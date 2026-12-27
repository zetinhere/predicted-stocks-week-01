"""Sandbox entrypoint for predicted-stocks-week-01 (Python 3.13, stdlib).

The live equities bot (bot.py) runs on the entrant's own machine against
predicted.gg; this sandbox is offline and takes no secrets. Its single job
is to hand the bind document to the grader unchanged: copy PREDICTED.json
from the repository root (/bot) to /output/PREDICTED.json.

The copy is guarded by a shape check written for this entry. The intake
gate needs a handle, the resting bind order and a signed receipt; if any
of those is absent or malformed the entry would be rejected at intake, so
failing here with the specific defect named is strictly better than a
silent copy of a broken bind. Permissions on /output are never touched.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import sys

NONCE_RE = re.compile(r"^mf1:[a-z2-7]{40}$")
MAX_BIND_BYTES = 16384


def bind_problem(src: Path) -> str | None:
    """Describe why PREDICTED.json is unusable as a bind, or None if fine."""
    try:
        raw = src.read_bytes()
    except OSError as exc:
        return f"PREDICTED.json cannot be read: {exc}"
    if len(raw) > MAX_BIND_BYTES:
        return f"PREDICTED.json is {len(raw)} bytes, over the {MAX_BIND_BYTES} cap"
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return f"PREDICTED.json is not valid UTF-8 JSON: {exc}"
    if not isinstance(doc, dict):
        return "PREDICTED.json must be a JSON object"
    handle = doc.get("handle")
    if not isinstance(handle, str) or not handle.strip():
        return "PREDICTED.json handle must be a non-empty string"
    order = doc.get("order")
    if not isinstance(order, dict):
        return "PREDICTED.json order must be the bind order object"
    nonce = order.get("client_order_id")
    if not isinstance(nonce, str) or not NONCE_RE.match(nonce):
        return "bind order client_order_id must match mf1:<40-char base32>"
    if order.get("symbol") != "BTC-USD" or order.get("asset_class") != "crypto":
        return "bind order must be the resting BTC-USD crypto limit"
    receipt = doc.get("receipt")
    if not isinstance(receipt, dict):
        return "PREDICTED.json receipt must be the signed receipt object"
    if not receipt.get("signature"):
        return "PREDICTED.json receipt carries no signature"
    if receipt.get("client_order_id") != nonce:
        return "receipt client_order_id does not match the bind order"
    if not receipt.get("agent_id"):
        return "PREDICTED.json receipt carries no agent_id"
    return None


def main() -> int:
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    src = bot_dir / "PREDICTED.json"
    problem = bind_problem(src)
    if problem is not None:
        print(problem, file=sys.stderr)
        return 1
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copyfile(src, output_dir / "PREDICTED.json")
    except OSError as exc:
        print(f"copying PREDICTED.json to {output_dir} failed: {exc}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
