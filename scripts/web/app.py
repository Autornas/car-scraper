"""
web/app.py — the website: the deals report for everyone signed in, the
control area for admins.

    /             the report, viewer copy (no labels; seller text only if
                  [web] viewer_descriptions)
    /report       the report: admins get the full copy, viewers the viewer copy
    /admin        the control page (admins)
    /api/me       who you are
    /api/prefs    your own settings (theme, start page); every signed-in user
    /api/status, /api/models, /api/watchlist, /api/action     admin only
    /api/v1/...   the REST API the React frontend uses (web/api.py)
    /app/...      the React frontend (frontend/, built into frontend/dist);
                  any path that isn't a built file gets its index.html, and
                  the app's own router shows the page

Every request is identified first (web/auth.py); admin pages and every
admin API refuse viewers on the server, whatever the page shows. Changes
(POST) must be JSON, come from this site's own pages (Origin = Host) and
are written to the audit log.

Run it with:  python scripts/scraper_dashboard.py
"""

import json
import sqlite3
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response

import backup
from settings import SETTINGS
from web import admin, api, usermenu
from web.auth import Authenticator, AuthError, User

MAX_BODY = 200_000

# Inline scripts and styles are how the report and control page are built, so
# 'unsafe-inline' stays; everything else is locked to this site: no outside
# scripts, no framing by other sites, no form posts elsewhere, no plugins.
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; "
       "style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
       "frame-src 'self'; frame-ancestors 'self'; form-action 'self'; base-uri 'none'; "
       "object-src 'none'")
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
NO_FRONTEND = """<!doctype html><meta charset="utf-8"><title>App not built</title>
<body style="font:15px system-ui;padding:40px;color:#444">The new web app hasn't been built
on this PC yet. In PowerShell, from the project folder: <code>cd frontend; npm install;
npm run build</code>, then reload this page.</body>"""
NO_REPORT = """<!doctype html><meta charset="utf-8"><title>No report yet</title>
<body style="font:15px system-ui;padding:40px;color:#444">The price report hasn't been built
yet. An admin can build it from the control page (Update database).</body>"""


def create_app(settings=SETTINGS, authenticator=None, managers=None, start_watcher=False,
               start_backups=False):
    auth = authenticator or Authenticator(settings["web"])
    managers = managers or {"jobs": admin.JobManager(), "watcher": admin.JobManager()}

    @asynccontextmanager
    async def lifespan(_app):
        if start_watcher:
            print(managers["watcher"].start("start_watcher")[1], flush=True)
        stop_backups = threading.Event()
        if start_backups and backup.backup_dir() is not None:
            # checks every half hour whether a backup is due ([backup] every_days)
            threading.Thread(target=backup.run_forever, args=(stop_backups,),
                             daemon=True, name="backups").start()
        yield
        stop_backups.set()
        for manager in managers.values():           # never leave a scraper running
            task, _ = manager.snapshot()
            if task and task["status"] == "running":
                manager.stop()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=2000)
    app.state.managers = managers
    app.state.settings = settings
    app.state.auth_mode = auth.mode
    app.include_router(api.router)

    @app.middleware("http")
    async def identify_and_harden(request: Request, call_next):
        try:
            request.state.user = auth.identify(request.headers.get("host"),
                                               request.headers, request.cookies)
        except AuthError as exc:
            response = JSONResponse({"ok": False, "message": str(exc)}, status_code=exc.status)
        else:
            response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    def user(request: Request) -> User:
        return request.state.user

    def admin_only(current: User = Depends(user)) -> User:
        if not current.is_admin:
            raise HTTPException(403, "Admins only.")
        return current

    # ------------------------------------------------------------ pages
    def report_response(request, path, current):
        """The report file, with the theme applied in <head> and the menu
        button added. ?embed=1 (the control page's Deals view, which has its
        own menu) gets the theme only."""
        try:
            stat = path.stat()
        except OSError:
            return HTMLResponse(NO_REPORT, status_code=404)
        embed = request.query_params.get("embed") == "1"
        variant = f"{current.role}-{'e' if embed else 'm'}-{usermenu.VERSION}"
        etag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}-{variant}"'
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag})
        body = path.read_bytes().replace(b"</head>", usermenu.HEAD.encode() + b"</head>", 1)
        if not embed:
            menu = usermenu.render(current, auth.mode, "report").encode()
            body = body.replace(b"</body>", menu + b"</body>", 1)
        return Response(body, media_type="text/html; charset=utf-8",
                        headers={"ETag": etag, "Cache-Control": "private, no-cache"})

    @app.get("/")
    def home(request: Request, current: User = Depends(user)):
        return report_response(request, admin.PUBLIC_REPORT_PATH, current)

    @app.get("/report")
    def report(request: Request, current: User = Depends(user)):
        path = admin.REPORT_PATH if current.is_admin else admin.PUBLIC_REPORT_PATH
        return report_response(request, path, current)

    @app.get("/admin")
    def control_page(current: User = Depends(admin_only)):
        page = (admin.PAGE.replace("<!--userhead-->", usermenu.HEAD, 1)
                .replace("<!--usermenu-->", usermenu.render(current, auth.mode, "admin"), 1))
        return HTMLResponse(page, headers={"Cache-Control": "no-store"})

    # ------------------------------------------------------------ the React app
    @app.get("/app", include_in_schema=False)
    def app_root(_: User = Depends(user)):
        return RedirectResponse("/app/", status_code=308)

    @app.get("/app/{path:path}", include_in_schema=False)
    def app_files(path: str, _: User = Depends(user)):
        """A built file, or index.html for the app's own routes (/app/cars/...).
        Hashed assets never change, so browsers keep them; index.html is
        checked every time so a new build shows at once."""
        dist = FRONTEND_DIST.resolve()
        index = dist / "index.html"
        if not index.is_file():
            return HTMLResponse(NO_FRONTEND, status_code=503)
        if path:
            wanted = (dist / path).resolve()
            if not wanted.is_relative_to(dist):
                raise HTTPException(404, "Not found.")
            if wanted.is_file():
                cache = ("public, max-age=31536000, immutable" if path.startswith("assets/")
                         else "no-cache")
                return FileResponse(wanted, headers={"Cache-Control": cache})
            if path.startswith("assets/") or "." in path.rsplit("/", 1)[-1]:
                raise HTTPException(404, "Not found.")   # a missing file, not a page
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    # ------------------------------------------------------------ API
    @app.get("/api/me")
    def me(current: User = Depends(user)):
        return {"email": current.email, "role": current.role, "auth": auth.mode}

    @app.get("/api/prefs")
    def get_prefs(current: User = Depends(user)):
        return JSONResponse(usermenu.load_prefs(current.email),
                            headers={"Cache-Control": "no-store"})

    @app.post("/api/prefs")
    async def set_prefs(request: Request, current: User = Depends(user)):
        """Your own settings (theme, start page): any signed-in user, viewers
        included, may change their own and nobody else's."""
        payload = await read_json(request)
        try:
            prefs = usermenu.save_prefs(current.email, payload)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        return {"ok": True, "prefs": prefs}

    @app.get("/api/status")
    def status(current: User = Depends(admin_only)):
        return JSONResponse(api.status_payload(managers, current),
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/models")
    def models(_: User = Depends(admin_only)):
        if not admin.DB_PATH.exists():
            return {"text": "", "count": 0}
        connection = sqlite3.connect(f"file:{admin.DB_PATH}?mode=ro", uri=True, timeout=5)
        try:
            rows = connection.execute(
                """SELECT DISTINCT make, model FROM models
                   WHERE source = 'autoplius' AND enabled = 1 ORDER BY make, model""").fetchall()
        finally:
            connection.close()
        return {"text": "\n".join(f"{mk}/{md}" for mk, md in rows), "count": len(rows)}

    @app.get("/api/watchlist")
    def get_watchlist(_: User = Depends(admin_only)):
        return JSONResponse(admin.watchlist_state(), headers={"Cache-Control": "no-store"})

    @app.post("/api/action")
    async def action(request: Request, current: User = Depends(admin_only)):
        payload = await read_json(request)
        name = payload.get("action")
        if name == "save_database_models":
            if not isinstance(payload.get("text"), str):
                raise HTTPException(400, "Model list must be text.")
            try:
                text, count, message = admin.save_database_models(payload["text"])
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
            admin.audit(current.email, "model list", message)
            return {"ok": True, "message": message, "text": text, "count": count}
        if name == "save_watchlist":
            try:
                wanted, message = admin.save_watchlist(payload)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
            admin.audit(current.email, "watchlist", admin.watchlist.describe(wanted))
            return {"ok": True, "message": message, **admin.watchlist_state(wanted)}
        if name == "label":
            try:
                message = admin.save_label(payload)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
            admin.audit(current.email, "label",
                        f"{payload['source']}:{payload['id']} {payload['label'] or 'cleared'}")
            return {"ok": True, "message": message}
        if name in ("stop", "stop_watcher"):
            ok, message = managers["watcher" if name == "stop_watcher" else "jobs"].stop()
            if ok:
                admin.audit(current.email, "stop", message)
            return JSONResponse({"ok": ok, "message": message}, status_code=200 if ok else 409)
        if name not in admin.TASKS:
            raise HTTPException(400, "Unknown action.")
        manager = managers["watcher" if name == "start_watcher" else "jobs"]
        try:
            ok, message = manager.start(name)
        except OSError as exc:
            raise HTTPException(500, f"Could not start: {exc}") from None
        if ok:
            admin.audit(current.email, "start", admin.TASKS[name][0])
        return JSONResponse({"ok": ok, "message": message}, status_code=202 if ok else 409)

    async def read_json(request: Request):
        """A change request must come from this site's own pages, as JSON."""
        origin = request.headers.get("origin")
        if not origin or urlparse(origin).netloc.lower() != (request.headers.get("host") or "").lower():
            raise HTTPException(403, "Changes must come from this site's own pages.")
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise HTTPException(415, "Expected JSON.")
        body = await request.body()
        if not 1 <= len(body) <= MAX_BODY:
            raise HTTPException(400, "Request body is empty or too large.")
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            raise HTTPException(400, "Invalid JSON.") from None
        if not isinstance(payload, dict):
            raise HTTPException(400, "Expected a JSON object.")
        return payload

    @app.exception_handler(HTTPException)
    async def http_error(_request, exc):
        return JSONResponse({"ok": False, "message": exc.detail}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, exc):
        """A bad query or body, in the same shape as every other refusal."""
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(part) for part in first.get("loc", ()) if part != "body")
        message = f"{where}: {first.get('msg', 'invalid')}" if where else first.get("msg", "Invalid request.")
        return JSONResponse({"ok": False, "message": message}, status_code=422)

    return app
