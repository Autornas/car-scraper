"""
collectors/priced.py — the price report's results, kept in the database.

autoplius_stats.py prices every car (expected price, p10-p90 range, verdict,
likely sale price, similar cars) and, besides writing the HTML report, saves
one row per car here. The website's API (web/api.py) filters, sorts and pages
through this table instead of shipping the whole report to every browser.

Each rebuild replaces the table in one transaction, so a reader sees either
the old results or the new ones, never half of each.

    priced_cars        one row per car in the report (cross-site duplicates
                       merged: the cheaper listing, with the other in `also`)
    meta report:meta   the report's summary figures (JSON)
    meta report:groups the price groups, without their fitted coefficients (JSON)

Labels and seller descriptions are not copied: the API reads them live from
the labels and listings tables, so a label set a minute ago shows at once.
"""

import json
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS priced_cars (
    source       TEXT NOT NULL,
    id           TEXT NOT NULL,
    make         TEXT,
    model        TEXT,
    grp          TEXT,      -- price group: generation + year band
    title        TEXT,
    year         INTEGER,
    price        INTEGER,   -- current asking price, EUR
    mileage_km   INTEGER,   -- NULL when unknown or implausible
    fuel         TEXT,
    engine_l     TEXT,
    power_kw     INTEGER,
    gearbox      TEXT,
    body         TEXT,
    location     TEXT,
    dealer       INTEGER,
    link         TEXT,
    expected     INTEGER,   -- typical asking price for this car (model p50)
    lo           INTEGER,   -- p10
    hi           INTEGER,   -- p90
    q25          INTEGER,
    q75          INTEGER,
    likely_sale  INTEGER,
    vs_low_pct   REAL,      -- price vs lo (or expected): -20 = 20% under
    km_ratio     REAL,      -- mileage / the group's median mileage
    drop_pct     REAL,      -- cut from the first price seen, percent
    first_price  INTEGER,
    days         REAL,      -- days listed (gone cars: until they left)
    gone         INTEGER,   -- 1 = left the site
    stale        INTEGER,   -- 1 = not seen for [report] stale_days
    outlier      INTEGER,   -- 1 = its group's percentiles excluded its price
    first_seen   TEXT,
    last_seen    TEXT,      -- date of the last sighting
    verdict      TEXT,      -- deal / unchecked / damaged / problem / not a real price; NULL = none
    flags        TEXT,      -- JSON list of problem flags
    description_checked INTEGER,
    similar      TEXT,      -- JSON {n, cheaper, median, p25, p75}, NULL without similar cars
    sold_similar TEXT,      -- JSON {n, median}, NULL without sold similar cars
    also         TEXT,      -- JSON [{source, price, link}]: the same car on other sites
    PRIMARY KEY (source, id)
);
CREATE INDEX IF NOT EXISTS idx_priced_make_model ON priced_cars(make, model);
CREATE INDEX IF NOT EXISTS idx_priced_verdict ON priced_cars(verdict);
CREATE INDEX IF NOT EXISTS idx_priced_live ON priced_cars(gone, make, model);
-- One per sort order of the API's car list (web/api.py SORTS), led by `gone`
-- since the list hides gone cars by default: the first page is read straight
-- off the index instead of sorting every car.
CREATE INDEX IF NOT EXISTS idx_priced_sort_best ON priced_cars(gone, vs_low_pct);
CREATE INDEX IF NOT EXISTS idx_priced_sort_price ON priced_cars(gone, price);
CREATE INDEX IF NOT EXISTS idx_priced_sort_year ON priced_cars(gone, year, price);
CREATE INDEX IF NOT EXISTS idx_priced_sort_km ON priced_cars(gone, mileage_km);
CREATE INDEX IF NOT EXISTS idx_priced_sort_newest ON priced_cars(gone, first_seen);
CREATE INDEX IF NOT EXISTS idx_priced_sort_drop ON priced_cars(gone, drop_pct);
"""

COLUMNS = ("source", "id", "make", "model", "grp", "title", "year", "price", "mileage_km",
           "fuel", "engine_l", "power_kw", "gearbox", "body", "location", "dealer", "link",
           "expected", "lo", "hi", "q25", "q75", "likely_sale", "vs_low_pct", "km_ratio",
           "drop_pct", "first_price", "days", "gone", "stale", "outlier", "first_seen",
           "last_seen", "verdict", "flags", "description_checked", "similar", "sold_similar",
           "also")

META_KEY, GROUPS_KEY = "report:meta", "report:groups"


def vs_low(price, lo, expected):
    """How far the price sits from the low end of the range (or the expected
    price without a range), in percent: -20.0 = 20% under. None unpriced."""
    base = lo or expected
    if not base or not price:
        return None
    return round((price - base) / base * 100, 1)


def row_for(car, packed):
    """One priced_cars row from a car of autoplius_stats.py and its packed
    report row (`packed` as a {column: value} dict)."""
    similar = packed["sim"]
    sold = packed["sold"]
    return (
        car["source"], car["id"], car["make"], car["model"], car["grp"], car.get("title"),
        car["year"], car["price_eur"], car["mileage_km"], car.get("fuel") or None,
        car.get("engine_l") or None, car.get("power_kw"), car.get("gearbox") or None,
        car.get("body") or None, car.get("location") or None, car.get("dealer"),
        car.get("link"), packed["exp"], packed["lo"], packed["hi"], packed["q25"],
        packed["q75"], packed["sale"], vs_low(car["price_eur"], packed["lo"], packed["exp"]),
        packed["kmr"], packed["drop"], packed["first"], packed["days"], packed["gone"],
        packed["stale"], packed["odd"], car.get("first_seen"), packed["seen"] or None,
        packed["verdict"] or None, json.dumps(car.get("flags") or []),
        packed["description_checked"],
        json.dumps(dict(zip(("n", "cheaper", "median", "p25", "p75"), similar)))
        if similar else None,
        json.dumps({"n": sold[0], "median": sold[1]}) if sold else None,
        json.dumps([{"source": o["source"], "price": o["price_eur"], "link": o["link"]}
                    for o in car.get("also", [])]),
    )


def save(conn, cars, cols, packed_rows, meta, groups):
    """Replace the saved results with this build's: `cars` and `packed_rows`
    are parallel (autoplius_stats.py builds one packed row per car)."""
    rows = [row_for(car, dict(zip(cols, packed))) for car, packed in zip(cars, packed_rows)]
    slim_groups = [{k: v for k, v in g.items() if k != "fit"} for g in groups]
    saved_meta = {**meta, "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    conn.executescript(SCHEMA)
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    with conn:                                   # one transaction: all or nothing
        conn.execute("DELETE FROM priced_cars")
        conn.executemany(
            f"INSERT INTO priced_cars ({', '.join(COLUMNS)}) "
            f"VALUES ({', '.join('?' * len(COLUMNS))})", rows)
        conn.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)",
                         [(META_KEY, json.dumps(saved_meta)),
                          (GROUPS_KEY, json.dumps(slim_groups))])
    conn.execute("ANALYZE priced_cars")          # fresh statistics for the query planner
    conn.commit()
    return len(rows)


def load_json(conn, key, default=None):
    """A JSON value from the meta table, or `default`."""
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    except Exception:                            # no meta table yet
        return default
    if not row:
        return default
    try:
        return json.loads(row[0])
    except ValueError:
        return default
