"""
web/admin.py — what the admin area does: the task runner, the database
summary, the model list, labels, the watchlist and the audit log.

The REST API (web/api.py) offers all of this to admins only; the React
admin pages (frontend/src/pages/ControlPage.tsx, ...) show it.
"""

import os
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import webbrowser
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from collectors import SITES, alerts, enabled_sites, priced, watchlist
from collectors.verdicts import LABELS, set_label
from collectors.store import Store
from collectors.watch import ensure_tables as ensure_watch_tables
from collectors.watch import health as watcher_health

import update_run
from settings import SETTINGS, project_path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PROJECT_ROOT / "scripts"
DATA_DIR = project_path(SETTINGS["paths"]["data_dir"])
DB_PATH = project_path(SETTINGS["paths"]["database"])
CANDIDATES_PATH = DATA_DIR / "candidates.txt"


def _script(name, *args):
    return [sys.executable, "-u", str(SCRIPTS / name), *args]


# action -> (task name shown in the dashboard, [command, command, ...]).
# Commands run one after another; a failed or stopped step ends the task.
# update.py is the whole routine in one task: both sites scraped at the same
# time, damage sweep, the best candidates' ads read, report rebuilt. The
# separate damage / candidate tasks it replaced were steps of it anyway.
TASKS = {
    "start_watcher": ("watcher", [
        _script("watch.py")]),
    "update": ("update", [_script("update.py")]),
    "rescrape_all": ("full re-scrape", [_script("update.py", "--force")]),
    "build_report": ("report build", [_script("autoplius_stats.py")]),
}

# Scrapers start every line with "[site] " (collectors.common.site_output).
SITE_LINE_RE = re.compile(r"\s*\[(\w+)\] (.*)", re.S)
# A site saying no, or a scan that got nothing ...
PROBLEM_RE = re.compile(
    r"HTTP (401|403|429|5\d\d)|refus|challenge|captcha|no response|not a results page"
    r"|could be read|cut short|newest-first|ConnectionError|Timeout|slow down"
    r"|request failure|is not an ad page", re.I)
# ... and a line that proves the site is answering again.
WORKING_RE = re.compile(
    r"\d+ new ad\(s\)|\d+ listing\(s\)|no listings|description saved|no description"
    r"|Damage sweep: \d+|Catalogue: \d+", re.I)
# Lines after a problem before a site counts as fine again without such proof.
CLEAR_AFTER = 4
REFUSED_HOSTS = {"autoplius.lt", "autogidas.lt"}


def _spawn(command):
    return subprocess.Popen(
        command,
        cwd=PROJECT_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )


def _describe(command):
    return " ".join([Path(command[2]).name, *command[3:]])

AUDIT_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit (
    at     TEXT,
    email  TEXT,
    action TEXT,
    detail TEXT
);
"""


def audit(email, action, detail=""):
    """Record who did what: started or stopped a task, labelled a car,
    changed the model list."""
    connection = sqlite3.connect(DB_PATH, timeout=10)
    try:
        connection.executescript(AUDIT_SCHEMA)
        connection.execute("INSERT INTO audit VALUES (?,?,?,?)",
                           (datetime.now(timezone.utc).isoformat(timespec="seconds"),
                            email, action, str(detail)[:300]))
        connection.commit()
    finally:
        connection.close()


def recent_audit(limit=15):
    if not DB_PATH.exists():
        return []
    connection = sqlite3.connect(DB_PATH, timeout=5)
    try:
        connection.executescript(AUDIT_SCHEMA)
        return [dict(zip(("at", "email", "action", "detail"), row)) for row in
                connection.execute(
                    "SELECT * FROM audit ORDER BY at DESC, rowid DESC LIMIT ?", (limit,))]
    finally:
        connection.close()


AD_ID_RE = re.compile(r"[0-9A-Za-z-]{1,40}")


def save_label(payload):
    """Your verdict on one car, from the report or the New deals list:
    {"source": "autoplius", "id": "32908972", "label": "deal" | "damaged" |
    "fake" | ""}. An empty label removes yours."""
    source, ad_id, label = payload.get("source"), payload.get("id"), payload.get("label")
    if source not in SITES:
        raise ValueError("Unknown site.")
    if not isinstance(ad_id, str) or not AD_ID_RE.fullmatch(ad_id):
        raise ValueError("Invalid listing id.")
    if label not in (*LABELS, ""):
        raise ValueError("Unknown label.")
    connection = sqlite3.connect(DB_PATH, timeout=10)
    try:
        set_label(connection, source, ad_id, label)
    finally:
        connection.close()
    return f"Marked as {LABELS[label]}." if label else "Label removed."


def watchlist_state(wanted=None):
    """The watchlist as the Watchlist page shows it, and whether alerts can
    actually be sent."""
    if wanted is None:
        wanted = dict(watchlist.EMPTY)
        if DB_PATH.exists():
            connection = sqlite3.connect(DB_PATH, timeout=5)
            try:
                wanted = watchlist.load(connection)
            finally:
                connection.close()
    return {"watchlist": wanted, "telegram": alerts.telegram_config() is not None,
            "alerts_on": SETTINGS["alerts"]["deals"]}


def save_watchlist(payload):
    """Check and save the watchlist from the Watchlist page, and mark the
    deals already listed against it. Returns (watchlist, message)."""
    connection = sqlite3.connect(DB_PATH, timeout=10)
    try:
        makes, pairs = watchlist.known_names(connection)
        wanted = watchlist.parse(payload, makes, pairs)
        watchlist.save(connection, wanted)
        ensure_watch_tables(connection)
        fits = watchlist.reflag(connection, wanted, SETTINGS["watcher"]["min_similar"])
    finally:
        connection.close()
    if not watchlist.is_set(wanted):
        return wanted, "Watchlist cleared: every confirmed deal counts again."
    return wanted, (f"Saved: {watchlist.describe(wanted)}. "
                    f"{fits} of the deals already listed fit it.")


def save_database_models(text):
    """
    Choose which catalogue models the database scraper covers. Listed models
    are enabled, all others switched off. Nothing is deleted: a switched-off
    model keeps its listings and history, and the weekly catalogue sync leaves
    it off.
    """
    if len(text.encode("utf-8")) > 200_000:
        raise ValueError("Model list is too large (maximum 200 KB).")
    wanted = []
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip().lower() for part in line.split("/")]
        if len(parts) != 2 or not all(re.fullmatch(r"[\w+-]{1,100}", p) for p in parts):
            raise ValueError(f"Line {line_number}: expected make/model, e.g. audi/a3.")
        if tuple(parts) not in wanted:
            wanted.append(tuple(parts))
    if not wanted:
        raise ValueError("Keep at least one make/model in the list.")

    store = Store(DB_PATH)
    try:
        with store.lock:
            known = {(mk, md) for mk, md in store.conn.execute(
                "SELECT make, model FROM models WHERE source = 'autoplius'")}
            unknown = [f"{mk}/{md}" for mk, md in wanted if (mk, md) not in known]
            if unknown:
                raise ValueError(
                    "Not in the Autoplius catalogue: " + ", ".join(unknown[:10])
                    + (f" and {len(unknown) - 10} more" if len(unknown) > 10 else "")
                    + ". Run 'Update database' once to sync the catalogue.")
            before = dict(((mk, md), en) for mk, md, en in store.conn.execute(
                """SELECT make, model, MAX(enabled) FROM models
                   WHERE source = 'autoplius' GROUP BY make, model"""))
            store.conn.execute("UPDATE models SET enabled = 0 WHERE source = 'autoplius'")
            store.conn.executemany(
                """UPDATE models SET enabled = 1
                   WHERE source = 'autoplius' AND make = ? AND model = ?""", wanted)
            store.conn.commit()
    finally:
        store.close()
    keep = set(wanted)
    added = sum(1 for pair in keep if not before.get(pair))
    removed = sum(1 for pair, on in before.items() if on and pair not in keep)
    saved_text = "\n".join(f"{mk}/{md}" for mk, md in sorted(keep)) + "\n"
    message = (f"{len(keep)} models enabled: {added} switched on, {removed} switched off. "
               "Listings already in the database were kept.")
    return saved_text, len(keep), message


class JobManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.name = None
        self.status = None
        self.started_at = None
        self.finished_at = None
        self.logs = deque(maxlen=1000)
        self.error = None
        self.exit_code = None
        self.stop_requested = False
        self.challenge_url = None
        self.challenge_opened = False
        self.sites = {}
        self.outside = None          # see UpdateRunner

    def _track_site(self, text, at=None):
        """Keep, per site, whether it is answering: {"state": "ok" | "blocked",
        "problem": the line that said no, "problem_at", "last", "at"}. Two sites
        run side by side, so "HTTP 403" has to be pinned on the one that got it."""
        match = SITE_LINE_RE.match(text)
        if not match or match.group(1) not in SITES or not match.group(2).strip():
            return
        line = match.group(2).strip()[:300]
        now = at or datetime.now().astimezone().isoformat(timespec="seconds")
        info = self.sites.setdefault(match.group(1), {
            "state": "ok", "problem": None, "problem_at": None, "clean": 0})
        info["last"], info["at"] = line, now
        if PROBLEM_RE.search(line):
            info.update(state="blocked", problem=line, problem_at=now, clean=0)
        elif info["state"] == "blocked":
            info["clean"] += 1
            if WORKING_RE.search(line) or info["clean"] >= CLEAR_AFTER:
                info["state"] = "ok"

    def append_log(self, text, at=None):
        """`at`: when the line was printed, if that isn't now."""
        with self.lock:
            self.logs.append(text)
            self._track_site(text, at)
            lowered = text.lower()
            if self.error is None and any(marker in lowered for marker in (
                "traceback (most recent call last)",
                "database import failed:",
                "could not build a model list.",
                "stopped: the site refused",
                "http 403",
                "http 429",
                "http 500",
                "http 502",
                "http 503",
                "http 504",
                "verification challenge",
                "description request failed",
            )):
                self.error = text.strip()[:500]

    def open_refused_page(self, text):
        match = re.search(
            r"(?:\bHTTP 403|verification challenge) for (https://[^\s]+)", text
        )
        if not match:
            return
        url = match.group(1).rstrip(".,)")
        host = urlparse(url).hostname
        if host not in REFUSED_HOSTS:
            return
        with self.lock:
            if self.challenge_opened:
                return
            self.challenge_opened = True
            self.challenge_url = url
        try:
            opened = webbrowser.open(url, new=2)
        except webbrowser.Error as exc:
            self.append_log(f"Could not open the refused page in a browser: {exc}\n")
        else:
            if opened:
                self.append_log(
                    f"{host} refused or challenged a request. Opened the page in your "
                    "browser for manual review; browser verification is not transferred "
                    "to the scraper.\n"
                )
            else:
                self.append_log(
                    f"{host} refused or challenged a request. The browser could not "
                    "be opened automatically; "
                    f"use the dashboard link: {url}\n"
                )

    def start(self, action):
        name, steps = TASKS[action]
        command, rest = steps[0], steps[1:]
        with self.lock:
            if self.process is not None and self.process.poll() is None:
                return False, f"{self.name} is already running. Stop it before starting another task."
            self.logs.clear()
            self.outside = None
            self.name = name
            self.status = "starting"
            self.started_at = datetime.now().astimezone().isoformat(timespec="seconds")
            self.finished_at = None
            self.error = None
            self.exit_code = None
            self.stop_requested = False
            self.challenge_url = None
            self.challenge_opened = False
            self.sites = {}
            self.process = _spawn(command)
            process = self.process
            self.status = "running"
            if rest:
                self.logs.append(f"▶ step 1 of {len(steps)}: {_describe(command)}\n")
        threading.Thread(
            target=self._collect_output, args=(process, name, rest), daemon=True,
        ).start()
        return True, f"Started {name}."

    def _pump(self, process, name):
        for line in process.stdout:
            self.append_log(line)
            self.open_refused_page(line)
        return process.wait()

    def _collect_output(self, process, name, rest=()):
        try:
            return_code = self._pump(process, name)
            # Multi-step tasks: each step runs only if the previous one succeeded
            # and nobody pressed Stop.
            for number, command in enumerate(rest, start=2):
                with self.lock:
                    if return_code != 0 or self.stop_requested or self.process is not process:
                        break
                    self.logs.append(
                        f"\n▶ step {number} of {len(rest) + 1}: {_describe(command)}\n")
                    process = self.process = _spawn(command)
                return_code = self._pump(process, name)
        except Exception as exc:
            self.append_log(f"Task output error: {type(exc).__name__}: {exc}\n")
            with self.lock:
                self.error = f"{type(exc).__name__}: {exc}"[:500]
            return_code = process.poll()
        with self.lock:
            if self.process is process:
                self.exit_code = return_code
                self.status = "running" if return_code is None else (
                    "stopped" if self.stop_requested
                    else "completed" if return_code == 0
                    else "failed"
                )
                self.finished_at = (
                    None if return_code is None
                    else datetime.now().astimezone().isoformat(timespec="seconds")
                )
                if return_code not in (None, 0):
                    self.logs.append(f"Task exited with code {return_code}.\n")

    def stop(self):
        with self.lock:
            process = self.process
            name = self.name
            if process is not None and process.poll() is None:
                self.stop_requested = True
        if process is None or process.poll() is not None:
            return False, "No task is running."
        try:
            ctrl_break = getattr(signal, "CTRL_BREAK_EVENT", None)
            if ctrl_break is not None:
                process.send_signal(ctrl_break)
            else:
                process.terminate()
            process.wait(timeout=8)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
            process.wait()
        self.append_log(f"Stopped {name} from the dashboard.\n")
        return True, f"Stopped {name}."

    def snapshot(self):
        with self.lock:
            task = None
            if self.process is not None or self.outside is not None:
                task = {
                    "name": self.name,
                    "status": self.status,
                    "started_at": self.started_at,
                    "finished_at": self.finished_at,
                    "error": self.error,
                    "exit_code": self.exit_code,
                    "challenge_url": self.challenge_url,
                    "sites": {name: dict(info) for name, info in self.sites.items()},
                    "outside": self.outside is not None,
                }
            return task, list(self.logs)


class UpdateRunner(JobManager):
    """The runner behind the control page's tasks. An update started somewhere
    else (the nightly task, a terminal, a dashboard that has since restarted)
    is shown as if it were this runner's own: its output, its progress, Stop.
    `outside` is that run's id; see update_run.py for how it is found."""

    STOP_WAIT = 15           # seconds Stop waits for an outside update to end

    def __init__(self, folder=None):
        super().__init__()
        self.folder = Path(folder or DATA_DIR)
        self.follow_lock = threading.Lock()
        self.offset = 0

    def _own_running(self):
        return self.process is not None and self.process.poll() is None

    def _outside_running(self):
        return self.outside is not None and self.finished_at is None

    def follow(self):
        """Pick up an update started elsewhere, or what it did since last time."""
        with self.follow_lock:
            if self._own_running():
                return
            if self.outside is not None and self.finished_at is not None:
                following = None
            else:
                following = self.outside
            run = update_run.read_state(self.folder)
            if run is None:
                return
            running = run["finished_at"] is None and update_run.is_locked(self.folder)
            if run["id"] != following:
                if following is not None:
                    self._outside_ended({})      # it was killed and another has started
                if not running:
                    return
                with self.lock:
                    self.logs.clear()
                    self.process = None
                    self.outside, self.offset = run["id"], 0
                    self.name, self.status = run["name"], "running"
                    self.started_at, self.finished_at = run["started_at"], None
                    self.error = self.exit_code = self.challenge_url = None
                    self.stop_requested = self.challenge_opened = False
                    self.sites = {}
            lines, self.offset = update_run.read_log(self.folder, self.offset)
            for at, text in lines:
                self.append_log(text + "\n", at)
            if not running:
                # it may have ended between reading its state and the lock
                self._outside_ended(update_run.read_state(self.folder) or run)

    def _outside_ended(self, run):
        with self.lock:
            self.exit_code = run.get("exit_code")
            self.finished_at = run.get("finished_at") or update_run.now()
            if run.get("stopped") or self.stop_requested:
                self.status = "stopped"
            elif self.exit_code == 0:
                self.status = "completed"
            else:
                self.status = "failed"
                if self.exit_code is None:
                    self.error = "It ended without finishing (killed, or the PC was shut down)."

    def start(self, action):
        self.follow()
        if self._outside_running():
            since = datetime.fromisoformat(self.started_at).strftime("%H:%M")
            return False, (f"The {self.name} is already running (since {since}), so nothing new "
                           "was started. Its output is shown here; stop it first if you want "
                           "to start another task.")
        if action in ("update", "rescrape_all") and not self._own_running() \
                and update_run.is_locked(self.folder):
            return False, ("Another update is already running, but this page can't show it (it "
                           "began just now, or before the dashboard was updated). Try again "
                           "when it is done; the nightly one can be ended in Task Scheduler.")
        return super().start(action)

    def stop(self):
        self.follow()
        if not self._outside_running():
            return super().stop()
        name, run_id = self.name, self.outside
        with self.lock:
            self.stop_requested = True
        update_run.request_stop(self.folder, run_id)
        end = time.monotonic() + self.STOP_WAIT
        while time.monotonic() < end:
            time.sleep(0.2)
            self.follow()
            if self.outside != run_id or not self._outside_running():
                return True, f"Stopped {name}."
        return True, f"Asked the {name} to stop; it hasn't ended yet."

    def snapshot(self):
        self.follow()
        return super().snapshot()


def database_summary():
    result = {"listings": 0, "gone": None, "models_done": 0, "models_total": 0,
              "watcher": None, "last_scraped": None,
              "damaged": None, "damage_checked": None, "power_known": None,
              "descriptions": None, "candidates": None, "report_built": None}
    if CANDIDATES_PATH.exists():
        try:
            lines = CANDIDATES_PATH.read_text(encoding="utf-8").splitlines()
            result["candidates"] = sum(1 for l in lines if l.strip() and not l.startswith("#"))
        except OSError:
            pass
    if not DB_PATH.exists():
        return result
    connection = sqlite3.connect(DB_PATH, timeout=2)
    try:
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        if "listings" in tables:
            result["listings"] = connection.execute(
                "SELECT COUNT(*) FROM listings"
            ).fetchone()[0]
            columns = {row[1] for row in connection.execute("PRAGMA table_info(listings)")}
            if "removed_at" in columns:       # left the site; kept for their last price
                result["gone"] = connection.execute(
                    "SELECT COUNT(removed_at) FROM listings").fetchone()[0]
            if {"damaged", "power_kw", "description_checked_at"} <= columns:
                (result["damaged"], result["damage_checked"], result["power_known"],
                 result["descriptions"]) = connection.execute(
                    """SELECT SUM(damaged = 1), COUNT(damaged), COUNT(power_kw),
                              COUNT(description_checked_at) FROM listings""").fetchone()
        if "meta" in tables:              # when the last report build saved its results
            result["report_built"] = (priced.load_json(connection, priced.META_KEY) or {}).get("saved_at")
        if "models" in tables:
            result["models_total"], result["models_done"], result["last_scraped"] = \
                connection.execute(
                    """SELECT COUNT(*), COUNT(last_scraped), MAX(last_scraped) FROM models"""
                ).fetchone()
        if "watch_scans" in tables:
            sites = {site.SOURCE: watcher_health(connection, site.SOURCE)
                     for site in enabled_sites()}
            deals = sorted((d for h in sites.values() if h for d in h["deals"]),
                           key=lambda d: d["found_at"], reverse=True)[:40]
            watched = sorted((d for h in sites.values() if h for d in h["watch_deals"]),
                             key=lambda d: d["found_at"], reverse=True)[:40]
            result["watcher"] = {
                "sites": sites, "deals": deals, "watch_deals": watched,
                "watchlist_set": watchlist.is_set(watchlist.load(connection)),
                "new_24h": sum(h["new_24h"] for h in sites.values() if h),
            }
    finally:
        connection.close()
    return result
