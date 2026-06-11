from __future__ import annotations

import argparse
from pathlib import Path

from wc26.data.sources import ingest_stage7
from wc26.data.stage7 import (
    audit_normalized_data,
    format_audit,
    load_normalized_stage7,
    normalize_stage7,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m wc26.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest = subparsers.add_parser("ingest")
    ingest.add_argument("--stage", choices=["stage7"], required=True)
    ingest.add_argument(
        "--source",
        choices=["all", "worldcup", "internationals", "leagues", "football_data", "statsbomb"],
        default="all",
    )
    ingest.add_argument("--data-root", default="data")
    ingest.add_argument("--force", action="store_true")

    normalize = subparsers.add_parser("normalize")
    normalize.add_argument("--stage", choices=["stage7"], required=True)
    normalize.add_argument("--data-root", default="data")

    audit = subparsers.add_parser("data-audit")
    audit.add_argument("--stage", choices=["stage7"], required=True)
    audit.add_argument("--data-root", default="data")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    data_root = Path(args.data_root)

    if args.command == "ingest":
        counts = ingest_stage7(data_root=data_root, source=args.source, force=args.force)
        for source, count in counts.items():
            print(f"{source}: {count} raw documents available")
        return 0

    if args.command == "normalize":
        data = normalize_stage7(data_root=data_root)
        print(f"normalized_match_count: {len(data.matches)}")
        print(f"teams: {len(data.teams)}")
        print(f"competitions: {len(data.competitions)}")
        return 0

    if args.command == "data-audit":
        data = load_normalized_stage7(data_root=data_root)
        if not data.matches:
            data = normalize_stage7(data_root=data_root)
        print(format_audit(audit_normalized_data(data)))
        return 0

    parser.error(f"Unsupported command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

