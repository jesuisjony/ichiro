# H5 v1 failed

[Freeze commit](https://github.com/jesuisjony/ichiro/commit/3f2c840) preceded the single score. Validation averaged −0.4682R (−108.00 bp). Across 109 holdout trades, the mean was −0.2743R with a 95% interval of [−0.4556, −0.0897]. Random direction did better at +0.0061R. Every neighbor remained negative in R, including delayed fills (−0.1294R). Doubling costs yielded −0.4072R.

The positive holdout average of +19.44 bp reflects fixed entry notional. Dividing each trade by its own gap gives narrow gaps more weight per basis point, including fees. The two means can have opposite signs. The frozen R hurdle governs. SOL and XRP also averaged negative R and have no vote. See [results](results.csv) and [gates](gates.txt).

Retire this fade. CME weekend trading removed the scheduled closure, so a prospective collector cannot confirm the same mechanism. Test a distinct event with a continuing clock under a separate freeze. No benchmark promotion, retuning or phase change.
