"""
:File:      q1q3/cli.py

:Details:   Provides conversion, inspection, tool discovery, and web server
            commands with configurable console logging.

:Date:      2026-12-22
:Author:    Mick K
"""

import argparse
import json
import logging
import os
from pathlib import Path
import sys
import zipfile

from . import __version__
from .model import ConversionError
from .pipeline import Options, convert, inspect
from .tools import TOOL_NAMES, doctor


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="q1q3", description="Best-effort Q3/QL to QuakeWorld conversion.")
    root.add_argument("--version", action="version", version=__version__)
    root.add_argument("--log-level", type=str.upper, default="INFO",
                      choices=("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"),
                      help="Console logging verbosity (default: INFO); logs go to stderr.")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="Locate external tools (also configurable with Q1Q3_<TOOL>).")
    examine = commands.add_parser("inspect", help="Inspect a BSP, MAP, or a selected map in a PK3.")
    examine.add_argument("source", type=Path)
    examine.add_argument("--map-name", help="Map basename to select from a multi-map PK3.")
    conversion = commands.add_parser("convert", help="Produce an editable MAP/WAD, textures, and a review report.")
    conversion.add_argument("source", type=Path)
    conversion.add_argument("-o", "--output", required=True, type=Path, help="New or empty output directory.")
    conversion.add_argument("--assets", action="append", type=Path, default=[], help="Asset directory or PK3; repeat, later wins.")
    conversion.add_argument("--mapping", type=Path, help="Semicolon source;target CSV overrides for the legacy mapping.")
    conversion.add_argument("--map-name")
    conversion.add_argument("--compile", action="store_true", help="Also run qbsp, vis and light for standard BSP29.")
    conversion.add_argument("--max-texture-size", type=int, default=256, choices=(32, 64, 128, 256, 512))
    conversion.add_argument("--patch-subdivisions", type=int, default=4, choices=range(1, 9))
    conversion.add_argument("--patch-thickness", type=float, default=2)
    patch_handling = conversion.add_mutually_exclusive_group()
    patch_handling.add_argument("--skip-patches", dest="skip_patches", action="store_true",
                                help="Omit curved patch surfaces (the default).")
    patch_handling.add_argument("--keep-patches", dest="skip_patches", action="store_false",
                                help="Tessellate curved patches into brushes.")
    conversion.set_defaults(skip_patches=True)
    conversion.add_argument("--timeout", type=int, default=600, help="Per-tool timeout in seconds.")
    conversion.add_argument("--full-vis", action="store_true", help="Use full VIS instead of fast preview VIS.")
    for tool in TOOL_NAMES:
        conversion.add_argument("--" + tool, help=f"Path to {tool}.")
    serve = commands.add_parser("serve", help="Run the local web menu.")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8080)
    serve.add_argument("--data", type=Path, default=Path(os.environ.get("Q1Q3_DATA", "data")))
    serve.add_argument("--assets", type=Path, default=Path(os.environ.get("Q1Q3_ASSETS", "assets")))
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    try:
        if args.command == "doctor":
            result = doctor()
            print(json.dumps(result, indent=2))
            return 0 if all(tool["available"] for tool in result.values()) else 1
        if args.command == "inspect":
            print(json.dumps(inspect(args.source, args.map_name), indent=2))
            return 0
        if args.command == "serve":
            import uvicorn
            from .web import create_app

            uvicorn.run(create_app(args.data, args.assets), host=args.host, port=args.port,
                        log_level=args.log_level.lower())
            return 0
        values = vars(args).copy()
        values.pop("command")
        values.pop("log_level")
        values["tools"] = {name: values.pop(name) for name in TOOL_NAMES if getattr(args, name)}
        for name in TOOL_NAMES:
            values.pop(name, None)
        report = convert(Options(**values))
        print(f"{report.status}: {args.output.resolve()}")
        print(f"Review report.txt ({len(report.issues)} finding categories).")
        return 0
    except (ConversionError, OSError, UnicodeError, zipfile.BadZipFile) as exc:
        print(f"q1q3: {exc}", file=sys.stderr)
        return 1
