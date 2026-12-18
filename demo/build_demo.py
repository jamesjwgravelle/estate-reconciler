"""Build the clickable web demo: one static HTML page that replays real runs of the tool.

    python demo/build_demo.py demo/matters.json --out demo/dist/index.html

The page does not run the reconciler in the browser. For each matter listed in the config this
script runs the real command line (`analyze`, or `report` with a saved investigation), reads the
triage report, the one-page memo and the matter's own documents, and writes them into the page as
data. The page then lets a visitor pick a matter, replay the run, work through the red-first
review list, open the cited lines of each source document, read the playbook and sign items off.

Config: a JSON list, one object per matter:

    {"id": "hartwell", "folder": "demo_matter", "title": "Estate of ...", "short": "Hartwell",
     "place": "Ontario", "blurb": "one sentence",
     "investigations": "evals/last_agent_run.json",        (optional: saved stage 2 run)
     "key": "path/to/ground_truth.json",                    (optional: held-out answer key)
     "eval": "demo",                                        (optional: score against evals/ground_truth.json)
     "first_run": "17 of 23 found, 21 false positives",     (optional: score before any fixes)
     "intake": false}                                       (optional: leave the matter's intake.csv out)

--playbook FILE swaps in another playbook (same columns) for the page: the Playbook tab shows
it, and each item's steps that came from the real playbook are replaced by that file's steps.
Use it to publish an illustrative playbook while keeping the working one private.

Relative paths are read from the repository root. Only fictional matters belong in a config:
the page publishes every document in each folder. Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TEXT = {".txt", ".csv", ".md"}


def run(args: list[str]) -> None:
    subprocess.run([sys.executable, "-m", "reconciler", *args], cwd=ROOT, check=True,
                   stdout=subprocess.DEVNULL)


def read_files(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8", errors="replace")
            for p in sorted(folder.rglob("*")) if p.is_file() and p.suffix.lower() in TEXT}


def locate(files: dict[str, str], doc: str, locator: str) -> tuple[str | None, int, int]:
    """Turn an evidence locator ("line 7", "lines 14-18", "row D-04", "header") into a line span."""
    path = doc if doc in files else next((p for p in files if p.endswith("/" + doc) or p == doc), None)
    if not path:
        return None, 0, 0
    lines = files[path].splitlines()
    loc = locator.lower().strip()
    if m := re.match(r"lines? (\d+)(?:\s*[-–]\s*(\d+))?", loc):
        a = int(m.group(1))
        return path, a, int(m.group(2) or a)
    if loc == "header":
        return path, 1, min(6, len(lines))
    if m := re.match(r"row (\S+)", locator.strip(), re.I):
        key = m.group(1)
        for n, line in enumerate(lines, start=1):
            if line.split(",", 1)[0].strip().strip('"') == key:
                return path, n, n
        if key.isdigit():   # numbered data row, counting the header as row 1
            n = int(key)
            return path, n, n
    return path, 0, 0


def memo_paragraphs(md: str) -> list[dict]:
    """The memo's Markdown is simple: a heading, an italic line, then paragraphs led by a bold phrase."""
    out = []
    for block in md.strip().split("\n\n")[2:]:
        m = re.match(r"\*\*(.+?)\*\*\s*(.*)", block.strip(), re.S)
        out.append({"lead": m.group(1), "text": m.group(2)} if m else {"lead": "", "text": block.strip()})
    return out


def playbook(path: Path = ROOT / "reconciler" / "review_playbook.csv") -> list[dict]:
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.reader(f):
            if not r or r[0] == "type" or r[0].startswith("#"):
                continue
            rows.append({"type": r[0], "label": r[1], "priority": r[2], "why": r[3],
                         "verify": [v for v in r[4:] if v.strip()]})
    return rows


def score(entry: dict, folder: Path) -> dict | None:
    if entry.get("key"):
        from evals.run_heldout import score as heldout
        r = heldout(str(folder), str(ROOT / entry["key"]))
        return {"found": len(r["found"]), "total": r["total"], "decoy_flags": len(r["on_decoys"]),
                "false_positives": len(r["false_positives"]), "first_run": entry.get("first_run", "")}
    if entry.get("eval") == "demo":
        from evals.run_eval import load_truth
        from reconciler.checks import run_all
        from reconciler.ingest import load_matter
        truth = load_truth()
        raised = {(f.type, f.key) for f in run_all(load_matter(folder))}
        real = {k for k, v in truth.items() if v == "real"}
        decoys = {k for k, v in truth.items() if v == "decoy"}
        return {"found": len(raised & real), "total": len(real), "decoy_flags": len(raised & decoys),
                "false_positives": len(raised - set(truth)), "first_run": entry.get("first_run", "")}
    return None


def build_matter(entry: dict, swap: dict[str, list[str]] | None = None) -> dict:
    folder = (ROOT / entry["folder"]).resolve()
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as copy:
        if entry.get("intake") is False and (folder / "intake.csv").exists():
            folder = Path(copy) / folder.name
            shutil.copytree((ROOT / entry["folder"]).resolve(), folder, ignore=shutil.ignore_patterns("intake.csv"))
        if entry.get("investigations"):
            (Path(tmp) / "investigations.json").write_text(
                (ROOT / entry["investigations"]).read_text(encoding="utf-8"), encoding="utf-8")
            run(["report", str(folder), "--out", tmp, "--title", entry["title"]])
        else:
            run(["analyze", str(folder), "--out", tmp, "--title", entry["title"]])
        report = json.loads((Path(tmp) / "triage.json").read_text(encoding="utf-8"))
        memo = (Path(tmp) / "review_memo.md").read_text(encoding="utf-8")
        files = read_files(folder)
        sc = score(entry, folder)
    if swap:
        real = {r["type"]: r["verify"] for r in playbook()}
        for item in report["items"]:
            t = next((t for t in item.get("tags", []) if t in real), None)
            if t and item["verify"] == real[t]:
                item["verify"] = swap.get(t, [])
    for item in report["items"]:
        for ev in item["evidence"]:
            ev["path"], ev["from"], ev["to"] = locate(files, ev["doc"], ev["locator"])
    keep = {k: entry[k] for k in ("id", "title", "short", "place", "blurb") if k in entry}
    return {**keep, "report": report, "memo": memo_paragraphs(memo), "files": files,
            "score": sc, "investigated": bool(entry.get("investigations"))}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("config")
    p.add_argument("--out", default=str(ROOT / "demo" / "dist" / "index.html"))
    p.add_argument("--playbook", help="publish this playbook in place of the working one (e.g. demo/playbook_illustrative.csv)")
    a = p.parse_args()
    entries = json.loads(Path(a.config).read_text(encoding="utf-8"))
    pb = playbook(Path(a.playbook)) if a.playbook else playbook()
    swap = {r["type"]: r["verify"] for r in pb} if a.playbook else None
    data = {"matters": [build_matter(e, swap) for e in entries], "playbook": pb, "illustrative": bool(a.playbook)}
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page = (ROOT / "demo" / "template.html").read_text(encoding="utf-8").replace("/*DATA*/null", blob)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    for m in data["matters"]:
        items = m["report"]["items"]
        print(f"{m['short']:<12} {sum(i['risk'] == 'red' and i['result'] == 'flag' for i in items):>3} red  "
              f"{len(items):>3} items  {len(m['files']):>3} files")
    print(f"wrote {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
