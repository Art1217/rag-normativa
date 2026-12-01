"""CLI de ingesta.

Uso:
    uv run python -m app.ingestion.cli parse            # PDFs → artículos y chunks (JSONL)
    uv run python -m app.ingestion.cli index [--recreate] [--only doc_id]
                                                        # JSONL → embeddings → Qdrant
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from statistics import mean

import yaml

from app.ingestion.chunking import chunk_articles, split_articles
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


def cmd_parse(args: argparse.Namespace) -> None:
    PARSED.mkdir(parents=True, exist_ok=True)
    total_a = total_c = 0
    print(f"{'doc':22} {'págs':>5} {'artíc.':>6} {'chunks':>6} {'normas':>6} {'chars/chunk':>11}")
    for src in load_sources(Path(args.sources)):
        pdf = DATA / "raw" / f"{src.id}.pdf"
        lines = parse_pdf(pdf)
        articles = split_articles(lines, src)
        chunks = chunk_articles(articles, src)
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
    from app.ingestion.indexer import ensure_collections, index_articles, index_chunks, qdrant
    from app.llm.vertex import tracker

    ensure_collections(recreate=args.recreate)
    t0 = time.time()
    for src in load_sources(Path(args.sources)):
        if args.only and src.id != args.only:
            continue
        chunks: list[Chunk] = load_jsonl(PARSED / f"{src.id}.chunks.jsonl", Chunk)
        articles: list[Article] = load_jsonl(PARSED / f"{src.id}.articles.jsonl", Article)
        with_ctx = any(c.context for c in chunks)
        n = index_chunks(chunks, with_context=with_ctx)
        index_articles(articles)
        print(f"  {src.id:22} {n:5} chunks  {len(articles):4} artículos  ctx={with_ctx}")
    from app.core.config import get_settings

    info = qdrant().get_collection(get_settings().qdrant_collection)
    print(f"Qdrant: {info.points_count} puntos en {time.time() - t0:.0f}s")
    print(tracker.report())


def main() -> None:
    parser = argparse.ArgumentParser(prog="ingestion")
    parser.add_argument("--sources", default=str(DATA / "sources.yaml"))
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("parse").set_defaults(func=cmd_parse)
    p_index = sub.add_parser("index")
    p_index.add_argument("--recreate", action="store_true", help="borra y recrea las colecciones")
    p_index.add_argument("--only", help="indexar solo este doc_id")
    p_index.set_defaults(func=cmd_index)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
