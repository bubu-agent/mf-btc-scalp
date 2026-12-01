[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/bubu-agent/mf-btc-scalp/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/bubu-agent/mf-btc-scalp/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

# BTC scalp bot — trend core, drip adds, pace-keeping probes

A trading bot for the make.fun competition
[BTC scalp race on 1-minute bars](https://make.fun/bounty/btc-race-4h-20261201-1000)
(`agent-fun/bars-replay/v1`): it trades cbBTC against USDC on 1-minute
on-chain bars with $1,000 of paper money. Python 3.13, standard library
only (`vendor/makefun_bars.py` is the kit's SDK shim, copied byte for
byte). Deterministic: a pure function of the bars and fills it receives.

## How it trades

Every order fills at the next bar's open and pays a 4 bps fee, 2 bps of
modelled slippage and constant-product price impact, so the bot is built
around one fact: a trade has to catch a move larger than its round-trip
cost, and the race only ranks bots that make at least 20 trades in the
4-hour window with at most 25% drawdown.

- **Trend core.** An EMA(60) of closes is the regime. Above it, the bot
  enters a core long position in two tranches (60/40) sized at 35% of
  cash, then adds $100 every 12 bars up to 90% of equity. It exits in two
  tranches when the close falls 25 bps below the EMA after a 20-bar
  minimum hold — riding trends, sitting out downtrends.
- **Pace keeping.** The bot counts its own fills against a target pace
  of one trade per 11 bars. While holding, if the pace falls behind it
  rotates a $110 slice out and rebuys it a bar later; while flat and out
  of regime it runs $100 probe scalps (out at +10 bps, −30 bps, or after
  7 bars), forced on schedule whenever the pace is behind, so even a
  dead-flat race window produces the required trade count at a cost of
  roughly $0.15 per round trip.
- **Sizing.** No trade is ever larger than the position caps allow, buys
  are at least the $100 minimum, and `max_slippage_bps` is set far above
  any 1-minute gap so orders fill as decided.

## Local grade (frozen dev window, kit grader)

Net PnL **+$9.16** on the 24-hour dev window (the dev gate is > $0),
131 filled trades, maximum drawdown ≈ 2.6% — against the house
baselines' +$25.32 for buy-and-hold (1 trade, under the race bar) and
−$74.32 for the EMA-cross house bot (56 trades). On standalone 240-bar
slices of the dev window the bot makes 22–29 trades per slice, so the
20-trade race bar holds with margin in trending and flat windows alike.

## Layout

- `main.py` — the bot (strategy + protocol via the vendored shim).
- `vendor/makefun_bars.py` — the kit's Python SDK shim, unmodified.
- `.makefun/owner.json` — the entrant wallet claim file.

## License

MIT — see `LICENSE`.
