# Backtest: do warnings say anything about the next year?

Scan of 2026-12-29, 220 companies, figures mostly from Yahoo Finance. Made by `evaluation/backtest.py`.

| Years | What happened | Most warnings (top quarter) | No warning | Chance of such a gap by luck |
| --- | --- | --- | --- | --- |
| FY2024 to FY2025 | Net profit fell the next year | 33% (18 of 55) | 27% (38 of 139) | 46% |
| FY2024 to FY2025 | Operating cash flow fell the next year | 38% (20 of 53) | 57% (59 of 104) | 2% |
| FY2024 to FY2025 | Middle value of net profit growth the next year | 13.7% | 12.3% | |
| FY2025 to FY2026 | Net profit fell the next year | 28% (15 of 54) | 27% (29 of 108) | 90% |
| FY2025 to FY2026 | Operating cash flow fell the next year | 35% (18 of 51) | 36% (28 of 77) | 90% |
| FY2025 to FY2026 | Middle value of net profit growth the next year | 14.0% | 7.8% | |
| Together | Net profit fell the next year | 30% (33 of 109) | 27% (67 of 247) | 54% |
| Together | Operating cash flow fell the next year | 37% (38 of 104) | 48% (87 of 181) | 6% |
| Together | Middle value of net profit growth the next year | 13.9% | 10.4% | |

## By warning

| Warning | Cases | Net profit fell the next year | Operating cash flow fell the next year |
| --- | --- | --- | --- |
| Profit up, cash flow down | 48 | 33% (16 of 48) | 29% (14 of 48) |
| Revenue up, cash flow down | 16 | 25% (4 of 16) | 38% (6 of 16) |
| Little profit turned into cash | 34 | 29% (10 of 34) | 29% (10 of 34) |
| Customers' unpaid bills grew faster than sales | 54 | 28% (15 of 54) | 31% (17 of 54) |
| Inventory grew faster than sales | 26 | 38% (10 of 26) | 46% (12 of 26) |
| Profit relied on one-off items | 33 | 36% (12 of 33) | 50% (16 of 32) |
| Debt jumped | 14 | 50% (7 of 14) | 43% (6 of 14) |
| Profit up, normal business down | 9 | 22% (2 of 9) | 56% (5 of 9) |
| Operating margin fell | 36 | 36% (13 of 36) | 38% (12 of 32) |
| Lender's profit up, interest income down | 5 | 0% (0 of 5) | - |
| Profit fell sharply | 39 | 18% (7 of 39) | 31% (11 of 35) |
| All companies | 438 | 29% (127 of 438) | 43% (154 of 358) |

## Reading it
Warnings do **not** predict falling profits. After a year with many warnings, net profit fell about as often as after a year with none, and the gap is well within chance. Operating cash flow fell *less* often after warnings, in one of the two year pairs. That is expected: a cash flow that has just dropped often recovers, and many warnings are about such a drop.

So a warning says "this year's figures do not fit together, find out why". It says nothing about next year or the share price, and the points are only an order for reading.

Weak spots of this test: two pairs of years, small groups for each warning, and today's large companies only, so companies that shrank or failed are missing. The thresholds were set before the test and were not tuned to it.
