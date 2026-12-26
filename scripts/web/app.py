"""
web/app.py — the website: the React app (frontend/) and its REST API.

    /api/v1/...   the REST API (web/api.py)
    everything else
                  the React app, built into frontend/dist: a built file
                  (/assets/..., /theme.js) is sent as it is, any other path
                  gets index.html and the app's own router shows the page
                  (/, /market, /cars/<site>/<id>, /admin, ...)
    /app/..., /report
                  addresses of the old pages: sent on to their new place

Every request is identified first (web/auth.py) and refused before it gets
here if the sign-in doesn't allow it; admin endpoints refuse viewers on the
server, whatever the page shows. The admin pages' code is served to anyone
signed in, but holds no data: everything comes through the API.

Run it with:  python scripts/scraper_dashboard.py
"""

import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

import backup
from settings import SETTINGS
from web import admin, api
from web.auth import Authenticator, AuthError, User

# Locked to this site: no outside scripts, no inline scripts (the app is
# plain files), no framing, no form posts elsewhere, no plugins. Inline
# styles stay allowed: React sets a few (chart and range bar positions).
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; connect-src 'self'; frame-src 'none'; frame-ancestors 'none'; "
       "form-action 'self'; base-uri 'none'; object-src 'none'")
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
NO_FRONTEND = """<!doctype html><meta charset="utf-8"><title>Site not built</title>
<body style="font:15px system-ui;padding:40px;color:#444">The website hasn't been built on
this PC yet. In PowerShell, from the project folder: <code>cd frontend; npm install;
npm run build</code>, then reload this page.</body>"""


def create_app(settings=SETTINGS, authenticator=None, managers=None, start_watcher=False,
               start_backups=False):
    auth = authenticator or Authenticator(settings["web"])
    managers = managers or {"jobs": admin.UpdateRunner(), "watcher": admin.JobManager()}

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
            # (an update started elsewhere, like the nightly one, isn't ours to stop)
            if task and task["status"] == "running" and not task.get("outside"):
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

    # ------------------------------------------------------------ old addresses
    @app.get("/report", include_in_schema=False)
    def old_report(_: User = Depends(user)):
        return RedirectResponse("/", status_code=308)

    @app.get("/app", include_in_schema=False)
    @app.get("/app/{path:path}", include_in_schema=False)
    def old_app(path: str = "", _: User = Depends(user)):
        """The React app was served under /app while the old pages had /."""
        return RedirectResponse("/" + path, status_code=308)

    # ------------------------------------------------------------ the React app
    @app.get("/{path:path}", include_in_schema=False)
    def app_files(path: str, _: User = Depends(user)):
        """A built file, or index.html for the app's own routes (/cars/...).
        Hashed assets never change, so browsers keep them; index.html is
        checked every time so a new build shows at once."""
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "No such API endpoint.")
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

    return app
