---
name: pr-steward
description: Watches a pushed pull request until it merges or closes. It fixes failing CI, resolves merge conflicts, and runs /fix-pr-comments for new review comments. A silent background poller wakes the agent only when there is something to do. Use for "/pr-steward", "watch my PR", or after a push.
disable-model-invocation: true
allowed-tools: "*"
---

# PR Steward

Watch one pull request in the background. React to failing CI, merge conflicts, and new review comments. Stop when the PR merges or closes. The user can keep working with the agent while this runs.

## Hard rules

- Act without the user only when both are true: no decision belongs to the user, and the issue is real with a clear cause and fix. If the cause is unclear, the fix is a judgement call, or the change could affect behaviour or design, send a PushNotification and wait. Do not guess.
- ALWAYS poll with `watch.sh` in a background Bash job. NEVER poll with cron ticks or with agent turns, because each agent turn prints tool calls to the console.
- Keep the console quiet. Print one line only when pr-steward starts, stops, acts, or needs the user. Print no status line for a poll, a running check, or a new commit.
- NEVER block the conversation. Each wake-up acts, starts the watcher again, then ends the turn.
- Edit only files under the PR worktree. If the branch is not checked out here, do not fix. Send a PushNotification and keep watching.
- NEVER force-push. Add a new commit. Push only the PR branch.
- Fix a failing check only when its cause is in the diff of this branch. For an unrelated or infrastructure failure, send a PushNotification and keep watching.
- Give comment work to `/fix-pr-comments --unattended`. It alone judges and replies. Do not post comments from this skill.
- A reply to a bot comment (a login ending in `[bot]`, Copilot, or an AI reviewer account) may be posted without the user. A reply to a person's comment waits for the user: fix the code if allowed, hold the reply, and send a PushNotification with the reply text.
- A design or architecture decision is the user's. `/fix-pr-comments` leaves it unchanged; pr-steward sends a PushNotification for it.
- Run one watcher per PR. Before you start a new one, stop the old one with `TaskStop` and its stored `taskId`.
- The watcher lives only in this session. It stops when the session ends. Tell the user this at the start.

## Arguments

| Form | Effect |
|---|---|
| `/pr-steward` | Watch the open PR of the current branch. |
| `/pr-steward <number \| url>` | Watch that PR. |
| `/pr-steward stop [<number>]` | Stop watching. Default: the PR of the current branch. |

Flags: `--min <1>` base minutes, `--max <10>` cap.

## Defaults

| Field | Default | Override |
|---|---|---|
| base interval | 1 minute | `--min` |
| cap interval | 10 minutes | `--max` |

## State

Keep one file per PR at `~/.claude/pr-steward/<key>.json`. `<key>` is `<owner>-<repo>-<number>`.

| Field | Meaning |
|---|---|
| `pr`, `repo`, `branch`, `worktree` | The PR, `owner/name`, its branch, and the worktree path |
| `min`, `max` | The interval limits, in minutes |
| `headSha`, `checksSig` | The last head commit and checks signature that the watcher saw |
| `lastInlineCommentId`, `lastIssueCommentId` | The newest handled comment id of each kind. GitHub numbers the two kinds separately, so NEVER compare one with the other. |
| `failedSig` | `<head>:<failed check names>` that the agent already handled |
| `dirtyHead` | The head commit whose merge conflict the agent already handled |
| `taskId` | The id of the background watcher job |
| `since` | The start time |

## Workflow

### Phase A — Start

Run on `/pr-steward` or `/pr-steward <pr>`.

1. Resolve the PR and repo:
   ```bash
   gh pr view <pr-or-blank> --json number,state,headRefName,headRefOid,url
   gh repo view --json nameWithOwner -q .nameWithOwner
   git rev-parse --show-toplevel
   ```
   The worktree is the toplevel path. If there is no open PR, tell the user and stop.
2. If a state file for this key exists and its `taskId` still runs, say pr-steward already watches this PR, and stop.
3. Read the current signals (Signals), and write the state file.
4. Start the watcher (Watcher), and store its `taskId`.
5. Print one line: `👁  Watching <pr> silently (every <min>–<max>m). Stop with /pr-steward stop <number>.` Say the watcher lives only in this session.

### Phase B — Wake-up

Run when the watcher job exits. Read its output line and the state file.

| Line | Action |
|---|---|
| `MERGED` or `CLOSED` | Send a PushNotification: `<repo> #<number> <merged\|closed>`. Delete the state file. Do not start the watcher. Stop. |
| `FAILED <names>` | Read the failing job with `gh run view <id> --log-failed`. Fix it only when the cause is in this branch, the cause is clear, and the fix needs no decision: edit the worktree, run the affected tests, commit the fix as its own commit, and push with `~/.claude/skills/safe-push/push.sh`. In every other case, send a PushNotification and change nothing. Then store `failedSig` as `<head>:<names>`. |
| `CONFLICT <head>` | Resolve it with "Resolve a conflict" in `~/.claude/skills/safe-push/SKILL.md`, as an unattended run. Then store `dirtyHead` as `<head>`. |
| `COMMENT <kind> <id>` | Run `/fix-pr-comments --unattended <number>`. After it ends, read the newest id of each kind again, including its own replies, and store both. If its summary lists an item that needs the user, send a PushNotification: `<repo> #<number>: review needs your decision`. |
| `ERROR <reason>` | Send a PushNotification with the reason. Start the watcher again once. If it fails again, stop and tell the user. |

After the action:
1. Start the watcher again (Watcher), unless the PR merged or closed.
2. If you acted, print one line that names what you did. Otherwise end the turn with no text.

### Phase C — Stop

Run on `/pr-steward stop [<number>]`.

1. Resolve the key. Read the state file.
2. Stop the watcher: `TaskStop` with the stored `taskId`.
3. Remove the state file.
4. Print one line: `🛑 Stopped watching <pr>.`

## Signals

Read these from the PR, and store them in the state file:

- Head commit: the `headRefOid` field.
- Checks signature:
  ```bash
  gh pr view <number> --json statusCheckRollup \
    --jq '[.statusCheckRollup[] | "\(.name):\(.status // .state):\(.conclusion // "")"] | sort | join(",")' \
    | shasum | cut -c1-12
  ```
- Newest comment of each kind not from you:
  ```bash
  ME=$(gh api user --jq .login)
  gh api "repos/<repo>/pulls/<number>/comments" --paginate \
    --jq "map(select(.user.login!=\"$ME\")) | map(.id) | max // 0"    # lastInlineCommentId
  gh api "repos/<repo>/issues/<number>/comments" --paginate \
    --jq "map(select(.user.login!=\"$ME\")) | map(.id) | max // 0"    # lastIssueCommentId
  ```

## Watcher

`watch.sh` in this skill directory polls the PR with no output, and exits with one line only when the agent must act. Start it with Bash `run_in_background: true`:

```bash
~/.claude/skills/pr-steward/watch.sh ~/.claude/pr-steward/<key>.json
```

Store the returned task id in `taskId`.

- It waits `min` minutes between polls. If nothing changes, it doubles the wait up to `max`: 1, 2, 4, 8, then 10 minutes. A new commit or a check change resets it to `min`.
- A new commit or a check change updates `headSha` and `checksSig` in the state file, with no exit and no output.
- It skips a failed poll silently, and exits with `ERROR` after 6 failures in a row.
- It exits on a failure or a conflict only once for each head commit, because it compares with `failedSig` and `dirtyHead`.

## Examples

- `/pr-steward` — watch the current branch's PR.
- `/pr-steward 1234` — watch PR 1234.
- `/pr-steward --max 15 https://github.com/acme/widgets/pull/1234` — watch, cap at 15 minutes.
- `/pr-steward stop 1234` — stop watching PR 1234.

## Retry

Say **"retry"** to restart the watch. Stop the current watcher first (Phase C), then start again (Phase A) with fresh signals.
