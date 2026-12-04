# <app> - ui-screenshot notes

Copy this file to `apps/<repo>.local.md`. `<repo>` is the last part of `git remote get-url origin`,
without `.git`. The `.local.md` file is gitignored, so it can name real paths, ports, and files.

## Start

- Folder: `<path inside the repo, for example projects/web>`
- Command: `<for example PORT=8091 pnpm run start:demo>`
- Ready line in the log: `<for example compiled successfully>`
- Base URL: `<for example http://localhost:8091>`
- Stop: `pkill -f '<a pattern unique to this server>'`

## Environment

- `<env file the server needs, and where to copy it from>`
- `<keys that are often missing, and where their values come from>`
- `<heap or other runtime flags, for example NODE_OPTIONS=--max-old-space-size=12288>`

## Libraries

- Playwright: `<path to the @playwright/test package folder>`
- sharp: `<path to the sharp package folder>`

## Routes

| Screen | URL path | Wait for |
|---|---|---|
| `<screen>` | `<path>` | `<heading text>` |

## Mock data

- `<file that holds the mock data, and how to add a record for a new screen>`
- `<state that is lost on a full page load, and the --start URL that keeps it>`

## Known problems

- `<a flow the mock app can't finish, and the workaround>`
