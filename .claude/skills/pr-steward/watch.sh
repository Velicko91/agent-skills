#!/bin/bash
# Polls one pull request with no output, and exits with one line only when the agent must act.
# Run it with Bash run_in_background: the agent wakes only when it exits.
#
# Usage: watch.sh <state-file>
#   The state file (JSON) gives repo, pr, min, max, headSha, checksSig, lastInlineCommentId,
#   lastIssueCommentId, failedSig and dirtyHead. The script updates headSha and checksSig as it goes.
#
# Exit line (one of):
#   MERGED | CLOSED
#   FAILED <check names>          a check failed, and failedSig in the state file differs
#   CONFLICT <head sha>           mergeStateStatus is DIRTY, and dirtyHead differs
#   COMMENT inline|issue <id>     a new comment from someone else
#   ERROR <reason>                6 failed polls in a row, or a bad state file
#
# Quiet changes (new commits, running or finished checks) update the state file, reset the
# interval to min, and do not exit. The interval doubles to max while nothing changes.
set -u
STATE="$1"
[ -f "$STATE" ] || { echo "ERROR state file not found: $STATE"; exit 0; }
get() { jq -r ".$1 // empty" "$STATE"; }
num() { v=$(get "$1"); echo "${v:-0}"; }
put() { tmp=$(mktemp) && jq --arg v "$2" ".$1 = \$v" "$STATE" > "$tmp" && mv "$tmp" "$STATE"; }
REPO=$(get repo) PR=$(get pr) MIN=$(get min) MAX=$(get max)
[ -n "$REPO" ] && [ -n "$PR" ] || { echo "ERROR state file has no repo or pr"; exit 0; }
MIN=${MIN:-1} MAX=${MAX:-10}
ME=$(gh api user --jq .login 2>/dev/null)
FAILED_RE='FAILURE|TIMED_OUT|CANCELLED|ACTION_REQUIRED|STARTUP_FAILURE|ERROR'
interval=$MIN errors=0

while true; do
  sleep $((interval * 60))
  if ! pr=$(gh pr view "$PR" -R "$REPO" --json state,mergeStateStatus,headRefOid,statusCheckRollup 2>/dev/null); then
    errors=$((errors + 1)); [ "$errors" -ge 6 ] && { echo "ERROR gh pr view failed 6 times in a row"; exit 0; }
    continue
  fi
  inline=$(gh api "repos/$REPO/pulls/$PR/comments" --paginate \
    --jq "map(select(.user.login!=\"$ME\")) | map(.id) | max // 0" 2>/dev/null) || inline=""
  issue=$(gh api "repos/$REPO/issues/$PR/comments" --paginate \
    --jq "map(select(.user.login!=\"$ME\")) | map(.id) | max // 0" 2>/dev/null) || issue=""
  if [ -z "$inline" ] || [ -z "$issue" ]; then
    errors=$((errors + 1)); [ "$errors" -ge 6 ] && { echo "ERROR comment polls failed 6 times in a row"; exit 0; }
    continue
  fi
  errors=0

  state=$(jq -r .state <<<"$pr")
  case "$state" in MERGED|CLOSED) echo "$state"; exit 0 ;; esac

  if [ "$inline" -gt "$(num lastInlineCommentId)" ]; then echo "COMMENT inline $inline"; exit 0; fi
  if [ "$issue" -gt "$(num lastIssueCommentId)" ]; then echo "COMMENT issue $issue"; exit 0; fi

  head=$(jq -r .headRefOid <<<"$pr")
  if [ "$(jq -r .mergeStateStatus <<<"$pr")" = DIRTY ] && [ "$head" != "$(get dirtyHead)" ]; then
    echo "CONFLICT $head"; exit 0
  fi

  failed=$(jq -r --arg re "$FAILED_RE" '[.statusCheckRollup[] | select((.conclusion // .state // "") | test($re)) | .name] | sort | join(",")' <<<"$pr")
  if [ -n "$failed" ] && [ "$head:$failed" != "$(get failedSig)" ]; then
    echo "FAILED $failed"; exit 0
  fi

  sig=$(jq -r '[.statusCheckRollup[] | "\(.name):\(.status // .state):\(.conclusion // "")"] | sort | join(",")' <<<"$pr" | shasum | cut -c1-12)
  if [ "$head" != "$(get headSha)" ] || [ "$sig" != "$(get checksSig)" ]; then
    put headSha "$head"; put checksSig "$sig"; interval=$MIN
  else
    interval=$((interval * 2)); [ "$interval" -gt "$MAX" ] && interval=$MAX
  fi
done
