"""The website: sign-in modes, roles and security headers. What each
role may do through the REST API is in test_api.py."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

import scraper_dashboard as launcher
from collectors import alerts
from collectors.store import Store
from web import admin
from web.app import create_app
from web.auth import Authenticator

TEAM = "team.cloudflareaccess.com"
AUD = "aud-tag-123"
ADMIN, VIEWER, STRANGER = "boss@example.com", "friend@example.com", "nobody@example.com"
SITE = "https://deals.example.com"


# --------------------------------------------------------------------------- #
# fixtures
# --------------------------------------------------------------------------- #
def rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


SIGNING_KEY, OTHER_KEY = rsa_key(), rsa_key()


class Keys:
    """Stands in for Cloudflare's published keys."""

    def get(self, kid):
        return SIGNING_KEY.public_key() if kid == "k1" else None


def token(email=ADMIN, key=SIGNING_KEY, kid="k1", aud=AUD, iss=f"https://{TEAM}", ttl=600):
    now = int(time.time())
    return jwt.encode({"email": email, "aud": [aud], "iss": iss, "iat": now - 5,
                       "exp": now + ttl, "sub": "x"}, key, algorithm="RS256",
                      headers={"kid": kid})


class FakeManager:
    """A task runner that runs nothing, to see what the app asks of it."""

    def __init__(self):
        self.calls = []

    def start(self, action):
        self.calls.append(("start", action))
        return True, f"Started {action}."

    def stop(self):
        self.calls.append(("stop",))
        return True, "Stopped."

    def snapshot(self):
        return None, []


WEB = {"host": "127.0.0.1", "port": 8765, "auth": "cloudflare", "team_domain": TEAM,
       "audience": AUD, "admins": [ADMIN], "viewers": [VIEWER], "viewer_descriptions": True}


@pytest.fixture
def site(tmp_path, monkeypatch):
    """The app in cloudflare mode, over a scratch database."""
    db = tmp_path / "t.db"
    Store(db).close()
    monkeypatch.setattr(admin, "DB_PATH", db)
    managers = {"jobs": FakeManager(), "watcher": FakeManager()}
    app = create_app({"web": WEB}, Authenticator(WEB, keys=Keys()), managers)
    client = TestClient(app, base_url=SITE)
    return client, managers


def as_user(email, **kw):
    return {"Cf-Access-Jwt-Assertion": token(email, **kw)}


ME = "/api/v1/me"


# --------------------------------------------------------------------------- #
# sign-in
# --------------------------------------------------------------------------- #
def test_no_token_no_entry(site):
    client, _ = site
    for path in ("/", "/admin", "/cars/autoplius/1", "/assets/x.js", ME, "/api/v1/cars",
                 "/api/v1/admin/status", "/report", "/app/"):
        assert client.get(path).status_code == 401, path


@pytest.mark.parametrize("bad", [
    dict(key=OTHER_KEY),                       # forged: signed with someone else's key
    dict(kid="k9"),                            # a key Cloudflare never published
    dict(aud="another-app"),                   # a token for a different application
    dict(iss="https://evil.cloudflareaccess.com"),
    dict(ttl=-60),                             # expired
])
def test_bad_tokens_are_refused(site, bad):
    client, _ = site
    assert client.get(ME, headers=as_user(ADMIN, **bad)).status_code == 401


def test_a_plain_email_header_is_not_a_login(site):
    client, _ = site
    r = client.get(ME, headers={"Cf-Access-Authenticated-User-Email": ADMIN})
    assert r.status_code == 401


def test_valid_login_but_not_on_the_list(site):
    client, _ = site
    assert client.get(ME, headers=as_user(STRANGER)).status_code == 403


def test_roles(site):
    client, _ = site
    me = client.get(ME, headers=as_user(ADMIN)).json()
    assert (me["email"], me["role"], me["auth"]) == (ADMIN, "admin", "cloudflare")
    assert client.get(ME, headers=as_user(VIEWER.upper())).json()["role"] == "viewer"


def test_the_cloudflare_cookie_works_too(site):
    client, _ = site
    client.cookies.set("CF_Authorization", token(VIEWER))
    assert client.get(ME).json()["role"] == "viewer"


def test_security_headers_on_every_answer(site):
    client, _ = site
    for r in (client.get(ME), client.get("/", headers=as_user(VIEWER)), client.get("/api/v1/me")):
        csp = r.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in csp and "script-src 'self';" in csp   # no inline scripts
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"


def test_old_addresses_lead_to_the_new_pages(site):
    client, _ = site
    go = lambda path: client.get(path, headers=as_user(VIEWER), follow_redirects=False)
    assert go("/report").headers["location"] == "/"
    assert go("/app").headers["location"] == "/"
    assert go("/app/market").headers["location"] == "/market"
    assert go("/api/status").status_code == 404 and go("/api/status").json()["ok"] is False
    assert go("/api/me").status_code == 404


# --------------------------------------------------------------------------- #
# local mode
# --------------------------------------------------------------------------- #
LOCAL = {**WEB, "auth": "local", "admins": [], "viewers": []}


def test_local_mode_is_this_pc_only(tmp_path, monkeypatch):
    monkeypatch.setattr(admin, "DB_PATH", tmp_path / "t.db")
    app = create_app({"web": LOCAL}, Authenticator(LOCAL),
                     {"jobs": FakeManager(), "watcher": FakeManager()})
    here = TestClient(app, base_url="http://127.0.0.1:8765")
    me = here.get(ME).json()
    assert (me["email"], me["role"], me["auth"]) == ("local", "admin", "local")
    assert TestClient(app, base_url="http://localhost:8765").get(ME).status_code == 200
    # what a request through a tunnel would look like
    assert TestClient(app, base_url=SITE).get(ME).status_code == 403


def test_cloudflare_mode_needs_its_settings():
    for missing in ({"team_domain": ""}, {"audience": ""}, {"admins": []}):
        with pytest.raises(ValueError):
            Authenticator({**WEB, **missing})
    with pytest.raises(ValueError):
        Authenticator({**WEB, "auth": "open"})


def test_tailscale_mode(tmp_path, monkeypatch):
    monkeypatch.setattr(admin, "DB_PATH", tmp_path / "t.db")
    cfg = {**WEB, "auth": "tailscale", "admins": [ADMIN], "viewers": [VIEWER]}
    app = create_app({"web": cfg}, Authenticator(cfg),
                     {"jobs": FakeManager(), "watcher": FakeManager()})
    ts = "https://pc.tail1234.ts.net"
    client = TestClient(app, base_url=ts)
    login = lambda who: {"Tailscale-User-Login": who}
    assert client.get(ME, headers=login(ADMIN)).json()["role"] == "admin"
    assert client.get(ME, headers=login(VIEWER)).json()["role"] == "viewer"
    assert client.get(ME, headers=login("stranger@x.com")).status_code == 403
    assert client.get(ME).status_code == 403                       # funnel: no identity
    assert client.get("/api/v1/admin/status", headers=login(VIEWER)).status_code == 403
    # a forged header through any other hostname is useless
    assert TestClient(app, base_url=SITE).get(ME, headers=login(ADMIN)).status_code == 403
    assert TestClient(app, base_url="http://127.0.0.1:8765").get(
        ME, headers=login(ADMIN)).status_code == 403
    with pytest.raises(ValueError):
        Authenticator({**cfg, "admins": []})


def test_launcher_only_listens_on_this_pc():
    assert launcher.is_loopback("127.0.0.1") and launcher.is_loopback("localhost")
    assert launcher.is_loopback("::1")
    assert not launcher.is_loopback("0.0.0.0") and not launcher.is_loopback("192.168.1.5")


# --------------------------------------------------------------------------- #
# alerts
# --------------------------------------------------------------------------- #
def test_alerts_are_off_without_a_token(tmp_path, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    assert alerts.telegram_config(tmp_path / "none.toml") is None
    assert alerts.send("hi", config=None, post=lambda *a, **k: 1 / 0) is False


def test_alerts_read_the_secrets_file_and_send(tmp_path, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    secrets = tmp_path / "secrets.toml"
    secrets.write_text('[telegram]\nbot_token = "123:ABC"\nchat_id = "42"\n', encoding="utf-8")
    config = alerts.telegram_config(secrets)
    sent = []

    class OK:
        status_code = 200
    assert alerts.send("Deal!", config, post=lambda url, **kw: sent.append((url, kw)) or OK())
    assert sent[0][0] == "https://api.telegram.org/bot123:ABC/sendMessage"
    assert sent[0][1]["json"]["chat_id"] == "42"


def test_deal_message():
    text = alerts.deal_message("autogidas", "BMW 320", 2015, 7000, 10_000, 8_000, "https://x/1",
                               {"source": "autoplius", "price_eur": 7200, "link": "https://y/2"})
    assert "Deal on autogidas: BMW 320 2015 for €7,000" in text
    assert "12% under the low end" in text and "Also on autoplius for €7,200" in text
