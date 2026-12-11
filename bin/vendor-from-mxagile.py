#!/usr/bin/env python3
"""Copy the MxAgile files this extension carries verbatim, and record them in vendor.lock.json.

MxAgile `main` stays the canonical home of these files during the pilot (decision D6). This
script takes them byte for byte from a commit of a local MxAgile clone (`git archive`), never
from a working tree, and writes their sha256 into vendor.lock.json. tests/check_extension.py
fails when a vendored file no longer matches the lock: edit upstream, then re-vendor.

  python3 bin/vendor-from-mxagile.py --repo /path/to/MxAgile --ref <commit-or-branch>
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDORED = [
    "products/MxMocketeer",                      # the Mocketeer product (Copilot agent source)
    ".mxagile/schemas/business-flow.schema.json",  # read at runtime by verify_functional_contract.py
    ".mxagile/schemas/test-contract.schema.json",  # proof-point shape the verifier emits
    "scripts/mermaid_generator.py",              # named by contracts' _flows_note
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--ref", required=True)
    args = parser.parse_args()
    commit = subprocess.run(["git", "-C", str(args.repo), "rev-parse", "--verify", args.ref + "^{commit}"],
                            check=True, capture_output=True, text=True).stdout.strip()
    archive = subprocess.run(["git", "-C", str(args.repo), "archive", "--format=tar", commit, *VENDORED],
                             check=True, capture_output=True).stdout
    files = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            data = tar.extractfile(member).read()
            target = ROOT / member.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            files[member.name] = hashlib.sha256(data).hexdigest()
    lock = {"source_repository": "MxAgile", "source_commit": commit, "paths": VENDORED,
            "files": dict(sorted(files.items()))}
    (ROOT / "vendor.lock.json").write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
    print(f"vendored {len(files)} files from {commit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
