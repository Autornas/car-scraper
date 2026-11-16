"""
web/usermenu.py — the round menu button in the top-right corner of every
page, for admins and viewers alike: Profile, Settings and Help, plus (admins
only) the control page, the viewer page and the model list.

The menu is built on the server for the signed-in user, so a viewer's page
never even contains the admin links (the admin pages and APIs refuse viewers
anyway, see web/app.py).

Personal settings (theme, and for admins the page the control area opens on)
are kept per signed-in user in the user_prefs table, so they follow you to
other devices. The browser keeps a copy so a page opens in the right theme
without flashing the other one first.
"""

import hashlib
import html
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from collectors import alerts
from settings import SETTINGS
from web import admin

# Part of the report's cache key (web/app.py): a changed menu reaches browsers
# at once instead of waiting for the next report rebuild.
VERSION = hashlib.sha1(Path(__file__).read_bytes()).hexdigest()[:8]

THEMES = ("auto", "light", "dark")
START_VIEWS = ("control", "report", "watchlist")
DEFAULTS = {"theme": "auto", "start_view": "control"}
CHOICES = {"theme": THEMES, "start_view": START_VIEWS}

PREFS_SCHEMA = """
CREATE TABLE IF NOT EXISTS user_prefs (
    email      TEXT PRIMARY KEY,
    prefs      TEXT NOT NULL,
    updated_at TEXT
);
"""


# --------------------------------------------------------------------------- #
# personal settings
# --------------------------------------------------------------------------- #
def clean_prefs(payload):
    """The settings in a save request, checked: only known keys with one of
    their allowed values. Raises ValueError with the reason otherwise."""
    cleaned = {}
    for key, value in payload.items():
        if key not in CHOICES:
            raise ValueError(f"Unknown setting: {str(key)[:40]}.")
        if value not in CHOICES[key]:
            raise ValueError(f"{key} must be one of: {', '.join(CHOICES[key])}.")
        cleaned[key] = value
    if not cleaned:
        raise ValueError("Nothing to save.")
    return cleaned


def load_prefs(email):
    prefs = dict(DEFAULTS)
    if not admin.DB_PATH.exists():
        return prefs
    connection = sqlite3.connect(admin.DB_PATH, timeout=5)
    try:
        connection.executescript(PREFS_SCHEMA)
        row = connection.execute("SELECT prefs FROM user_prefs WHERE email = ?",
                                 (email.lower(),)).fetchone()
    finally:
        connection.close()
    try:
        stored = json.loads(row[0]) if row else {}
    except ValueError:
        stored = {}
    if isinstance(stored, dict):
        # a value saved by an older version that is no longer allowed is ignored
        prefs.update({k: v for k, v in stored.items() if k in CHOICES and v in CHOICES[k]})
    return prefs


def save_prefs(email, payload):
    """Merge the checked settings into this user's saved ones; returns them all."""
    prefs = {**load_prefs(email), **clean_prefs(payload)}
    connection = sqlite3.connect(admin.DB_PATH, timeout=10)
    try:
        connection.executescript(PREFS_SCHEMA)
        connection.execute(
            """INSERT INTO user_prefs VALUES (?,?,?)
               ON CONFLICT(email) DO UPDATE SET prefs = excluded.prefs,
                                                updated_at = excluded.updated_at""",
            (email.lower(), json.dumps(prefs),
             datetime.now(timezone.utc).isoformat(timespec="seconds")))
        connection.commit()
    finally:
        connection.close()
    return prefs


# --------------------------------------------------------------------------- #
# what goes into the pages
# --------------------------------------------------------------------------- #
# In <head>: applies the theme this browser last saw, before anything is drawn.
HEAD = """<script>try{const p=JSON.parse(localStorage.getItem("userPrefs")||"{}");
if(p.theme==="light"||p.theme==="dark")document.documentElement.dataset.theme=p.theme;}catch(e){}</script>"""

SIGN_IN = {
    "local": ("This PC only", "The site only answers on this PC, so there is nothing to sign out of."),
    "tailscale": ("Tailscale", "To sign out, log out of Tailscale on this device."),
    "cloudflare": ("Cloudflare Access", ""),
}
ROLE_TEXT = {
    "admin": "Runs the scrapers, edits the watchlist and the model list, and labels cars.",
    "viewer": "Browses the deals and prices. Scraping and settings are run by an admin.",
}

STYLE = """<style>
.um{--um-bg:#fff;--um-bg2:#f0f0ed;--um-line:#dcdcd8;--um-text:#111;--um-muted:#6d6c68;--um-accent:#2a78d6;
 --um-ok:#0b8a0b;--um-bad:#c93c3c;position:relative;font:14px/1.45 system-ui,"Segoe UI",sans-serif;color:var(--um-text)}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]) .um{--um-bg:#1d1d1c;--um-bg2:#262624;
 --um-line:#363634;--um-text:#f2f2ef;--um-muted:#9c9b94;--um-accent:#4a95ec;--um-ok:#46c446;--um-bad:#ff7b7b}}
:root[data-theme="dark"] .um{--um-bg:#1d1d1c;--um-bg2:#262624;--um-line:#363634;--um-text:#f2f2ef;
 --um-muted:#9c9b94;--um-accent:#4a95ec;--um-ok:#46c446;--um-bad:#ff7b7b}
.um.floating{position:fixed;top:10px;right:14px;z-index:20}
.app>.top{padding-right:44px}  /* the report's title line: room for the floating button */
.um *{box-sizing:border-box}
.um-btn{width:34px;height:34px;border-radius:50%;border:1px solid var(--um-line);background:var(--um-bg2);
 color:var(--um-text);font:600 14px system-ui,"Segoe UI",sans-serif;cursor:pointer;display:grid;place-items:center;padding:0}
.um-btn:hover,.um-btn[aria-expanded="true"]{border-color:var(--um-accent)}
.um-btn svg{width:18px;height:18px}
.um-pop{position:absolute;right:0;top:40px;min-width:240px;background:var(--um-bg);border:1px solid var(--um-line);
 border-radius:10px;box-shadow:0 12px 32px #0003;padding:6px;z-index:30}
.um-who{padding:8px 10px 10px;border-bottom:1px solid var(--um-line);margin-bottom:4px}
.um-who b{display:block;overflow-wrap:anywhere}
.um-pill{display:inline-block;margin-top:3px;font-size:11px;font-weight:650;padding:1px 8px;border-radius:99px;
 background:color-mix(in srgb,var(--um-accent) 16%,transparent);color:var(--um-accent)}
.um-pop a,.um-pop button{display:flex;align-items:center;gap:10px;width:100%;padding:8px 10px;border:0;border-radius:7px;
 background:none;color:var(--um-text);font:inherit;text-align:left;text-decoration:none;cursor:pointer}
.um-pop a:hover,.um-pop button:hover,.um-pop a:focus-visible,.um-pop button:focus-visible{background:var(--um-bg2);outline:0}
.um-pop svg{width:16px;height:16px;flex:none;color:var(--um-muted)}
.um-sep{height:1px;background:var(--um-line);margin:4px 2px}
.um-dlg{border:1px solid var(--um-line);border-radius:12px;padding:0;width:min(440px,calc(100vw - 32px));
 background:var(--um-bg);color:var(--um-text);box-shadow:0 20px 50px #0005}
.um-dlg::backdrop{background:#0006}
.um-dlg header{display:flex;align-items:center;padding:12px 16px;border-bottom:1px solid var(--um-line)}
.um-dlg h2{margin:0;font-size:16px;flex:1}
.um-dlg .um-x{border:0;background:none;color:var(--um-muted);font-size:20px;cursor:pointer;padding:0 4px}
.um-body{padding:14px 16px 16px;display:flex;flex-direction:column;gap:14px;max-height:70vh;overflow:auto}
.um-row .k{font-size:12px;color:var(--um-muted)}
.um-row .d{font-size:13px;color:var(--um-muted)}
.um-row b{overflow-wrap:anywhere}
.um-seg{display:inline-flex;border:1px solid var(--um-line);border-radius:8px;overflow:hidden;margin-top:5px}
.um-seg label{padding:6px 14px;cursor:pointer;font-size:13px;font-weight:600;border-left:1px solid var(--um-line)}
.um-seg label:first-child{border-left:0}
.um-seg input{position:absolute;opacity:0;pointer-events:none}
.um-seg label:has(input:checked){background:var(--um-accent);color:#fff}
.um-seg label:has(input:focus-visible){outline:2px solid var(--um-accent);outline-offset:-2px}
.um select{margin-top:5px;font:inherit;padding:6px 10px;border-radius:7px;border:1px solid var(--um-line);
 background:var(--um-bg2);color:var(--um-text)}
.um-status{font-size:12px;color:var(--um-muted);min-height:1em}
.um-status.ok{color:var(--um-ok)}.um-status.bad{color:var(--um-bad)}
.um dl{margin:0;display:grid;grid-template-columns:auto 1fr;gap:6px 12px;font-size:13px}
.um dt{font-weight:650;white-space:nowrap}.um dd{margin:0;color:var(--um-muted)}
.um p{margin:0;font-size:13px;color:var(--um-muted)}
</style>"""

ICONS = {
    "user": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"'
            ' aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 4-6 8-6s8 2 8 6"/></svg>',
    "gear": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"'
            ' aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1'
            ' 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5'
            ' 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1'
            ' 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7'
            ' 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8'
            ' 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg>',
    "help": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"'
            ' aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3"/>'
            '<path d="M12 17h.01"/></svg>',
    "panel": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"'
             ' aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M9 21V9"/></svg>',
    "eye": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"'
           ' aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
    "list": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"'
            ' aria-hidden="true"><path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/></svg>',
}

HELP = """<p>Every car is compared with similar cars in the database (same model, age, mileage, engine).
The <b>typical range</b> is what 8 in 10 of those ask; a car under its low end is a candidate.</p>
<dl>
 <dt>deal</dt><dd>Under the low end of its range, the ad was read and nothing wrong was found.</dd>
 <dt>maybe</dt><dd>Looks like a deal, but too few similar cars to be sure.</dd>
 <dt>unchecked</dt><dd>Under the low end, but the ad hasn't been read yet.</dd>
 <dt>damaged</dt><dd>The seller declared damage or a defect.</dd>
 <dt>problem</dt><dd>The ad mentions a problem: not running, no TA, export, parts, a US or UK import.</dd>
 <dt>not a real price</dt><dd>Far too cheap to be an asking price: a deposit, a lease payment, a typo.</dd>
</dl>
<p>The same car posted on both sites is shown once, with a link to the other listing.</p>"""


def _initial(user):
    for ch in user.email:
        if ch.isalnum():
            return html.escape(ch.upper())
    return ICONS["user"]


def render(user, auth_mode, page):
    """The menu for this user. page: "admin" (sits in the control page's top
    bar) or "report" (floats in the top-right corner)."""
    is_admin = user.is_admin
    local = auth_mode == "local"
    name = "You, on this PC" if local else user.email
    method, method_note = SIGN_IN.get(auth_mode, (auth_mode, ""))
    if auth_mode == "cloudflare":
        method_note = '<a href="/cdn-cgi/access/logout">Sign out of Cloudflare Access</a>'
    else:
        method_note = html.escape(method_note)

    links = []
    if is_admin:
        if page == "admin":
            links.append(f'<a href="/" role="menuitem">{ICONS["eye"]}Viewer page</a>')
            links.append(f'<a href="/admin#models" role="menuitem" data-um-close>{ICONS["list"]}Models</a>')
        else:
            links.append(f'<a href="/admin" role="menuitem">{ICONS["panel"]}Control page</a>')
            links.append(f'<a href="/admin#models" role="menuitem">{ICONS["list"]}Models</a>')

    telegram = ""
    if is_admin:
        if alerts.telegram_config() is None:
            state = "Not set up (add a bot token to data/secrets.toml)."
        elif SETTINGS["alerts"]["deals"]:
            state = "On: a message for each new deal that fits the watchlist."
        else:
            state = "Set up, but deal alerts are off in config.toml ([alerts] deals)."
        telegram = (f'<div class="um-row"><div class="k">Telegram alerts</div>'
                    f'<div>{html.escape(state)}</div></div>')

    start_page = ""
    if is_admin:
        start_page = """<div class="um-row"><div class="k">Control page opens on</div>
  <select name="start_view" aria-label="Control page opens on">
   <option value="control">Control</option><option value="report">Deals &amp; prices</option>
   <option value="watchlist">Watchlist</option></select></div>"""

    floating = " floating" if page == "report" else ""
    sep = '<div class="um-sep" role="separator"></div>'
    return f"""{STYLE}
<div class="um{floating}" id="um">
 <button class="um-btn" id="umBtn" aria-haspopup="menu" aria-expanded="false" aria-controls="umPop"
  title="Menu: profile, settings, help">{_initial(user) if not local else ICONS["user"]}</button>
 <div class="um-pop" id="umPop" role="menu" hidden>
  <div class="um-who"><b>{html.escape(name)}</b><span class="um-pill">{"Admin" if is_admin else "Viewer"}</span></div>
  <button role="menuitem" data-um-open="umProfile">{ICONS["user"]}Profile</button>
  <button role="menuitem" data-um-open="umSettings">{ICONS["gear"]}Settings</button>
  {sep + "".join(links) + sep if links else ""}
  <button role="menuitem" data-um-open="umHelp">{ICONS["help"]}Help</button>
 </div>

 <dialog class="um-dlg" id="umProfile" aria-labelledby="umProfileT">
  <header><h2 id="umProfileT">Profile</h2><button class="um-x" data-um-close aria-label="Close">×</button></header>
  <div class="um-body">
   <div class="um-row"><div class="k">Signed in as</div><b>{html.escape(name)}</b></div>
   <div class="um-row"><div class="k">Role</div><div>{"Admin" if is_admin else "Viewer"}</div>
    <div class="d">{ROLE_TEXT["admin" if is_admin else "viewer"]}</div></div>
   <div class="um-row"><div class="k">Signed in with</div><div>{html.escape(method)}</div>
    <div class="d">{method_note}</div></div>
   {telegram}
  </div>
 </dialog>

 <dialog class="um-dlg" id="umSettings" aria-labelledby="umSettingsT">
  <header><h2 id="umSettingsT">Settings</h2><button class="um-x" data-um-close aria-label="Close">×</button></header>
  <form class="um-body" id="umSettingsForm">
   <div class="um-row"><div class="k">Theme</div>
    <div class="um-seg" role="radiogroup" aria-label="Theme">
     <label><input type="radio" name="theme" value="auto">Auto</label>
     <label><input type="radio" name="theme" value="light">Light</label>
     <label><input type="radio" name="theme" value="dark">Dark</label></div>
    <div class="d">Auto follows your device.</div></div>
   {start_page}
   <p>Saved to your account, so they follow you to other devices.</p>
   <div class="um-status" id="umStatus" role="status"></div>
  </form>
 </dialog>

 <dialog class="um-dlg" id="umHelp" aria-labelledby="umHelpT">
  <header><h2 id="umHelpT">Help</h2><button class="um-x" data-um-close aria-label="Close">×</button></header>
  <div class="um-body">{HELP}</div>
 </dialog>
</div>
{SCRIPT}"""


SCRIPT = r"""<script>
(()=>{
const g=id=>document.getElementById(id);
const btn=g("umBtn"),pop=g("umPop"),form=g("umSettingsForm"),status=g("umStatus");
function setOpen(open){pop.hidden=!open;btn.setAttribute("aria-expanded",open);
 if(open)pop.querySelector("[role=menuitem]")?.focus();}
btn.addEventListener("click",e=>{e.stopPropagation();setOpen(pop.hidden);});
document.addEventListener("click",e=>{if(!pop.hidden&&!pop.contains(e.target))setOpen(false);});
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&!pop.hidden){setOpen(false);btn.focus();}});
pop.addEventListener("keydown",e=>{
 if(e.key!=="ArrowDown"&&e.key!=="ArrowUp")return;
 const items=[...pop.querySelectorAll("[role=menuitem]")],i=items.indexOf(document.activeElement);
 items[(i+(e.key==="ArrowDown"?1:-1)+items.length)%items.length].focus();e.preventDefault();
});
pop.querySelectorAll("[data-um-open]").forEach(b=>b.addEventListener("click",()=>{
 setOpen(false);g(b.dataset.umOpen).showModal();}));
pop.querySelectorAll("a[data-um-close]").forEach(a=>a.addEventListener("click",()=>setOpen(false)));
document.querySelectorAll(".um-dlg").forEach(d=>{
 d.querySelectorAll("[data-um-close]").forEach(x=>x.addEventListener("click",()=>d.close()));
 d.addEventListener("click",e=>{if(e.target===d)d.close();});
});

/* ---- personal settings: applied at once, saved to the account ---- */
function applyTheme(theme){
 const docs=[document];
 document.querySelectorAll("iframe").forEach(f=>{try{if(f.contentDocument)docs.push(f.contentDocument);}catch(e){}});
 for(const d of docs){if(theme==="light"||theme==="dark")d.documentElement.dataset.theme=theme;
  else delete d.documentElement.dataset.theme;}
}
function remember(prefs){try{localStorage.setItem("userPrefs",JSON.stringify(prefs));}catch(e){}}
function fill(prefs){
 form.querySelectorAll("input[name=theme]").forEach(r=>r.checked=r.value===prefs.theme);
 const s=form.querySelector("select[name=start_view]");if(s)s.value=prefs.start_view;
}
let prefs={};try{prefs=JSON.parse(localStorage.getItem("userPrefs")||"{}");}catch(e){}
fill(prefs);
fetch("/api/prefs",{cache:"no-store"}).then(r=>r.ok?r.json():null).then(p=>{
 if(!p)return;prefs=p;remember(p);applyTheme(p.theme);fill(p);
 document.dispatchEvent(new CustomEvent("userprefs",{detail:p}));
}).catch(()=>{});
form.addEventListener("submit",e=>e.preventDefault());
form.addEventListener("change",async e=>{
 const change={[e.target.name]:e.target.value};
 if(e.target.name==="theme")applyTheme(e.target.value);
 status.className="um-status";status.textContent="Saving…";
 try{
  const r=await fetch("/api/prefs",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(change)});
  const j=await r.json();
  if(!r.ok)throw Error(j.message||r.statusText);
  prefs=j.prefs;remember(prefs);status.className="um-status ok";status.textContent="Saved.";
  document.dispatchEvent(new CustomEvent("userprefs",{detail:prefs}));
 }catch(err){status.className="um-status bad";status.textContent="Could not save: "+err.message;}
});
})();
</script>"""
