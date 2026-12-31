"""CLI: python -m buildbible.tracks list|suggest|preview (read-only)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .service import ProductionTracks, TrackLink


def main() -> int:
    parser = argparse.ArgumentParser(description="BuildBible production tracks (preview only)")
    parser.add_argument("--catalog-dir", type=Path, help="Add local custom track JSON manifests")
    operations = parser.add_subparsers(dest="command", required=True)
    operations.add_parser("list", help="Show available production paths")

    suggest = operations.add_parser("suggest", help="Suggest tracks from an author's explicit goal")
    suggest.add_argument("--goal", required=True)

    preview = operations.add_parser("preview", help="Compose tracks without changing a project")
    preview.add_argument("--goal", required=True)
    preview.add_argument("tracks", nargs="+")
    preview.add_argument(
        "--link", action="append", default=[], metavar="FROM=TO",
        help="Explicit dependency between qualified stages, e.g. game:vertical_slice=film:animatic",
    )
    args = parser.parse_args()
    try:
        registry = ProductionTracks(args.catalog_dir)
    except ValueError as exc:
        parser.error(str(exc))
    if args.command == "list":
        result = registry.list_tracks()
    elif args.command == "suggest":
        result = {"goal": args.goal, "candidates": registry.suggest(args.goal)}
    else:
        connections = []
        for expression in args.link:
            if "=" not in expression:
                parser.error(f"Expected FROM=TO in --link, got {expression!r}")
            source, destination = expression.split("=", 1)
            connections.append(TrackLink(from_stage=source, to_stage=destination))
        try:
            result = registry.preview(args.goal, args.tracks, connections)
        except ValueError as exc:
            parser.error(str(exc))
    # ASCII JSON keeps CLI output portable across Windows legacy code pages.
    # Consumers decoding JSON recover the original Unicode strings.
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
