"""
Clean research layer built from the raw EODHD store. The raw store is opened read-only and
never changed; everything here is written to research/quant/data/derived/ as Parquet.

Outputs
  calendar.parquet     TSX sessions (rule-based; see audit_raw.tsx_sessions)
  securities.parquet   one row per ticker: class, exchange, dates, dedupe + quality flags
  events.parquet       every split/dividend with the verdict used (accepted / rejected / ...)
  bars.parquet         daily rows on sessions only, raw OHLCV, total return, quality flags
  duplicates.parquet   ticker pairs carrying the same history, and which one is canonical

Information timing: every column of bars.parquet for date T uses data up to T only, EXCEPT
the verification flags (event verdicts, move_check), which look at T-3..T+3 and at month-end
prices. Those flags say whether a bar is trustworthy; they must never be used as features.

Usage: python -m research.quant.src.data.build_clean [--since 2008-01-01]
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from research.quant.src import config
from research.quant.src.data.audit_raw import split_ratio
from research.quant.src.data.calendars import sessions as market_sessions

ROOT = Path(__file__).resolve().parents[4]
# market-specific paths and limits come from config (QUANT_MARKET; Canada by default)
DB_PATH = ROOT / config.mkt()["raw_db"]
OUT = config.path("derived")
XIC_DIR = ROOT / config.mkt()["xic_dir"] if config.mkt()["xic_dir"] else None   # BlackRock files (Canada only)
YAHOO_DB = ROOT / config.mkt()["yahoo_check_db"]   # independent check only
YAHOO_ADJUSTED = bool(config.mkt()["yahoo_check_adjusted"])

DIV_FREE_PCT = 0.03          # dividends below this share of the prior close are accepted as is
DIV_MIN_DROP_SHARE = 0.30    # a larger one needs the price to fall by >= 30% of the amount
SPLIT_WINDOW = 3             # sessions either side of the split date to find the price move
SPLIT_MIN_LOG = 0.10         # |log(1/ratio)| below this: too small to see in prices
SPLIT_ABS_TOL = 0.05         # a large split's move must match log(1/ratio) within
SPLIT_REL_TOL = 0.25         #   max(0.05, 25% of |log(1/ratio)|)
FLIP_JUMP = 3.0             # scale flip: a >= 3x (or <= 1/3) one-day move...
FLIP_WINDOW = 10            # ...reversed within 10 sessions...
FLIP_BACK = 1.5             # ...to within 1.5x of the starting level
BREAK_JUMP = 5.0            # unexplained level break: >= 5x without volume confirmation
EXTREME_JUMP = 20.0         # >= 20x (-95% / +1900%) in a day with no split: never a real move
MAX_PRICE = float(config.mkt()["max_price"])   # CA: 2x the highest TSX member price; US: BRK-A
SMALL_TOL = 0.02             # small split: raw-vs-adjusted log-return gap must match within this
MOVE_CHECK = 0.20            # liquid bars with |total return| above this are verified
LIQ_PRICE = float(config.cfg()["universe"]["min_price"])                   # "liquid" (prior close,
LIQ_DOLLAR_VOL = float(config.cfg()["universe"]["min_median_dollar_volume"])  # 60d median $ volume)
DISPUTE_TOL = 0.005         # daily return disagreement that needs a third source
MONTH_TOL = 0.01            # month total return vs BlackRock's, to confirm ours
LEVEL_MIN_GAP = 0.02        # BlackRock level anchor: only gaps above 2%...
LEVEL_STABLE = 0.02         # ...that repeat (within 2%) in a neighbouring month
VOL_SPLIT_MIN_LOG = np.log(1.5)   # splits smaller than 1.5x can't be told from volume noise
VOL_WINDOW = 20             # sessions either side of a split to compare volume levels
VOL_RAW_SCORE = 0.75        # volume jump / log ratio >= this: volume left as traded
VOL_ADJ_SCORE = 0.25        # <= this: adjusted; in between: ambiguous (liquidity takes the lower)
FOREIGN_MIN_PRICE = 5.0     # series check: closes at or above this (cents are visible there)...
FOREIGN_WHOLE_SHARE = 0.10  # ...a delisted-only code closing on whole units this often...
FOREIGN_MAX_MEDIAN = 1000.0 # ...or at a median above this is another market's (or a future's) prices
TEST_CODE = r"^(Z[A-Z]ZZT|[AN]TEST|ZXYZ|IGZ)(-[A-Z])?$"           # exchange test symbols
TEST_NAME = r"TEST STOCK|SYMBOLOGY TEST|Tst Security"
DUP_MIN_PRICE = 1.0         # duplicate search ignores closes below $1 (shared penny ticks)
DUP_SHARE = 0.9             # returns within DUP_TOL of each other on >= 90% of the days both trade
DUP_TOL = 0.0002            # 2 bps: true duplicates differ by rounding only; index ETFs (XIC/XIU) fail it
DUP_LOOSE_TOL = 0.002       # a pair verified at DUP_TOL in some month: its other months at 0.2%
                            # (copies a cent apart, FB_old/META 2017); also the splice-day test
DUP_SKIP_CLASSES = ("etf", "fund", "index", "other")   # not searched for duplicates
DUP_MIN_DAYS = 20           # candidate: same rounded return on two consecutive days, this many times
EXCHANGE_RANK = dict(config.mkt()["exchange_rank"])


# ---- instrument classes ---------------------------------------------------------------------
def classify(ticker: str, eod_type: str, name: str) -> str:
    code, ex = ticker.rsplit(".", 1)
    code = re.sub(r"_old\d*$", "", code)
    nm = (name or "").upper()
    if eod_type == "ETF":
        return "etf"
    if ex == "US":                         # US-only cases (Canadian classes unchanged below)
        if re.search(r"\bACQUISITION\b|\bSPAC\b", nm) or re.search(r"-(U|UN|WS)$", code):
            return "spac"                  # blank-cheque companies and their units/warrants
        if re.search(r"\bFUND\b|MUNICIPAL|\bINCOME TRUST\b|CLOSED-END", nm):
            return "fund"                  # closed-end funds typed "Common Stock"
        if "ADR" in nm.split() or "DEPOSITARY" in nm or "ADS" in nm.split():
            return "cdr"                   # foreign companies' depositary receipts (like Canada's CDRs)
    if "INDEX" in nm:                      # S&P/TSX index levels listed as tickers (TXEW.TO, RTRE.TO)
        return "index"
    if re.search(r"SPLIT CORP|PHYSICAL|BITCOIN|ETHER\b|ETHEREUM|BULLION|SECTOR FUND|MINING TRUST|NINEPOINT", nm):
        return "fund"                      # split-share funds, physical/crypto trusts, closed-end funds
    if eod_type == "Preferred Stock" or re.search(r"-P[A-Z]{1,2}$", code) or "PREF" in nm:
        return "preferred"
    if eod_type == "FUND" and (re.search(r"-(UN|U)$", code) or re.search(r"\b(INCOME FUND|TRUST|L\.?P\.?)\b", nm)):
        return "trust_unit"         # exchange-listed income funds/trusts typed FUND (BYD-UN, ENF)
    if eod_type in ("FUND", "Notes"):
        return "other"
    if re.search(r"-WT(-[A-Z])?$", code) or " WARRANT" in nm:
        return "warrant"
    if re.search(r"-RT(-[A-Z])?$", code) or " RIGHTS" in nm:
        return "right"
    if re.search(r"-DB(-[A-Z])?$", code) or "DEBENTURE" in nm:
        return "debenture"
    if "CDR" in nm or "DEPOSITARY RECEIPT" in nm:
        return "cdr"
    if ex == "V" and code.endswith("-P"):
        return "capital_pool"
    if ex == "V" and code.endswith("-H"):
        return "nex"
    if re.search(r"-(UN|U)$", code) or re.search(r"\b(REIT|TRUST|FUND|L\.?P\.?)\b", nm):
        return "trust_unit"
    return "common"


# ---- events ---------------------------------------------------------------------------------
def verify_splits(close: pd.Series, sp: pd.DataFrame, adj: pd.Series | None = None) -> pd.DataFrame:
    """Decide, for each split, whether the raw closes contain its price change and on which day.

    Large ratios (|log(1/ratio)| >= SPLIT_MIN_LOG): the price must move by 1/ratio within
    +-SPLIT_WINDOW sessions (error < max(SPLIT_ABS_TOL, SPLIT_REL_TOL * |target|)):
      accepted        -> applied on the session where it moves
      already_in_raw  -> no move of even half that size: EODHD already adjusted the history
      unresolved      -> neither: skipped and the bars near it flagged
    Small ratios (TRI's 0.963, CNQ's 1.02) can't be told from ordinary moves. EODHD's
    adjusted_close decides: the raw close contains the change on the day where raw and
    adjusted log returns differ by the target (+-SMALL_TOL) -> accepted; otherwise
    already_in_raw; without adjusted closes -> unresolved."""
    out = []
    lr = np.log(close / close.shift())
    la = np.log(adj / adj.shift()).reindex(close.index) if adj is not None else None
    idx = close.index
    for d, ratio in zip(sp.date, sp.ratio):
        pos = idx.searchsorted(d)
        lo, hi = max(1, pos - SPLIT_WINDOW), min(len(idx) - 1, pos + SPLIT_WINDOW)
        if not np.isfinite(ratio) or ratio <= 0 or pos >= len(idx) or lo > hi:
            out.append((d, ratio, "out_of_range", pd.NaT)); continue
        target = np.log(1 / ratio)
        win = lr.iloc[lo:hi + 1].dropna()
        if not len(win):
            out.append((d, ratio, "unresolved", pd.NaT)); continue
        if abs(target) >= SPLIT_MIN_LOG:
            err = (win - target).abs()
            if err.min() < max(SPLIT_ABS_TOL, SPLIT_REL_TOL * abs(target)):
                out.append((d, ratio, "accepted", err.idxmin()))
            elif win.abs().max() < 0.5 * abs(target):
                out.append((d, ratio, "already_in_raw", pd.NaT))
            else:
                out.append((d, ratio, "unresolved", pd.NaT))
        elif la is not None:
            gap = (win - la.reindex(win.index) - target).abs().dropna()
            if len(gap) and gap.min() < SMALL_TOL:
                out.append((d, ratio, "accepted", gap.idxmin()))
            else:
                out.append((d, ratio, "already_in_raw", pd.NaT))
        else:
            out.append((d, ratio, "unresolved", pd.NaT))
    return pd.DataFrame(out, columns=["date", "ratio", "verdict", "effective_date"])


def as_traded_factor(index: pd.DatetimeIndex, splits: pd.DataFrame) -> pd.Series:
    """Multiplier turning EODHD's close into the price actually traded on each day: the
    product of the ratios of later splits that EODHD had already folded into the raw history
    (verdict already_in_raw). E.g. a later 1-for-400 consolidation already in the raw
    history makes old closes 400x too high: factor 1/400 before it, 1 after."""
    f = pd.Series(1.0, index=index)
    for d, ratio in zip(splits.date, splits.ratio):
        f[index < d] *= ratio
    return f


def volume_split_basis(volume: pd.Series, splits: pd.DataFrame) -> pd.DataFrame:
    """Whether EODHD left each split's volume as traded. Its volume is usually on the fully
    split-adjusted share basis (AAPL 2020 4:1: 187M before the split, on the $499 close), but not
    always (SOS 2022 1:50: 15M at $0.17, then 0.5M at $8.31). Across an adjusted split, volume
    stays level; across an unadjusted one it jumps by the ratio. Score = log(median volume of
    VOL_WINDOW sessions after / before the effective date) / log(ratio): >= VOL_RAW_SCORE "raw",
    <= VOL_ADJ_SCORE "adjusted", else "ambiguous" (US 2015-2026: ~11% of splits, since volume
    itself shifts around splits). Ratios under 1.5x are not judged."""
    v = volume.where(volume > 0)
    out = []
    for d, ratio in zip(splits.date, splits.ratio):
        lr = np.log(ratio)
        if abs(lr) < VOL_SPLIT_MIN_LOG:
            continue
        pre, post = v[v.index < d].tail(VOL_WINDOW).median(), v[v.index >= d].head(VOL_WINDOW).median()
        if not (pre > 0 and post > 0):
            out.append((d, ratio, "ambiguous")); continue
        score = np.log(post / pre) / lr
        out.append((d, ratio, "raw" if score >= VOL_RAW_SCORE else "adjusted" if score <= VOL_ADJ_SCORE else "ambiguous"))
    return pd.DataFrame(out, columns=["date", "ratio", "verdict"])


def scale_checks(ret: pd.Series, volume: pd.Series, split_ratio: pd.Series):
    """Price-scale errors that both EODHD series share, so no return cross-check sees them.

    flip:  a jump of >= FLIP_JUMP that reverses within FLIP_WINDOW sessions (cumulative back
           within FLIP_BACK, the reversal itself a big jump): BCT.V 12 -> 0.04 -> 12.
           Returns over the episode are quarantined; bars inside it have no valid price.
    break: a jump of >= BREAK_JUMP on a day with no applied split, not part of a flip, and
           volume below 2x its prior 20-day median (KML.TO 14.91 -> 1491 at zero volume,
           ITE.TO 20,971 -> 0.02), or any jump >= EXTREME_JUMP (RNX.TO 3.71 -> 0.005 on 50M
           shares: a rename mixing two securities). A real crash (VGCX.TO -82% on 40x volume)
           is kept. The break's return is quarantined; the ticker stays (the eras on either
           side are handled by the $2 floor, MAX_PRICE and the volume filter).
    Returns (quarantine_mask, bad_price_mask, break_mask) aligned to ret's index."""
    x = np.log1p(ret.to_numpy(dtype=float))
    n = len(x)
    q = np.zeros(n, bool); bad = np.zeros(n, bool); brk = np.zeros(n, bool)
    vol = volume.to_numpy(dtype=float)
    med = pd.Series(vol).shift(1).rolling(20, min_periods=5).median().to_numpy()
    split_day = (split_ratio.to_numpy(dtype=float) != 1.0)
    i = 0
    while i < n:
        xi = x[i]
        if np.isfinite(xi) and abs(xi) >= np.log(FLIP_JUMP) and not split_day[i]:
            cum, done = xi, False
            for k in range(1, FLIP_WINDOW + 1):
                if i + k >= n or not np.isfinite(x[i + k]):
                    break
                cum += x[i + k]
                if abs(x[i + k]) >= 0.7 * np.log(FLIP_JUMP) and abs(cum) < np.log(FLIP_BACK):
                    q[i:i + k + 1] = True
                    bad[i:i + k] = True
                    i, done = i + k + 1, True
                    break
            if done:
                continue
            confirmed = np.isfinite(med[i]) and med[i] > 0 and vol[i] >= 2 * med[i]
            if abs(xi) >= np.log(EXTREME_JUMP) or (abs(xi) >= np.log(BREAK_JUMP) and not confirmed):
                q[i] = True
                brk[i] = True
        i += 1
    return q, bad, brk


def verify_dividends(close: pd.Series, dv: pd.DataFrame) -> pd.DataFrame:
    out = []
    idx = close.index
    for d, val in zip(dv.date, dv.value):
        pos = idx.searchsorted(d)
        if pos >= len(idx) or pos == 0 or idx[pos] != d:
            # ex-date not a bar of this ticker: future, before listing, or a non-session
            out.append((d, val, "no_bar", np.nan)); continue
        prev, cur = close.iloc[pos - 1], close.iloc[pos]
        share = val / prev if prev > 0 else np.inf
        if not np.isfinite(val) or val <= 0:
            out.append((d, val, "rejected_nonpositive", share))
        elif share < DIV_FREE_PCT:
            out.append((d, val, "accepted", share))
        elif (prev - cur) >= DIV_MIN_DROP_SHARE * val:
            out.append((d, val, "accepted_price_confirmed", share))
        else:
            out.append((d, val, "rejected_no_price_drop", share))
    return pd.DataFrame(out, columns=["date", "value", "verdict", "share_of_prev_close"])


def sec_tickers(sym: pd.DataFrame) -> list:
    return list(sym.ticker)


def mark_duplicates(bars: pd.DataFrame, dup: pd.DataFrame) -> pd.DataFrame:
    """For each bar of a dropped ticker in a month where it duplicates another ticker, the canonical
    ticker that also has a bar that day. Every candidate pair is considered; when several
    canonicals qualify, the first in sorted order wins, so the result does not depend on the row
    order of `dup` (SQL GROUP BY gives no order). Returns index, date, ret_tr, canonical,
    canon_index, canon_ret of the marked bars."""
    pairs = (dup[["dropped", "ym", "canonical"]].drop_duplicates()
             .rename(columns={"dropped": "ticker"}).sort_values(["ticker", "ym", "canonical"]))
    b = bars[["ticker", "date", "ret_tr"]].assign(ym=bars.date.dt.to_period("M"))
    hit = b.reset_index().merge(pairs, on=["ticker", "ym"])
    have = bars[["ticker", "date", "ret_tr"]].reset_index().rename(
        columns={"ticker": "canonical", "ret_tr": "canon_ret", "index": "canon_index"})
    hit = hit.merge(have, on=["canonical", "date"], how="inner")
    return hit.sort_values(["index", "canonical"]).drop_duplicates("index").reset_index(drop=True)


# ---- main build -----------------------------------------------------------------------------
def build(since: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH), read_only=True)
    P = lambda *x: print(*x, flush=True)

    sessions = market_sessions(since, con.execute("SELECT max(date) FROM prices").fetchone()[0])
    pd.DataFrame({"date": sessions}).to_parquet(OUT / "calendar.parquet", index=False)
    sset = set(sessions)

    sym = con.execute("""SELECT ticker, any_value(code) code, any_value(exchange) exchange,
                                any_value(name) name, any_value(type) eod_type, any_value(currency) currency,
                                bool_or(delisted) in_delisted_list, bool_and(delisted) only_delisted
                         FROM symbols GROUP BY ticker""").df()
    sym = sym.sort_values("ticker").reset_index(drop=True)          # SQL GROUP BY has no order
    sym["cls"] = [classify(t, ty, nm) for t, ty, nm in zip(sym.ticker, sym.eod_type, sym.name)]

    px = con.execute(f"SELECT * FROM prices WHERE date >= '{since}' ORDER BY ticker, date").df()
    px["date"] = pd.to_datetime(px["date"])
    n0 = len(px)
    on = px.date.isin(sset)
    foreign = px[~on & (px.volume > 0)].groupby("ticker").size()
    px = px[on].copy()
    P(f"bars: {n0:,} raw since {since}; dropped {n0 - len(px):,} on non-sessions; "
      f"{len(foreign)} tickers had volume on non-sessions (flagged foreign_mixed)")
    for c in ("open", "high", "low", "close", "adjusted_close"):
        px.loc[px[c] <= 0, c] = np.nan

    dv = con.execute(f"SELECT ticker, date, value FROM dividends WHERE date >= '{since}'").df()
    sp = con.execute(f"SELECT ticker, date, split FROM splits WHERE date >= '{since}'").df()
    dv["date"] = pd.to_datetime(dv.date); sp["date"] = pd.to_datetime(sp.date)
    sp["ratio"] = sp.split.map(split_ratio)
    dvg = dict(tuple(dv.groupby("ticker"))); spg = dict(tuple(sp.groupby("ticker")))

    ev_rows, parts = [], []
    for t, g in px.groupby("ticker", sort=False):
        g = g.set_index("date")
        close = g.close
        ratio = pd.Series(1.0, index=g.index)
        div = pd.Series(0.0, index=g.index)
        flag = pd.Series("", index=g.index)
        g["as_traded_close"] = close
        g["split_adj_close"] = close
        g["vol_alt"] = 1.0
        if t in spg:
            v = verify_splits(close.dropna(), spg[t], g.adjusted_close.dropna())
            g["as_traded_close"] = close * as_traded_factor(g.index, v[v.verdict == "already_in_raw"])
            # EODHD's volume is on a fully split-adjusted share basis even where its close is
            # as traded (TLRY/WEED/ACB before their consolidations: close*volume was 10x too
            # low vs Yahoo). Put the close on that same basis: undo the later splits the raw
            # closes still show (accepted ones, on their effective date).
            acc = v[v.verdict == "accepted"].assign(date=lambda x: x.effective_date)
            g["split_adj_close"] = close / as_traded_factor(g.index, acc)
            # ...and the volume too, where EODHD left a split's volume as traded (US: SOS);
            # vol_alt: the volume multiplier if the ambiguous splits were as traded too
            vb = volume_split_basis(g.volume, acc)
            g["volume"] = g.volume * as_traded_factor(g.index, vb[vb.verdict == "raw"])
            g["vol_alt"] = as_traded_factor(g.index, vb[vb.verdict == "ambiguous"])
            for r in vb.itertuples():
                ev_rows.append((t, "split_volume", r.date, r.ratio, r.verdict, r.date, np.nan))
            for r in v.itertuples():
                ev_rows.append((t, "split", r.date, r.ratio, r.verdict, r.effective_date, np.nan))
                if r.verdict == "accepted":
                    ratio[r.effective_date] *= r.ratio
                elif r.verdict == "unresolved":
                    near = g.index[(g.index >= r.date - pd.Timedelta(days=7)) & (g.index <= r.date + pd.Timedelta(days=7))]
                    flag[near] = flag[near] + "split_unresolved;"
        if t in dvg:
            v = verify_dividends(close.dropna(), dvg[t])
            for r in v.itertuples():
                ev_rows.append((t, "dividend", r.date, r.value, r.verdict, pd.NaT, r.share_of_prev_close))
                if r.verdict.startswith("accepted"):
                    div[r.date] += r.value
                elif r.verdict.startswith("rejected") and r.share_of_prev_close >= DIV_FREE_PCT:
                    flag[r.date] = flag[r.date] + "dividend_rejected;"
        prev = close.shift()
        g["split_ratio"] = ratio
        g["dividend"] = div
        g["ret_tr"] = (close * ratio + div) / prev - 1
        g["ret_eodhd_adj"] = g.adjusted_close / g.adjusted_close.shift() - 1
        sq, sbad, sbrk = scale_checks(g["ret_tr"], g["volume"], ratio)
        g["scale_flag"] = np.where(sbrk, "scale_break;", np.where(sq, "scale_flip;", ""))
        g["bad_price"] = sbad
        g["gap_sessions"] = 0
        g["event_flag"] = flag
        g["ticker"] = t
        parts.append(g.reset_index())
    bars = pd.concat(parts, ignore_index=True)
    del parts
    events = pd.DataFrame(ev_rows, columns=["ticker", "kind", "date", "value", "verdict", "effective_date", "share_of_prev_close"])
    events.to_parquet(OUT / "events.parquet", index=False)
    P("events:", events.groupby(["kind", "verdict"]).size().to_dict())

    # sessions skipped between consecutive bars of a ticker (return spans them)
    pos = pd.Series(np.arange(len(sessions)), index=sessions)
    p = pos.reindex(bars.date).values
    bars["gap_sessions"] = np.r_[0, np.diff(p) - 1]
    first = bars.ticker.ne(bars.ticker.shift())
    bars.loc[first, "gap_sessions"] = 0

    if XIC_DIR is not None:      # Canada: BlackRock XIC month-end prices (US: none)
        # BlackRock month-end check for members: close at the last session <= as_of vs file price
        br = []
        for f in sorted(XIC_DIR.glob("*.csv")):
            d = pd.Timestamp(f.stem)
            if d < pd.Timestamp(since):
                continue
            x = pd.read_csv(f, skiprows=2, thousands=",")
            x = x[(x["Asset Class"] == "Equity") & x.Ticker.notna()]
            s = sessions[sessions <= d][-1]
            for tk, nm, pr in zip(x.Ticker.astype(str), x.Name.astype(str), pd.to_numeric(x.Price, errors="coerce")):
                if not re.match(r"^[A-Z][A-Z0-9.]*$", tk):   # BlackRock placeholders: '-', '2299955D'
                    continue
                br.append((tk.replace(".", "-") + ".TO", nm, s, d, pr))
        brd = pd.DataFrame(br, columns=["xic_ticker", "xic_name", "date", "as_of", "br_price"])
        # candidates: the plain symbol and its reused-symbol variants (CODE_old.TO, CODE_old1.TO)
        have = bars[["ticker", "date", "as_traded_close", "close"]]
        variants = {}
        for t in sec_tickers(sym):
            base = re.sub(r"_old\d*(?=\.TO$)", "", t)
            if t.endswith(".TO"):
                variants.setdefault(base, []).append(t)
        cand = brd.assign(ticker=brd.xic_ticker.map(lambda t: variants.get(t, [t]))).explode("ticker")
        m = cand.merge(have, on=["ticker", "date"], how="left")
        m["err"] = (m.as_traded_close / m.br_price - 1).abs()
        m = m.sort_values("err").drop_duplicates(["xic_ticker", "as_of"])   # best-matching variant
        m.to_parquet(OUT / "blackrock_check.parquet", index=False)

        # level anchor: where a member's as-traded close is off BlackRock's price by a stable
        # factor (an event EODHD folded into the raw history without a split record: PWF, ECA,
        # KML), rescale that month's closes. Levels only feed the $2 filter; returns untouched.
        m = m.sort_values(["ticker", "as_of"])
        m["factor"] = m.br_price / m.as_traded_close
        nb_prev = (m.factor / m.groupby("ticker").factor.shift() - 1).abs() < LEVEL_STABLE
        nb_next = (m.factor / m.groupby("ticker").factor.shift(-1) - 1).abs() < LEVEL_STABLE
        fix = m[m.factor.notna() & ((m.factor - 1).abs() > LEVEL_MIN_GAP) & (nb_prev | nb_next)]
        fix = fix.assign(month=fix.as_of.dt.to_period("M"))[["ticker", "month", "factor"]].drop_duplicates(["ticker", "month"])
        m.assign(month=m.as_of.dt.to_period("M")).merge(fix.assign(anchored=True)[["ticker", "month", "anchored"]],
            on=["ticker", "month"], how="left").fillna({"anchored": False}).drop(columns="month").to_parquet(
            OUT / "blackrock_check.parquet", index=False)
        bars["month"] = bars.date.dt.to_period("M")
        bars = bars.merge(fix, on=["ticker", "month"], how="left")
        bars["level_anchored"] = bars.factor.notna()
        bars["as_traded_close"] = bars.as_traded_close * bars.factor.fillna(1.0)
        bars = bars.drop(columns=["factor", "month"])
        P(f"level-anchored to BlackRock: {int(bars.level_anchored.sum()):,} bars in {bars[bars.level_anchored].ticker.nunique()} tickers")
    else:
        bars["level_anchored"] = False

    # quality flags (information up to T)
    # bars inside a scale flip, or above any price a TSX stock has traded at, have no valid level
    bars["bad_price"] = bars.bad_price | (bars.as_traded_close > MAX_PRICE)
    bars.loc[bars.bad_price, ["as_traded_close", "split_adj_close"]] = np.nan
    bars["prev_close"] = bars.groupby("ticker").close.shift()
    bars["prev_as_traded_close"] = bars.groupby("ticker").as_traded_close.shift()
    bars["zero_volume"] = bars.volume == 0
    bars["copied_open"] = bars.open == bars.prev_close
    bars["ohlc_bad"] = (bars.high < bars[["open", "close"]].max(axis=1) * (1 - 1e-6)) | (bars.low > bars[["open", "close"]].min(axis=1) * (1 + 1e-6))
    # dollars traded = split-adjusted close * EODHD volume (both on the same share basis);
    # checked against Yahoo's split-adjusted price * volume for TLRY, WEED, ACB, HUT
    # where a split's volume basis is ambiguous, the lower of the two readings (conservative)
    dollar = bars.split_adj_close * bars.volume * np.minimum(1.0, bars.vol_alt)
    bars["med_dollar_vol_60"] = dollar.groupby(bars.ticker).transform(lambda s: s.rolling(60, min_periods=20).median().shift())
    bars["liquid"] = (bars.prev_as_traded_close >= LIQ_PRICE) & (bars.med_dollar_vol_60 >= LIQ_DOLLAR_VOL)

    # duplicates: the same company under two tickers (renames, venue moves, interlistings,
    # share classes EODHD copies). Candidates: the same daily return (rounded to 0.1%) on two
    # consecutive days, >= DUP_MIN_DAYS times (chance matches between unrelated stocks are
    # negligible). Verified: returns within DUP_TOL of each other on >= DUP_SHARE of the days both
    # trade, checked MONTH BY MONTH (MOGO/ORIO share history only from 2020, ARIS/GCM from
    # 2020-06). Returns, not price
    # levels, because EODHD adjusts the two histories differently
    # (BAM-A/BN, CURA.CN/CURA.TO). Closes >= $1 only, so penny ticks don't pair up.
    dcon = duckdb.connect()
    company = set(sym.loc[~sym.cls.isin(DUP_SKIP_CLASSES), "ticker"])   # ETFs track each other closely
    dcon.register("bars_v", bars.loc[bars.ticker.isin(company), ["ticker", "date", "close", "volume", "ret_tr"]])
    dup = dcon.execute(f"""
        WITH b AS (SELECT ticker, date, close, ret_tr r0,
                          lag(ret_tr) OVER (PARTITION BY ticker ORDER BY date) rp0
                   FROM bars_v WHERE volume > 0),
        f AS (SELECT ticker, date, round(r0, 3) r, round(rp0, 3) rp FROM b
              WHERE close >= {DUP_MIN_PRICE} AND r0 IS NOT NULL AND rp0 IS NOT NULL
                AND round(r0, 3) <> 0 AND round(rp0, 3) <> 0),
        m AS (SELECT a.ticker a, b.ticker b, count(*) n FROM f a JOIN f b
              ON a.date = b.date AND a.r = b.r AND a.rp = b.rp AND a.ticker < b.ticker
              GROUP BY ALL HAVING count(*) >= {DUP_MIN_DAYS}),
        g AS (SELECT ticker, date, r0 FROM b WHERE close >= {DUP_MIN_PRICE} AND r0 IS NOT NULL),
        o AS (SELECT m.a, m.b, date_trunc('month', x.date) AS ym, count(*) overlap, min(x.date) first, max(x.date) last,
                     avg(CASE WHEN abs(x.r0 - y.r0) < {DUP_TOL} THEN 1 ELSE 0 END) share,
                     avg(CASE WHEN abs(x.r0 - y.r0) < {DUP_LOOSE_TOL} THEN 1 ELSE 0 END) share_loose
              FROM m JOIN g x ON x.ticker = m.a JOIN g y ON y.ticker = m.b AND y.date = x.date
              GROUP BY ALL),
        v AS (SELECT DISTINCT a, b FROM o WHERE share >= {DUP_SHARE})
        SELECT m.a, m.b, m.n, o.ym, o.overlap, o.first, o.last, o.share FROM m JOIN o USING (a, b) JOIN v USING (a, b)
        WHERE o.share >= {DUP_SHARE} OR o.share_loose >= {DUP_SHARE}""").df()
    dcon.close()
    info = sym.set_index("ticker")
    def rank(t):
        code, ex = t.rsplit(".", 1)
        return (code.endswith("_old") or "_old" in code, code.endswith("-H"), bool(info.only_delisted.get(t, False)), EXCHANGE_RANK.get(ex, 9))
    dup["canonical"] = [a if rank(a) <= rank(b) else b for a, b in zip(dup.a, dup.b)]
    dup["dropped"] = np.where(dup.canonical == dup.a, dup.b, dup.a)
    dup.to_parquet(OUT / "duplicates.parquet", index=False)
    # mark rows of the dropped ticker, in the months the pair is a duplicate, on dates the
    # canonical ticker also has a bar (vectorized: (dropped, month) -> canonical, then a date check)
    dup["ym"] = pd.to_datetime(dup.ym).dt.to_period("M")
    hit = mark_duplicates(bars, dup)
    bars["duplicate_of"] = None
    bars.loc[hit["index"].to_numpy(), "duplicate_of"] = hit.canonical.to_numpy()
    # inside a duplicate month, a day where the two returns differ (a splice, e.g. ARIS.TO on
    # 2020-06-01 when GCM's history starts under it) can't be settled: quarantine the kept one
    mism = hit[(hit.ret_tr - hit.canon_ret).abs() >= DUP_LOOSE_TOL]
    bars.loc[mism.canon_index.to_numpy(), "event_flag"] = bars.loc[mism.canon_index.to_numpy(), "event_flag"] + "duplicate_mismatch;"
    P(f"duplicate pairs: {dup[['a', 'b']].drop_duplicates().shape[0]} ({len(dup)} pair-months); "
      f"rows marked duplicate: {int(bars.duplicate_of.notna().sum()):,}; mismatch days quarantined: {len(mism):,}")

    # move check on liquid bars (looks at T+1 and month-ends: a trust flag, never a feature)
    bars["ret_next"] = bars.groupby("ticker").ret_tr.shift(-1)
    vol20 = bars.groupby("ticker").volume.transform(lambda s: s.rolling(20, min_periods=10).median().shift())
    bars["move_check"] = None
    big = bars.liquid & (bars.ret_tr.abs() > MOVE_CHECK) & bars.duplicate_of.isna()
    lr, lrn = np.log1p(bars.ret_tr), np.log1p(bars.ret_next)
    spike = big & (lr.abs() > np.log(1 + MOVE_CHECK)) & ((lr + lrn).abs() < 0.05)
    volume_ok = bars.volume >= 2 * vol20
    has_event = (bars.split_ratio != 1) | (bars.dividend > 0)
    bars.loc[big, "move_check"] = "unverified"
    bars.loc[big & volume_ok, "move_check"] = "volume_confirmed"
    bars.loc[big & has_event, "move_check"] = "event_day"
    bars.loc[spike & ~volume_ok, "move_check"] = "suspect_spike"

    # Return disputes: liquid days where our total return and EODHD's adjusted return differ
    # by > DISPUTE_TOL. A third source decides: Yahoo's adjusted daily return (2018+), else
    # BlackRock's month-end price return plus our accepted dividends for that member-month.
    # Ours confirmed -> kept; otherwise quarantined. (Uses T+1..month-end: trust flag only.)
    both = bars.ret_tr.notna() & bars.ret_eodhd_adj.notna()
    disputed = bars.liquid & both & ((bars.ret_tr - bars.ret_eodhd_adj).abs() > DISPUTE_TOL)
    bars["ret_check"] = None
    bars.loc[bars.liquid & both & ~disputed, "ret_check"] = "agrees_with_eodhd"
    y = duckdb.connect(str(YAHOO_DB), read_only=True).execute(
        "SELECT ticker, date, close FROM ohlcv_daily ORDER BY ticker, date").df()
    y["date"] = pd.to_datetime(y.date)
    y["ret_y"] = y.groupby("ticker").close.pct_change()
    if config.market() == "us":
        y["ticker"] = y.ticker + ".US"          # the Yahoo cache stores plain US symbols
    d = bars.loc[disputed, ["ticker", "date", "ret_tr", "ret_eodhd_adj", "gap_sessions", "dividend", "prev_close"]].merge(
        y[["ticker", "date", "ret_y"]], on=["ticker", "date"], how="left")
    d.loc[d.gap_sessions > 0, "ret_y"] = np.nan
    if not YAHOO_ADJUSTED:   # Yahoo closes without dividends: compare price-only returns
        div_part = (d.dividend / d.prev_close).fillna(0.0)
        d["ret_tr"], d["ret_eodhd_adj"] = d.ret_tr - div_part, d.ret_eodhd_adj - div_part
    d["verdict"] = "unresolved"
    d.loc[(d.ret_tr - d.ret_y).abs() <= DISPUTE_TOL, "verdict"] = "confirmed_by_yahoo"
    d.loc[(d.verdict == "unresolved") & ((d.ret_eodhd_adj - d.ret_y).abs() <= DISPUTE_TOL), "verdict"] = "eodhd_confirmed_by_yahoo"
    # BlackRock month-end check for what is still unresolved (Canada only)
    mm = pd.read_parquet(OUT / "blackrock_check.parquet") if XIC_DIR is not None else pd.DataFrame(
        {"ticker": pd.Series(dtype=object), "br_price": pd.Series(dtype=float),
         "as_of": pd.Series(dtype="datetime64[ns]"), "date": pd.Series(dtype="datetime64[ns]")})
    mm = mm[mm.ticker.notna() & mm.br_price.notna()].sort_values(["ticker", "as_of"])
    mm["prev_br"] = mm.groupby("ticker").br_price.shift()
    mm["prev_date"] = mm.groupby("ticker").date.shift()
    mm["month"] = mm.as_of.dt.to_period("M")
    un = d[d.verdict == "unresolved"].assign(month=lambda x: x.date.dt.to_period("M"))
    un = un.merge(mm[["ticker", "month", "date", "prev_date", "br_price", "prev_br"]].rename(columns={"date": "me"}),
                  on=["ticker", "month"], how="inner")
    by_t = {t: g for t, g in bars[bars.ticker.isin(set(un.ticker))].groupby("ticker")}
    for i, r in un.iterrows():
        if pd.isna(r.prev_br) or pd.isna(r.prev_date):
            continue
        g = by_t[r.ticker]
        w = g[(g.date > r.prev_date) & (g.date <= r.me)]
        ours = float(np.prod(1 + w.ret_tr.fillna(0)) - 1)
        br_tr = (r.br_price * float(np.prod(w.split_ratio)) + float(w.dividend.sum())) / r.prev_br - 1
        if abs(ours - br_tr) <= MONTH_TOL:
            d.loc[(d.ticker == r.ticker) & (d.date == r.date), "verdict"] = "confirmed_by_blackrock_month"
    bars = bars.merge(d[["ticker", "date", "verdict"]], on=["ticker", "date"], how="left")
    bars.loc[bars.verdict.notna(), "ret_check"] = bars.verdict
    bars = bars.drop(columns="verdict")
    P("return disputes (liquid):", d.verdict.value_counts().to_dict())

    # suspect moves and unresolved events -> quarantine those bars' returns. foreign_mixed
    # (volume on Canadian holidays) is a ticker-level warning only: its holiday bars are
    # already dropped, and quarantining its whole history would discard real data.
    # Series that are not this market's stock prices (US data, 2026-12-01): delisted-only codes
    # carrying a foreign listing's or a future's prices (VPI.US ~64,000 won-like whole numbers,
    # HSBA.US in pence, GC.US gold ~$1,500), and exchange test symbols (ZVZZT, NTEST).
    # Active codes are trusted (BRK-A and NVR close on whole dollars legitimately).
    sel = bars[bars.as_traded_close >= FOREIGN_MIN_PRICE]
    whole = (sel.as_traded_close - sel.as_traded_close.round()).abs().lt(1e-6).groupby(sel.ticker).mean()
    medpx = sel.groupby("ticker").as_traded_close.median()
    odl = info.only_delisted.reindex(whole.index).fillna(False).astype(bool)
    foreign_px = set(whole.index[odl & ((whole >= FOREIGN_WHOLE_SHARE) | (medpx.reindex(whole.index) > FOREIGN_MAX_MEDIAN))])
    codes = info.code.fillna("")
    test = set(info.index[codes.str.match(TEST_CODE) | info.name.fillna("").str.contains(TEST_NAME, case=False)])
    P(f"series not this market's stock prices: {len(foreign_px)} foreign/future-priced, {len(test & set(bars.ticker))} test symbols")
    foreign = pd.Series(1, index=sorted(set(foreign.index) | foreign_px | test))
    bars["foreign_mixed"] = bars.ticker.isin(set(foreign.index))
    bars["scale_break_ticker"] = bars.ticker.isin(set(bars.loc[bars.scale_flag.str.contains("scale_break"), "ticker"]))
    bars["quarantine"] = ((bars.move_check == "suspect_spike") | bars.event_flag.str.len().gt(0)
                          | bars.scale_flag.str.len().gt(0)
                          | bars.ret_check.isin(["unresolved", "eodhd_confirmed_by_yahoo"]))
    keep = ["ticker", "date", "open", "high", "low", "close", "as_traded_close", "split_adj_close", "volume", "adjusted_close", "prev_close",
            "split_ratio", "dividend", "ret_tr", "ret_eodhd_adj", "gap_sessions", "med_dollar_vol_60", "liquid",
            "zero_volume", "copied_open", "ohlc_bad", "duplicate_of", "foreign_mixed", "event_flag", "move_check",
            "level_anchored", "ret_check", "scale_flag", "bad_price", "scale_break_ticker", "quarantine"]
    bars[keep].to_parquet(OUT / "bars.parquet", index=False)

    s = bars.groupby("ticker").agg(first=("date", "min"), last=("date", "max"), n_bars=("date", "size"),
                                   liquid_days=("liquid", "sum"), quarantined=("quarantine", "sum"))
    sec = sym.set_index("ticker").join(s, how="left")
    sec["foreign_mixed"] = sec.index.isin(set(foreign.index))
    sec["series_flag"] = np.where(sec.index.isin(test), "test_symbol", np.where(sec.index.isin(foreign_px), "foreign_price", ""))
    sec["scale_break"] = sec.index.isin(set(bars.loc[bars.scale_break_ticker, "ticker"]))
    sec["duplicate_of"] = None   # ticker-level note only; the row-level flag in bars is what counts
    for r in dup.sort_values(["dropped", "canonical"]).drop_duplicates("dropped").itertuples():
        sec.loc[r.dropped, "duplicate_of"] = r.canonical
    sec.reset_index().to_parquet(OUT / "securities.parquet", index=False)
    P(f"securities: {len(sec):,}; by class: {sec.cls.value_counts().to_dict()}")
    P(f"bars written: {len(bars):,}; quarantined: {int(bars.quarantine.sum()):,}; liquid quarantined: {int((bars.quarantine & bars.liquid).sum()):,}")
    P("move_check:", bars.move_check.value_counts().to_dict())


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2008-01-01")
    build(ap.parse_args(argv).since)


if __name__ == "__main__":
    main()
