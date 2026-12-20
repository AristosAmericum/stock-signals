# Sell-Side Edge Study (2026-07-09 14:36)

- Events: 1080 (550 sells); Stock Watcher: unavailable.
- **NOTE: criterion 3 (era split) unevaluable on this window — PASS is
  unreachable this run; FAIL verdicts reflect criteria 1-2 only.**
- Price panel: 360 tickers × 1267 days; benchmark SPY.
- Criteria (pre-registered): t>=2.0 & mean>0 at 20/60d on ticker-week-
  collapsed events; n>=100/50 (agg/member); direction stable
  across eras (split 2024-01-01, era n>=20); basket positive
  after 20bps.
- CAVEAT: S2 uses CURRENT committee rosters (anachronistic pre-2023).
- CAVEAT: closes from security_prices are not guaranteed dividend-adjusted
  (see panel.py docstring); Tiingo override deliberately not wired (same as
  iter1 — per-ticker fetch too slow for this universe, drag is small).

| slice | n raw | n coll | 20d abn (t) | 60d abn (t) | basket 20d | verdict |
|---|--:|--:|--:|--:|--:|---|
| S0 baseline (all sells) | 550 | 470 | -0.11% (-0.19) | -1.42% (-0.73) | -11.11% | **FAIL** |
| S1 track record | 41 | 37 | -1.29% (-0.65) | -7.90% (-1.62) | +6.28% | **FAIL** |
| S2 committee relevance | 191 | 166 | +1.27% (+1.41) | +3.52% (+1.66) | +16.99% | **FAIL** |
| S3 cluster (>=2 members/21d) | 83 | 41 | +1.72% (+1.31) | +1.76% (+0.73) | -4.22% | **FAIL** |
| S4a large (>=100k) | 22 | 18 | -1.72% (-0.55) | -3.12% (-1.24) | -8.02% | **FAIL** |
| S4b fast disclosure (<15d) | 146 | 129 | +1.18% (+1.11) | +6.54% (+2.20) | -5.70% | **INCONCLUSIVE** |
| S4c large + fast | 12 | 9 | -7.32% (-1.53) | -8.03% (-2.11) | -22.02% | **FAIL** |

## Reasons

- **S0 baseline (all sells)** → FAIL: criterion 1: no judged horizon with t>=2 and mean>0
- **S1 track record** → FAIL: criterion 1: no judged horizon with t>=2 and mean>0
- **S2 committee relevance** → FAIL: criterion 1: no judged horizon with t>=2 and mean>0
- **S3 cluster (>=2 members/21d)** → FAIL: criterion 1: no judged horizon with t>=2 and mean>0
- **S4a large (>=100k)** → FAIL: criterion 1: no judged horizon with t>=2 and mean>0
- **S4b fast disclosure (<15d)** → INCONCLUSIVE: criterion 3 @60d: era n too thin (0/109)
- **S4c large + fast** → FAIL: criterion 1: no judged horizon with t>=2 and mean>0
