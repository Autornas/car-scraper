"""The REST API (/api/v1): what it returns, and what a viewer can never do."""

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from collectors import priced
from collectors.store import Store
from collectors.verdicts import set_label
from test_web import ADMIN, SITE, VIEWER, WEB, FakeManager, Keys, as_user
from web import admin
from web.app import create_app
from web.auth import Authenticator

COLS = ["exp", "lo", "hi", "q25", "q75", "sale", "kmr", "drop", "first", "days", "gone",
        "stale", "odd", "seen", "verdict", "description_checked", "sim", "sold"]


def car(ad_id, make="bmw", model="320", year=2015, price=10_000, km=150_000, *,
        source="autoplius", expected=12_000, lo=11_000, hi=14_000, verdict="",
        flags=(), gone=0, stale=0, fuel="dyzelinas", also=(), title=None, sim=None):
    """One car as autoplius_stats.py hands it to priced.save: (car, packed row)."""
    c = {"source": source, "id": ad_id, "make": make, "model": model, "grp": "E90 2014-2016",
         "title": title or f"{make.upper()} {model} {year}", "year": year, "price_eur": price,
         "mileage_km": km, "fuel": fuel, "engine_l": "2.0", "power_kw": 135,
         "gearbox": "automatinė", "body": "sedanas", "location": "Vilnius", "dealer": 0,
         "link": f"https://example.com/{ad_id}", "first_seen": f"2026-11-0{1 + len(ad_id) % 8}",
         "flags": list(flags), "also": list(also)}
    packed = [expected, lo, hi, None, None, round(expected * 0.9) if expected else None,
              1.0, 5.0 if price < 10_000 else 0.0, price + 500, 12.0, gone, stale, 0,
              "2026-12-01", verdict, 0, sim, None]
    return c, packed


GROUP = {"make": "bmw", "model": "320", "grp": "E90 2014-2016", "gen": "E90", "is_gen": True,
         "band": "2014-2016", "n": 40, "n_stat": 38, "p25": 9000, "median": 11_500,
         "p75": 13_000, "lo": 5000, "hi": 20_000, "median_km": 160_000, "spread": 35,
         "err_median": 12.0, "err": 10.5, "basis": "fit", "fit": {"coef": [1, 2, 3]},
         "spark": [1, 2], "by_fuel": [], "by_engine": []}
META = {"cars": 6, "models": 2, "groups": 1, "gen_groups": 1, "median": 11_000, "drops": 2,
        "duplicates": 1, "priced": 6, "stale": 1, "stale_days": 14,
        "sold": {"gone": 1, "unmeasured": 0, "cheap_n": 1, "dear_n": 0, "cheap_days": 3.0,
                 "dear_days": None},
        "sale": {"ratio": 0.85, "n": 40}, "generated": "2026-12-09 10:00 UTC",
        "verdicts": [{"verdict": "deal", "n": 1, "labelled": 1, "agreed": 1, "gone_n": 0,
                      "gone_days": None}]}


def build(db):
    cars = [
        car("1", price=8_000, verdict="deal",
            also=[{"source": "autogidas", "price_eur": 8_200, "link": "https://g/1"}],
            sim=[6, 0, 11_000, 10_000, 12_000]),
        car("2", price=9_500, verdict="unchecked", km=140_000),
        car("3", price=12_000, km=160_000),
        car("4", price=4_000, verdict="damaged", flags=["daužta"]),
        car("5", price=7_000, verdict="deal", gone=1),
        car("6", make="audi", model="a4", year=2012, price=6_000, expected=7_000, lo=6_500,
            hi=8_000, stale=1, fuel="benzinas", title="Audi A4 quattro"),
        car("G7", source="autogidas", price=11_000, km=155_000),
    ]
    con = sqlite3.connect(db)
    try:
        con.execute("INSERT INTO listings (source, id, description) VALUES "
                    "('autoplius', '1', 'Seller says: perfect condition')")
        for at, price in (("2026-11-01", 9_000), ("2026-11-05", 9_000), ("2026-11-10", 8_000)):
            con.execute("INSERT INTO price_history VALUES ('autoplius', '1', ?, ?)", (at, price))
        con.commit()
        saved = priced.save(con, [c for c, _ in cars], COLS, [p for _, p in cars], META, [GROUP])
    finally:
        con.close()
    return saved


@pytest.fixture
def api(tmp_path, monkeypatch):
    """The app in cloudflare mode over a scratch database with a built report."""
    db = tmp_path / "t.db"
    Store(db).close()
    monkeypatch.setattr(admin, "DB_PATH", db)
    managers = {"jobs": FakeManager(), "watcher": FakeManager()}
    web = {**WEB, "viewer_descriptions": False}
    app = create_app({"web": web}, Authenticator(web, keys=Keys()), managers)
    return TestClient(app, base_url=SITE), db, managers


def get(client, path, email=ADMIN, **params):
    return client.get(f"/api/v1{path}", params=params, headers=as_user(email))


def send(client, method, path, payload=None, email=ADMIN, origin=SITE):
    headers = as_user(email)
    if origin:
        headers["Origin"] = origin
    body = None
    if payload is not None:
        body = json.dumps(payload)
        headers["Content-Type"] = "application/json"
    return client.request(method, f"/api/v1{path}", content=body, headers=headers)


def ids(response):
    return [c["id"] for c in response.json()["items"]]


# --------------------------------------------------------------------------- #
# the saved results
# --------------------------------------------------------------------------- #
def test_save_replaces_the_previous_build(tmp_path):
    db = tmp_path / "t.db"
    Store(db).close()
    assert build(db) == 7
    con = sqlite3.connect(db)
    try:
        c, p = car("9")
        priced.save(con, [c], COLS, [p], META, [GROUP])
        assert con.execute("SELECT id FROM priced_cars").fetchall() == [("9",)]
        groups = priced.load_json(con, priced.GROUPS_KEY)
        assert "fit" not in groups[0] and groups[0]["median"] == 11_500
        assert priced.load_json(con, priced.META_KEY)["saved_at"]
    finally:
        con.close()


def test_vs_low_is_measured_from_the_low_end():
    assert priced.vs_low(8_000, 10_000, 12_000) == -20.0
    assert priced.vs_low(8_000, None, 10_000) == -20.0      # no range: the expected price
    assert priced.vs_low(8_000, None, None) is None


# --------------------------------------------------------------------------- #
# cars
# --------------------------------------------------------------------------- #
def test_before_the_first_report_everything_is_empty(api):
    client, _, _ = api
    page = get(client, "/cars").json()
    assert page["report_built"] is False and page["items"] == []
    assert get(client, "/stats/overview").json()["report_built"] is False
    assert get(client, "/facets").json()["makes"] == []
    assert get(client, "/cars/autoplius/1").status_code == 404


def test_cars_are_listed_best_first_without_gone_ones(api):
    client, db, _ = api
    build(db)
    response = get(client, "/cars")
    assert response.status_code == 200
    page = response.json()
    assert page["report_built"] is True and page["total"] == 6       # "5" left the site
    assert ids(response)[:2] == ["4", "1"]                            # furthest under first
    first = page["items"][1]
    assert first["vs_low_pct"] == round((8_000 - 11_000) / 11_000 * 100, 1)
    assert first["also"] == [{"source": "autogidas", "price": 8_200, "link": "https://g/1"}]
    assert "5" in ids(get(client, "/cars", include_gone=True))


def test_filters_and_paging(api):
    client, db, _ = api
    build(db)
    assert ids(get(client, "/cars", make="audi")) == ["6"]
    assert sorted(ids(get(client, "/cars", verdict=["deal", "unchecked"]))) == ["1", "2"]
    assert sorted(ids(get(client, "/cars", verdict=["none"]))) == ["3", "6", "G7"]
    assert ids(get(client, "/cars", price_min=9_000, price_max=11_000, sort="price_asc")) == \
        ["2", "G7"]
    assert ids(get(client, "/cars", q="quattro")) == ["6"]
    assert ids(get(client, "/cars", q="100%")) == []                  # % is not a wildcard
    assert "6" not in ids(get(client, "/cars", include_stale=False))
    assert ids(get(client, "/cars", source=["autogidas"])) == ["G7"]
    assert ids(get(client, "/cars", fuel=["benzinas"])) == ["6"]
    paged = get(client, "/cars", sort="price_asc", page=2, page_size=2).json()
    assert paged["total"] == 6 and [c["id"] for c in paged["items"]] == ["1", "2"]


@pytest.mark.parametrize("params", [{"sort": "random"}, {"page_size": 1000}, {"page": 0},
                                    {"verdict": ["great"]}, {"source": ["ebay"]}])
def test_bad_queries_are_refused_plainly(api, params):
    client, db, _ = api
    build(db)
    response = get(client, "/cars", **params)
    assert response.status_code == 422
    assert response.json()["ok"] is False and response.json()["message"]


def test_car_detail(api):
    client, db, _ = api
    build(db)
    detail = get(client, "/cars/autoplius/1").json()
    # 9000, 9000, 8000: one point per change
    assert detail["price_history"] == [{"at": "2026-11-01", "price": 9_000},
                                       {"at": "2026-11-10", "price": 8_000}]
    assert detail["group"]["median"] == 11_500 and "fit" not in detail["group"]
    assert detail["similar"] == {"n": 6, "cheaper": 0, "median": 11_000, "p25": 10_000,
                                 "p75": 12_000}
    assert detail["description"] == "Seller says: perfect condition"
    assert get(client, "/cars/autoplius/nope").status_code == 404
    assert get(client, "/cars/autoplius/bad%20id").status_code == 422


def test_similar_cars_leave_out_flagged_and_far_off_ones(api):
    client, db, _ = api
    build(db)
    similar = [c["id"] for c in get(client, "/cars/autoplius/2/similar").json()]
    # "4" is flagged, "6" is an Audi, "2" is the car itself; mileage within 30%
    assert similar == ["5", "1", "G7", "3"]


def test_facets_count_cars_still_listed(api):
    client, db, _ = api
    build(db)
    f = get(client, "/facets").json()
    bmw = next(m for m in f["makes"] if m["make"] == "bmw")
    assert bmw["count"] == 5 and bmw["models"] == [{"model": "320", "count": 5}]
    assert {"value": "autogidas", "count": 1} in f["sources"]
    assert f["year_min"] == 2012 and f["price_max"] == 12_000


def test_overview_and_price_by_year(api):
    client, db, _ = api
    build(db)
    o = get(client, "/stats/overview").json()
    assert o["report_built"] and o["cars"] == 6 and o["sale_ratio"] == 0.85
    assert "labelled" not in o["verdicts"][0]
    years = get(client, "/stats/price-by-year", make="bmw", model="320").json()
    # sound, still listed: 1, 2, 3, G7 (4 is flagged, 5 is gone)
    assert years == [{"year": 2015, "n": 4, "p25": 9_125, "median": 10_250, "p75": 11_250,
                      "median_expected": 12_000}]
    assert get(client, "/stats/price-by-year", make="bmw", min_n=5).json() == []


# --------------------------------------------------------------------------- #
# labels
# --------------------------------------------------------------------------- #
def test_admin_labels_a_car(api):
    client, db, _ = api
    build(db)
    response = send(client, "PUT", "/cars/autoplius/1/label", {"label": "deal"})
    assert response.status_code == 200 and response.json()["ok"]
    assert get(client, "/cars/autoplius/1").json()["label"] == "deal"
    assert ids(get(client, "/cars", labelled=True)) == ["1"]
    con = sqlite3.connect(db)
    try:
        assert con.execute("SELECT action, detail FROM audit").fetchall() == \
            [("label", "autoplius:1 deal")]
    finally:
        con.close()
    assert send(client, "DELETE", "/cars/autoplius/1/label").status_code == 200
    assert get(client, "/cars/autoplius/1").json()["label"] is None


def test_queue_and_agreement(api):
    client, db, _ = api
    build(db)
    assert [c["id"] for c in get(client, "/labels/queue").json()] == ["1", "2"]
    con = sqlite3.connect(db)
    try:
        set_label(con, "autoplius", "1", "deal")
        set_label(con, "autoplius", "4", "fake")
    finally:
        con.close()
    assert [c["id"] for c in get(client, "/labels/queue").json()] == ["2"]
    rows = {r["verdict"]: r for r in get(client, "/labels/agreement").json()}
    assert rows["deal"] == {"verdict": "deal", "n": 2, "labelled": 1, "agreed": 1}
    assert rows["damaged"] == {"verdict": "damaged", "n": 1, "labelled": 1, "agreed": 0}


def test_viewers_never_see_labels_or_hidden_descriptions(api):
    client, db, _ = api
    build(db)
    con = sqlite3.connect(db)
    try:
        set_label(con, "autoplius", "1", "deal")
    finally:
        con.close()
    assert all(c["label"] is None for c in get(client, "/cars", VIEWER).json()["items"])
    detail = get(client, "/cars/autoplius/1", VIEWER).json()
    assert detail["label"] is None
    assert detail["description"] is None          # [web] viewer_descriptions = false here
    # a viewer asking for "labelled only" gets the plain list, not a leak of which are labelled
    assert get(client, "/cars", VIEWER, labelled=True).json()["total"] == 6


# --------------------------------------------------------------------------- #
# who may do what
# --------------------------------------------------------------------------- #
ADMIN_READS = ["/labels/queue", "/labels/agreement", "/admin/status", "/admin/models",
               "/admin/watchlist", "/admin/audit"]
ADMIN_CHANGES = [("PUT", "/cars/autoplius/1/label", {"label": "deal"}),
                 ("DELETE", "/cars/autoplius/1/label", None),
                 ("POST", "/admin/jobs", {"task": "update"}),
                 ("DELETE", "/admin/jobs/jobs", None),
                 ("PUT", "/admin/models", {"text": "bmw/320"}),
                 ("PUT", "/admin/watchlist", {"makes": []})]


def test_nobody_gets_in_without_signing_in(api):
    client, _, _ = api
    for path in ("/me", "/cars", "/facets", "/admin/status"):
        assert client.get(f"/api/v1{path}").status_code == 401


@pytest.mark.parametrize("path", ADMIN_READS)
def test_viewers_cannot_read_admin_endpoints(api, path):
    client, db, _ = api
    build(db)
    assert get(client, path, VIEWER).status_code == 403
    assert get(client, path).status_code == 200


@pytest.mark.parametrize("method,path,payload", ADMIN_CHANGES)
def test_viewers_cannot_change_anything(api, method, path, payload):
    client, db, managers = api
    build(db)
    assert send(client, method, path, payload, VIEWER).status_code == 403
    assert managers["jobs"].calls == []


@pytest.mark.parametrize("method,path,payload", ADMIN_CHANGES)
@pytest.mark.parametrize("origin", [None, "https://evil.example.com"])
def test_changes_must_come_from_this_site(api, method, path, payload, origin):
    client, db, managers = api
    build(db)
    assert send(client, method, path, payload, origin=origin).status_code == 403
    assert managers["jobs"].calls == []


def test_changes_must_be_json(api):
    client, _, _ = api
    headers = {**as_user(ADMIN), "Origin": SITE, "Content-Type": "text/plain"}
    response = client.post("/api/v1/admin/jobs", content='{"task": "update"}', headers=headers)
    assert response.status_code == 415


def test_admin_starts_and_stops_tasks(api):
    client, _, managers = api
    response = send(client, "POST", "/admin/jobs", {"task": "update"})
    assert response.status_code == 202 and managers["jobs"].calls == [("start", "update")]
    send(client, "POST", "/admin/jobs", {"task": "start_watcher"})
    assert managers["watcher"].calls == [("start", "start_watcher")]
    assert send(client, "POST", "/admin/jobs", {"task": "rm -rf"}).status_code == 422
    assert send(client, "DELETE", "/admin/jobs/watcher").status_code == 200
    assert managers["watcher"].calls[-1] == ("stop",)
    assert send(client, "DELETE", "/admin/jobs/everything").status_code == 422
    actions = [entry["action"] for entry in get(client, "/admin/audit").json()]
    assert actions.count("start") == 2 and actions.count("stop") == 1


def test_me_and_prefs(api):
    client, _, _ = api
    me = get(client, "/me", VIEWER).json()
    assert me == {"email": VIEWER, "role": "viewer", "auth": "cloudflare",
                  "prefs": {"theme": "auto"}, "alerts": None}
    assert set(get(client, "/me").json()["alerts"]) == {"telegram", "deals"}   # admins only
    response = send(client, "PATCH", "/me/prefs", {"theme": "dark"}, VIEWER)
    assert response.status_code == 200 and response.json()["theme"] == "dark"
    assert get(client, "/me", VIEWER).json()["prefs"]["theme"] == "dark"
    assert get(client, "/me").json()["prefs"]["theme"] == "auto"        # only your own
    assert send(client, "PATCH", "/me/prefs", {"theme": "neon"}, VIEWER).status_code == 422
    assert send(client, "PATCH", "/me/prefs", {}, VIEWER).status_code == 400
    assert send(client, "PATCH", "/me/prefs", {"start_view": "report"}, VIEWER).status_code == 400


# --------------------------------------------------------------------------- #
# the React app
# --------------------------------------------------------------------------- #
@pytest.fixture
def built_app(api, tmp_path, monkeypatch):
    """A stand-in for frontend/dist."""
    import web.app
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>app</title>", encoding="utf-8")
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
    (dist / "theme.js").write_text("// theme", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("outside dist", encoding="utf-8")
    monkeypatch.setattr(web.app, "FRONTEND_DIST", dist)
    return api[0]


def app_get(client, path, email=ADMIN):
    return client.get(path, headers=as_user(email), follow_redirects=False)


def test_app_pages_get_the_index_and_files_are_served(built_app):
    for path in ("/", "/market", "/cars/autoplius/1", "/admin", "/admin/labels"):
        response = app_get(built_app, path, VIEWER)
        assert response.status_code == 200 and "<title>app</title>" in response.text, path
        assert response.headers["cache-control"] == "no-cache"
    asset = app_get(built_app, "/assets/index-abc123.js")
    assert asset.text == "console.log(1)" and "immutable" in asset.headers["cache-control"]
    assert app_get(built_app, "/theme.js").headers["cache-control"] == "no-cache"


def test_app_refuses_missing_files_and_paths_outside_it(built_app):
    assert app_get(built_app, "/assets/index-old.js").status_code == 404
    assert app_get(built_app, "/favicon.ico").status_code == 404
    for path in ("/../secret.txt", "/..%2Fsecret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"):
        response = app_get(built_app, path)
        assert "outside dist" not in response.text, path


def test_unknown_api_addresses_are_not_pages(built_app):
    for path in ("/api", "/api/v1/nope", "/api/v2/cars"):
        response = app_get(built_app, path)
        assert response.status_code == 404 and response.json()["ok"] is False, path


def test_app_needs_a_sign_in(built_app):
    assert built_app.get("/").status_code == 401
    assert built_app.get("/assets/index-abc123.js").status_code == 401


def test_app_not_built_says_how_to_build_it(api, tmp_path, monkeypatch):
    import web.app
    monkeypatch.setattr(web.app, "FRONTEND_DIST", tmp_path / "nothing")
    response = app_get(api[0], "/")
    assert response.status_code == 503 and "npm run build" in response.text


# --------------------------------------------------------------------------- #
# the control page's status, filled in
# --------------------------------------------------------------------------- #
class BusyManager(FakeManager):
    """A task runner in the middle of a task, as the control page sees it."""

    def snapshot(self):
        return ({"name": "update", "status": "running", "started_at": "2026-12-10T10:00:00+02:00",
                 "finished_at": None, "error": None, "exit_code": None, "challenge_url": None,
                 "sites": {"autoplius": {"state": "blocked", "problem": "HTTP 429", "clean": 0,
                                         "problem_at": "2026-12-10T10:01:00+02:00",
                                         "last": "HTTP 429", "at": "2026-12-10T10:01:00+02:00"}}},
                ["▶ step 1 of 3: scrape.py\n", "[autoplius] HTTP 429\n"])


def test_admin_status_with_a_task_and_a_watcher(api, monkeypatch):
    from collectors.watch import ensure_tables
    client, db, managers = api
    managers["jobs"] = BusyManager()
    client.app.state.managers = managers
    monkeypatch.setattr(admin, "enabled_sites", lambda: [admin.SITES["autoplius"]])
    con = sqlite3.connect(db)
    try:
        ensure_tables(con)
        con.execute("INSERT INTO watch_scans (source, started_at, finished_at, status, pages, seen,"
                    " new, reached_known, hit_cap) VALUES ('autoplius', '2026-12-10T09:58:00+00:00',"
                    " '2026-12-10T09:58:30+00:00', 'ok', 2, 40, 3, 1, 0)")
        con.execute("INSERT INTO new_deals (source, id, found_at, make, model, title, year,"
                    " mileage_km, price, lo, mid, verdict, link) VALUES ('autoplius', '77',"
                    " '2026-12-10T09:58:20+00:00', 'bmw', '320', 'BMW 320d', 2015, 150000,"
                    " 7000, 9000, 10500, 'deal', 'https://example.com/77')")
        con.commit()
    finally:
        con.close()
    status = get(client, "/admin/status").json()
    assert status["task"]["sites"]["autoplius"]["state"] == "blocked"
    assert status["logs"][-1] == "[autoplius] HTTP 429\n"
    watcher = status["database"]["watcher"]
    assert watcher["sites"]["autoplius"]["last"]["new"] == 3
    assert watcher["deals"][0]["title"] == "BMW 320d" and watcher["deals"][0]["source"] == "autoplius"


def test_watchlist_round_trip(api):
    client, db, _ = api
    build(db)
    state = get(client, "/admin/watchlist").json()
    assert state["watchlist"]["makes"] == [] and "telegram" in state
    saved = send(client, "PUT", "/admin/watchlist", {"makes": "bmw", "price_max": 9000})
    assert saved.status_code == 200, saved.text
    assert saved.json()["watchlist"]["makes"] == ["bmw"] and saved.json()["watchlist"]["price_max"] == 9000
    assert send(client, "PUT", "/admin/watchlist", {"min_discount": 95}).status_code == 422
