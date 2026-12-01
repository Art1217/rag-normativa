"""CLI de ingesta.

Uso:
    uv run python -m app.ingestion.cli parse   # PDFs locales → artículos y chunks en JSONL + estadísticas
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean

import yaml

from app.ingestion.chunking import chunk_articles, split_articles
from app.ingestion.models import Source
from app.ingestion.parsers import parse_pdf

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data"


def load_sources(path: Path) -> list[Source]:
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [Source(**s) for s in cfg["sources"]]


def cmd_parse(args: argparse.Namespace) -> None:
    out_dir = DATA / "parsed"
    out_dir.mkdir(parents=True, exist_ok=True)
    total_a = total_c = 0
    print(f"{'doc':22} {'págs':>5} {'artíc.':>6} {'chunks':>6} {'normas':>6} {'chars/chunk':>11}")
    for src in load_sources(Path(args.sources)):
        pdf = DATA / "raw" / f"{src.id}.pdf"
        lines = parse_pdf(pdf)
        articles = split_articles(lines, src)
        chunks = chunk_articles(articles, src)
        (out_dir / f"{src.id}.articles.jsonl").write_text(
            "\n".join(a.model_dump_json() for a in articles), encoding="utf-8"
        )
        (out_dir / f"{src.id}.chunks.jsonl").write_text(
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
    (out_dir / "_summary.json").write_text(json.dumps(summary), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(prog="ingestion")
    parser.add_argument("--sources", default=str(DATA / "sources.yaml"))
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("parse").set_defaults(func=cmd_parse)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
