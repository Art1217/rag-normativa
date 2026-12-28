"""CLI de ingesta.

Uso:
    uv run python -m app.ingestion.cli parse            # PDFs → artículos y chunks (JSONL)
    uv run python -m app.ingestion.cli contextualize [--only doc_id]   # contexto por chunk (LLM)
    uv run python -m app.ingestion.cli index [--recreate] [--only doc_id]
                                                        # JSONL → embeddings → Qdrant
    uv run python -m app.ingestion.cli reindex [--only doc_id] [--simular] [--forzar] [--aprobar]
                                                        # descarga y actualiza solo lo que cambió
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from statistics import mean

import yaml

from app.ingestion.chunking import chunk_articles, split_articles
from app.ingestion.curation import curar
from app.ingestion.models import Article, Chunk, Source
from app.ingestion.parsers import parse_pdf

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data"
PARSED = DATA / "parsed"


def load_sources(path: Path) -> list[Source]:
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [Source(**s) for s in cfg["sources"]]


def load_jsonl(path: Path, model: type[Article] | type[Chunk]) -> list:
    return [model.model_validate_json(ln) for ln in path.read_text(encoding="utf-8").splitlines()]


def _keep_contexts(chunks: list[Chunk], previous: Path) -> list[Chunk]:
    """Re-parsear no debe tirar los contextos ya generados (y pagados): si el chunk existe con el
    mismo texto, se conserva su contexto."""
    if not previous.exists():
        return chunks
    old = {c.chunk_id: c for c in load_jsonl(previous, Chunk)}
    return [
        c.model_copy(update={"context": old[c.chunk_id].context})
        if c.chunk_id in old and old[c.chunk_id].text == c.text
        else c
        for c in chunks
    ]


def cmd_contextualize(args: argparse.Namespace) -> None:
    from app.ingestion.contextualizer import contextualize, summarize_document
    from app.llm.vertex import tracker

    summaries_path = PARSED / "_summaries.json"
    summaries = (
        json.loads(summaries_path.read_text(encoding="utf-8")) if summaries_path.exists() else {}
    )
    for src in load_sources(Path(args.sources)):
        if args.only and src.id != args.only:
            continue
        chunks_path = PARSED / f"{src.id}.chunks.jsonl"
        chunks: list[Chunk] = load_jsonl(chunks_path, Chunk)
        articles: list[Article] = load_jsonl(PARSED / f"{src.id}.articles.jsonl", Article)
        if src.id not in summaries:
            summaries[src.id] = summarize_document(src.titulo, articles)
            summaries_path.write_text(
                json.dumps(summaries, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        t0 = time.time()
        pending = sum(1 for c in chunks if not c.context)
        chunks = contextualize(chunks, articles, summaries[src.id])
        chunks_path.write_text("\n".join(c.model_dump_json() for c in chunks), encoding="utf-8")
        print(
            f"  {src.id:22} {pending:5} chunks contextualizados en {time.time() - t0:.0f}s"
            f"  (acumulado ${tracker.cost():.3f})"
        )
    print(tracker.report())


def cmd_parse(args: argparse.Namespace) -> None:
    PARSED.mkdir(parents=True, exist_ok=True)
    total_a = total_c = 0
    print(f"{'doc':22} {'págs':>5} {'artíc.':>6} {'chunks':>6} {'normas':>6} {'chars/chunk':>11}")
    for src in load_sources(Path(args.sources)):
        pdf = DATA / "raw" / f"{src.id}.pdf"
        lines = parse_pdf(pdf)
        articles = split_articles(lines, src)
        chunks = _keep_contexts(chunk_articles(articles, src), PARSED / f"{src.id}.chunks.jsonl")
        (PARSED / f"{src.id}.articles.jsonl").write_text(
            "\n".join(a.model_dump_json() for a in articles), encoding="utf-8"
        )
        (PARSED / f"{src.id}.chunks.jsonl").write_text(
            "\n".join(c.model_dump_json() for c in chunks), encoding="utf-8"
        )
        pages = lines[-1].page if lines else 0
        normas = len({a.segment for a in articles})
        avg = int(mean(len(c.text) for c in chunks)) if chunks else 0
        print(f"{src.id:22} {pages:5} {len(articles):6} {len(chunks):6} {normas:6} {avg:11}")
        total_a += len(articles)
        total_c += len(chunks)
    print(f"{'TOTAL':22} {'':5} {total_a:6} {total_c:6}")
    summary = {"articles": total_a, "chunks": total_c}
    (PARSED / "_summary.json").write_text(json.dumps(summary), encoding="utf-8")


def cmd_index(args: argparse.Namespace) -> None:
    from app.cache import bump_corpus_version
    from app.ingestion.indexer import ensure_collections, index_articles, index_chunks, qdrant
    from app.llm.vertex import tracker

    ensure_collections(recreate=args.recreate)
    t0 = time.time()
    for src in load_sources(Path(args.sources)):
        if args.only and src.id != args.only:
            continue
        chunks: list[Chunk] = load_jsonl(PARSED / f"{src.id}.chunks.jsonl", Chunk)
        articles: list[Article] = load_jsonl(PARSED / f"{src.id}.articles.jsonl", Article)
        chunks = [c.model_copy(update=curar(c.parent_id, c.norma)) for c in chunks]
        articles = [a.model_copy(update=curar(a.article_id, a.norma)) for a in articles]
        with_ctx = any(c.context for c in chunks)
        n = index_chunks(chunks, with_context=with_ctx)
        index_articles(articles)
        print(f"  {src.id:22} {n:5} chunks  {len(articles):4} artículos  ctx={with_ctx}")
    bump_corpus_version()
    from app.core.config import get_settings

    info = qdrant().get_collection(get_settings().qdrant_collection)
    print(f"Qdrant: {info.points_count} puntos en {time.time() - t0:.0f}s")
    print(tracker.report())


def cmd_curate(args: argparse.Namespace) -> None:
    """Aplica curation.py sobre lo ya indexado: solo cambia metadatos, no recalcula embeddings."""
    from collections import Counter, defaultdict

    from app.cache import bump_corpus_version
    from app.ingestion.indexer import curate_payloads

    grupos: dict[tuple, list[str]] = defaultdict(list)
    for src in load_sources(Path(args.sources)):
        for a in load_jsonl(PARSED / f"{src.id}.articles.jsonl", Article):
            c = curar(a.article_id, a.norma)
            grupos[(c["norma"], c["estado"], c["nota_vigencia"])].append(a.article_id)
    for (norma, estado, nota), ids in grupos.items():
        curate_payloads(ids, {"norma": norma, "estado": estado, "nota_vigencia": nota})
    bump_corpus_version()
    print(Counter({}) + sum((Counter({e: len(i)}) for (_, e, _), i in grupos.items()), Counter()))


def cmd_refs(args: argparse.Namespace) -> None:
    from app.graph_refs.extract import build_graph, save_graph

    articles = [
        a.model_copy(update=curar(a.article_id, a.norma))
        for src in load_sources(Path(args.sources))
        for a in load_jsonl(PARSED / f"{src.id}.articles.jsonl", Article)
    ]
    graph = build_graph(articles)
    save_graph(graph)
    print(f"{len(graph)} artículos citan a otros; {sum(map(len, graph.values()))} referencias")


def cmd_reindex(args: argparse.Namespace) -> None:
    from app.ingestion.reindex import reindexar
    from app.llm.vertex import tracker

    fuentes = [s for s in load_sources(Path(args.sources)) if args.only in (None, s.id)]
    if args.aprobar and not args.only:
        sys.exit("--aprobar se usa documento por documento: agrega --only")
    estados = reindexar(fuentes, forzar=args.forzar, simular=args.simular, aprobar=args.aprobar)
    print(tracker.report())
    pendientes = [d for d, e in estados.items() if e in ("revision", "error")]
    if pendientes:
        sys.exit(f"Necesitan atención: {', '.join(pendientes)}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="ingestion")
    parser.add_argument("--sources", default=str(DATA / "sources.yaml"))
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("parse").set_defaults(func=cmd_parse)
    p_ctx = sub.add_parser("contextualize", help="genera contexto por chunk con un LLM")
    p_ctx.add_argument("--only", help="solo este doc_id")
    p_ctx.set_defaults(func=cmd_contextualize)
    sub.add_parser("curate", help="actualiza vigencia y nombres en Qdrant").set_defaults(
        func=cmd_curate
    )
    sub.add_parser("refs", help="construye el grafo de referencias").set_defaults(func=cmd_refs)
    p_index = sub.add_parser("index")
    p_index.add_argument("--recreate", action="store_true", help="borra y recrea las colecciones")
    p_index.add_argument("--only", help="indexar solo este doc_id")
    p_index.set_defaults(func=cmd_index)
    p_re = sub.add_parser("reindex", help="descarga las fuentes y actualiza solo lo que cambió")
    p_re.add_argument("--only", help="solo este doc_id")
    p_re.add_argument("--simular", action="store_true", help="muestra los cambios sin aplicarlos")
    p_re.add_argument("--forzar", action="store_true", help="compara aunque el PDF sea el mismo")
    p_re.add_argument("--aprobar", action="store_true", help="publica un cambio ya revisado")
    p_re.set_defaults(func=cmd_reindex)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
