#!/usr/bin/env python3
"""Detect incidents I acknowledged or accepted, and open an investigate session for each.

Replaces the Haiku `acked` loop: no Claude turn is spent to detect. The script calls the
incident.io REST API with the API key in the macOS Keychain, dedupes against an append-only
"seen" file, and opens a cmux workspace running `claude '/investigate-incident <permalink>'`.

Two signals, both read-only, matching the old loop's meaning of "new":
  1. Pages I acknowledged  - escalations with status `acked` in the window whose `acked`
     event lists my user id.
  2. Incidents I accepted   - incident updates in the window that I authored and that moved
     the incident into the `live` (Active) status category.

Independent of rig: rig's loops daemon only runs `incident-detect.py --once` on a timer.
It never changes anything in incident.io.

Usage:
  incident-detect.py --once      one tick: open a session for each new incident (default)
  incident-detect.py --dry-run   detect and print what it would open; open nothing, write nothing
  incident-detect.py --check     validate config + Keychain key (calls /v1/identity), print settings
  incident-detect.py --status    print seen count, last run, consecutive-failure count
  incident-detect.py --setup     print the incident.io key + Keychain setup steps
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
API = "https://api.incident.io"
STATE = os.path.expanduser("~/.claude/incident-detect/state.json")
CMUX = os.environ.get("INCIDENT_DETECT_CMUX") or shutil.which("cmux") \
    or "/Applications/cmux.app/Contents/Resources/bin/cmux"
WORKSPACE_REF = re.compile(r"workspace:[0-9A-Za-z-]+")
GROUP_REF = re.compile(r"workspace_group:[0-9A-Za-z-]+")


def die(msg, code=1):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


class ApiError(Exception):
    def __init__(self, status, msg):
        super().__init__(f"{status}: {msg}")
        self.status = status


# --- config and state --------------------------------------------------------------------

def load_config():
    path = os.path.join(HERE, "config.local.json")
    if not os.path.exists(path):
        die("config.local.json is missing. Run `incident-detect.py --setup`, or copy "
            "config.example.json to config.local.json and fill it in.")
    cfg = json.load(open(path))
    cfg.setdefault("window_hours", 2)
    cfg.setdefault("fail_notify_after", 2)
    cfg.setdefault("cmux_group", "incident")
    cfg.setdefault("cwd", "~/work")
    cfg.setdefault("seen_file", "~/.config/cmux/loops/acked-sessions.md")
    for key in ("user_id", "keychain_service"):
        if not cfg.get(key):
            die(f"config.local.json is missing '{key}'.")
    return cfg


def load_state():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {"fails": 0, "last_run": None}


def save_state(state):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
        f.write("\n")
    os.replace(tmp, STATE)


def keychain(service):
    try:
        out = subprocess.run(["security", "find-generic-password", "-s", service, "-w"],
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as e:
        die(f"could not read the Keychain: {e}")
    if out.returncode != 0:
        die(f"no Keychain item for service '{service}'. Run `incident-detect.py --setup`.")
    return out.stdout.strip()


# --- incident.io REST --------------------------------------------------------------------

def api_get(key, path, params=None):
    """GET <API><path> with bracketed-operator params, returning the parsed JSON body."""
    url = API + path
    if params:
        # params is a list of (name, value); names may hold operators like "status[one_of]".
        pairs = [f"{urllib.parse.quote(n, safe='[]')}={urllib.parse.quote(str(v))}" for n, v in params]
        url += "?" + "&".join(pairs)
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {key}", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            # strict=False: incident update messages can carry raw control characters.
            return json.loads(resp.read().decode(), strict=False)
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode()[:200]
        except Exception:
            pass
        raise ApiError(e.code, body or e.reason)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ApiError(0, str(e))


def paged(key, path, params, items_field, max_pages=10):
    """Yield items across pages, following pagination_meta.after."""
    after = None
    for _ in range(max_pages):
        page_params = list(params) + ([("after", after)] if after else [])
        body = api_get(key, path, page_params)
        for item in body.get(items_field, []):
            yield item
        after = (body.get("pagination_meta") or {}).get("after")
        if not after:
            return


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s):
    if not isinstance(s, str):
        return None
    s = s.rstrip("Z")
    base = s.split(".")[0].split("+")[0]
    try:
        return datetime.datetime.strptime(base, "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


# --- detection ---------------------------------------------------------------------------

class Candidate:
    """An incident to open: its reference (INC-NNNNN), used for dedupe and to build the link.

    The two API objects disagree on fields (the slim object in escalations has external_id but
    no permalink; the full incident has permalink but no external_id), but both carry the
    reference, and the dashboard link is `<dashboard_url>/incidents/<number>`, matching the old
    loop and the seen-file key."""

    def __init__(self, ref, visibility):
        self.ref, self.visibility = ref, visibility

    def permalink_for(self, dashboard_url):
        m = re.search(r"(\d+)$", self.ref or "")
        return f"{dashboard_url}/incidents/{m.group(1)}" if m else None


def acked_escalations(key, me, cutoff, cutoff_date):
    """Signal 1: incidents from escalations I acknowledged in the window.

    The API filter is date-granular (yyyy-mm-dd), so over-fetch by date and apply the
    precise cutoff here. No status filter: an escalation moves to resolved or cancelled
    after it is acked, so filtering on status `acked` would miss it; the ack is preserved
    in events regardless of the current status.
    """
    found = []
    for esc in paged(key, "/v2/escalations",
                     [("created_at[gte]", cutoff_date), ("page_size", "50")],
                     "escalations"):
        created = parse_ts(esc.get("created_at"))
        if created and created < cutoff:
            continue
        acked_by_me = any(
            ev.get("event") == "acked" and any(u.get("id") == me for u in ev.get("users", []))
            for ev in esc.get("events", []))
        if not acked_by_me:
            continue
        for inc in esc.get("related_incidents", []):
            if inc.get("reference"):
                found.append(Candidate(inc["reference"], inc.get("visibility")))
    return found


def accepted_incidents(key, me, cutoff):
    """Signal 2: incidents I accepted (moved to the `live`/Active category) in the window.

    Incident updates have no time filter and are returned newest first, so page the newest
    and stop at the first update older than the window. A large page_size times out on this
    unfiltered endpoint, so keep it small.
    """
    found, log_skips = [], []
    for upd in paged(key, "/v2/incident_updates", [("page_size", "25")], "incident_updates",
                     max_pages=20):
        when = parse_ts(upd.get("created_at"))
        if when and when < cutoff:
            break  # newest first: everything after this is older than the window
        updater = (upd.get("updater") or {}).get("user") or {}
        status = (upd.get("new_incident_status") or {}).get("category")
        if updater.get("id") != me or status != "live":
            continue
        inc_id = upd.get("incident_id")
        if not inc_id:
            continue
        try:
            inc = api_get(key, f"/v2/incidents/{inc_id}").get("incident") or {}
        except ApiError as e:
            if e.status in (403, 404):  # private incident an underscoped key cannot read
                log_skips.append(f"{inc_id}: no access ({e.status}) - skipped")
                continue
            raise
        if inc.get("reference"):
            found.append(Candidate(inc["reference"], inc.get("visibility")))
    for line in log_skips:
        print(line, file=sys.stderr)
    return found


def identity(key):
    return api_get(key, "/v1/identity").get("identity") or {}


# --- seen file (dedupe) ------------------------------------------------------------------

def read_seen(path):
    try:
        text = open(os.path.expanduser(path)).read()
    except OSError:
        return set()
    return set(re.findall(r"\bINC-\d+\b", text))


def append_seen(path, ref, workspace):
    path = os.path.expanduser(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(path, "a") as f:
        f.write(f"{ref} {stamp} {workspace}\n")


# --- cmux --------------------------------------------------------------------------------

def cmux(*args):
    try:
        out = subprocess.run([CMUX, *args], capture_output=True, text=True, timeout=30,
                             env={**os.environ, "CMUX_QUIET": "1"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def ensure_group(name):
    out = cmux("--id-format", "both", "workspace-group", "create",
               "--name", name, "--idempotency-key", f"group-{name}")
    m = GROUP_REF.search(out or "")
    return m.group(0) if m else None


def open_session(group, name, cwd, command):
    """Create a cmux workspace running `command`, place it in `group`, return its ref or None."""
    out = cmux("--id-format", "both", "workspace", "create",
               "--name", name, "--cwd", os.path.expanduser(cwd), "--command", command)
    m = WORKSPACE_REF.search(out or "")
    if not m:
        return None
    ws = m.group(0)
    gref = ensure_group(group)
    if gref:
        cmux("workspace-group", "add", "--group", gref, "--workspace", ws)
    return ws


def notify(title, body, workspace=None):
    args = ["notify", "--title", title, "--body", body]
    if workspace:
        args += ["--workspace", workspace]
    cmux(*args)  # best effort; a failed notify never stops a tick


# --- commands ----------------------------------------------------------------------------

def detect(cfg, key):
    me = cfg["user_id"]
    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=cfg["window_hours"])
    cutoff_date = cutoff.strftime("%Y-%m-%d")
    cands = acked_escalations(key, me, cutoff, cutoff_date) + accepted_incidents(key, me, cutoff)
    unique = {}
    for c in cands:
        unique.setdefault(c.ref, c)
    return unique


def cmd_once(cfg, dry_run=False):
    state = load_state()
    key = keychain(cfg["keychain_service"])
    try:
        cands = detect(cfg, key)
        state["fails"] = 0
    except ApiError as e:
        state["fails"] += 1
        if state["fails"] >= cfg["fail_notify_after"]:
            notify("incident-detect", f"{state['fails']} consecutive failures - {e}")
        state["last_run"] = now_iso()
        save_state(state)
        die(f"fetch failed: {e}")

    dash = identity(key).get("dashboard_url", "https://app.incident.io").rstrip("/")
    seen = read_seen(cfg["seen_file"])
    opened = []
    for ref, c in cands.items():
        if ref in seen:
            continue
        perma = c.permalink_for(dash)
        if not perma:
            print(f"error: no permalink for {ref}", file=sys.stderr)
            continue
        if dry_run:
            print(f"would open {ref} ({c.visibility}) -> {perma}")
            continue
        ws = open_session(cfg["cmux_group"], ref, cfg["cwd"],
                          f"claude '/investigate-incident {perma}'")
        if ws:
            append_seen(cfg["seen_file"], ref, ws)
            notify("\U0001F534 Incident", f"{ref} - investigate session opened", workspace=ws)
            opened.append(f"{ref} opened in {ws}")
        else:
            notify("incident-detect", f"could not open a session for {ref}")
            print(f"error: could not open a session for {ref}", file=sys.stderr)

    state["last_run"] = now_iso()
    save_state(state)
    if dry_run:
        return
    for line in opened:
        print(line)  # the tick prints only when it acted; silence keeps the loop log clean


def cmd_check(cfg):
    key = keychain(cfg["keychain_service"])
    try:
        ident = identity(key)
    except ApiError as e:
        die(f"the key is not valid: {e}")
    print("key OK")
    print(f"  name:      {ident.get('name')}")
    print(f"  roles:     {', '.join(ident.get('roles', [])) or '(none)'}")
    print(f"  dashboard: {ident.get('dashboard_url')}")
    print(f"  user_id:   {cfg['user_id']}")
    print(f"  group:     {cfg['cmux_group']}   cwd: {cfg['cwd']}   window: {cfg['window_hours']}h")
    print(f"  seen_file: {cfg['seen_file']} ({len(read_seen(cfg['seen_file']))} incidents)")


def cmd_status(cfg):
    state = load_state()
    print(f"seen incidents: {len(read_seen(cfg['seen_file']))}")
    print(f"last run:       {state.get('last_run') or '(never)'}")
    print(f"fails in a row: {state.get('fails', 0)}")


def cmd_setup(cfg=None):
    service = (cfg or {}).get("keychain_service", "incident-io-api-key")
    print(f"""Setup - incident-detect

1. Create an incident.io API key:
   incident.io dashboard -> Settings -> API keys -> Add.
   Enable at least: "View data" (escalations.view, incidents.view).
   For private incidents too, create it with private access.

2. Store the key in the macOS Keychain (it never touches the repo):
   security add-generic-password -a "$USER" -s {service} -w '<paste-the-key>'

3. Fill in config.local.json (copy from config.example.json):
   - user_id: your incident.io user id
   - keychain_service: {service}

4. Verify:
   incident-detect.py --check
""")


def main(argv):
    mode = argv[0] if argv else "--once"
    if mode == "--setup":
        try:
            cmd_setup(load_config())
        except SystemExit:
            cmd_setup()
        return
    cfg = load_config()
    if mode in ("--once", ""):
        cmd_once(cfg)
    elif mode == "--dry-run":
        cmd_once(cfg, dry_run=True)
    elif mode == "--check":
        cmd_check(cfg)
    elif mode == "--status":
        cmd_status(cfg)
    else:
        die(f"unknown argument '{mode}'. Use --once, --dry-run, --check, --status, or --setup.", 2)


if __name__ == "__main__":
    main(sys.argv[1:])
