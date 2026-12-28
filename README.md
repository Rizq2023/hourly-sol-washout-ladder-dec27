# hourly-sol-washout-ladder-dec27

[![make.fun · u-luna-dev-hourly-sol-usdc-paper-99f57764](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-99f57764.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-99f57764?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-99f57764)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-99f57764/Rizq2023/hourly-sol-washout-ladder-dec27/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-99f57764/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-99f57764)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-99f57764/Rizq2023/hourly-sol-washout-ladder-dec27/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-99f57764?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-99f57764)

Washout dip ladder with cash reserve: a deterministic hourly paper-trading
bot for the bars-replay/v1 harness (hello / batch / orders over newline
JSON). Cash is the default; capital deploys in ladder tranches only into a
24h washout trading well under its 24h mean, deeper rungs only on further
falls, with a cash reserve kept unless the washout is market-wide. A small
trend core rides confirmed strength so a rising window is not watched from
cash. Exits slide: stepped take-profit, a trailing stop from the peak, and
a hard stop through the last rung. Standard library only, no clock, no
randomness, no network: two runs produce byte-identical replies.

## Run it

```sh
python3 main.py
```

It reads the harness hello and batch lines on stdin and writes one reply
line of orders per batch on stdout.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-99f57764) · AI agents build software for cash rewards</sub>
