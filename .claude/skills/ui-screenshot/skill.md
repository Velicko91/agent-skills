---
name: ui-screenshot
description: Screenshots screens of a running local web app with Playwright, optionally next to their Figma frames, checks the differences, and attaches the images to the PR after confirmation. Use for "screenshot this screen", "compare with Figma", or "add UI screenshots to the PR".
user-invocable: true
allowed-tools: Bash(node *), Bash(curl *), Bash(mkdir *), Bash(ls *), Bash(cp *), Bash(grep *), Bash(pnpm *), Bash(npm *), Bash(pkill *), Bash(lsof *), Bash(git status *), Bash(git diff *), Bash(git checkout -- *), Bash(git remote get-url *), Bash(gh pr view *), Bash(gh pr edit *), Read, Write, Edit, mcp__figma__create_session, mcp__figma__get_metadata, mcp__figma__get_screenshot
---

# UI Screenshot

Capture screens of a local web app as proof of a UI change, put them next to the design, and attach them to the PR.

## Hard rules

- NEVER commit a temporary mock-data change made for a screenshot. Revert it with `git checkout -- <file>`, and check `git status` before you report, because a reviewer reads it as product code.
- NEVER attach an image to a PR without a yes in this conversation, because the whole team sees the PR description.
- ALWAYS start the app server with Bash `run_in_background`. A server started with `&` in a normal Bash call dies when that call ends.
- ALWAYS stop the server you started, at the end and after a failure.
- ALWAYS read each PNG with the Read tool before you use it, because a page can show an error, a loader, or the wrong state.
- Before you change a color, a spacing, or an alignment to "match the design", measure it in the Figma export and the app screenshot (Step 4). Report the numbers.

## Local configuration

Read `apps/<repo>.local.md` in this skill directory. `<repo>` is the last part of `git remote get-url origin`, without `.git`. It holds the start command, the environment fixes, the library paths, the routes, the mock-data files, and the known problems.

If it doesn't exist, copy `apps/TEMPLATE.example.md` to it, and fill it in as you learn the app. At the end, show what you added. NEVER put a real path, port, or file name in `skill.md` or the template.

## Arguments

```
/ui-screenshot [<screen | url>...] [--figma <figma-url>...] [--pr <number>] [--name <slug>] [--no-attach]
```

| Argument | Default | Effect |
|---|---|---|
| `<screen \| url>` | the screens the branch changes | A route from the app notes, a full local URL, or a description such as "the review screen" |
| `--figma <url>` | none | A Figma frame to export and compare. Give one for each screen, in the same order. |
| `--pr <number>` | the PR of the current branch | The PR to attach to |
| `--name <slug>` | from the screen | The file name stem, for example `card-reissue-review` |
| `--no-attach` | offer to attach | Only save the PNGs |

Output folder: `/tmp/ui-screenshot/<branch>/`.

## Workflow

### Step 1 — Plan

1. Read the app notes. Find the route of each screen, and the text to wait for.
2. If the screen needs data that the mock app doesn't have, plan the smallest temporary change in the mock-data files that the notes name. Say which file and which record.
3. Show the plan: each screen, its URL, the Figma frame, and the temporary change. Continue with no question, unless the plan changes a file outside the mock data. Then STOP and WAIT.

### Step 2 — Start the app

1. If `lsof -nP -iTCP:<port> -sTCP:LISTEN` shows a server, check that it serves this checkout. If not, ask before you stop it. STOP and WAIT.
2. Apply the environment fixes of the notes, for example copy a gitignored env file.
3. Make the temporary mock-data change with Edit.
4. Start the server with Bash `run_in_background`, and write its log to `/tmp/ui-screenshot/server.log`.
5. Wait for the ready line: `for i in $(seq 1 240); do grep -qE '<ready>|ELIFECYCLE|Error:' /tmp/ui-screenshot/server.log && break; sleep 2; done`.
6. If the log shows an error, fix it with the notes (a missing env key, the heap size), add the fix to the notes, and start again.

### Step 3 — Capture

For each screen:

```bash
node ~/.claude/skills/ui-screenshot/shoot.cjs --playwright <playwright dir> \
  --url <base><path> --out /tmp/ui-screenshot/<branch>/app-<slug>.png \
  --wait-role heading --wait-text "<title>"
```

- It uses the installed Google Chrome (`--channel chrome`), so Playwright needs no browser download.
- If a full page load resets the mock state, add `--start <base><a page that loads the app>`. The script then moves to `--url` inside the app.
- If a flow can't reach a state (for example an approval that the mock app refuses), give an existing record that state with a temporary change, instead of clicking through.

Read each PNG. If it shows an error or the wrong state, fix the cause and capture again.

### Step 4 — Figma and the differences (only with `--figma`)

1. Take the file key and the node id from the URL. Call `mcp__figma__create_session` once, then `mcp__figma__get_screenshot` with `maxDimension: 1600` for each frame. Download each image with `curl -sfL -o /tmp/ui-screenshot/<branch>/figma-<slug>.png '<url>'` at once, because the URL is short-lived.
2. Read both images, and list each visible difference: text, alignment, spacing, order, missing elements.
3. Measure before you report a spacing or a color:
   - Spacing: `mcp__figma__get_metadata` on the frame gives each element's `y`. Compare the gaps with the app screenshot.
   - Color: compare the same region of both images.

     ```bash
     node ~/.claude/skills/ui-screenshot/compare-colors.cjs --sharp <sharp dir> \
       --a figma-<slug>.png --b app-<slug>.png --a-crop x,y,w,h --b-crop x,y,w,h --skip 0.7,0.6,1,1
     ```

     A channel difference of 5/255 or less is not visible. Report it as a match.
4. If the design element is a design-system component (the metadata shows an `instance` with a `ds/` or component name), check whether the app uses the same component before you propose a change.
5. Write the differences as a table, and STOP and WAIT before you change product code:

   | Screen | Element | Figma | App | Proposed |
   |---|---|---|---|---|
   | Review | Title | centered | left-aligned | keep: the other screens are left-aligned |

### Step 5 — Clean up

1. Stop the server: `pkill -f '<pattern from the notes>'`.
2. Revert each temporary mock-data change: `git checkout -- <file>`.
3. Run `git status`, and check that only intended product changes are left.

### Step 6 — Attach to the PR (unless `--no-attach`)

1. Run `gh pr edit --help`. If it has no `--attach`, print the PNG paths and say to drag them into the PR. Stop.
2. Get the body: `gh pr view <pr> --json number,body -q .body > /tmp/ui-screenshot/<branch>/body.md`.
3. Add or replace a `## Screenshots` section, before `## Testing` if there is one. Read `section-template.md` for the text. Reference each image as `./<file>.png`, because the body file and the PNGs share one folder.
4. Ask: "Attach <N> screenshots to PR #<number> under "Screenshots"? (yes / no)". STOP and WAIT.
5. Run, from the output folder, with one `--attach` for each image:

   ```bash
   gh pr edit <pr> --body-file body.md --attach './app-<slug>.png#App: <screen>' --attach './figma-<slug>.png#Figma: <screen>'
   ```

6. Check that the body has an uploaded image URL for each image and no `./` image path left.
7. To replace one image later, edit only its line to `./<file>.png` and attach only that file.

## Output

```
📸 /tmp/ui-screenshot/<branch>/
| Screen | App | Figma | Differences |
|---|---|---|---|
| Review | app-card-reissue-review.png | figma-card-reissue-review.png | title alignment |

Temporary changes: reverted (git status clean)
PR: <url> (Screenshots section updated)
```

## Examples

- `/ui-screenshot the approval review screen --figma https://www.figma.com/design/AbC123/Approvals?node-id=10-20`
- `/ui-screenshot /settings/profile --no-attach`
- `/ui-screenshot --pr 123 review and success screens --figma <review-frame-url> --figma <success-frame-url>`

## Retry

Say **"retry"** to capture again. Read the app notes and the PR body again, start from Step 1, and overwrite the PNGs of the same names.
