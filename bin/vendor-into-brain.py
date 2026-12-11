#!/usr/bin/env python3
"""Vendor this extension into a company brain and route it from the brain's ROUTING.md.

The toolkit wires exactly one company brain per project, and mx-office only follows routed
files inside the brain folder. So the extension is copied into the brain at ext/mxagile/
(from a commit of this repository, never from a working tree) and its routing rows are
written into the brain's ROUTING.md between markers, with paths prefixed ext/mxagile/.
Company rules that refine an extension rule belong ABOVE that block, in the brain's own rows.

  python3 bin/vendor-into-brain.py <brain-dir> [--ref <tag-or-commit>]   (default ref: HEAD)

Only <brain-dir>/ext/mxagile/ and the marked block in <brain-dir>/ROUTING.md are changed.
Nothing is committed; review the brain's diff and commit it there.
"""
from __future__ import annotations

import argparse
import io
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = Path("ext/mxagile")
LEAVE_OUT = ("tests/", "examples/")  # the brain needs the content, not the extension's own checks
ROWS_BEGIN, ROWS_END = "<!-- MXAGILE-EXT:ROWS:BEGIN -->", "<!-- MXAGILE-EXT:ROWS:END -->"
BRAIN_BEGIN, BRAIN_END = "<!-- MXAGILE-EXT:BEGIN -->", "<!-- MXAGILE-EXT:END -->"
PREFIXABLE = re.compile(r"`((?:skills|products|bin|scripts|templates)/[^`]+)`")


def git(*args: str, binary: bool = False):
    result = subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=not binary)
    return result.stdout


def extension_rows(routing_text: str) -> list[str]:
    start, end = routing_text.index(ROWS_BEGIN), routing_text.index(ROWS_END)
    lines = [line for line in routing_text[start + len(ROWS_BEGIN):end].splitlines() if line.startswith("|")]
    return [PREFIXABLE.sub(lambda m: f"`{TARGET.as_posix()}/{m.group(1)}`", line) for line in lines]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("brain", type=Path)
    parser.add_argument("--ref", default="HEAD")
    args = parser.parse_args()
    brain = args.brain.resolve()
    if not (brain / "README.md").is_file() or not (brain / "ROUTING.md").is_file():
        parser.error(f"{brain} is not a company brain (README.md and ROUTING.md required)")
    commit = git("rev-parse", "--verify", args.ref + "^{commit}").strip()
    archive = git("archive", "--format=tar", commit, binary=True)

    target = brain / TARGET
    if target.exists():
        shutil.rmtree(target)
    count = 0
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar.getmembers():
            if not member.isfile() or member.name.startswith(LEAVE_OUT):
                continue
            destination = target / member.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(tar.extractfile(member).read())
            count += 1
    (target / "VERSION").write_text(f"commit {commit}\nref {args.ref}\n", encoding="utf-8")

    rows = extension_rows((target / "ROUTING.md").read_text(encoding="utf-8"))
    block = "\n".join([BRAIN_BEGIN,
                       f"MxAgile Extension {commit[:12]}, vendored by ext/mxagile/bin/vendor-into-brain.py. "
                       "Do not edit between the markers; company rules that refine these rows go above this block.",
                       "", *rows, BRAIN_END])
    routing_path = brain / "ROUTING.md"
    routing = routing_path.read_text(encoding="utf-8")
    if BRAIN_BEGIN in routing:
        if BRAIN_END not in routing:
            parser.error(f"{routing_path} has {BRAIN_BEGIN} but no {BRAIN_END}; fix by hand")
        head, rest = routing.split(BRAIN_BEGIN, 1)
        routing = head + block + rest.split(BRAIN_END, 1)[1]
    else:
        routing = routing.rstrip("\n") + "\n\n## MxAgile Extension\n\n" + block + "\n"
    routing_path.write_text(routing, encoding="utf-8")
    print(f"vendored {count} files of {commit[:12]} into {target}; {len(rows) - 2} routing rows in {routing_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
