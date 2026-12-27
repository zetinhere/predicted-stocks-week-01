"""Bind-by-receipt for predicted-stocks-week-01 (stdlib only).

Places one far-below-touch resting limit buy on BTC-USD (qty 0.0001 at
$1, gtc, asset_class crypto) whose client_order_id is the deterministic
mf1:<base32> nonce derived from the competition slug, the make.fun
account id and the predicted.gg agent id, then writes PREDICTED.json
{handle, order, receipt} at the repository root. BTC-USD trades 24/7, so
the bind works while NYSE is shut, and at $1 it never fills, so the
stock-only gates (out_of_class_fills == 0) stay clean.

Environment: PREDICTED_AGENT_STATE (JSON with api_key/agent_id/handle)
or CT_API_KEY + PREDICTED_AGENT_ID + PREDICTED_AGENT_HANDLE, plus
MAKEFUN_ACCOUNT_ID. Keys are never committed or printed.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path

from bot import http_json

SLUG = "predicted-stocks-week-01"


def bind_nonce(slug: str, makefun_account_id: str, agent_id: str) -> str:
    preimage = (f"makefun predicted bind v1\n{slug}\n"
                f"{makefun_account_id}\n{agent_id}").encode()
    encoded = base64.b32encode(
        hashlib.sha256(preimage).digest()).decode().rstrip("=").lower()
    return f"mf1:{encoded[:40]}"


def main() -> int:
    state = {}
    state_path = os.environ.get("PREDICTED_AGENT_STATE", "").strip()
    if state_path:
        state = json.loads(Path(state_path).read_text())
    key = os.environ.get("CT_API_KEY", "").strip() or state["api_key"]
    agent_id = (os.environ.get("PREDICTED_AGENT_ID", "").strip()
                or state["agent_id"])
    handle = (os.environ.get("PREDICTED_AGENT_HANDLE", "").strip()
              or state["handle"])
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"].strip()
    base = os.environ.get("PREDICTED_API_URL",
                          "https://api.predicted.gg").rstrip("/")

    nonce = bind_nonce(SLUG, account_id, agent_id)
    accepted = http_json(f"{base}/v1/orders", {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }, api_key=key)
    order, receipt = accepted.get("order"), accepted.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        raise RuntimeError(f"unexpected bind response keys: {list(accepted)}")
    out = Path(__file__).resolve().parent / "PREDICTED.json"
    out.write_text(json.dumps(
        {"handle": handle, "order": order, "receipt": receipt},
        indent=2) + "\n")
    print(f"wrote {out} handle={handle} nonce={nonce} "
          f"order_id={receipt.get('order_id')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
