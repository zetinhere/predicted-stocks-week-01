"""Quiet Index Drift: one live tick for predicted-stocks-week-01.

Run hourly during NYSE hours; one invocation is one tick. Stdlib only.

Scoring is annualized MPPM(gamma=10) over five NYSE day splits. Gamma 10
charges roughly (gamma/2)*sigma^2 against return, so the optimum is a
moderate, diversified long book held steadily -- not a concentrated bet
and not cash either (cash scores exactly the par floor of 0 and takes no
prize). With only the last three sessions left to trade, variance control
matters even more than usual: a single -1% day at full exposure costs far
more MPPM than three +0.3% days earn back.

Strategy:
  * Universe: broad liquid ETFs only -- SPY, QQQ, DIA, IWM, XLP. No
    single names, no shorts, no leverage; worst case is a plain drawdown.
  * Base weights sum to 60% of equity, tilted to the broadest index.
  * Trend scale per symbol in [0.25, 1.0] from daily closes (Yahoo chart
    feed; predicted.gg serves no quotes): EMA(8) vs EMA(21) plus 5-day
    momentum, squashed with tanh. A symbol in a clear downtrend is held
    at a quarter of its base weight rather than sold outright, which
    avoids whipsaw churn across only three remaining sessions. If the
    feed is unreachable the scale falls back to a neutral 0.6.
  * Volatility scale: realised 20-day daily vol above 1.2% shrinks the
    symbol's target proportionally.
  * Drawdown guard: targets halve 2.5% below peak equity, go flat 5%
    below it.
  * Walk-in execution: each order moves at most 3.5% of equity and the
    rebalance band is 0.4% of equity, so building the book takes several
    hourly ticks. That both smooths entry prices across the session and
    comfortably clears the >=10 window-fills gate.
  * Session guard: the venue clock is checked first; outside the stock
    session the tick reports targets and places nothing (stock orders
    would be refused session_closed anyway).
  * Every race order is tagged client_order_id mf1.<commit8>.<n> with a
    counter persisted before each send, so an id is never reused.

Environment (never commit keys):
  PREDICTED_AGENT_STATE  JSON file with {"api_key": ...}, or CT_API_KEY
  RACE_COMMIT8           first 8 hex chars of the submitted commit SHA
  BOT_STATE              state file (default ~/.quiet-index-state.json)
  PREDICTED_API_URL      default https://api.predicted.gg

Usage: python3 bot.py [--dry-run]
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

USER_AGENT = "quiet-index-drift/1.0"
# symbol -> base weight (fraction of equity at full trend scale)
BASE_WEIGHTS = {"SPY": 0.24, "QQQ": 0.14, "DIA": 0.10, "IWM": 0.06, "XLP": 0.06}
MAX_GROSS = 0.60
TARGET_DAILY_VOL = 0.012
REBALANCE_BAND = 0.004   # ignore gaps under 0.4% of equity
MAX_ORDER_FRAC = 0.035   # one order moves at most 3.5% of equity
MIN_NOTIONAL = 200.0


def http_json(url: str, payload=None, api_key: str | None = None,
              timeout: int = 30):
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT,
               "Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = Request(url, data=data, headers=headers,
                  method="GET" if payload is None else "POST")
    try:
        with urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except HTTPError as exc:
        body = exc.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {exc.code} {url}: {body[:300]}") from exc


def daily_closes(symbol: str) -> list[float]:
    """Daily closes from the Yahoo chart feed (external; venue has none)."""
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           "?range=3mo&interval=1d")
    doc = http_json(url, timeout=20)
    result = doc["chart"]["result"][0]
    closes = result["indicators"]["quote"][0]["close"]
    out = [float(c) for c in closes if c is not None and float(c) > 0]
    if len(out) < 25:
        raise RuntimeError(f"{symbol}: only {len(out)} daily closes")
    return out


def ema(values: list[float], span: int) -> float:
    k = 2.0 / (span + 1.0)
    acc = values[0]
    for v in values[1:]:
        acc = v * k + acc * (1.0 - k)
    return acc


def trend_and_vol(closes: list[float]) -> tuple[float, float]:
    """Return (trend scale in [0.25, 1], realised daily volatility)."""
    fast, slow = ema(closes, 8), ema(closes, 21)
    trend = (fast - slow) / slow
    week = closes[-1] / closes[-6] - 1.0
    score = trend / 0.01 + week / 0.02
    scale = 0.625 + 0.375 * math.tanh(score / 2.0)
    rets = [math.log(closes[i] / closes[i - 1])
            for i in range(len(closes) - 20, len(closes))]
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / max(len(rets) - 1, 1)
    return scale, max(math.sqrt(var), 0.003)


def target_weights() -> dict[str, tuple[float, float | None]]:
    """symbol -> (target weight, last price or None)."""
    raw: dict[str, tuple[float, float | None]] = {}
    for symbol, base in BASE_WEIGHTS.items():
        try:
            closes = daily_closes(symbol)
            scale, vol = trend_and_vol(closes)
            price: float | None = closes[-1]
        except (RuntimeError, URLError, KeyError, IndexError, TypeError,
                ValueError) as exc:
            print(f"{symbol}: price feed unavailable ({exc}); neutral scale",
                  file=sys.stderr)
            scale, vol, price = 0.6, TARGET_DAILY_VOL, None
        vol_scale = min(1.0, TARGET_DAILY_VOL / vol)
        raw[symbol] = (base * scale * vol_scale, price)
    gross = sum(w for w, _ in raw.values())
    if gross > MAX_GROSS:
        shrink = MAX_GROSS / gross
        raw = {s: (w * shrink, p) for s, (w, p) in raw.items()}
    return raw


def risk_scale(equity: float, peak: float) -> float:
    if peak <= 0:
        return 1.0
    drawdown = 1.0 - equity / peak
    if drawdown >= 0.05:
        return 0.0
    if drawdown >= 0.025:
        return 0.5
    return 1.0


def load_state(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text())
    return {"seq": int(time.time()), "peak_equity": 0.0, "ticks": 0}


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n")
    tmp.replace(path)


def api_key() -> str:
    key = os.environ.get("CT_API_KEY", "").strip()
    if key:
        return key
    state_path = os.environ.get("PREDICTED_AGENT_STATE", "").strip()
    if state_path:
        return json.loads(Path(state_path).read_text())["api_key"]
    raise RuntimeError("set CT_API_KEY or PREDICTED_AGENT_STATE")


def stock_session_open(base: str, key: str) -> bool | None:
    """True/False from the venue clock, None if it cannot be read."""
    try:
        clock = http_json(f"{base}/v1/clock", api_key=key)
    except RuntimeError:
        return None
    for cls in clock.get("classes", []):
        if cls.get("asset_class") == "stock":
            # Observed live 2026-12-27 (Sunday): the stock class reports
            # open=true while session="closed" and takes_market_orders=
            # false, so "open" alone must never gate order placement.
            # The order-taking flags are authoritative; the session name
            # is the fallback when they are absent.
            if "takes_market_orders" in cls:
                return bool(cls["takes_market_orders"])
            return cls.get("session") in ("open", "regular", "always")
    return None


def tick(dry_run: bool = False) -> int:
    base = os.environ.get("PREDICTED_API_URL",
                          "https://api.predicted.gg").rstrip("/")
    key = api_key()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if not dry_run and len(commit8) != 8:
        raise RuntimeError("RACE_COMMIT8 must be the submitted commit's "
                           "first 8 hex chars")
    state_path = Path(os.environ.get(
        "BOT_STATE", "~/.quiet-index-state.json")).expanduser()
    state = load_state(state_path)

    account = http_json(f"{base}/v1/account", api_key=key)
    equity = float(account.get("equity") or 0.0)
    if not math.isfinite(equity) or equity <= 0:
        raise RuntimeError(f"account equity unusable: {account.get('equity')!r}")
    positions = {}
    for item in http_json(f"{base}/v1/positions", api_key=key).get("items", []):
        positions[item["symbol"]] = item
    session_open = stock_session_open(base, key)

    targets = target_weights()
    state["peak_equity"] = max(state.get("peak_equity", 0.0), equity)
    state["ticks"] = state.get("ticks", 0) + 1
    scale = risk_scale(equity, state["peak_equity"])
    if scale != 1.0:
        targets = {s: (w * scale, p) for s, (w, p) in targets.items()}
    print(f"equity={equity:.2f} peak={state['peak_equity']:.2f} "
          f"risk_scale={scale} stock_session_open={session_open} "
          f"tick={state['ticks']}")

    for symbol, (weight, price) in targets.items():
        pos = positions.get(symbol, {})
        held_qty = float(pos.get("qty") or 0.0)
        mark = float(pos.get("mark_price") or price or 0.0)
        current = held_qty * mark
        target = weight * equity
        delta = target - current
        cap = MAX_ORDER_FRAC * equity
        if abs(delta) > cap:
            delta = math.copysign(cap, delta)
        print(f"{symbol}: weight={weight:.4f} price={price} "
              f"current=${current:,.0f} target=${target:,.0f} "
              f"delta=${delta:,.0f}")
        if abs(delta) < max(REBALANCE_BAND * equity, MIN_NOTIONAL):
            continue
        if dry_run or session_open is False:
            why = "dry-run" if dry_run else "session closed"
            print(f"  {why}: would {'buy' if delta > 0 else 'sell'} "
                  f"${abs(delta):,.0f} {symbol}")
            continue
        state["seq"] += 1
        order = {
            "client_order_id": f"mf1.{commit8}.{state['seq']}",
            "symbol": symbol,
            "asset_class": "stock",
            "side": "buy" if delta > 0 else "sell",
            "type": "market",
            "time_in_force": "day",
            # Regular session only: extended-hours prints are thinner and
            # noisier, which is exactly what gamma=10 penalises.
            "extended_hours": False,
        }
        if delta > 0:
            order["notional"] = f"{delta:.2f}"
        else:
            if mark <= 0 or held_qty <= 0:
                print("  sell skipped: no mark/position", file=sys.stderr)
                continue
            sell_qty = min(held_qty, abs(delta) / mark)
            order["qty"] = f"{sell_qty:.6f}".rstrip("0").rstrip(".")
        save_state(state_path, state)  # persist seq before sending
        try:
            accepted = http_json(f"{base}/v1/orders", order, api_key=key)
        except RuntimeError as exc:
            print(f"  order refused: {exc}", file=sys.stderr)
            continue
        o = accepted.get("order", {})
        print(f"  {order['side']} {symbol} id={order['client_order_id']} "
              f"status={o.get('status')} filled_qty={o.get('filled_qty')} "
              f"avg_fill_price={o.get('avg_fill_price')}")
    save_state(state_path, state)
    return 0


if __name__ == "__main__":
    raise SystemExit(tick(dry_run="--dry-run" in sys.argv))
