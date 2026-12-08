---
name: incident-detect
description: Detects incidents you acknowledged or accepted in incident.io and opens an /investigate-incident cmux session for each new one, by calling the REST API from a script - no Claude turn per check. Use for "/incident-detect", "check my incidents", or to set up or verify the detector.
disable-model-invocation: true
allowed-tools: Bash(~/.claude/skills/incident-detect/incident-detect.py *), Bash(security find-generic-password *), Read, Edit
---

# Incident detect

Replace the Haiku `acked` loop that spent tokens every 5 minutes. `incident-detect.py`
calls the incident.io REST API, finds incidents you acknowledged or accepted, and opens a
cmux workspace running `claude '/investigate-incident <permalink>'` for each new one. It is
read-only in incident.io and spends no Claude tokens to detect.

It is self-contained: the only link to rig is a `commands` entry in the loops daemon's
`loops.json` that runs `incident-detect.py --once` on a timer. The script runs the same by
hand or from any scheduler.

## Hard rules

- NEVER change anything in incident.io. The script only reads (escalations, incident
  updates, incidents) and opens cmux sessions.
- The API key lives ONLY in the macOS Keychain, never in the repo, `loops.json`, or a plist.
  `user_id` and other personal values live in `config.local.json`, which is gitignored.
- Dedupe against `seen_file` (default `~/.config/cmux/loops/acked-sessions.md`) so an
  incident never opens twice. Append the incident the moment its session opens.
- The detector depends on incident.io REST shapes. If a field moves, fix the script; do not
  guess silently.

## Signals (both read-only, each over the last `window_hours`)

1. **Acknowledged** - `GET /v2/escalations?status[one_of]=acked&created_at[gte]=<since>`,
   kept when an `acked` event lists your `user_id`. The incident comes from the escalation's
   `related_incidents`.
2. **Accepted** - `GET /v2/incident_updates`, kept when you authored the update and its
   `new_incident_status.category` is `live` (Active). The incident ref and permalink come
   from `GET /v2/incidents/{id}` (a `403`/`404` on a private incident an underscoped key
   cannot read is logged and skipped).

The permalink is built as `<dashboard_url>/incidents/<external_id>`; `dashboard_url` comes
from `GET /v1/identity`.

## Commands

```
incident-detect.py --once      one tick: open a session for each new incident (default; the loop calls this)
incident-detect.py --dry-run   detect and print what it would open; open nothing, write nothing
incident-detect.py --check     validate config + Keychain key (calls /v1/identity), print settings
incident-detect.py --status    seen count, last run, consecutive-failure count
incident-detect.py --setup     print the incident.io key + Keychain setup steps
```

When the user runs `/incident-detect`, run `incident-detect.py --once` and report what it
printed. For "verify" or "is it working", run `--check`. For "what would it do", run
`--dry-run`.

## Local configuration

Read `config.local.json` in this directory. If it is missing, copy `config.example.json` to
it and run `--setup`. Keys: `user_id`, `keychain_service`, `cmux_group`, `cwd`,
`window_hours`, `fail_notify_after`, `seen_file`. NEVER put the API key in any of these - it
stays in the Keychain under `keychain_service`.

## Failure behavior

- A `cmux notify` fires for each opened incident, and after `fail_notify_after` consecutive
  fetch failures (default 2), so a transient blip at a 1-minute cadence stays quiet but a
  dead key or outage reaches you within ~2 minutes. A success resets the counter.
- A failed cmux open notifies and prints an error; the incident is not marked seen, so the
  next tick retries it.
- An idle tick that opens nothing prints nothing, so the loop log stays clean.

## Connecting it to the rig loop

Add a `commands` entry to the loops daemon config and remove the old Claude `acked` job:

```json
"commands": [
  { "name": "incident-detect", "every": "1m", "run": ["~/.claude/skills/incident-detect/incident-detect.py"] }
]
```

The daemon runs the program with no Claude session (see `rig-loops-commands/loops/loops.py`
`commands`). Nothing else in rig is needed.

## Examples

- `/incident-detect` - run one detection tick now.
- `/incident-detect --dry-run` - show what it would open, change nothing.
- `/incident-detect --check` - confirm the key and config are good.

## Retry

Say **"retry"** to run `--once` again. The seen file makes a repeat run safe: an incident
already opened is not opened again.
