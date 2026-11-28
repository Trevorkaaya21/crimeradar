"""Command line: python -m pipeline <command>. `make refresh` runs the whole chain."""

from __future__ import annotations

import argparse
import json
import sys

from . import config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    ingest = sub.add_parser("ingest", help="download new Seattle crime data into data/bronze")
    ingest.add_argument("--full", action="store_true", help="re-download all history, not just the last 90 days")
    sub.add_parser("status", help="show what is stored locally")
    sub.add_parser("export", help="write clean tables for Tableau and the app to data/exports")
    sub.add_parser("charts", help="draw presentation charts into presentation/charts")
    args = parser.parse_args(argv)

    if args.command == "ingest":
        from .ingest import run
        run(force_full=args.full)
    elif args.command == "status":
        path = config.state_path()
        print(json.dumps(json.loads(path.read_text()), indent=2) if path.exists() else "No data yet: run `make ingest`.")
    elif args.command == "export":
        from .export import run
        run()
    elif args.command == "charts":
        from .charts import run
        run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
