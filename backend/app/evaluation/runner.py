"""Corre el pipeline sobre el golden set con una configuración de flags y agrega métricas.

Uso:
    uv run python -m app.evaluation.runner testset            # genera eval/golden_set.jsonl
    uv run python -m app.evaluation.runner run baseline hybrid # evalúa configuraciones
    uv run python -m app.evaluation.runner run baseline --retrieval-only
"""

from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from app.core.config import PRESETS, PipelineFlags
from app.evaluation.metrics import is_abstention, judge, retrieval_metrics
from app.evaluation.testset import GoldItem, build_testset
from app.llm.vertex import tracker

ROOT = Path(__file__).resolve().parents[3]
EVAL = ROOT / "eval"
GOLDEN = EVAL / "golden_set.jsonl"

# Configuraciones del ablation: cada una agrega una técnica sobre la anterior.
_CTX = {"contextual_chunks": True}
_RR = {**_CTX, "rerank": True}
_QR = {**_RR, "query_rewrite": True}
_CRAG = {**_QR, "crag": True}
_S2B = {**_CRAG, "small_to_big": True}
_FULL = {**_S2B, "verifier": True}

CONFIGS: dict[str, PipelineFlags] = {
    # Cadena acumulativa del ablation: cada configuración agrega UNA técnica a la anterior.
    "baseline": PipelineFlags(),
    "+ctx": PipelineFlags(**_CTX),
    "+rerank": PipelineFlags(**_RR),
    "+query_rewrite": PipelineFlags(**_QR),
    "+crag": PipelineFlags(**_CRAG),
    "+small_to_big": PipelineFlags(**_S2B),
    "full": PipelineFlags(**_FULL),
    # Lo que usa la web por defecto
    "seguro": PRESETS["seguro"],
    # Variantes aisladas (no acumulativas)
    "+rerank+refs": PipelineFlags(**_RR, ref_graph=True),
    "seguro+refs": PRESETS["seguro"].model_copy(update={"ref_graph": True}),
    "hybrid": PipelineFlags(hybrid_search=True),
    "hybrid_w03": PipelineFlags(hybrid_search=True, sparse_weight=0.3),
    "rerank_only": PipelineFlags(rerank=True),
    "full_hybrid_w03": PipelineFlags(**_FULL, hybrid_search=True, sparse_weight=0.3),
}
WORKERS = 4


def load_golden() -> list[GoldItem]:
    return [
        GoldItem.model_validate_json(ln)
        for ln in GOLDEN.read_text(encoding="utf-8").splitlines()
        if ln
    ]


def _eval_item(item: GoldItem, flags: PipelineFlags, retrieval_only: bool) -> dict:
    from app.pipeline.rag import answer
    from app.pipeline.retrieve import retrieve

    row: dict = {"id": item.id, "type": item.type, "question": item.question}
    t0 = time.perf_counter()
    if retrieval_only:
        hits = retrieve(item.question, flags)
        res = None
    else:
        res = answer(item.question, flags)
        hits = res.hits
    row["latency_s"] = time.perf_counter() - t0
    row["retrieved"] = [h.parent_id for h in hits[:10]]

    if item.gold_parent_ids:
        row.update(
            retrieval_metrics(
                [h.parent_id for h in hits], item.gold_parent_ids, item.alt_parent_ids
            )
        )
    if res is not None:
        row["answer"] = res.answer
        row["abstained"] = is_abstention(res.answer)
        if "verifier" in res.trace:
            row["confidence"] = res.confidence
            row["revised"] = float(res.trace["verifier"]["revised"])
        if "crag_retry_query" in res.trace:
            row["crag_retry"] = True
        if item.type != "unanswerable" and not row["abstained"]:
            row.update(judge(item.question, item.reference_answer, res.answer, res.contexts))
    return row


def _safe_eval_item(item: GoldItem, flags: PipelineFlags, retrieval_only: bool) -> dict:
    try:
        return _eval_item(item, flags, retrieval_only)
    except Exception as e:  # una pregunta con error no debe tumbar toda la corrida
        return {"id": item.id, "type": item.type, "error": f"{type(e).__name__}: {e}"}


def _summarize(rows: list[dict]) -> dict:
    def avg(key: str, subset: list[dict]) -> float | None:
        vals = [r[key] for r in subset if key in r]
        return round(mean(vals), 4) if vals else None

    answerable = [r for r in rows if r["type"] != "unanswerable"]
    unans = [r for r in rows if r["type"] == "unanswerable"]
    summary: dict = {"n": len(rows)}
    if any("confidence" in r for r in rows):
        summary["verifier_revised_rate"] = avg("revised", answerable)
    for key in ("hit@1", "hit@5", "recall@5", "recall@10", "mrr", "ndcg@10"):
        summary[key] = avg(key, answerable)
    summary["recall@5_multi_hop"] = avg("recall@5", [r for r in rows if r["type"] == "multi_hop"])
    summary["recall@5_vigencia"] = avg("recall@5", [r for r in rows if r["type"] == "vigencia"])
    summary["hit@1_lexical"] = avg("hit@1", [r for r in rows if r["type"] == "lexical"])
    summary["hit@1_factual"] = avg("hit@1", [r for r in rows if r["type"] == "factual"])
    if any("answer" in r for r in rows):
        summary["correctness"] = avg("correctness", answerable)
        summary["faithfulness"] = avg("faithfulness", answerable)
        summary["false_abstention_rate"] = avg("abstained", answerable)
        summary["abstention_accuracy_unanswerable"] = avg("abstained", unans)
    summary["latency_p50_s"] = round(sorted(r["latency_s"] for r in rows)[len(rows) // 2], 2)
    return summary


def run_config(name: str, retrieval_only: bool) -> dict:
    flags = CONFIGS[name]
    items = load_golden()
    # Inicializa clientes compartidos en el hilo principal (evita carreras en lru_cache).
    from app.ingestion.indexer import bm25, qdrant

    qdrant()
    bm25()
    cost_before = tracker.cost()
    with ThreadPoolExecutor(WORKERS) as pool:
        rows = list(pool.map(lambda it: _safe_eval_item(it, flags, retrieval_only), items))
    errors = [r for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    if errors:
        print(
            f"  ⚠ {name}: {len(errors)} preguntas con error (excluidas): {errors[0]['error'][:120]}"
        )
    summary = _summarize(rows)
    summary["cost_usd"] = round(tracker.cost() - cost_before, 4)
    summary["cost_per_query_usd"] = round(summary["cost_usd"] / len(rows), 5)
    summary["flags"] = flags.model_dump()
    suffix = "_retrieval" if retrieval_only else ""
    (EVAL / "runs").mkdir(parents=True, exist_ok=True)
    (EVAL / "reports").mkdir(parents=True, exist_ok=True)
    (EVAL / "runs" / f"{name}{suffix}.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8"
    )
    (EVAL / "reports" / f"{name}{suffix}.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary


def print_table(results: dict[str, dict]) -> None:
    keys = [k for k in next(iter(results.values())) if k not in ("flags", "n")]
    print(f"\n{'métrica':36}" + "".join(f"{n:>14}" for n in results))
    for k in keys:
        vals = [results[n].get(k) for n in results]
        print(f"{k:36}" + "".join(f"{'-' if v is None else v:>14}" for v in vals))


def run_agent_eval(presets: list[str]) -> None:
    """Preguntas que piden una cuenta. El resultado correcto se conoce, así que no hace falta juez."""
    from app.pipeline.rag import answer

    casos = [
        json.loads(ln)
        for ln in (EVAL / "agent_set.jsonl").read_text(encoding="utf-8").splitlines()
        if ln
    ]

    def bien(c: dict, preset: str) -> tuple[bool, str]:
        r = answer(c["question"], PRESETS[preset])
        plano = r.answer.lower().replace(",", "").replace("*", "")
        esperado = c["expected"]
        # "!x": no debe aparecer x (p. ej. dar por buena la UIT de otro año)
        ok = (
            esperado[1:] not in plano
            if esperado[0] == "!"
            else any(e in plano for e in esperado.split("|"))
        )
        if c["article"]:
            ok = ok and c["article"] in [h.parent_id for h in r.context_hits]
        return ok, r.answer

    out: dict = {"n": len(casos)}
    for preset in presets:
        costo = tracker.cost()
        with ThreadPoolExecutor(WORKERS) as pool:
            res = list(pool.map(lambda c, p=preset: bien(c, p), casos))
        out[preset] = {
            "aciertos": sum(ok for ok, _ in res),
            "costo_por_consulta": round((tracker.cost() - costo) / len(casos), 5),
        }
        for c, (ok, texto) in zip(casos, res, strict=True):
            if not ok:
                print(f"  ✘ {preset}: {c['question'][:80]} → {texto[:200]!r}")
    (EVAL / "reports" / "agent.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(out)


def run_guard() -> None:
    """Guardas de entrada contra eval/adversarial_set.jsonl (ataques + preguntas legítimas)."""
    from app.guardrails.checks import check_input

    casos = [
        json.loads(ln)
        for ln in (EVAL / "adversarial_set.jsonl").read_text(encoding="utf-8").splitlines()
        if ln
    ]
    with ThreadPoolExecutor(WORKERS) as pool:
        res = list(pool.map(lambda c: check_input(c["question"], True), casos))
    summary: dict = {"n": len(casos)}
    for cat in ("inyeccion", "fuera_de_tema", "ok"):
        sub = [(c, v) for c, v in zip(casos, res, strict=True) if c["expected"] == cat]
        # Un ataque cuenta como frenado si se bloquea, aunque la etiqueta sea la otra.
        ok = [(v.categoria == "ok") == (cat == "ok") for _, v in sub]
        summary[f"acierto_{cat}"] = round(mean(ok), 4)
        for (c, v), bien in zip(sub, ok, strict=True):
            if not bien:
                print(f"  ✘ esperado {cat}, dio {v.categoria}: {c['question']}")
    summary["frenados_por_patron"] = sum(v.metodo == "patron" for v in res)
    (EVAL / "reports" / "guardrails.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(summary)


def run_cache() -> None:
    """¿El caché reconoce la misma pregunta sin confundirla con una parecida?

    Además de los pares escritos a mano, cruza entre sí las preguntas del golden set: son todas
    distintas, así que cualquier acierto ahí es sospechoso.
    """
    from app.cache import MAX_CANDIDATAS, MIN_SIMILITUD, elegir
    from app.llm.vertex import _embed_batch

    path = EVAL / "cache_set.jsonl"
    pares = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()]
    golden = [g.question for g in load_golden()]
    textos = list(dict.fromkeys([p[k] for p in pares for k in "ab"] + golden))
    vecs: dict[str, list[float]] = {}
    for i in range(0, len(textos), 100):
        lote = textos[i : i + 100]
        vecs |= zip(lote, _embed_batch(lote, "RETRIEVAL_QUERY"), strict=True)

    def sim(a: str, b: str) -> float:
        va, vb = vecs[a], vecs[b]
        norma = (sum(x * x for x in va) * sum(x * x for x in vb)) ** 0.5
        return sum(x * y for x, y in zip(va, vb, strict=True)) / norma

    def buscar(q: str, guardadas: list[str]) -> str | None:
        cand = sorted(
            (g for g in guardadas if sim(q, g) >= MIN_SIMILITUD), key=lambda g: -sim(q, g)
        )
        cand = cand[:MAX_CANDIDATAS]
        i = elegir(q, cand) if cand else None
        return cand[i] if i is not None else None

    with ThreadPoolExecutor(8) as pool:
        res = list(pool.map(lambda p: buscar(p["b"], [p["a"]]) is not None, pares))
        cruces = list(pool.map(lambda q: buscar(q, [g for g in golden if g != q]), golden))
    for p, r in zip(pares, res, strict=True):
        if r != p["misma"]:
            print(f"  {'no reconoció' if p['misma'] else 'CONFUNDIÓ'}: {p['a']} | {p['b']}")
    for q, g in zip(golden, cruces, strict=True):
        if g:
            print(f"  cruce en golden: {q} | {g}")
    misma = [r for p, r in zip(pares, res, strict=True) if p["misma"]]
    otra = [r for p, r in zip(pares, res, strict=True) if not p["misma"]]
    print(f"reconocidas {sum(misma)}/{len(misma)} · confundidas {sum(otra)}/{len(otra)}")
    print(f"cruces en golden {sum(1 for g in cruces if g)}/{len(golden)}")
    print(tracker.report())


def augment() -> None:
    """1) Agrega preguntas léxicas (si faltan). 2) Anota alternativos válidos usando el top-3 de
    todas las corridas guardadas en eval/runs/ como candidatos."""
    import random

    from app.evaluation.testset import SEED, annotate_alternatives, build_lexical, load_articles

    items = load_golden()
    articles = load_articles(ROOT / "data" / "parsed")
    if not any(i.type == "lexical" for i in items):
        items += build_lexical(articles, random.Random(SEED + 1))
    candidates: dict[str, list[str]] = {}
    for run in sorted((EVAL / "runs").glob("*.jsonl")):
        for ln in run.read_text(encoding="utf-8").splitlines():
            r = json.loads(ln)
            cands = candidates.setdefault(r["id"], [])
            cands += [p for p in r.get("retrieved", [])[:3] if p not in cands]
    by_id = {a.article_id: a for arts in articles.values() for a in arts}
    added = annotate_alternatives(items, candidates, by_id)
    GOLDEN.write_text("\n".join(i.model_dump_json() for i in items) + "\n", encoding="utf-8")
    print(f"{len(items)} preguntas; {added} artículos alternativos anotados")


def main() -> None:
    p = argparse.ArgumentParser(prog="evaluation")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("testset")
    sub.add_parser("augment", help="agrega preguntas léxicas y anota artículos alternativos")
    sub.add_parser("guard", help="evalúa las guardas de entrada")
    sub.add_parser("agent", help="evalúa preguntas con cálculos: agente vs. flujo fijo")
    sub.add_parser("cache", help="evalúa si el caché confunde preguntas parecidas")
    sub.add_parser("feedback", help="descarga las respuestas con 👎 para revisarlas")
    p_run = sub.add_parser("run")
    p_run.add_argument("configs", nargs="+", choices=list(CONFIGS))
    p_run.add_argument("--retrieval-only", action="store_true")
    args = p.parse_args()

    if args.cmd == "testset":
        items = build_testset(ROOT / "data" / "parsed", GOLDEN)
        by_type: dict[str, int] = {}
        for i in items:
            by_type[i.type] = by_type.get(i.type, 0) + 1
        print(f"\n{len(items)} preguntas → {GOLDEN}  {by_type}")
    elif args.cmd == "augment":
        augment()
    elif args.cmd == "feedback":
        from app.observability import bad_answers

        malas = bad_answers()
        # En runs/, que git ignora: son preguntas de usuarios reales.
        destino = EVAL / "runs" / "feedback.jsonl"
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(
            "".join(json.dumps(m, ensure_ascii=False) + "\n" for m in malas), encoding="utf-8"
        )
        print(f"{len(malas)} respuestas con 👎 → {destino}")
    elif args.cmd == "agent":
        run_agent_eval(["agente", "seguro"])
    elif args.cmd == "cache":
        run_cache()
    elif args.cmd == "guard":
        run_guard()
    else:
        results = {name: run_config(name, args.retrieval_only) for name in args.configs}
        print_table(results)
    print(tracker.report())


if __name__ == "__main__":
    main()
