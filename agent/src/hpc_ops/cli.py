"""Command-line entry point for hpc-ops."""

import argparse
from collections.abc import Sequence

from hpc_ops import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hpc-ops",
        description="Ask operations questions about an HPC or GPU cluster.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0
