# H6 v1 | Non-structural KILL

The [freeze](https://github.com/jesuisjony/ichiro/commit/6ab653b) preceded the single read. The sample is INCONCLUSIVE under the 100-trade minimum. The placebo independently kills the proposed fixing effect.

| Binance window (ET) | Validation mean R | Holdout trades | Holdout mean R | Holdout mean bp |
| --- | ---: | ---: | ---: | ---: |
| 15:00–16:00 fixing | −0.1481 | 35 | −0.5759 | −67.34 |
| 14:00–15:00 placebo | −0.0576 | 34 | −0.2079 | −16.75 |

The fixing interval for mean R was [−0.8380, −0.3042] at 95%. Random direction lost less (−0.2964R). All five neighbors and doubled costs lost money in simulation. The fixing move failed even before costs. See [results](results.csv) and [gates](gates.txt).

Hyperliquid also favored the placebo (−0.2000R across four trades versus −0.6645R across seven fixing trades). This short diagnostic uses an opening-price funding proxy and cannot establish a venue effect.

Retire the scheduled reversal. Any future structural study should identify an independent flow measure and reserve fresh observations before scoring. No threshold search, benchmark promotion or phase change.
