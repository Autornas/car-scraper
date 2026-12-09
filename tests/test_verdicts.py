"""Verdicts, your labels, and the report build end to end."""

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import autoplius_stats as st
import web.admin as dash
from collectors import priced
from collectors import watch as w
from collectors.store import Store
from collectors.verdicts import classify, label_agrees, load_labels, set_label

ROOT = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------- #
# verdict rules
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("kw, expected", [
    (dict(price=12_000), None),                               # at or above expected
    (dict(price=9_500), None),                                # cheap, but not under the low end
    (dict(price=2_000), "not a real price"),                  # under 30% of expected
    (dict(price=4_500, outlier=True), "not a real price"),    # outside its group, under half
    # outside its group but close to what the model expects: a real price
    (dict(price=9_500, outlier=True), None),
    (dict(price=7_000, outlier=True), "unchecked"),
    (dict(price=7_000, declared=True), "damaged"),
    (dict(price=7_000, flags=["not running"]), "problem"),
    (dict(price=7_000, declared=True, flags=["Daužtas"]), "damaged"),
    (dict(price=7_000, read=True), "deal"),
    (dict(price=7_000), "unchecked"),
    (dict(price=None), None),
])
def test_classify(kw, expected):
    price = kw.pop("price")
    assert classify(price, 8_000, 10_000, **kw) == expected


def test_labels_agree_with_the_right_verdicts():
    assert label_agrees("deal", "deal") and not label_agrees("deal", "unchecked")
    assert label_agrees("damaged", "damaged") and label_agrees("damaged", "problem")
    assert label_agrees("fake", "not a real price") and not label_agrees("fake", "deal")


def test_watcher_uses_the_same_rules():
    assert w.verdict(7_000, 8_000, 10_000, {}, "BMW", "Tvarkingas", read=True)[0] == "deal"
    assert w.verdict(7_000, 8_000, 10_000, {"damage_type": "Daužtas"}, read=True)[0] == "damaged"


# --------------------------------------------------------------------------- #
# labels
# --------------------------------------------------------------------------- #
def test_labels_round_trip(tmp_path):
    con = sqlite3.connect(tmp_path / "t.db")
    set_label(con, "autoplius", "1", "deal")
    set_label(con, "autogidas", "1", "fake")
    set_label(con, "autoplius", "1", "damaged")               # changed your mind
    assert load_labels(con) == {("autoplius", "1"): "damaged", ("autogidas", "1"): "fake"}
    set_label(con, "autoplius", "1", "")                      # cleared
    assert load_labels(con) == {("autogidas", "1"): "fake"}
    with pytest.raises(ValueError):
        set_label(con, "autoplius", "1", "great")


@pytest.fixture
def dash_db(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    Store(path).close()
    monkeypatch.setattr(dash, "DB_PATH", path)
    return path


def test_dashboard_label_endpoint(dash_db):
    assert dash.save_label({"source": "autogidas", "id": "0140173686", "label": "deal"}) \
        == "Marked as real deal."
    with sqlite3.connect(dash_db) as con:
        assert load_labels(con) == {("autogidas", "0140173686"): "deal"}


@pytest.mark.parametrize("payload", [
    {"source": "ebay", "id": "1", "label": "deal"},
    {"source": "autoplius", "id": "1; DROP TABLE listings", "label": "deal"},
    {"source": "autoplius", "id": 1, "label": "deal"},
    {"source": "autoplius", "id": "1", "label": "maybe"},
])
def test_dashboard_label_endpoint_rejects_bad_input(dash_db, payload):
    with pytest.raises(ValueError):
        dash.save_label(payload)


def test_new_deals_show_your_label(tmp_path):
    store = Store(tmp_path / "t.db")
    watch = w.WatchStore(store, "autoplius")
    row = {"id": "5", "title": "BMW 320", "year": 2015, "mileage_km": 1, "price_eur": 7000,
           "link": "https://x/5"}
    watch.record_deal(row, "bmw", "320", w.now_utc(), 8000, 10000, 12000, "deal", [])
    set_label(store.conn, "autoplius", "5", "fake")
    assert w.health(store.conn, "autoplius")["deals"][0]["label"] == "fake"
    store.close()


# --------------------------------------------------------------------------- #
# verdict summary and the whole report build
# --------------------------------------------------------------------------- #
def test_stale_listings():
    from datetime import datetime, timedelta, timezone
    now = datetime(2026, 11, 4, 12, tzinfo=timezone.utc)
    cars = [{"last_seen": (now - timedelta(days=d)).isoformat(), "gone": g}
            for d, g in [(1, False), (9, False), (11, False), (30, True)]]
    st.mark_stale(cars, 10, now)
    assert [c["stale"] for c in cars] == [False, False, True, False]   # gone isn't "stale"
    assert cars[2]["seen_date"] == "2026-10-24"


def test_verdict_summary_counts_agreement():
    cars = [{"verdict": "deal", "label": "deal", "gone": True, "days": 2.0},
            {"verdict": "deal", "label": "fake", "gone": False, "days": None},
            {"verdict": "damaged", "label": "damaged", "gone": True, "days": 9.0},
            {"verdict": None, "label": None, "gone": False, "days": None}]
    rows = {r["verdict"]: r for r in st.verdict_summary(cars)}
    assert rows["deal"] == {"verdict": "deal", "n": 2, "labelled": 2, "agreed": 1,
                            "gone_n": 1, "gone_days": 2.0}
    assert rows["damaged"]["agreed"] == 1 and rows["not a candidate"]["n"] == 1


def _listing(source, ad_id, model, year, km, price, town="Kaunas"):
    return {"id": ad_id, "title": f"BMW {model}", "year": year, "price_eur": price,
            "mileage_km": km, "fuel": "Dyzelinas", "engine_l": "2.0", "power_kw": 140,
            "gearbox": "Automatinė", "location": town, "dealer": 0,
            "link": f"https://{source}.lt/skelbimai/bmw-{model}-{ad_id}.html"}


def test_report_build_end_to_end(tmp_path):
    db = tmp_path / "t.db"
    store = Store(db)
    ap, ag = store.site("autoplius"), store.site("autogidas")
    rows = [_listing("autoplius", str(i), "320", 2010 + i % 6, 100_000 + 7_919 * i,
                     6_000 + 300 * (i % 6) - 20 * (i % 7), town="Vilnius" if i % 2 else "Kaunas")
            for i in range(60)]
    ap.upsert_many(rows, "bmw", "320")
    twin = dict(rows[0], id="g1")                              # the same car on autogidas
    ag.upsert_many([twin, _listing("autogidas", "g2", "320", 2012, 140_000, 6_400)],
                   "bmw", "320")
    set_label(store.conn, "autoplius", "3", "deal")
    store.conn.execute("""UPDATE listings SET last_seen = '2026-09-01T00:00:00+00:00'
                          WHERE source = 'autoplius' AND id = '5'""")      # a month unseen
    store.conn.commit()
    store.close()

    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "autoplius_stats.py"), "--db", str(db),
         "--candidates-file", str(tmp_path / "cand.txt"), "--no-pooled", "--min-n", "3"],
        capture_output=True, text=True, encoding="utf-8", cwd=ROOT)
    assert result.returncode == 0, result.stderr
    assert "1 cars are listed on two sites" in result.stdout

    # the results the website reads: one row per car, the cross-site twin merged
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    try:
        cars = {(r["source"], r["id"]): r for r in con.execute("SELECT * FROM priced_cars")}
        meta = priced.load_json(con, priced.META_KEY)
    finally:
        con.close()
    assert meta["duplicates"] == 1 and len(cars) == 61               # 62 listings, 1 merged
    assert ("autogidas", "g1") not in cars                           # shown once, as autoplius:0
    assert json.loads(cars[("autoplius", "0")]["also"])[0]["source"] == "autogidas"
    assert sum(r["labelled"] for r in meta["verdicts"]) == 1         # your label counted
    assert (cars[("autoplius", "5")]["stale"], cars[("autoplius", "5")]["last_seen"]) == (1, "2026-09-01")
    assert cars[("autoplius", "6")]["stale"] == 0 and meta["stale"] == 1
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT COUNT(*) FROM duplicates").fetchone()[0] == 1
