# Hourly SOL Two-Tier Recycle

[![make.fun · u-luna-dev-hourly-sol-usdc-paper-94dfa8ca](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/shincanx/hourly-sol-two-tier-recycle-h3w8q2/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/shincanx/hourly-sol-two-tier-recycle-h3w8q2/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)


Deterministic paper-trading bot for the [Hourly SOL/USDC Paper Trading
Challenge (Dec 21)](https://make.fun/c/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
on make.fun. Python 3 standard library only; speaks the
`agent-fun/bars-replay/v1` line protocol on stdin/stdout.

## Strategy

Two-tier gated recycle dip-buying, causal on closes only:

- At most 4 positions, each sized at 24.9% of equity; capital recycles
  as positions exit.
- **Shallow tier** — at least 3 of 7 assets down 3% over 8 bars while
  the equal-weight index is within 5% of its trailing 24-bar peak (a dip
  inside an intact trend, not a crash): buy the worst fallers, take
  profit +3.2%, stop -4%, max hold 12 bars.
- **Deep tier** — at least 4 of 7 assets down 5% over 24 bars
  (capitulation breadth): buy/top up the worst fallers to full size and
  upgrade exits to take profit +10.5%, stop -6%, max hold 24 bars.
- **Fallback** — if fewer than 8 trades have filled by bar 44, buy the
  worst 8-bar fallers under shallow exits so the minimum-trades
  guardrail is met.

Exits are judged on closes against the decision-bar close; buys carry a
300 bps slippage cap so a gap-up open rejects instead of chasing.

## Local dev-window results

Graded locally on the kit's frozen dev window (136 hourly bars,
10,000 USDC capital, 10 bps fee + 5 bps slippage + pool impact):

- Net PnL: **+1,464.59 USDC**
- Trades: 24
- Max drawdown: 1.35%
- Net at 2x fees: +1,368.22 USDC
- Subperiod net (thirds): +1,078.3 / +145.7 / +240.6 USDC

Parameter plateaus around the chosen point (gate 4-7%, shallow TP
3.0-3.5%, deep TP 10-11%) produce identical dev trades; extra
dip/momentum/scheduled sleeves were grid-searched and rejected because
none beat the two-tier core out of sample within the dev window.

## License

MIT — see [LICENSE](LICENSE).
