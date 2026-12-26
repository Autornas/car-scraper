"""
web/api.py — the website's REST API, version 1, under /api/v1.

The React frontend (frontend/) talks to the server only through these
endpoints. Every answer is JSON described by the Pydantic models below; the
OpenAPI spec they make (scripts/export_openapi.py) is turned into TypeScript
types for the frontend, so both sides agree on every field.

    GET    /me                          who you are, and your settings
    PATCH  /me/prefs                    change your own settings
    GET    /cars                        priced cars: filter, sort, page
    GET    /cars/{source}/{id}          one car: price history, group, description
    GET    /cars/{source}/{id}/similar  the cars it is compared with
    GET    /facets                      values for the filters (makes, fuels, ...)
    GET    /stats/overview              the report's summary figures
    GET    /stats/price-by-year         median asking price per year
    PUT    /cars/{source}/{id}/label    admin: your verdict on a car
    DELETE /cars/{source}/{id}/label    admin: remove it
    GET    /labels/queue                admin: candidates still to label, best first
    GET    /labels/agreement            admin: how often your labels agree with the verdicts
    GET    /admin/status                admin: tasks, watcher, database, backups
    POST   /admin/jobs                  admin: start a task
    DELETE /admin/jobs/{runner}         admin: stop the task or the watcher
    GET    /admin/models, PUT ...       admin: the scraped model list
    GET    /admin/watchlist, PUT ...    admin: the alert watchlist
    GET    /admin/audit                 admin: who did what

The same rules as the rest of the site (web/app.py): every request is
identified first, admin endpoints refuse viewers on the server, and a
change must come from this site's own pages (Origin = Host) as JSON. Viewers
never receive labels, and sellers' descriptions only with
[web] viewer_descriptions.

The cars come from the priced_cars table that each report build writes
(collectors/priced.py); before the first build they are simply empty.
"""

import json
import sqlite3
import statistics
from contextlib import contextmanager
from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import backup
from collectors import priced
from collectors.verdicts import VERDICTS, label_agrees
from web import admin, prefs
from web.auth import User

MAX_BODY = 200_000
SIMILAR_YEARS, SIMILAR_KM, SIMILAR_MIN = 1, 0.3, 5     # as autoplius_stats.attach_similar

Verdict = Literal["deal", "unchecked", "damaged", "problem", "not a real price"]
Label = Literal["deal", "damaged", "fake"]
Source = Literal["autoplius", "autogidas"]
Sort = Literal["best", "price_asc", "price_desc", "year_desc", "year_asc", "km_asc",
               "newest", "drop_desc"]
assert set(Verdict.__args__) == set(VERDICTS)
assert set(Label.__args__) == set(admin.LABELS)
assert set(Source.__args__) == set(admin.SITES)

# NULLS LAST (not "x IS NULL, x") lets SQLite walk the index instead of
# sorting every car; rowid keeps the order stable between pages.
SORTS = {
    "best": "p.vs_low_pct ASC NULLS LAST",
    "price_asc": "p.price ASC",
    "price_desc": "p.price DESC",
    "year_desc": "p.year DESC, p.price ASC",
    "year_asc": "p.year ASC, p.price ASC",
    "km_asc": "p.mileage_km ASC NULLS LAST",
    "newest": "p.first_seen DESC",
    "drop_desc": "p.drop_pct DESC",
}

router = APIRouter(prefix="/api/v1")


# --------------------------------------------------------------------------- #
# response models
# --------------------------------------------------------------------------- #
class Result(BaseModel):
    ok: bool
    message: str


class Prefs(BaseModel):
    theme: Literal["auto", "light", "dark"]


class PrefsChange(BaseModel):
    theme: Literal["auto", "light", "dark"] | None = None


class Alerts(BaseModel):
    telegram: bool = Field(description="a bot token and chat are set up")
    deals: bool = Field(description="[alerts] deals: a message for each new deal")


class Me(BaseModel):
    email: str
    role: Literal["admin", "viewer"]
    auth: Literal["local", "tailscale", "cloudflare"]
    prefs: Prefs
    alerts: Alerts | None = Field(description="admins only: the Telegram alert state")


class OtherListing(BaseModel):
    source: str
    price: int | None
    link: str | None


class Similar(BaseModel):
    n: int
    cheaper: int
    median: int | None
    p25: int | None
    p75: int | None


class SoldSimilar(BaseModel):
    n: int
    median: int


class CarSummary(BaseModel):
    source: Source
    id: str
    make: str
    model: str
    title: str | None
    year: int
    price: int
    mileage_km: int | None
    fuel: str | None
    engine_l: str | None
    power_kw: int | None
    gearbox: str | None
    body: str | None
    location: str | None
    dealer: bool | None
    link: str | None
    expected: int | None = Field(description="typical asking price for this car")
    lo: int | None = Field(description="low end of the usual range (p10)")
    hi: int | None = Field(description="high end of the usual range (p90)")
    likely_sale: int | None
    vs_low_pct: float | None = Field(description="price vs the low end: -20 = 20% under")
    drop_pct: float
    days: float | None
    gone: bool
    stale: bool
    verdict: Verdict | None
    flags: list[str]
    also: list[OtherListing]
    label: Label | None = Field(description="your label; always null for viewers")


class PricePoint(BaseModel):
    at: str
    price: int


class GroupStats(BaseModel):
    grp: str
    gen: str
    band: str
    n: int
    p25: int
    median: int
    p75: int
    median_km: int | None
    spread: float
    err: float | None


class CarDetail(CarSummary):
    grp: str | None
    q25: int | None
    q75: int | None
    km_ratio: float | None
    first_price: int | None
    first_seen: str | None
    last_seen: str | None
    outlier: bool
    description: str | None
    description_checked: bool
    similar: Similar | None
    sold_similar: SoldSimilar | None
    price_history: list[PricePoint]
    group: GroupStats | None


class CarPage(BaseModel):
    report_built: bool
    total: int
    page: int
    page_size: int
    items: list[CarSummary]


class Count(BaseModel):
    value: str
    count: int


class ModelFacet(BaseModel):
    model: str
    count: int


class MakeFacet(BaseModel):
    make: str
    count: int
    models: list[ModelFacet]


class Facets(BaseModel):
    makes: list[MakeFacet]
    fuels: list[Count]
    gearboxes: list[Count]
    bodies: list[Count]
    sources: list[Count]
    verdicts: list[Count]
    year_min: int | None
    year_max: int | None
    price_min: int | None
    price_max: int | None


class VerdictStat(BaseModel):
    verdict: str
    n: int
    gone_n: int
    gone_days: float | None


class SoldStats(BaseModel):
    gone: int
    cheap_n: int
    dear_n: int
    cheap_days: float | None
    dear_days: float | None


class Overview(BaseModel):
    report_built: bool
    generated: str | None
    cars: int
    models: int
    groups: int
    priced: int
    median_price: int | None
    price_drops: int
    duplicates: int
    stale: int
    stale_days: int | None
    sold: SoldStats | None
    sale_ratio: float | None = Field(description="likely sale / typical asking, from cars that left")
    verdicts: list[VerdictStat]


class YearPoint(BaseModel):
    year: int
    n: int
    p25: int
    median: int
    p75: int
    median_expected: int | None


class LabelChange(BaseModel):
    label: Label


class Agreement(BaseModel):
    verdict: str
    n: int
    labelled: int
    agreed: int


class JobStart(BaseModel):
    task: Literal["update", "rescrape_all", "build_report", "start_watcher"]


class AuditEntry(BaseModel):
    at: str | None
    email: str | None
    action: str | None
    detail: str | None


class SiteOutput(BaseModel):
    """Whether a site is answering, judged from the task's own output."""
    state: Literal["ok", "blocked"]
    problem: str | None = Field(description="the line where the site said no")
    problem_at: str | None
    last: str | None = None
    at: str | None = None


class TaskState(BaseModel):
    name: str
    status: Literal["starting", "running", "completed", "failed", "stopped"] | None
    started_at: str | None
    finished_at: str | None
    error: str | None
    exit_code: int | None
    challenge_url: str | None = Field(description="a page a site refused, opened for you")
    sites: dict[str, SiteOutput]
    outside: bool = Field(False, description="started elsewhere, e.g. by the nightly task")


class WatchScan(BaseModel):
    started_at: str | None
    status: str | None
    pages: int | None
    new: int | None
    reached_known: int | None
    hit_cap: int | None
    message: str | None


class NewDeal(BaseModel):
    """A cheap car the watcher found."""
    source: str
    id: str
    found_at: str | None
    make: str | None
    model: str | None
    title: str | None
    year: int | None
    km: int | None
    price: int | None
    lo: int | None
    mid: int | None
    verdict: str | None
    flags: str | None = Field(description='"flag|flag"')
    link: str | None
    also: str | None = Field(description='"site|price|link" of the same car elsewhere')
    label: str | None
    similar_n: int | None
    similar_cheaper: int | None
    similar_median: int | None
    watch: int | None = Field(description="1 = fits the watchlist")


class WatcherSite(BaseModel):
    last: WatchScan | None
    last_ok: str | None
    failures: int
    stale: bool
    new_24h: int
    deals: list[NewDeal]
    watch_deals: list[NewDeal]


class WatcherSummary(BaseModel):
    sites: dict[str, WatcherSite | None]
    deals: list[NewDeal]
    watch_deals: list[NewDeal]
    watchlist_set: bool
    new_24h: int


class DatabaseSummary(BaseModel):
    listings: int
    gone: int | None = Field(description="of those, no longer on their site; kept for their last price")
    models_done: int | None
    models_total: int | None
    watcher: WatcherSummary | None
    last_scraped: str | None
    damaged: int | None
    damage_checked: int | None
    power_known: int | None
    descriptions: int | None
    candidates: int | None
    report_built: str | None


class BackupState(BaseModel):
    dir: str
    every_days: float
    count: int
    last: str | None
    error: str | None


class StatusUser(BaseModel):
    email: str
    role: Literal["admin", "viewer"]


class AdminStatus(BaseModel):
    task: TaskState | None
    logs: list[str]
    watcher_task: TaskState | None
    watcher_logs: list[str]
    sites: list[str]
    database: DatabaseSummary
    backup: BackupState | None
    report_exists: bool
    audit: list[AuditEntry]
    user: StatusUser


class Watchlist(BaseModel):
    makes: list[str] = Field(description='e.g. ["bmw", "audi/a4"]; empty = every make')
    price_min: int
    price_max: int
    year_min: int
    km_max: int
    min_discount: int = Field(description="percent under the typical price")
    include_maybe: bool


class WatchlistChange(BaseModel):
    makes: str | list[str] = Field("", description='"bmw, audi a4, volkswagen/passat" or a list')
    price_min: int = Field(0, ge=0)
    price_max: int = Field(0, ge=0)
    year_min: int = Field(0, ge=0)
    km_max: int = Field(0, ge=0)
    min_discount: int = Field(0, ge=0, le=90)
    include_maybe: bool = False


class WatchlistState(BaseModel):
    watchlist: Watchlist
    telegram: bool = Field(description="a Telegram bot is set up")
    alerts_on: bool = Field(description="[alerts] deals")


class WatchlistSaved(WatchlistState):
    ok: bool
    message: str


class ModelList(BaseModel):
    text: str
    count: int


class ModelListChange(BaseModel):
    text: str = Field(max_length=200_000)


class ModelListSaved(Result):
    text: str
    count: int


assert set(JobStart.model_fields["task"].annotation.__args__) == set(admin.TASKS)


# --------------------------------------------------------------------------- #
# who is asking, and is a change allowed
# --------------------------------------------------------------------------- #
def current_user(request: Request) -> User:
    return request.state.user


def admin_only(current: User = Depends(current_user)) -> User:
    if not current.is_admin:
        raise HTTPException(403, "Admins only.")
    return current


async def same_site(request: Request):
    """A change must come from this site's own pages; a body must be JSON."""
    origin = request.headers.get("origin")
    if not origin or urlparse(origin).netloc.lower() != (request.headers.get("host") or "").lower():
        raise HTTPException(403, "Changes must come from this site's own pages.")
    body = await request.body()
    if body:
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise HTTPException(415, "Expected JSON.")
        if len(body) > MAX_BODY:
            raise HTTPException(400, "Request body is too large.")
    elif request.method in ("POST", "PUT", "PATCH"):
        raise HTTPException(400, "Request body is empty.")


def viewer_descriptions(request: Request) -> bool:
    return bool(request.app.state.settings.get("web", {}).get("viewer_descriptions", True))


# --------------------------------------------------------------------------- #
# database
# --------------------------------------------------------------------------- #
@contextmanager
def read_db():
    """A read-only connection, or None before the database exists."""
    path = admin.DB_PATH
    if not path.exists():
        yield None
        return
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _json(text, default):
    if not text:
        return default
    try:
        return json.loads(text)
    except ValueError:
        return default


def car_summary(row, show_label):
    keys = row.keys()
    return CarSummary(
        source=row["source"], id=row["id"], make=row["make"] or "", model=row["model"] or "",
        title=row["title"], year=row["year"], price=row["price"], mileage_km=row["mileage_km"],
        fuel=row["fuel"], engine_l=row["engine_l"], power_kw=row["power_kw"],
        gearbox=row["gearbox"], body=row["body"], location=row["location"],
        dealer=None if row["dealer"] is None else bool(row["dealer"]), link=row["link"],
        expected=row["expected"], lo=row["lo"], hi=row["hi"], likely_sale=row["likely_sale"],
        vs_low_pct=row["vs_low_pct"], drop_pct=row["drop_pct"] or 0.0, days=row["days"],
        gone=bool(row["gone"]), stale=bool(row["stale"]), verdict=row["verdict"],
        flags=_json(row["flags"], []), also=_json(row["also"], []),
        label=(row["label"] if show_label and "label" in keys else None))


def _source(conn, show_label):
    """(columns, FROM clause, label column) for reading priced cars, with
    your label joined in for admins. Viewers' queries never touch labels."""
    if show_label and "labels" in tables(conn):
        return ("p.*, l.label AS label",
                "priced_cars p LEFT JOIN labels l ON l.source = p.source AND l.id = p.id",
                "l.label")
    return "p.*, NULL AS label", "priced_cars p", "NULL"


def _like(text):
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _in(column, values, where, args):
    if values:
        where.append(f"{column} IN ({', '.join('?' * len(values))})")
        args.extend(values)


# Cached per report build: the groups JSON is large and changes only on a rebuild.
_groups_cache = {"key": None, "index": {}}


def _group_index(conn):
    meta = priced.load_json(conn, priced.META_KEY, {}) or {}
    key = (str(admin.DB_PATH), meta.get("saved_at"))
    if _groups_cache["key"] != key:
        groups = priced.load_json(conn, priced.GROUPS_KEY, []) or []
        _groups_cache["index"] = {(g.get("make"), g.get("model"), g.get("grp")): g
                                  for g in groups if isinstance(g, dict)}
        _groups_cache["key"] = key
    return _groups_cache["index"]


# --------------------------------------------------------------------------- #
# you
# --------------------------------------------------------------------------- #
@router.get("/me", response_model=Me)
def me(request: Request, current: User = Depends(current_user)):
    alerts = None
    if current.is_admin:
        alerts = Alerts(telegram=admin.alerts.telegram_config() is not None,
                        deals=bool(admin.SETTINGS["alerts"]["deals"]))
    return Me(email=current.email, role=current.role, auth=request.app.state.auth_mode,
              prefs=Prefs(**prefs.load_prefs(current.email)), alerts=alerts)


@router.patch("/me/prefs", response_model=Prefs, dependencies=[Depends(same_site)])
def change_prefs(change: PrefsChange, current: User = Depends(current_user)):
    wanted = change.model_dump(exclude_none=True)
    try:
        return Prefs(**prefs.save_prefs(current.email, wanted))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


# --------------------------------------------------------------------------- #
# cars
# --------------------------------------------------------------------------- #
@router.get("/cars", response_model=CarPage)
def list_cars(
    current: User = Depends(current_user),
    q: str | None = Query(None, max_length=100, description="words in the title, make or model"),
    make: str | None = Query(None, max_length=100),
    model: str | None = Query(None, max_length=100),
    source: list[Source] = Query([]),
    verdict: list[Verdict | Literal["none"]] = Query([], description='"none" = no verdict'),
    fuel: list[str] = Query([]),
    gearbox: list[str] = Query([]),
    body: list[str] = Query([]),
    year_min: int | None = Query(None, ge=1900, le=2100),
    year_max: int | None = Query(None, ge=1900, le=2100),
    price_min: int | None = Query(None, ge=0),
    price_max: int | None = Query(None, ge=0),
    km_max: int | None = Query(None, ge=0),
    power_min: int | None = Query(None, ge=0),
    dealer: bool | None = None,
    include_gone: bool = False,
    include_stale: bool = True,
    under_only: bool = Query(False, description="only cars priced under their low end"),
    labelled: bool | None = Query(None, description="admins: only (un)labelled cars"),
    sort: Sort = "best",
    page: int = Query(1, ge=1, le=10_000),
    page_size: int = Query(50, ge=1, le=100),
):
    with read_db() as conn:
        if conn is None or "priced_cars" not in tables(conn):
            return CarPage(report_built=False, total=0, page=page, page_size=page_size, items=[])
        where, args = [], []
        if q:
            for word in q.split()[:5]:
                where.append("(p.title LIKE ? ESCAPE '\\' OR p.make LIKE ? ESCAPE '\\' "
                             "OR p.model LIKE ? ESCAPE '\\')")
                args += [_like(word)] * 3
        if make:
            where.append("p.make = ?")
            args.append(make)
        if model:
            where.append("p.model = ?")
            args.append(model)
        _in("p.source", source, where, args)
        real = [v for v in verdict if v != "none"]
        if real or "none" in verdict:
            parts = []
            if real:
                parts.append(f"p.verdict IN ({', '.join('?' * len(real))})")
                args.extend(real)
            if "none" in verdict:
                parts.append("p.verdict IS NULL")
            where.append("(" + " OR ".join(parts) + ")")
        _in("p.fuel", fuel, where, args)
        _in("p.gearbox", gearbox, where, args)
        _in("p.body", body, where, args)
        for column, op, value in (("p.year", ">=", year_min), ("p.year", "<=", year_max),
                                  ("p.price", ">=", price_min), ("p.price", "<=", price_max),
                                  ("p.mileage_km", "<=", km_max),
                                  ("p.power_kw", ">=", power_min)):
            if value is not None:
                where.append(f"{column} {op} ?")
                args.append(value)
        if dealer is not None:
            where.append("p.dealer = ?" if dealer else "(p.dealer = 0 OR p.dealer IS NULL)")
            if dealer:
                args.append(1)
        if not include_gone:
            where.append("p.gone = 0")
        if not include_stale:
            where.append("p.stale = 0")
        if under_only:
            where.append("p.vs_low_pct < 0")
        show_label = current.is_admin
        columns, source_sql, label_col = _source(conn, show_label)
        if labelled is not None and show_label:
            where.append(f"{label_col} IS NOT NULL" if labelled else f"{label_col} IS NULL")
        where_sql = " WHERE " + " AND ".join(where) if where else ""
        # Labels are joined for the count and the paging only when filtered on.
        # The page's cars are picked by rowid first and only those 50 rows read
        # in full: sorting narrow (key, rowid) pairs instead of whole rows.
        filter_source = source_sql if labelled is not None and show_label else "priced_cars p"
        order = f"{SORTS[sort]}, p.rowid"
        total = conn.execute(f"SELECT COUNT(*) FROM {filter_source}{where_sql}", args).fetchone()[0]
        rows = conn.execute(
            f"SELECT {columns} FROM {source_sql} WHERE p.rowid IN "
            f"(SELECT p.rowid FROM {filter_source}{where_sql} ORDER BY {order} LIMIT ? OFFSET ?) "
            f"ORDER BY {order}",
            [*args, page_size, (page - 1) * page_size]).fetchall()
    return CarPage(report_built=True, total=total, page=page, page_size=page_size,
                   items=[car_summary(r, show_label) for r in rows])


def _price_history(conn, source, ad_id):
    """The prices seen, one point per change."""
    if "price_history" not in tables(conn):
        return []
    points = []
    for at, price in conn.execute(
            "SELECT seen_at, price_eur FROM price_history WHERE source = ? AND id = ? "
            "AND price_eur IS NOT NULL ORDER BY seen_at", (source, ad_id)):
        if not points or points[-1].price != price:
            points.append(PricePoint(at=at or "", price=price))
    return points


@router.get("/cars/{source}/{ad_id}", response_model=CarDetail)
def car_detail(request: Request, source: Source,
               ad_id: str = Path(pattern=r"^[0-9A-Za-z-]{1,40}$"),
               current: User = Depends(current_user)):
    with read_db() as conn:
        if conn is None or "priced_cars" not in tables(conn):
            raise HTTPException(404, "No report has been built yet.")
        show_label = current.is_admin
        columns, source_sql, _ = _source(conn, show_label)
        row = conn.execute(f"SELECT {columns} FROM {source_sql} "
                           "WHERE p.source = ? AND p.id = ?", (source, ad_id)).fetchone()
        if row is None:
            raise HTTPException(404, "No such car in the report.")
        description = None
        if current.is_admin or viewer_descriptions(request):
            found = conn.execute("SELECT description FROM listings WHERE source = ? AND id = ?",
                                 (source, ad_id)).fetchone()
            description = found[0] if found else None
        group = _group_index(conn).get((row["make"], row["model"], row["grp"]))
        history = _price_history(conn, source, ad_id)
    summary = car_summary(row, show_label)
    similar = _json(row["similar"], None)
    sold = _json(row["sold_similar"], None)
    return CarDetail(
        **summary.model_dump(), grp=row["grp"], q25=row["q25"], q75=row["q75"],
        km_ratio=row["km_ratio"], first_price=row["first_price"], first_seen=row["first_seen"],
        last_seen=row["last_seen"], outlier=bool(row["outlier"]), description=description,
        description_checked=bool(row["description_checked"]),
        similar=Similar(**similar) if similar else None,
        sold_similar=SoldSimilar(**sold) if sold else None,
        price_history=history,
        group=GroupStats(**{k: group.get(k) for k in GroupStats.model_fields}) if group else None)


@router.get("/cars/{source}/{ad_id}/similar", response_model=list[CarSummary])
def similar_cars(source: Source, ad_id: str = Path(pattern=r"^[0-9A-Za-z-]{1,40}$"),
                 limit: int = Query(30, ge=1, le=100),
                 current: User = Depends(current_user)):
    """The cars this one is compared with: same make and model, year within
    one, mileage within 30% when known, no problem flags, cheapest first.
    The same fuel when that still leaves enough of them."""
    with read_db() as conn:
        if conn is None or "priced_cars" not in tables(conn):
            raise HTTPException(404, "No report has been built yet.")
        car = conn.execute("SELECT * FROM priced_cars WHERE source = ? AND id = ?",
                           (source, ad_id)).fetchone()
        if car is None:
            raise HTTPException(404, "No such car in the report.")
        show_label = current.is_admin
        where = ["p.make = ?", "p.model = ?", "p.year BETWEEN ? AND ?", "p.flags = '[]'",
                 "p.outlier = 0", "NOT (p.source = ? AND p.id = ?)"]
        args = [car["make"], car["model"], car["year"] - SIMILAR_YEARS,
                car["year"] + SIMILAR_YEARS, source, ad_id]
        if car["mileage_km"]:
            where.append("p.mileage_km BETWEEN ? AND ?")
            args += [car["mileage_km"] * (1 - SIMILAR_KM), car["mileage_km"] * (1 + SIMILAR_KM)]
        columns, source_sql, _ = _source(conn, show_label)
        tail = " WHERE " + " AND ".join(where)
        if car["fuel"]:
            same_fuel = conn.execute(f"SELECT COUNT(*) FROM priced_cars p{tail} AND p.fuel = ?",
                                     [*args, car["fuel"]]).fetchone()[0]
            if same_fuel >= SIMILAR_MIN:
                tail += " AND p.fuel = ?"
                args.append(car["fuel"])
        rows = conn.execute(f"SELECT {columns} FROM {source_sql}{tail} "
                            "ORDER BY p.price, p.rowid LIMIT ?", [*args, limit]).fetchall()
    return [car_summary(r, show_label) for r in rows]


_facets_cache = {"key": None, "facets": None}


@router.get("/facets", response_model=Facets)
def facets(_: User = Depends(current_user)):
    """The values the filters offer, with how many cars (still listed) have
    each. Counted once per report build."""
    empty = Facets(makes=[], fuels=[], gearboxes=[], bodies=[], sources=[], verdicts=[],
                   year_min=None, year_max=None, price_min=None, price_max=None)
    with read_db() as conn:
        if conn is None or "priced_cars" not in tables(conn):
            return empty
        meta = priced.load_json(conn, priced.META_KEY, {}) or {}
        key = (str(admin.DB_PATH), meta.get("saved_at"))
        if _facets_cache["key"] != key:
            _facets_cache["facets"] = _count_facets(conn)
            _facets_cache["key"] = key
        return _facets_cache["facets"]


def _count_facets(conn):
    live = "FROM priced_cars WHERE gone = 0"
    makes = {}
    for mk, md, n in conn.execute(
            f"SELECT make, model, COUNT(*) {live} GROUP BY make, model ORDER BY make, model"):
        entry = makes.setdefault(mk, MakeFacet(make=mk or "", count=0, models=[]))
        entry.count += n
        entry.models.append(ModelFacet(model=md or "", count=n))

    def counts(column):
        return [Count(value=v, count=n) for v, n in conn.execute(
            f"SELECT {column}, COUNT(*) AS n {live} AND {column} IS NOT NULL "
            f"GROUP BY {column} ORDER BY n DESC")]

    y0, y1, p0, p1 = conn.execute(
        f"SELECT MIN(year), MAX(year), MIN(price), MAX(price) {live}").fetchone()
    return Facets(makes=list(makes.values()), fuels=counts("fuel"),
                  gearboxes=counts("gearbox"), bodies=counts("body"),
                  sources=counts("source"), verdicts=counts("verdict"),
                  year_min=y0, year_max=y1, price_min=p0, price_max=p1)


# --------------------------------------------------------------------------- #
# stats
# --------------------------------------------------------------------------- #
@router.get("/stats/overview", response_model=Overview)
def overview(_: User = Depends(current_user)):
    with read_db() as conn:
        meta = priced.load_json(conn, priced.META_KEY, None) if conn is not None else None
    if not meta:
        return Overview(report_built=False, generated=None, cars=0, models=0, groups=0,
                        priced=0, median_price=None, price_drops=0, duplicates=0, stale=0,
                        stale_days=None, sold=None, sale_ratio=None, verdicts=[])
    sold = meta.get("sold") or None
    return Overview(
        report_built=True, generated=meta.get("generated"), cars=meta.get("cars", 0),
        models=meta.get("models", 0), groups=meta.get("groups", 0),
        priced=meta.get("priced", 0), median_price=meta.get("median"),
        price_drops=meta.get("drops", 0), duplicates=meta.get("duplicates", 0),
        stale=meta.get("stale", 0), stale_days=meta.get("stale_days"),
        sold=SoldStats(**{k: sold.get(k) for k in SoldStats.model_fields}) if sold else None,
        sale_ratio=(meta.get("sale") or {}).get("ratio"),
        # labelled / agreed are left out: they are the admin's own (see /labels/agreement)
        verdicts=[VerdictStat(verdict=v["verdict"], n=v["n"], gone_n=v.get("gone_n", 0),
                              gone_days=v.get("gone_days")) for v in meta.get("verdicts", [])])


def _quantile(sorted_values, share):
    """Linear-interpolated quantile of an already sorted list."""
    position = (len(sorted_values) - 1) * share
    low = int(position)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (position - low)


@router.get("/stats/price-by-year", response_model=list[YearPoint])
def price_by_year(make: str | None = Query(None, max_length=100),
                  model: str | None = Query(None, max_length=100),
                  min_n: int = Query(3, ge=1, le=1000),
                  _: User = Depends(current_user)):
    """Asking prices per model year, sound cars only (no problem flags, no
    price outliers), still listed. Years with fewer than `min_n` cars are left out."""
    with read_db() as conn:
        if conn is None or "priced_cars" not in tables(conn):
            return []
        where, args = ["gone = 0", "flags = '[]'", "outlier = 0"], []
        if make:
            where.append("make = ?")
            args.append(make)
        if model:
            where.append("model = ?")
            args.append(model)
        rows = conn.execute(f"SELECT year, price, expected FROM priced_cars WHERE "
                            f"{' AND '.join(where)}", args).fetchall()
    by_year = {}
    for year, price, expected in rows:
        bucket = by_year.setdefault(year, ([], []))
        bucket[0].append(price)
        if expected:
            bucket[1].append(expected)
    points = []
    for year in sorted(by_year):
        prices, expected = by_year[year]
        if len(prices) < min_n:
            continue
        prices.sort()
        points.append(YearPoint(
            year=year, n=len(prices), p25=round(_quantile(prices, 0.25)),
            median=round(statistics.median(prices)), p75=round(_quantile(prices, 0.75)),
            median_expected=round(statistics.median(expected)) if expected else None))
    return points


# --------------------------------------------------------------------------- #
# labels (admins)
# --------------------------------------------------------------------------- #
@router.put("/cars/{source}/{ad_id}/label", response_model=Result,
            dependencies=[Depends(same_site)])
def set_label(change: LabelChange, source: Source,
              ad_id: str = Path(pattern=r"^[0-9A-Za-z-]{1,40}$"),
              current: User = Depends(admin_only)):
    message = admin.save_label({"source": source, "id": ad_id, "label": change.label})
    admin.audit(current.email, "label", f"{source}:{ad_id} {change.label}")
    return Result(ok=True, message=message)


@router.delete("/cars/{source}/{ad_id}/label", response_model=Result,
               dependencies=[Depends(same_site)])
def remove_label(source: Source, ad_id: str = Path(pattern=r"^[0-9A-Za-z-]{1,40}$"),
                 current: User = Depends(admin_only)):
    message = admin.save_label({"source": source, "id": ad_id, "label": ""})
    admin.audit(current.email, "label", f"{source}:{ad_id} cleared")
    return Result(ok=True, message=message)


@router.get("/labels/queue", response_model=list[CarSummary])
def label_queue(verdict: list[Verdict] = Query(["deal", "unchecked"]),
                limit: int = Query(20, ge=1, le=100),
                _: User = Depends(admin_only)):
    """Cars still listed that you haven't labelled, furthest under their
    low end first: the ones where your answer teaches the most."""
    with read_db() as conn:
        if conn is None or "priced_cars" not in tables(conn):
            return []
        columns, source_sql, label_col = _source(conn, True)
        sql = (f"SELECT {columns} FROM {source_sql} WHERE {label_col} IS NULL "
               f"AND p.gone = 0 AND p.stale = 0 "
               f"AND p.verdict IN ({', '.join('?' * len(verdict))}) "
               f"ORDER BY {SORTS['best']}, p.rowid LIMIT ?")
        rows = conn.execute(sql, [*verdict, limit]).fetchall()
    return [car_summary(r, True) for r in rows]


@router.get("/labels/agreement", response_model=list[Agreement])
def label_agreement(_: User = Depends(admin_only)):
    """Per verdict: how many cars, how many you labelled, and how many of
    your labels agree with it. Live: a label counts the moment it is set."""
    with read_db() as conn:
        if conn is None or "priced_cars" not in tables(conn):
            return []
        _, source_sql, label_col = _source(conn, True)
        rows = conn.execute(f"SELECT p.verdict, {label_col} FROM {source_sql}").fetchall()
    stats = {v: [0, 0, 0] for v in (*VERDICTS, None)}
    for verdict, label in rows:
        entry = stats.setdefault(verdict, [0, 0, 0])
        entry[0] += 1
        if label:
            entry[1] += 1
            entry[2] += label_agrees(label, verdict)
    return [Agreement(verdict=v or "not a candidate", n=n, labelled=lab, agreed=agr)
            for v, (n, lab, agr) in stats.items()]


# --------------------------------------------------------------------------- #
# admin
# --------------------------------------------------------------------------- #
def status_payload(managers, current):
    """What the control page shows."""
    task, logs = managers["jobs"].snapshot()
    watcher_task, watcher_logs = managers["watcher"].snapshot()
    database = admin.database_summary()
    return {
        "task": task, "logs": logs[-500:],
        "watcher_task": watcher_task, "watcher_logs": watcher_logs[-500:],
        "sites": [site.SOURCE for site in admin.enabled_sites()],
        "database": database,
        "backup": backup.status(),
        "report_exists": database["report_built"] is not None,
        "audit": admin.recent_audit(),
        "user": {"email": current.email, "role": current.role},
    }


@router.get("/admin/status", response_model=AdminStatus)
def admin_status(request: Request, current: User = Depends(admin_only)):
    status = AdminStatus.model_validate(status_payload(request.app.state.managers, current))
    return JSONResponse(status.model_dump(mode="json"), headers={"Cache-Control": "no-store"})


@router.post("/admin/jobs", response_model=Result, status_code=202,
             dependencies=[Depends(same_site)],
             responses={409: {"model": Result, "description": "something is already running"}})
def start_job(job: JobStart, request: Request, current: User = Depends(admin_only)):
    manager = request.app.state.managers["watcher" if job.task == "start_watcher" else "jobs"]
    try:
        ok, message = manager.start(job.task)
    except OSError as exc:
        raise HTTPException(500, f"Could not start: {exc}") from None
    if ok:
        admin.audit(current.email, "start", admin.TASKS[job.task][0])
    return JSONResponse({"ok": ok, "message": message}, status_code=202 if ok else 409)


@router.delete("/admin/jobs/{runner}", response_model=Result,
               dependencies=[Depends(same_site)],
               responses={409: {"model": Result, "description": "nothing was running"}})
def stop_job(runner: Literal["jobs", "watcher"], request: Request,
             current: User = Depends(admin_only)):
    ok, message = request.app.state.managers[runner].stop()
    if ok:
        admin.audit(current.email, "stop", message)
    return JSONResponse({"ok": ok, "message": message}, status_code=200 if ok else 409)


@router.get("/admin/models", response_model=ModelList)
def get_models(_: User = Depends(admin_only)):
    with read_db() as conn:
        if conn is None or "models" not in tables(conn):
            return ModelList(text="", count=0)
        rows = conn.execute("""SELECT DISTINCT make, model FROM models
                               WHERE source = 'autoplius' AND enabled = 1
                               ORDER BY make, model""").fetchall()
    return ModelList(text="\n".join(f"{mk}/{md}" for mk, md in rows), count=len(rows))


@router.put("/admin/models", response_model=ModelListSaved, dependencies=[Depends(same_site)])
def put_models(change: ModelListChange, current: User = Depends(admin_only)):
    try:
        text, count, message = admin.save_database_models(change.text)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    admin.audit(current.email, "model list", message)
    return ModelListSaved(ok=True, message=message, text=text, count=count)


@router.get("/admin/watchlist", response_model=WatchlistState)
def get_watchlist(_: User = Depends(admin_only)):
    state = WatchlistState.model_validate(admin.watchlist_state())
    return JSONResponse(state.model_dump(mode="json"), headers={"Cache-Control": "no-store"})


@router.put("/admin/watchlist", response_model=WatchlistSaved, dependencies=[Depends(same_site)])
def put_watchlist(change: WatchlistChange, current: User = Depends(admin_only)):
    """Which new deals you hear about (Telegram) and which get a star.
    All empty / zero clears it: every confirmed deal counts again."""
    try:
        wanted, message = admin.save_watchlist(change.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    admin.audit(current.email, "watchlist", admin.watchlist.describe(wanted))
    return WatchlistSaved(ok=True, message=message, **admin.watchlist_state(wanted))


@router.get("/admin/audit", response_model=list[AuditEntry])
def audit_log(limit: int = Query(50, ge=1, le=500), _: User = Depends(admin_only)):
    return [AuditEntry(**entry) for entry in admin.recent_audit(limit)]
