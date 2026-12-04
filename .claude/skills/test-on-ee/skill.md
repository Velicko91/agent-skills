---
name: test-on-ee
description: Tests a PR's change on its own ephemeral environment end to end - labels the PR, waits until it is Ready, tests the eph-<n> URLs, debugs failures via vcluster, and can tear it down. Use for "/test-on-ee <pr>" or "test this PR on an ephemeral env".
user-invocable: true
allowed-tools: Read, Write, Edit, Glob, Grep, Skill, Bash(gh *), Bash(curl *), Bash(grpcurl *), Bash(jq *), Bash(python3 *), Bash(git *), Bash(kubectl *), Bash(vcluster *), Bash(gcloud *), Bash(brew install vcluster), Bash(mkdir *), Bash(chmod *), Bash(date *), Bash(cat *), Bash(rm /tmp/test-on-ee/*), mcp__linear__get_issue, mcp__plugin_slack_slack__slack_search_public_and_private, mcp__plugin_slack_slack__slack_read_thread
---

# Test on EE

Take a pull request through its own ephemeral environment (EE): a throwaway copy of dev that runs the PR's code. Label the PR, wait until the environment is Ready, test the change against its URLs, debug failures, and tear it down.

## Hard rules

- An EE is a throwaway copy of dev, so a write is SAFE and expected. Show the plan, but do not gate writes the way `/test-on-dev` does.
- ALWAYS send a test call only to a host that matches the environment's own URL (`eph-<n>-*` on the EE domain). If a URL or a kubectl context is not this environment, STOP and say which one, because a call to dev or prod can change real data.
- Creating an EE uses one of the user's `max_per_user` slots and takes about `provision_minutes` minutes. Starting the skill is the user's consent to create one, so add the label without a question.
- NEVER press the Slack confirm button. The owner presses "Create it". The skill only waits for the Ready message.
- NEVER change a feature flag or a shared secret. Use the bot's `secret` slash commands, listed in `guide_url`, for a value in this environment only.
- NEVER print a token, a password, or another secret. Refer to it by its variable or file name.
- Run `vcluster disconnect` at the end of the run, also after a failure, to restore the `kubectl` context.
- NEVER copy a value from `config.local.json` into `skill.md`, because `skill.md` is public.
- Write a phase marker when each phase starts, as `~/.claude/skills/phase-markers/skill.md` says. The ID is the `⟨ph:…⟩` on the phase heading.

## Local configuration

Read `config.local.json` in this skill directory for the EE settings: `label`, `attach_label_prefix`, `url_template`, `cluster`, `region`, `gcp_project`, `deployments_repo`, `slack_bot`, `support_tag`, `max_per_user`, `provision_minutes`, and `guide_url`. If it is missing, copy `config.example.json` to it and ask the user for the real values. NEVER guess a host, a project, or a label.

The how-to guide is at `guide_url`. Read it when a step here is not enough.

## Arguments

```
/test-on-ee <pr> [<criteria | file | ticket-id>] [--service <name>] [--via mcp|rest|gql|grpc] [--keep] [--evidence]
```

| Argument | Required | Meaning |
|---|---|---|
| `<pr>` | yes | The PR number or URL. Its repo must be a supported service. Default with no value: the PR of the current branch. |
| `<criteria>` | no | The acceptance criteria as text, a file path, or a ticket ID such as `PROJ-1234`. With none, test the branch diff and the service's main flows. |
| `--service <name>` | no | The service to test, matching a `test-on-dev` service file. Default: the service of the PR's repo. |
| `--via <protocol>` | no | Run every test through this protocol. |
| `--keep` | no | Skip the teardown question. Leave the environment up. |
| `--evidence` | no | After the run, make a PNG of the calls with `/make-curl-png`. |

## Test assets

Reuse `/test-on-dev`'s files, so an EE does not duplicate them:

- Call patterns per protocol: `~/.claude/skills/test-on-dev/protocols.md`.
- Endpoints, tokens, test data, main flows, known problems: `~/.claude/skills/test-on-dev/services/<service>.local.md`.

Use the same endpoints and tokens, but swap the host for the environment's URL (Phase 3). If the service has no file, copy `~/.claude/skills/test-on-dev/services/TEMPLATE.example.md` and ask the user for the endpoints. STOP and WAIT.

## Workflow

### Phase 0 — Load config and the PR ⟨ph:0e11a7c3⟩

1. Read `config.local.json`.
2. Resolve the PR: the argument, or `gh pr view --json number,url,headRefName,labels,state` for the current branch. Show `🔗 PR #<n> — <title>`.
3. Pick the service: `--service`, else the service file whose name matches the PR's repo.

### Phase 1 — Ensure the environment ⟨ph:9c4b21da⟩

1. Read the PR labels. Decide the state:
   - The `label` is already present: an environment exists or is being made. Go to step 3.
   - No `label`: this run must create one.
2. Add the label at once: `gh pr edit <n> --add-label <label>`. Then show: `Creating an EE uses 1 of your <max_per_user> environments and takes ~<provision_minutes> min.` Tell the user that the Slack bot now DMs them to confirm, and that they must press **Create it**.
3. Find `eph-<n>`: search the `slack_bot` DMs for the PR URL and `eph-` with `slack_search_public_and_private`, and read the "being created" or "Ready" message. If you cannot find it, ask the user for the environment name. STOP and WAIT.
4. Wait for Ready: look for the bot's "Ready" message for this environment. Ready means a test business was created end to end.
   - If it is Ready, go to Phase 2.
   - If not, tell the user it takes about `provision_minutes` minutes, and to say "ready" when the Ready DM arrives, or re-run with the environment name. STOP and WAIT.
   - If the bot sent "Not healthy" or "refused", show the reason. An EE is only as healthy as dev, so say to check dev first, and point to `support_tag` for help.

### Phase 2 — Show URLs and health ⟨ph:4f7d8e02⟩

1. When the environment is Ready, build its URLs from `url_template` (fill `<n>` and the service name) and print them, so the user can open or call them at once:

   ```
   ## eph-<n> is ready - test URLs

   | Service | URL |
   |---|---|
   | app | https://eph-<n>-app.<domain> |
   | <service under test> | https://eph-<n>-<service>.<domain> |

   Any other service follows the same pattern: https://eph-<n>-<service>.<domain>
   ```

   List the `app` service, the service under test, and the service of each attached PR. For the full list of supported services, see `guide_url`.
2. Health-check the service URL. If it fails, go to Phase 5 to read why before you plan tests.

### Phase 3 — Plan the tests ⟨ph:1a6c93bb⟩

Read `protocols.md` and the service file. Read the criteria: a ticket ID through `~/.claude/skills/tracker/skill.md`, a file path, or the text. With none, or the main flows, read the branch diff (`gh pr diff <n>`) and test what it changes plus its edge cases: empty input, a missing field, a wrong type, no permission, a repeated call.

Write one test per criterion with concrete values, each targeting this environment's URL. Add the service's mandatory tests.

```
## Test plan - <service> on eph-<n>

| # | Test | Protocol | Call | Expect |
|---|------|----------|------|--------|
| M1 | Health | REST | GET https://eph-<n>-<service>.<domain>/health | 200 |
| T1 | <criterion 1> | GQL | mutation createThing(...) | thing returned, status ACTIVE |

Needs: <tokens or accounts, and where each comes from>
```

# --- CHECKPOINT --- Show the plan. STOP and WAIT for a yes. If the user changes the plan, show it again.

### Phase 4 — Run the tests ⟨ph:7b20c5e9⟩

1. Make the run folder: `mkdir -p /tmp/test-on-ee/eph-<n>-<YYYYMMDD-HHMM>`.
2. For each token, run the command from the service file. Write it to `<run folder>/.token-<name>`, then `chmod 600`. If there is none, ask the user. STOP and WAIT.
3. Run the tests in order. Read each token from its file in the command. Save each response to `<run folder>/<test #>.json`.
4. Compare each response with "Expect". A test passes only when each expected part is true.
5. If a test fails, go to Phase 5 for that call, then continue.

### Phase 5 — Debug a failure ⟨ph:c3e0f4a1⟩

1. Connect to the environment's cluster, once per run:
   ```bash
   gcloud container clusters get-credentials <cluster> --region <region> --project <gcp_project>
   vcluster connect eph-<n>-vcluster -n eph-<n>
   ```
2. Read the logs and state of the failing call: `kubectl logs -n <namespace> <pod>` and `kubectl get pods -A`.
3. An EE is built from dev, so a service that fails to come up on dev fails here too. If a pod never gets Ready, check dev first before you treat it as a bug in the PR.
4. If the failure is a known problem in the service file, mark the test `blocked`, not `fail`.

### Phase 6 — Report and tear down ⟨ph:a85df260⟩

Give the result first:

```
## <service> on eph-<n> - <passed>/<total> passed

| # | Test | Result | Evidence |
|---|------|--------|----------|
| T1 | <criterion> | ✅ pass | 200, status ACTIVE |
| T2 | <edge case> | ❌ fail | expected NOT_FOUND, got INTERNAL - log: "<error line>" |

Environment: eph-<n> (<url>)   Responses: <run folder>
```

Then:
1. `vcluster disconnect`. Delete each token file: `rm /tmp/test-on-ee/<run>/.token-*`.
2. If `--evidence`, run `/make-curl-png` with the calls. Use the token variable, never the token.
3. If the run taught something new (a token command, an endpoint, a known problem), show it as a diff of the service file and ask to save it. STOP and WAIT.
4. Teardown, unless `--keep`: ask "Tear down eph-<n> now?" After a yes, remove the label: `gh pr edit <n> --remove-label <label>`. Tell the user the bot schedules deletion and gives 5 minutes to re-add the label. Closing or merging the PR also destroys it.

## Several services in one environment

If the change spans more than one repo, keep the PRs in one environment. Create the first with `/test-on-ee <pr>`, note its `eph-<n>`, then add `<attach_label_prefix>eph-<n>` to each other PR (for example `ephemeral-attach:eph-3`). Only the owner and collaborators can attach, one PR per repo. Removing the attach label takes a PR back out.

## Examples

- `/test-on-ee 774` - full lifecycle for PR 774: label, wait for Ready, test the branch diff, offer teardown.
- `/test-on-ee https://github.com/acme/widgets/pull/774 PROJ-1234` - test the ticket's acceptance criteria.
- `/test-on-ee 774 --via grpc --keep` - gRPC only, and leave the environment up.
- `/test-on-ee 774 "a refund over the balance returns 422" --evidence` - one criterion, with a PNG for the PR.

## Retry

If the user says "retry", reuse no response and no token. Read `config.local.json`, the PR, and the criteria again, and start from Phase 0. Do not create a second environment if one already exists for the PR.
