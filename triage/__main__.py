"""Command line. Works on any triage.json, whichever tool wrote it.

    python -m triage validate triage.json
    python -m triage render   triage.json --out out [--signoff signoff.csv]
    python -m triage sheet    triage.json --out out/signoff.csv
    python -m triage status   triage.json [--signoff signoff.csv]

`status` exits with code 1 while any red item is unreviewed, so it can gate a later step
(sending a letter, filing a document) on a person having looked at every red flag.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import render, signoff
from .model import Report, validate


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="triage")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("validate", "render", "sheet", "status"):
        a = sub.add_parser(name)
        a.add_argument("report")
        if name in ("render", "status"):
            a.add_argument("--signoff", help="a filled-in sign-off sheet (CSV)")
        if name in ("render", "sheet"):
            a.add_argument("--out", required=True)
    args = p.parse_args(argv)

    r = Report.load(args.report)
    errors = validate(r)
    if errors:
        print("\n".join(f"invalid: {e}" for e in errors), file=sys.stderr)
        return 2
    if args.cmd == "validate":
        print(f"ok: {len(r.items)} items, report {r.fingerprint()}")
        return 0
    if args.cmd == "sheet":
        print(signoff.sheet(r, Path(args.out)))
        return 0

    signs = signoff.load(r, Path(args.signoff)) if getattr(args, "signoff", None) else {}
    if args.cmd == "render":
        for path in render.write(r, Path(args.out), signs):
            print(path)
        return 0

    st = signoff.status(r, signs)
    print(f"report {st['fingerprint']}: {st['reviewed']} of {st['to_review']} items signed off")
    for level in ("red", "amber", "green"):
        if st[f"{level}_open"]:
            print(f"  {level} still open: {', '.join(st[f'{level}_open'])}")
    return 1 if st["red_open"] else 0


if __name__ == "__main__":
    sys.exit(main())
