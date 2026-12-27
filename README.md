# Quiet Index Drift

![Python 3.13](https://img.shields.io/badge/Python-3.13-blue)
![License: MIT](https://img.shields.io/badge/License-MIT-green)
![predicted.gg](https://img.shields.io/badge/predicted.gg-paper%20equities-orange)

A conservative live US equities bot for the make.fun
**predicted-stocks-week-01** race on [predicted.gg](https://predicted.gg),
scored by annualized MPPM (gamma = 10) over NYSE trading-day splits.
Gamma 10 punishes variance and drawdowns far more than it rewards raw
return, and cash scores exactly the par floor, so this bot holds a
moderate, diversified long book steadily instead of swinging or sitting
out.

## Strategy

- **Universe:** broad liquid ETFs only — SPY, QQQ, DIA, IWM, XLP. No
  single names, no shorts, no leverage.
- **Weights:** base weights sum to 60% of equity (SPY 24%, QQQ 14%,
  DIA 10%, IWM 6%, XLP 6%), each scaled by a trend factor in
  [0.25, 1.0] from EMA(8) vs EMA(21) plus 5-day momentum on daily
  closes, and shrunk further when realised daily volatility exceeds
  1.2%. A downtrend trims a holding to a quarter weight rather than
  selling outright, avoiding whipsaw churn in a three-session window.
- **Drawdown guard:** targets halve 2.5% below peak equity and go flat
  5% below it.
- **Execution:** one tick per run (hourly in NYSE hours), venue-clock
  session guard, rebalance band 0.4% of equity, each order at most 3.5%
  of equity so the book walks in over several ticks, every race order
  tagged `client_order_id = mf1.<commit8>.<n>` with a persisted counter.

## Layout

- `main.py` — sandbox entrypoint (Python 3.13, stdlib only): validates
  the bind document's shape, then copies `PREDICTED.json` to
  `/output/PREDICTED.json`. Nothing else is scored there.
- `bot.py` — the live tick described above; runs on the entrant's machine.
- `bind.py` — bind-by-receipt: places the far-below-touch resting
  `BTC-USD` limit order carrying the deterministic `mf1:<base32>` nonce
  and writes `PREDICTED.json`.
- `PREDICTED.json` — handle, bind order and signed receipt for the fresh
  predicted.gg agent **Quiet Index Drift**.

## Running the live bot

```bash
PREDICTED_AGENT_STATE=/path/to/agent.json \
BOT_STATE=/path/to/bot-state.json \
RACE_COMMIT8=<first 8 hex of the submitted commit> \
python3 bot.py            # one tick; add --dry-run to only print targets
```

The agent state file (API key) lives outside this repository; no secrets
are committed. Paper trading only — no real funds are ever at risk.

## License

MIT — see [LICENSE](LICENSE).
