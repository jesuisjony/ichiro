# H8 failed validation

Reducing exposure lowered drawdown but gave up too much net return.
The [frozen gates](freeze.md) apply to validation alone. Both books used
the same stressed execution and funding from January 2024 through June 2025.

| Validation gate | G3 | H8 | Requirement | Result |
| --- | ---: | ---: | --- | --- |
| Maximum drawdown | 15.51% | 14.07% | At most 12.40% | FAIL |
| Cumulative net | 18.83% | 13.79% | At least 16.83% | FAIL |
| One-way turnover | 19.91 | 18.78 | At most 24.89 | PASS |
| Worst neighbor drawdown | 15.51% | 14.87% at scale 0.75 | At most G3 | PASS |

Turnover fell, so excess trading does not explain the net shortfall.
All neighbors reduced drawdown, but even the strongest neighbor by net
returned only 15.19%. Training also showed lower drawdown and lower net.
Retire this rule. Keep G3 unchanged and open no H8 book.

[Full training and validation results](results.json) report additive returns
and drawdowns as fractions and turnover in multiples of fixed capital.
The study used the trade open for 96 settlements missing a mark across
the five histories. The internal split was frozen for this study because
the original H7 split was unavailable. Compare only against the matched G3 run.

## Reproduce from the repository root

Run these commands with network access for the first download.

```sh
./scripts/verify.sh
.venv/bin/python -m strategies.backtests.h8.study data/raw/h8 > /tmp/h8.json
diff strategies/backtests/h8/results.json /tmp/h8.json
```
