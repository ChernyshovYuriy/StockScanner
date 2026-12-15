"""
rbc_dashboard_data.py
=====================
Read-only assembly of the RBC research tracker (rbc_reports/) for the web
dashboard's /rbc route.

Same isolation pattern as scanner_dashboard_data.py: opens its OWN
read-only sqlite3 connection straight at RBC_REPORTS_DB_PATH -- never
rbc_reports/store.py's connect() (a write-shaped self-migrate the
dashboard's long-running process shouldn't do on every page load). A
missing DB (nothing ingested yet) reads as an empty state, not an error.
tagger.py's labels (report_tags) are optional too: an untagged report
shows no labels, and a DB from before the tagger reads as all-untagged.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from config import RBC_CANDIDATE_DAYS, RBC_CANDIDATE_DIP_PCT, RBC_REPORTS_DB_PATH
from rbc_reports import store
from rbc_reports import outcomes
from rbc_reports import highlights
from rbc_reports.tagger import ACTIONS, REPORT_TYPES, THEMES, TONES

FEED_LIMIT = 500
TOP_TICKERS = 25
# A report listing more tickers than this is a sector note or a daily
# digest whose list is a peer list (often alphabetical), not its subject --
# kept out of the "Most covered" ranking. On the first 13 digests: 847
# reports had 1 ticker, 62 had 2, and 3+ were sector notes/morning digests.
COMPANY_NOTE_MAX_TICKERS = store.COMPANY_NOTE_MAX_TICKERS
# Filter dropdown choices -- the tagger's own vocabularies, so a filter can
# never offer a value it doesn't produce.
TAG_FILTERS = {"tone": TONES, "action": ACTIONS, "theme": THEMES, "report_type": REPORT_TYPES}
# Action filter shortcuts covering several actions at once.
ACTION_GROUPS = {
    "positive": ("upgrade", "pt_raise", "initiation", "results_beat"),
    "negative": ("downgrade", "pt_cut", "results_miss"),
}
# The "Latest digest" summary's rows, in display order: (label, actions).
LATEST_ACTION_ROWS = (
    ("Upgrades", ("upgrade",)), ("Downgrades", ("downgrade",)), ("Initiations", ("initiation",)),
    ("PT raises", ("pt_raise",)), ("PT cuts", ("pt_cut",)),
    ("Beats", ("results_beat",)), ("Misses", ("results_miss",)),
)


def _connect(db_path):
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)


def _empty_state(days, ticker, query, tags):
    return {"reports": [], "digests": [], "top_tickers": [], "themes": [], "days": days,
            "candidates": [], "candidates_all": 0, "candidates_unpriced": 0, "ticker_price": None,
            "track_record": [], "track_horizons": outcomes.HORIZONS, "track_events": 0,
            "track_first": None, "latest": None,
            "ticker": ticker, "query": query, "tags": tags, "total_reports": 0, "truncated": False,
            "feed_shown": True,
            "tagged": False, "untagged": 0}


def _tag_filters(tone, action, theme, report_type) -> dict:
    """Only known values survive -- anything else (a hand-edited URL) is
    dropped rather than matching nothing."""
    out = {}
    for field, value in (("tone", tone), ("theme", theme), ("report_type", report_type)):
        value = (value or "").strip().lower()
        if value in TAG_FILTERS[field]:
            out[field] = value
    action = (action or "").strip().lower()
    if action in ACTION_GROUPS or action in ACTIONS:
        out["action"] = action
    return out


def build_rbc_state(days: int | None = 7, ticker: str | None = None, query: str | None = None,
                    db_path=RBC_REPORTS_DB_PATH, now: datetime | None = None,
                    tone: str | None = None, action: str | None = None, theme: str | None = None,
                    report_type: str | None = None, show_all_candidates: bool = False,
                    with_feed: bool = True) -> dict:
    """Feed rows for the last `days` days (None = all), optionally only one
    ticker symbol's reports or those matching a free-text `query` (company,
    headline, view or analyst). A ticker view ignores `days` -- it's that
    ticker's whole timeline. Also returns the digests' shown/total counts
    and the most-covered tickers over the same window -- counted only over
    company notes (see COMPANY_NOTE_MAX_TICKERS), by their first-listed
    ticker, so sector notes' peer lists don't swamp the ranking.
    tone/action/theme/report_type filter on the tagger's labels (action
    also takes an ACTION_GROUPS name); "themes" counts the window's tagged
    reports per theme with their bullish/bearish split."""
    ticker = (ticker or "").strip().upper() or None
    query = (query or "").strip() or None
    tags = _tag_filters(tone, action, theme, report_type)
    if not Path(db_path).exists():
        return _empty_state(days, ticker, query, tags)

    since = None
    if days and not ticker:
        since = ((now or datetime.now()) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")

    where, params = [], []
    if since:
        where.append("r.published_at >= ?")
        params.append(since)
    if ticker:
        where.append("r.report_key IN (SELECT report_key FROM report_tickers WHERE symbol = ?)")
        params.append(ticker)
    if query:
        where.append("(r.title LIKE ? OR r.view LIKE ? OR r.analysts LIKE ?)")
        params += [f"%{query}%"] * 3

    conn = _connect(db_path)
    try:
        tagged = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='report_tags'").fetchone() is not None
        if tags and not tagged:
            where.append("0")
        for field, value in (tags.items() if tagged else ()):
            if field == "action" and value in ACTION_GROUPS:
                group = ACTION_GROUPS[value]
                where.append(f"g.action IN ({','.join('?' * len(group))})")
                params += list(group)
            else:
                where.append(f"g.{field} = ?")
                params.append(value)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        join = "LEFT JOIN report_tags g ON g.report_key = r.report_key " if tagged else ""
        tag_cols = ("g.report_type, g.action, g.tone, g.rating, g.theme" if tagged
                    else "NULL, NULL, NULL, NULL, NULL")
        total = conn.execute(f"SELECT COUNT(*) FROM reports r {join}{clause}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT r.report_key, r.published_at, r.company, r.headline, r.title, r.link, r.view, "
            f"r.analysts, {tag_cols} FROM reports r {join}{clause} "
            f"ORDER BY r.published_at DESC LIMIT ?",
            params + [FEED_LIMIT],
        ).fetchall() if with_feed else []
        keys = [r[0] for r in rows]
        tickers_by_key: dict = {}
        for i in range(0, len(keys), 500):
            chunk = keys[i:i + 500]
            for key, sym, exch in conn.execute(
                f"SELECT report_key, symbol, exchange FROM report_tickers "
                f"WHERE report_key IN ({','.join('?' * len(chunk))}) ORDER BY position", chunk,
            ):
                tickers_by_key.setdefault(key, []).append({"symbol": sym, "exchange": exch})

        top = conn.execute(
            "SELECT t.symbol, COUNT(DISTINCT t.report_key) n FROM report_tickers t "
            "JOIN reports r ON r.report_key = t.report_key WHERE t.position = 0 "
            f"AND t.report_key IN (SELECT report_key FROM report_tickers GROUP BY report_key "
            f"HAVING COUNT(*) <= {COMPANY_NOTE_MAX_TICKERS}) "
            + ("AND r.published_at >= ? " if since else "")
            + "GROUP BY t.symbol ORDER BY n DESC, t.symbol LIMIT ?",
            ([since] if since else []) + [TOP_TICKERS],
        ).fetchall()

        themes, untagged = [], 0
        if tagged:
            window = "WHERE r.published_at >= ? " if since else ""
            themes = conn.execute(
                "SELECT g.theme, COUNT(*), SUM(g.tone = 'bullish'), SUM(g.tone = 'bearish') "
                f"FROM reports r JOIN report_tags g ON g.report_key = r.report_key {window}"
                "GROUP BY g.theme ORDER BY COUNT(*) DESC, g.theme", [since] if since else [],
            ).fetchall()
            untagged = conn.execute(
                "SELECT COUNT(*) FROM reports r WHERE NOT EXISTS "
                "(SELECT 1 FROM report_tags g WHERE g.report_key = r.report_key)").fetchone()[0]

        cands = _candidates(conn, now, show_all_candidates)
        track = _track_record(conn)
        ticker_price = _ticker_price(conn, ticker) if ticker else None
        latest = _latest_digest(conn, tagged)

        digests = conn.execute(
            "SELECT as_of, subscription, shown, total FROM digests "
            + ("WHERE as_of >= ? " if since else "")
            + "ORDER BY as_of DESC", [since] if since else [],
        ).fetchall()
    finally:
        conn.close()

    reports = []
    for (key, published, company, headline, title, link, view, analysts,
         rtype, act, tone_, rating, theme_) in rows:
        reports.append({
            "published_at": published, "date": published[:10], "time": published[11:16],
            "company": company or title, "headline": headline, "link": link, "view": view,
            "analysts": analysts, "tickers": tickers_by_key.get(key, []),
            "report_type": rtype, "action": act, "tone": tone_, "rating": rating, "theme": theme_,
        })
    return {
        "reports": reports,
        "digests": [{"date": a[:10], "subscription": sub, "shown": s, "total": t,
                     "missed": (t - s) if (s is not None and t is not None) else 0}
                    for a, sub, s, t in digests],
        "top_tickers": [{"symbol": s, "count": n} for s, n in top],
        "themes": [{"theme": t, "count": n, "bullish": b or 0, "bearish": x or 0}
                   for t, n, b, x in themes if t != "other"],
        "days": days, "ticker": ticker, "query": query, "tags": tags,
        "total_reports": total, "truncated": with_feed and total > len(reports),
        "feed_shown": with_feed,
        "tagged": tagged, "untagged": untagged, "ticker_price": ticker_price, "latest": latest,
        **cands, **track,
    }


def _alert_name(subscription: str) -> str:
    """'RBC Capital Markets - Equities, Fundamental Equity, Sectors, Health
    Care' -> 'Health Care'; 'RBC Capital Markets - All Reports' -> 'All
    Reports'."""
    return (subscription or "").split(" - ", 1)[-1].split(",")[-1].strip() or subscription


def _latest_digest(conn, tagged: bool) -> dict | None:
    """The newest digest day at a glance -- independent of the page's
    filters, so it's always at the top instead of below the growing feed:
    each alert's shown/total, the reports' tone split, and the rating/PT/
    results moves (LATEST_ACTION_ROWS), each by its first-listed ticker."""
    row = conn.execute("SELECT MAX(substr(as_of, 1, 10)) FROM digests").fetchone()
    if not row or not row[0]:
        return None
    day = row[0]
    alerts = conn.execute(
        "SELECT as_of, subscription, shown, total FROM digests WHERE substr(as_of, 1, 10) = ? "
        "ORDER BY as_of DESC, subscription", [day]).fetchall()
    in_day = "r.digest_as_of IN (SELECT as_of FROM digests WHERE substr(as_of, 1, 10) = ?)"
    join = "LEFT JOIN report_tags g ON g.report_key = r.report_key " if tagged else ""
    cols = "g.action, g.tone" if tagged else "NULL, NULL"
    rows = conn.execute(
        f"SELECT r.report_key, r.company, r.title, r.headline, r.link, {cols}, "
        f"(SELECT symbol FROM report_tickers t WHERE t.report_key = r.report_key ORDER BY position LIMIT 1) "
        f"FROM reports r {join}WHERE {in_day} ORDER BY r.published_at DESC", [day]).fetchall()
    tones = {"bullish": 0, "neutral": 0, "bearish": 0, "untagged": 0}
    by_action: dict = {}
    for _key, company, title, headline, link, act, tone, symbol in rows:
        tones[tone if tone in tones else "untagged"] += 1
        by_action.setdefault(act, []).append({
            "symbol": symbol, "company": company or title, "headline": headline,
            "link": link, "tone": tone})
    moves = [{"label": label, "notes": [i for a in acts for i in by_action.get(a, [])]}
             for label, acts in LATEST_ACTION_ROWS]
    # The day's missed count across all its alerts: the reports were deduped
    # on their link, so the largest alert total (All Reports' is the whole
    # day's) minus what got stored -- a per-alert "missed" overstates it once
    # narrower alerts (e.g. the sector ones) cover what one alert's cap dropped.
    totals = [t for _a, _s, _sh, t in alerts if t is not None]
    picks = _highlights(conn, day)
    return {
        "date": day, "reports": len(rows), "tones": tones,
        "highlights": picks,
        "highlights_pending": _highlights_pending(conn, day, picks),
        "missed": max(0, max(totals) - len(rows)) if totals else 0,
        "alerts": [{"time": a[11:16], "subscription": sub, "name": _alert_name(sub),
                    "shown": sh, "total": t,
                    "missed": (t - sh) if (sh is not None and t is not None) else 0}
                   for a, sub, sh, t in alerts],
        "moves": [m for m in moves if m["notes"]],
    }


def _highlights_pending(conn, day: str, picks: dict) -> bool:
    """True while `day` has no highlights yet but will get some: the
    evening run hasn't picked them, and the day is still being tagged/looked
    up or has listed company notes to pick from. A day the run did, or one
    with no listed company notes at all (e.g. a weekend digest), is not."""
    if picks["bullish"] or picks["bearish"]:
        return False
    if _has_table(conn, "highlight_runs") and conn.execute(
            "SELECT 1 FROM highlight_runs WHERE day = ?", [day]).fetchone():
        return False
    if not (_has_table(conn, "report_tags") and _has_table(conn, "symbol_map")):
        return True                         # an older DB: not tagged/looked up yet
    return highlights.waiting_for_inputs(conn, day) or bool(highlights.day_notes(conn, day))


def _highlights(conn, day: str) -> dict:
    """rbc_reports/highlights.py's picks for `day` -- {"bullish": [...],
    "bearish": [...]}, strongest first -- each with the note, the model's
    one-line reason, and the stock's price context (as the Candidates
    table), so a first look needs no trip to Yahoo. Empty lists when the
    day has no picks yet."""
    out = {"bullish": [], "bearish": []}
    if not _has_table(conn, "highlights"):
        return out
    prices_ready = all(_has_table(conn, t) for t in ("symbol_map", "price_context", "report_prices"))
    cols = ("m.yahoo_symbol, m.currency, p.close, p.as_of, p.pct_off_high, p.range_pos, p.ret_20d, "
            "p.above_sma50, p.turning_up, rp.base_close" if prices_ready else ", ".join(["NULL"] * 10))
    joins = ("LEFT JOIN symbol_map m ON m.symbol = t.symbol AND m.exchange = t.exchange "
             "AND m.company = r.company "
             "LEFT JOIN price_context p ON p.yahoo_symbol = m.yahoo_symbol "
             "LEFT JOIN report_prices rp ON rp.report_key = r.report_key " if prices_ready else "")
    rows = conn.execute(
        "SELECT h.side, h.why, t.symbol, r.company, r.headline, r.link, r.published_at, "
        f"g.action, g.rating, g.tone, {cols} FROM highlights h "
        "JOIN reports r ON r.report_key = h.report_key "
        "LEFT JOIN report_tags g ON g.report_key = r.report_key "
        "LEFT JOIN report_tickers t ON t.report_key = r.report_key AND t.position = 0 "
        f"{joins}WHERE h.day = ? ORDER BY h.side, h.rank", [day]).fetchall()
    for (side, why, sym, company, headline, link, published, action, rating, tone, ys, cur,
         close, as_of, off_high, range_pos, ret20, above50, turning, base) in rows:
        if side not in out:
            continue
        out[side].append({
            "symbol": sym, "company": company, "headline": headline, "link": link, "why": why,
            "time": (published or "")[11:16], "action": action, "rating": rating, "tone": tone,
            "yahoo_symbol": ys, "currency": cur, "close": close, "as_of": as_of,
            "pct_off_high": off_high, "range_pos": range_pos, "ret_20d": ret20,
            "above_sma50": _flag(above50), "turning_up": _flag(turning),
            "since_note": (close / base - 1) if close and base else None,
        })
    return out


def _track_record(conn) -> dict:
    """Step 5: every scored note grouped by outcomes.GROUPS -- see
    rbc_reports/outcomes.py for the entry rule and the benchmarks."""
    empty = {"track_record": [], "track_horizons": outcomes.HORIZONS, "track_events": 0,
             "track_first": None}
    if not all(_has_table(conn, t) for t in ("note_outcomes", "report_tags")):
        return empty
    cols = ", ".join(f"o.ret_{h}, o.bench_{h}" for h in outcomes.HORIZONS)
    rows = conn.execute(
        f"SELECT o.yahoo_symbol, o.entry_date, r.published_at, g.tone, "
        f"(g.tone = 'bullish'), o.off_high, o.turning_up, {cols}, "
        "r.company, r.headline, r.link, (SELECT t.symbol FROM report_tickers t "
        "WHERE t.report_key = o.report_key ORDER BY t.position LIMIT 1) "
        "FROM note_outcomes o JOIN reports r ON r.report_key = o.report_key "
        "JOIN report_tags g ON g.report_key = o.report_key").fetchall()
    if not rows:
        return empty
    events = []
    for row in rows:
        e = {"yahoo_symbol": row[0], "entry_date": row[1], "published_at": row[2], "tone": row[3],
             "bullish": bool(row[4]), "off_high": row[5], "turning_up": row[6]}
        for j, h in enumerate(outcomes.HORIZONS):
            e[f"ret_{h}"], e[f"bench_{h}"] = row[7 + 2 * j], row[8 + 2 * j]
        e["company"], e["headline"], e["link"], e["symbol"] = row[7 + 2 * len(outcomes.HORIZONS):]
        events.append(e)
    groups = outcomes.summarize(events)
    return {"track_record": groups, "track_horizons": outcomes.HORIZONS,
            "track_events": len({(e["yahoo_symbol"], e["entry_date"]) for e in events}),
            "track_first": min(e["entry_date"] for e in events)}


def build_rbc_track_group(index: int, db_path=RBC_REPORTS_DB_PATH) -> dict:
    """One Track record group's member stocks (index counts from 1, as on
    the page). The /rbc page renders only the group rows and fetches a
    group's stocks when it is opened: all groups' members inlined made the
    page ~3 MB."""
    groups = []
    if Path(db_path).exists():
        conn = _connect(db_path)
        try:
            groups = _track_record(conn)["track_record"]
        finally:
            conn.close()
    group = groups[index - 1] if 1 <= index <= len(groups) else None
    return {"group": group, "track_horizons": outcomes.HORIZONS}


def _flag(v):
    """A stored 0/1 as a bool; None (a new listing's short-history price
    context, see prices.price_context) stays None."""
    return None if v is None else bool(v)


def _has_table(conn, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (name,)).fetchone() is not None


def _candidates(conn, now, show_all: bool) -> dict:
    """The Candidates table (step 3): one row per stock with a bullish
    company note (the tagger's tone -- a beat or PT raise RBC itself framed
    as neutral doesn't count) in the last RBC_CANDIDATE_DAYS -- its
    latest such note, how many there were, and its price context (see
    rbc_reports/prices.py). By default only stocks at least
    RBC_CANDIDATE_DIP_PCT off their 52-week high; show_all keeps every
    priced one. Most beaten-down first."""
    empty = {"candidates": [], "candidates_all": 0, "candidates_unpriced": 0,
             "candidate_days": RBC_CANDIDATE_DAYS, "candidate_dip_pct": RBC_CANDIDATE_DIP_PCT,
             "show_all_candidates": show_all}
    if not all(_has_table(conn, t) for t in ("report_tags", "symbol_map", "price_context")):
        return empty
    since = ((now or datetime.now()) - timedelta(days=RBC_CANDIDATE_DAYS)).strftime("%Y-%m-%dT%H:%M")
    rows = conn.execute(
        "SELECT t.symbol, m.yahoo_symbol, m.currency, r.published_at, r.company, r.headline, "
        "r.link, g.tone, g.action, g.rating, p.close, p.as_of, p.pct_off_high, p.range_pos, "
        "p.ret_20d, p.above_sma50, p.turning_up, rp.base_close FROM reports r "
        "JOIN report_tags g ON g.report_key = r.report_key "
        "JOIN report_tickers t ON t.report_key = r.report_key AND t.position = 0 "
        "LEFT JOIN symbol_map m ON m.symbol = t.symbol AND m.exchange = t.exchange "
        "AND m.company = r.company "
        "LEFT JOIN price_context p ON p.yahoo_symbol = m.yahoo_symbol "
        "LEFT JOIN report_prices rp ON rp.report_key = r.report_key "
        f"WHERE r.published_at >= ? AND r.{store.COMPANY_NOTE_SQL} "
        "AND g.tone = 'bullish' ORDER BY r.published_at DESC",
        [since]).fetchall()
    by_symbol: dict = {}
    for (sym, ys, cur, published, company, headline, link, tone, action, rating, close, as_of,
         off_high, range_pos, ret20, above50, turning, base) in rows:
        c = by_symbol.get((sym, company))
        if c:
            c["notes"] += 1
            continue
        by_symbol[(sym, company)] = {
            "symbol": sym, "yahoo_symbol": ys, "currency": cur, "published_at": published,
            "date": published[:10], "company": company, "headline": headline, "link": link,
            "tone": tone, "action": action, "rating": rating, "notes": 1, "close": close,
            "as_of": as_of, "pct_off_high": off_high, "range_pos": range_pos, "ret_20d": ret20,
            "above_sma50": _flag(above50), "turning_up": _flag(turning),
            "since_note": (close / base - 1) if close and base else None,
        }
    priced = [c for c in by_symbol.values() if c["close"] is not None]
    shown = priced if show_all else [
        c for c in priced if c["pct_off_high"] is not None and c["pct_off_high"] <= -RBC_CANDIDATE_DIP_PCT]
    shown.sort(key=lambda c: (c["pct_off_high"] is None, c["pct_off_high"] or 0))
    return {**empty, "candidates": shown, "candidates_all": len(priced),
            "candidates_unpriced": len(by_symbol) - len(priced)}


def _ticker_price(conn, ticker: str) -> dict | None:
    """Price context for a ticker timeline's header, if prices.py has it."""
    if not _has_table(conn, "price_context"):
        return None
    row = conn.execute(
        "SELECT m.yahoo_symbol, m.currency, p.close, p.as_of, p.pct_off_high, p.range_pos, "
        "p.ret_20d, p.above_sma50, p.turning_up FROM symbol_map m "
        "JOIN price_context p ON p.yahoo_symbol = m.yahoo_symbol WHERE m.symbol = ? "
        "ORDER BY p.updated_at DESC LIMIT 1", (ticker,)).fetchone()
    if not row:
        return None
    keys = ("yahoo_symbol", "currency", "close", "as_of", "pct_off_high", "range_pos", "ret_20d",
            "above_sma50", "turning_up")
    return dict(zip(keys, row))
