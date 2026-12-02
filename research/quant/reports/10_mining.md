# 10 Broad pattern mining: found in Canada, confirmed in the US

Generated 2026-12-01 by `python -m research.quant.src.phase10_mining` (steps: features, discover,
validate, trade). Pre-registered in `docs/PLAN.md` (Phase 10) before any download, code or result.

## Question

With a much wider set of inputs, mechanically generated and all searched, does anything predict
5- or 20-day excess returns strongly enough to survive a false-discovery correction, an untouched
later Canadian period, the independent US market, and a long-only trade test with costs?

## Data and features

- 57 cross-asset series downloaded (EODHD, `research/quant/data/eodhd_xasset.duckdb`); the
  pre-registered check dropped 5 (XLRE, XLC start after 2015; CPER, GDXJ, XOP flagged for
  reversing one-day moves; the GDXJ/XOP ones are probably the real March 2020 crash, so the rule
  was too strict, but it was applied as written). 49 series used.
- 256 features per stock-day: 49 own price/volume, 196 cross-asset (beta to each series and
  beta x its 1/5/20-day move), 6 sector-relative, 5 corporate facts. Canada 674k rows, US 4.19M.
- Look-ahead test: rebuilding with data cut at 2019-12-31 changes none of the 256 features on that
  date. Sanity: gold miners' beta to GDX ~0.87, oil producers' to USO ~0.9, SHOP's to QQQ 1.33.

## Results

**Stage 1 (Canada 2017-2021):** 31 of 512 feature x horizon tests survive BH q=0.05 and
|t| >= 3. Mostly one known effect, low volatility / "lottery" stocks (high volatility, large max
daily gain, high beta, illiquid -> lower returns), plus closeness to the 52-week high, dividend
yield, and 5-day reversal of gold/silver-driven moves.

| feature         |   h |      ic |       t |   p_bh |
|:----------------|----:|--------:|--------:|-------:|
| A_max_20        |   5 | -0.0531 | -4.9577 | 0.0003 |
| A_vol_10        |   5 | -0.0556 | -4.8323 | 0.0003 |
| A_vol_5         |   5 | -0.0494 | -4.6746 | 0.0005 |
| A_vol_20        |   5 | -0.0539 | -4.3793 | 0.0015 |
| A_max_20        |  20 | -0.0839 | -4.323  | 0.0016 |
| A_amihud_20     |   5 | -0.0335 | -4.2669 | 0.0017 |
| A_vol_60        |   5 | -0.0543 | -4.237  | 0.0017 |
| A_amihud_60     |   5 | -0.0327 | -4.1792 | 0.0019 |
| D_since_split   |   5 |  0.0493 |  4.0031 | 0.0035 |
| A_min_20        |   5 |  0.0452 |  3.9811 | 0.0035 |
| A_vol_120       |   5 | -0.0514 | -3.9383 | 0.0038 |
| A_vol_5         |  20 | -0.0756 | -3.9056 | 0.004  |
| A_idio_vol_60   |   5 | -0.047  | -3.7891 | 0.006  |
| A_vol_10        |  20 | -0.0797 | -3.6978 | 0.008  |
| A_vol_20        |  20 | -0.0832 | -3.6642 | 0.0085 |
| A_vol_60        |  20 | -0.0854 | -3.6348 | 0.0089 |
| A_dist_hi_252   |   5 |  0.0449 |  3.4933 | 0.014  |
| B_SLV_x_5       |   5 | -0.034  | -3.4845 | 0.014  |
| A_skew_60       |   5 | -0.0161 | -3.4245 | 0.0166 |
| A_beta_60       |   5 | -0.0502 | -3.3577 | 0.0195 |
| A_vol_120       |  20 | -0.081  | -3.346  | 0.0195 |
| B_GLD_x_5       |   5 | -0.034  | -3.3405 | 0.0195 |
| A_min_20        |  20 |  0.0678 |  3.3133 | 0.0205 |
| B_QQQ_x_5       |  20 | -0.0389 | -3.2388 | 0.0256 |
| A_amihud_20     |  20 | -0.0481 | -3.1274 | 0.0355 |
| A_idio_vol_60   |  20 | -0.0731 | -3.1208 | 0.0355 |
| D_div_yield_252 |   5 |  0.0297 |  3.0899 | 0.038  |
| D_div_yield_252 |  20 |  0.0547 |  3.0695 | 0.0392 |
| A_overnight_20  |  20 | -0.043  | -3.0511 | 0.0402 |
| A_dist_hi_252   |  20 |  0.0671 |  3.0176 | 0.0429 |
| B_beta_XLU      |  20 |  0.0583 |  3.0117 | 0.0429 |

Two LightGBM models on all 256 features were frozen (best iterations
{'5': 44, '20': 56}).

**Stage 2 (Canada 2022-2025 and US 2017-2025; sign fixed; one-sided Holm over 33 tests per market):**

| test                |   ic_signed_ca |   ic_signed_us |    t_ca |   t_us |   p_holm_ca |   p_holm_us | confirmed   |
|:--------------------|---------------:|---------------:|--------:|-------:|------------:|------------:|:------------|
| LGB|h20             |         0.0031 |         0.0582 |  0.1607 | 5.0597 |      1      |      0      | False       |
| LGB|h5              |         0.0114 |         0.0321 |  0.9371 | 4.7903 |      1      |      0      | False       |
| A_amihud_60|h5      |         0.0276 |         0.0183 |  3.4283 | 3.5828 |      0.01   |      0.0053 | True        |
| A_amihud_20|h5      |         0.0269 |         0.0179 |  3.2369 | 3.3725 |      0.0193 |      0.0112 | True        |
| A_amihud_20|h20     |         0.0365 |         0.0298 |  2.4918 | 3.0631 |      0.197  |      0.0318 | False       |
| A_idio_vol_60|h5    |         0.0182 |         0.0205 |  1.3927 | 2.6732 |      1      |      0.1052 | False       |
| B_beta_XLU|h20      |         0.0235 |         0.0344 |  1.0412 | 2.5319 |      1      |      0.1532 | False       |
| A_idio_vol_60|h20   |         0.0218 |         0.0359 |  0.9506 | 2.4745 |      1      |      0.1735 | False       |
| A_max_20|h20        |        -0.0008 |         0.0302 | -0.0385 | 2.2322 |      1      |      0.32   | False       |
| A_max_20|h5         |         0.009  |         0.016  |  0.723  | 2.232  |      1      |      0.32   | False       |
| B_QQQ_x_5|h20       |         0.0111 |         0.0185 |  0.9372 | 2.2279 |      1      |      0.32   | False       |
| A_overnight_20|h20  |        -0.0009 |         0.0174 | -0.0588 | 2.1947 |      1      |      0.32   | False       |
| A_vol_60|h5         |         0.0113 |         0.0193 |  0.7907 | 2.1796 |      1      |      0.32   | False       |
| A_vol_20|h20        |         0.0089 |         0.032  |  0.3704 | 2.0548 |      1      |      0.399  | False       |
| A_vol_60|h20        |         0.0089 |         0.0337 |  0.3498 | 2.0404 |      1      |      0.399  | False       |
| A_dist_hi_252|h5    |         0.0153 |         0.017  |  1.2781 | 2.0383 |      1      |      0.399  | False       |
| A_skew_60|h5        |         0.0043 |         0.0055 |  0.7    | 2.0134 |      1      |      0.399  | False       |
| A_vol_120|h5        |         0.0121 |         0.0177 |  0.8407 | 2.0017 |      1      |      0.399  | False       |
| A_vol_20|h5         |         0.008  |         0.017  |  0.575  | 2.0013 |      1      |      0.399  | False       |
| A_vol_5|h20         |         0.0021 |         0.0253 |  0.1102 | 1.9772 |      1      |      0.399  | False       |
| B_GLD_x_5|h5        |         0.0063 |         0.0099 |  0.4806 | 1.9733 |      1      |      0.399  | False       |
| A_vol_10|h20        |         0.0048 |         0.0284 |  0.216  | 1.95   |      1      |      0.399  | False       |
| A_vol_10|h5         |         0.0062 |         0.0153 |  0.4773 | 1.9184 |      1      |      0.399  | False       |
| A_dist_hi_252|h20   |         0.0153 |         0.0276 |  0.6887 | 1.8606 |      1      |      0.399  | False       |
| A_vol_120|h20       |         0.0121 |         0.0303 |  0.4772 | 1.8281 |      1      |      0.399  | False       |
| A_min_20|h20        |         0.023  |         0.0244 |  1.0721 | 1.8026 |      1      |      0.399  | False       |
| B_SLV_x_5|h5        |         0.0128 |         0.0093 |  0.9321 | 1.7458 |      1      |      0.399  | False       |
| A_min_20|h5         |         0.0058 |         0.0129 |  0.4558 | 1.6976 |      1      |      0.399  | False       |
| A_vol_5|h5          |         0.0028 |         0.0113 |  0.2378 | 1.5926 |      1      |      0.399  | False       |
| D_since_split|h5    |         0.0087 |         0.0054 |  0.942  | 1.4959 |      1      |      0.399  | False       |
| D_div_yield_252|h20 |         0.0218 |         0.0149 |  1.3224 | 1.2026 |      1      |      0.399  | False       |
| A_beta_60|h5        |        -0.0142 |         0.0116 | -0.8955 | 1.1365 |      1      |      0.399  | False       |
| D_div_yield_252|h5  |         0.0161 |         0.0059 |  1.689  | 0.8789 |      1      |      0.399  | False       |

- Confirmed in both markets: only illiquidity at 5 days (Amihud 20 and 60).
- The low-volatility family faded in Canada after 2021 (t <= 1.4).
- The Canadian-trained LightGBM models are strong in the US (t 5.1 and 4.8) but fail on
  Canada's own later years (t 0.2 and 0.9), so they are not confirmed.

**Stage 3 (long-only, enter top 10%, exit outside top 30%, costs):**

| market | net excess bps/day | t (NW 20) | gross | cost | names held |
|---|---|---|---|---|---|
| Canada 2022-2025 vs XIU | 0.85 | 1.32 | 0.95 | 0.10 | 44 |
| US 2017-2025 vs SPY | -0.85 | -1.46 | -0.79 | 0.06 | 305 |

The confirmed composite buys the most liquid stocks, which is close to holding the index: no
excess return in either market. Fails the pre-registered t >= 2. The US holdout stays unused.

## Verdict

Mining 256 mechanically generated features, including 49 cross-asset series, found statistically
real cross-sectional patterns (31 in discovery, 2 confirmed in both markets), but none of them is
a portfolio that beats the index after costs.

## Notes for any follow-up (hypotheses only, not results)

- The Canadian-trained 20-day LightGBM ranks US stocks well (IC 0.058, t 5.1) yet failed in
  Canada after 2021 and was never trade-tested. It could be pre-registered for the unused US
  holdout as a US trade test; its in-sample US result is known now, so only the holdout would be
  clean evidence.
- Known weaknesses: Canada 2017-2025 was used by Phases 3-9; ~294 Canadian names/day.
