# Evidence-based approval

**Status: accepted by the owner on 2026-12-19,** with the
recommendations of section 10. It was written for lean-c-iot-client and
tiny-test-harness, the two projects that "both" means below; lean-iot-gateway,
lean-iot-cloud-demo and tls-handshake-lab follow it too.
It comes into force phase by phase (section 11);
until a phase is in place, each project's maintaining.md
([lean-c-iot-client](https://github.com/mmikki/lean-c-iot-client/blob/main/docs/maintaining.md),
[tiny-test-harness](https://github.com/mmikki/tiny-test-harness/blob/main/docs/maintaining.md))
stays the process for what that phase covers. It was written in
lean-c-iot-client, and moved here on 2026-12-20 with the tools it shares.

## 1. The problem

An AI agent now writes, tests and documents most changes. It works fast,
and it works well enough that reading every line stops being practical.
That is exactly how direction drifts: each change is reasonable, nobody
reads the sum, and months later the project is something nobody decided.

Today the guard is the owner's approval in a chat. It works, but:

- **It leaves no record** outside the conversation. Nothing in git or
  GitHub shows who approved what, or what they saw.
- **It isn't bound to anything.** "Commit and push" approves whatever the
  agent commits next, not a reviewed state.
- **The agent can act alone.** It works with the owner's own GitHub token,
  which is an admin: it could push to main, tag, change the rules. Only
  its instructions stop it.
- **The evidence is prose.** The owner reads the agent's own account of
  its work. The agent decides what to mention.
- **It needs a computer,** or at least a long chat on one.

The aim: the owner decides everything that matters, on a phone, from
evidence the agent can't shape, and does nothing mechanical. **The
approval counts, not the button.** Merging, tagging and publishing follow
from the approval by themselves.

## 2. Principles

1. **An approval is a record, bound to an exact state.** It names the
   commit it approves. A later push makes it void.
2. **Evidence is deterministic first.** Scripts compute what changed; the
   agent's explanation comes second, and a check makes sure it addresses
   every flag the scripts raised. The agent can explain, never omit.
3. **The agent can't judge its own change by its own rules.** The
   evidence for a pull request is computed with the scripts of the base
   branch, not the pull request's. A change to the evidence scripts or the
   gates is itself a flag, and takes effect only once approved.
4. **The agent can't approve, or merge past the rules.** GitHub enforces
   that: the agent works under its own identity, without admin rights,
   and the rules bind the owner's account too. The owner's admin token
   stays within the agent's reach for the rare task that needs it, behind
   a prompt to the owner, and every use of it is logged (section 13).
5. **Drift is measured against intent.** Every change names the approved
   plan it carries out. What it touches beyond that plan is flagged.
6. **A weakened gate is always red.** A test removed or skipped, a
   coverage floor lowered, a warning suppressed, a check taken out of CI:
   each is shown, whatever else the change does.
7. **Every approval leaves the owner with less to read, not more.** One
   card on top says whether there is anything to look at; details fold
   away below it.

## 3. Roles and identities

| Who | Can | Can't |
|---|---|---|
| **Owner** (mmikki) | Approve or ask for changes, on GitHub's mobile app or site. Change the rules. | Nothing is asked of them besides reading and approving. |
| **Agent** (its own GitHub account, Write role) | Push branches, open pull requests, turn on auto-merge, answer review comments, re-run CI, manage issues. With the owner's token, behind a prompt to the owner each time: admin tasks (section 13.3). | Approve, push to main, merge past the rules. Approve or merge with the owner's token: refused by the harness, and by its instructions. |
| **GitHub Actions** | Run the checks, compute the evidence, merge an approved pull request (auto-merge), tag and publish an approved release. | Act on a pull request nobody approved. |

**Why the agent needs its own account:** GitHub doesn't let anyone
approve their own pull request. As long as the agent works as the owner,
the owner can't use GitHub's review, which is the one approval that is
recorded, bound to a commit and enforced. tiny-test-harness's pull
requests today are opened and merged by the same account with no review.

Two ways to give the agent an identity (question A, section 10; the
machine user was chosen):

- **A machine user** (allowed by GitHub's terms, one per person), invited
  as a collaborator with the Write role on both repositories, with a token
  that expires. Simple to set up; `gh` and git use it as they use any
  account. Fine-grained tokens can't be used where the account is only a
  collaborator, which leaves a classic token with the `repo` scope: broad
  in kind, but the account can reach only these two repositories.
- **A GitHub App** installed on both repositories, with contents and pull
  request write permission, minting tokens that last an hour. Safer, more
  setup: the agent needs a small script to get each token.

## 4. The flow of a change

```mermaid
sequenceDiagram
    participant O as Owner (phone)
    participant A as Agent
    participant G as GitHub
    O->>A: approves a plan (in a plan PR or a section)
    A->>G: branch, commits, pull request with "Intent:"
    G->>G: checks; evidence from main's scripts
    G->>O: notification: the card
    O->>G: Approve (or comments)
    G->>G: auto-merge (squash) once approved and green
```

1. **Intent.** A change starts from a plan the owner approved, as today:
   a section of api-design.md, a roadmap item, an issue. Bigger plans
   come as a pull request of their own, approved like any other, so the
   approval is recorded. Each plan says which areas it expects to touch
   (section 6.6).
2. **Work.** The agent works on a branch, runs the checks locally, and
   opens a pull request. Its description begins with `Intent:` and the
   plan's reference, and ends with its explanation (section 7) and the
   judgement calls it made without asking.
3. **Evidence.** A workflow computes the evidence pack for the head commit
   and keeps it as one comment on the pull request, replaced at each
   push, and as the job's summary and a JSON artifact.
4. **Approval.** The agent requests the owner's review, which is what
   notifies them and lists the pull request among the review requests of
   GitHub's mobile app (a pull request by another account shows there
   only so). The owner reads the card and approves, or comments. A comment goes back to the agent, which pushes
   again; the push voids any approval.
5. **Merge.** The agent turned on auto-merge when it opened the pull
   request. GitHub squashes it into main once it is approved and every
   required check is green. Nobody presses merge.

**The ruleset on main** that makes this hold, in both repositories:

- a pull request is required, with one approval;
- a push dismisses an approval, and the last push must be approved by
  someone other than its pusher;
- the required checks include the evidence job;
- squash merges only, linear history, no deletion, no force push;
- no one on the bypass list.

The owner, as admin, can still change the ruleset: that is a human act,
and the next evidence pack shows it (section 6.4).

## 5. The flow of a release

1. **The release pull request.** The agent opens it as today's release
   commit: the version, the CHANGELOG section, the figures. Its evidence
   pack covers the whole release, from the last tag to the pull request's
   head, and adds the direction review (section 6.6) and the trends.
2. **The approval** is the same as for any change, on the same card.
3. **After the merge,** a release workflow on main sees that the version
   changed. It runs every gate, nightly ones included. Only if they pass,
   and only if the merged tree is the tree that was approved, it tags
   `vX.Y.Z`, creates the GitHub release with the CHANGELOG section as its
   notes, and attaches the evidence pack (Markdown and JSON). The release
   then carries a permanent record of what the owner approved.
4. **If a gate fails,** nothing is published. The agent reports, fixes in
   a new pull request, and the release pull request's successor goes
   through approval again.

A tag ruleset lets only the release workflow create `v*` tags. Actions'
own token can't be a ruleset's bypass actor (checked on 2026-12-19: the
bypass list takes roles, teams, users, GitHub Apps and deploy keys), so
the workflow pushes the tag with a deploy key kept as an Actions secret,
or with a GitHub App's token; phase 5 chooses.

One approval per release is the proposal. The alternative, a second
approval after the post-merge gates through a protected environment, is
question B.

## 6. The evidence pack

Computed by scripts, in this order on the phone. Each section has a light:
green (nothing to look at), amber (look), red (decide).

### 6.0 The card

The first screen, and often the only one needed:

```
Intent: api-design 33 (cloud-interop Q7)        risk: normal
Areas: core ▲ reg ▲ tests ▲ docs ▲
🟢 contract   🟢 boundaries   🟡 security   🟢 gates
🟢 verified 14/14 steps        blind spots: 2
Outside the plan: none            AI explanation covers 3/3 flags
```

Risk is computed: **low** (documents and tests only, no gate weakened),
**normal**, **high** (a breaking contract change, a security area, a
gate weakened), **process** (the gates, the evidence scripts, the
workflows, the rulesets). Every tier needs the owner's approval; the
tier tells them how closely to read.

### 6.1 The change map

- **A Mermaid diagram of the areas** the change touches, and of new or
  removed edges between them (section 6.3). Small: areas, not files.
- **A churn table per area:** files, lines added and removed, and markers
  for what is sensitive: identity and TLS, stored formats, configuration,
  the contract, CI and process.
- **The area map is a file in each repository,** paths to areas. A path
  in no area is itself a flag.

| | lean-c-iot-client | tiny-test-harness |
|---|---|---|
| Areas | core, each module (reg, recon, fwd), PAL Linux, PAL FreeRTOS, TLS and identity, reference app, firmware, tests by kind, docs, contract (`api/`), scripts, pins and patches | each module group (mqtt, proxy, pki, pkcs11, tpm, journal, reports, plugin, device and logs), examples, tests, docs, packaging |

### 6.2 The contract delta

The public API as each project's maintaining.md defines it,
extracted and compared, old against new. Each item: added, changed or
removed, and breaking or not.

| lean-c-iot-client | tiny-test-harness |
|---|---|
| `include/iotc/`: functions, types, struct fields and sizes, enums, macros, from clang's AST | The Python API: `griffe check` reports breaking changes |
| `iotc_config.h`'s settings and their defaults (a default may change; it is listed) | The journal schema version and its record vocabulary |
| The AsyncAPI documents and their schemas: properties, required, enums, types | The pytest plugin: fixtures, options, environment variables |
| The log events and the compact log's numbers | The command-line tools' arguments |
| The forwarder's local file schema; the stored record formats | |

**A breaking item with no "Breaking" entry in the CHANGELOG fails the
check,** as does a schema change with no example that uses it.

### 6.3 The boundary delta

- **Which areas reach which:** the include graph (C) or import graph
  (Python), between areas. A new edge is amber; one that crosses a layer
  rule (the core reaching into a PAL's internals, a module bypassing the
  module interface) is red.
- **New outside dependencies:** pins and patches in `scripts/fetch.sh`,
  packages in `pyproject.toml`, container images, GitHub actions.
- **New ways in or out:** environment variables read, build options and
  presets, files the code writes, ports, subprocesses, network endpoints
  in tests.

### 6.4 The security delta

- **Sensitive areas touched**, by the area map: TLS and its verification,
  identity and PKCS#11, everything that parses what the network sends
  (MQTT, JSON, CBOR), the licence verifier, the cloud guide's policies
  (CLOUD-7), the requirements marked SEC.
- **A parser changed but its fuzz target not run** long enough: red.
- **Known vulnerabilities** in pinned versions: OSV for the Python
  dependencies; the advisories of coreMQTT and Mbed TLS (SECURITY.md
  lists them) for the C pins.
- **A secret scanner** (gitleaks) over the diff.
- **The workflows' own risk:** wider token permissions, an action not
  pinned by commit, a new trigger such as `pull_request_target`.
- **The gate log** (principle 6): tests removed, skipped or marked to
  fail; coverage floors lowered; suppressions added (cppcheck, clang-tidy,
  `noqa`, `type: ignore`); sanitizer or warning flags removed; steps
  removed from `check.sh` or CI; a ruleset or setting changed.

### 6.5 Verification and blind spots

- **The gates:** each step of `check.sh` (and the harness's own), its
  result and its log.
- **Changed lines no test runs,** from the coverage data, listed by file.
- **What CI can't test,** a list kept in each repository and shown when a
  change touches its area: real hardware (TEST-3), AWS IoT Core
  (milestone 3), a real TPM or secure element, timing on a device.
- **Known flakes** in what ran, with their history.
- **Confidence and blind spots:** the deterministic part above, then the
  agent's own: what it couldn't check, what it assumed.

### 6.6 Direction (the drift review)

The section that keeps the owner aware of where the project goes. Short
for a change; full for a release.

- **Intent trace:** each commit's plan. Commits with none are listed.
- **Outside the plan:** the areas touched that the plan didn't name.
- **Requirements:** status changes, changed text, new requirements, and
  requirements whose evidence tests changed.
- **Decisions:** owner decisions recorded since the last release, so a
  decision can't be reinterpreted quietly.
- **Trends, at a release:** code size against MEM-1 and MEM-2, tests,
  coverage, open questions, lines per area, dependencies, across the last
  releases. MEM-2's growth release by release is the kind of drift this
  is for.
- **The open list:** what was added to it and what was closed.

## 7. The agent's explanation

- **Written by the agent that made the change,** in the pull request's
  description, under its own heading, marked as the agent's. Not by an
  AI call in CI: that needs no API key in CI, costs nothing more, and the
  author answers for it.
- **It must name every amber and red flag** by its ID and say why. A check
  fails the pull request if one is missing. It may not argue a flag away;
  only the owner decides.
- **It lists the judgement calls** the agent made without asking.
- **A second opinion,** for high and process tiers: an independent review
  in a fresh session (`/code-review`), its findings added to the pack. An
  author explaining its own work tends to defend it.

## 8. Keeping the approvals meaningful

Fast agents produce many pull requests, and the real failure mode is the
owner approving without reading. Against it:

- **Risk tiers** (6.0) say where to look.
- **A limit on open pull requests** (say three): the agent waits rather
  than piling up work, so nothing ships faster than the owner reads.
- **Small steps,** one plan section each, as today.
- **A digest** once a week, as an issue: what merged, the direction
  section across those changes, and anything amber the owner approved.

## 9. Shared and per project

The machinery is the same in both repositories: the card, the flags, the
explanation check, the workflows. What differs is a small adapter per
project: the area map, the contract extractors, the layer rules, the
sensitive areas, the list of what CI can't test.

The shared part lives in this repository, dev-process (question C).
Each project uses it **pinned to a full commit,** as GitHub Actions use
an action (`uses: mmikki/dev-process/settings/compare@<commit>`): the
code that runs is fixed by its commit as a copy would be, and moves only
by a pull request in the project, approved like any other, which shows
what changed between the two commits. The agent opens those pull
requests after a change here. What a copy would add is independence from this repository
being there at all: if it went, a project's jobs that use it fail, and
fail red, never green; the watcher's issue step runs in the project's
own workflow, so a failure still reaches the owner.

(The first version of this section proposed copying the shared part
into each project, to keep each gate free of code outside it. A pinned
commit gives the same fixed code without keeping copies in step; the
owner agreed to it on 2026-12-20, with this repository.)

## 10. Decisions

**Decided by the owner on 2026-12-19:** the recommendation of each, A
to D.


- **A. The agent's identity:** a machine user (simpler) or a GitHub App
  (short-lived tokens, more setup)? **Decided:** the machine user to
  start, the App if it proves worth it.
- **B. One approval per release, or two?** One: the release pull request
  is approved, and the release follows if every gate passes. Two: a
  second approval after the post-merge gates, through a protected
  environment. **Decided:** one; a failed gate already stops it.
- **C. Where the shared part lives:** in tiny-test-harness, in
  lean-c-iot-client, or in a third, small repository? **Decided:** a third, as
  neither project should carry the other's process: this one,
  dev-process, made on 2026-12-20.
- **D. Red items: approve, or approve and acknowledge?** The approval
  could have to name the red items ("ack S2, G1"), so none passes
  unread. **Decided:** only for the process tier.

## 11. Rollout

1. **Identities and rules:** the agent's account, the rulesets on main,
   auto-merge allowed. lean-c-iot-client moves from commits on main to
   pull requests, as tiny-test-harness already works.
2. **A first pack on tiny-test-harness:** the card, the churn table, the
   intent check, verification. Check on the owner's phone how GitHub's
   mobile app shows it: Mermaid, folded sections and tables may not render
   there as on the site (unverified).
3. **The contract delta and the gate log,** in both.
4. **The boundary and security deltas.**
5. **Release automation and the trends,** first on a patch release.

Each phase is a plan of its own, approved before it is built.

## 12. What it doesn't solve

- **A compromised owner account** approves anything. Two-factor
  authentication with a security key is the guard.
- **The owner's token within the agent's reach** could approve a pull
  request as the owner. Only the harness's rules and the agent's
  instructions stop it, and only the logs would show it (section 13.1).
  The owner accepted that on 2026-12-19, for the admin tasks it keeps
  possible.
- **The evidence reports what scripts can see.** A change that does the
  wrong thing within the plan, in the right area, with tests, passes
  every light. Only reading catches it: the explanation and the second
  opinion help, the tiers say where to read.
- **The agent still writes the plans** it later carries out. The plan's
  approval is where direction is set; it deserves the closest reading.

## 13. Phase 1: identities and rules

The plan of rollout phase 1, for the owner's approval.

### 13.1 Option 2: the agent's account, the owner's token behind a prompt

**Decided by the owner on 2026-12-19,** among four options:

1. One identity, as today: approval in chat, on instructions and logs
   alone. Nothing could show the owner approved.
2. **The agent's account by default, the owner's token behind a prompt
   (chosen).**
3. The agent's account only, the owner's credentials off the machine: the
   owner would do each admin task by hand in a browser.
4. The agent in a container with only its own token: setup, editor
   friction, and the owner runs the admin commands.

A second account of the owner's own, for approving on the phone, is not
an option: GitHub's terms allow one free account per person, besides a
machine account that only runs a machine.

What separates the agent from the owner in option 2:

- **The approval:** the owner approves on the phone, as themselves; the
  agent's pull requests are its own account's, so the review is the
  owner's and GitHub enforces it.
- **The rules bind everyone:** with nobody on the bypass list, the
  owner's token and SSH key can't push to main or merge without an
  approval either. Getting past them means changing a ruleset.
- **The owner's token is apart:** in a `gh` configuration of its own,
  used only through a wrapper, `gh-owner`. Claude Code asks the owner
  before each use, showing the command; its rules refuse approving and
  merging with it outright.
- **The owner's token is kept in a file,** not the system keyring: `gh`
  keys its keyring entries by host and account, not by configuration, so
  any process of the same Linux user reads them, and no rule can name
  them. A file has a path the rules can name.
- **Every use is visible:** the wrapper logs each, the weekly digest
  lists them, and Claude Code's transcripts hold them too.
- **A changed rule is noticed:** a scheduled workflow compares the
  rulesets and settings with a file in the repository, and opens an issue
  when they differ, which reaches the owner's phone.

What it leaves to trust: the harness's rules match commands by their
text, so they stop mistakes, not an agent determined to get round them
(Claude Code's own documentation says so: the same program run another
way isn't matched); the agent's instructions stop that. Claude Code's
sandbox could make it a limit of the operating system, the owner's file
unreadable to every command but `gh-owner`; not verified, and kept for
later if the rules prove too weak. The owner accepted it, as the agent
keeps every admin task within reach.

The cost: day-to-day work runs under the agent's account, as before. An
admin task, rare (making a repository public, turning on vulnerability
reporting, a ruleset), waits for one confirmation. Claude Code's Remote Control forwards permission
prompts to the Claude app, with a push notification if "Push when
actions required" is on, by its documentation; to be tried before
relying on it.

### 13.2 What only the owner can do

1. **Create the machine user,** say `mmikki-agent`, with its own email
   (a `+agent` address works), two-factor authentication, and a profile
   that says it is an AI agent operated by mmikki.
2. **Invite it** to both repositories with the Write role; the agent
   accepts with its token.
3. **Make its token:** a classic token with the `repo` and `workflow`
   scopes, expiring in 90 days, with a calendar reminder. A fine-grained
   token can't be used where its account is only a collaborator (GitHub's
   documentation lists it among their limits). The classic token's scopes
   are broad in kind, but the account reaches only these two
   repositories.
4. **Move their own login,** in this order, as `gh auth logout` deletes
   the account's keyring entry for every configuration:
    1. `gh auth logout` in the default configuration, which removes the
       owner's token from the keyring;
    2. `GH_CONFIG_DIR=~/.config/gh-owner gh auth login --insecure-storage`,
       signed in on the phone or in a browser, so the token is kept in
       that directory's `hosts.yml`, readable by the Linux user only;
    3. `gh auth login --with-token` with the agent's token, in the
       default configuration.
5. **A security key** as their second factor, if not already
   (section 12).

### 13.3 What the agent sets up

**On the machine,** shown to the owner before it takes effect:

- **The wrapper** `~/.local/bin/gh-owner`: runs `gh` with the owner's
  configuration, and appends the time and the command to
  `~/.local/state/gh-owner.log`.
- **Claude Code's rules,** in the user's settings, as they apply to both
  repositories:
    - ask before: `gh-owner`;
    - refuse: `gh-owner pr review`, `gh-owner pr merge`, and approving
      with `gh-owner api` (`Bash(gh-owner api *reviews*)`); reading or
      changing the owner's configuration (`Read(~/.config/gh-owner/**)`,
      which also covers `cat` and the like), the wrapper, its log, and
      the settings themselves (`Edit(~/.claude/settings.json)`, though
      Claude Code already asks before writing under `.claude`).
    - a hook before each command, which refuses any that names the
      owner's configuration or sets `GH_CONFIG_DIR`, however written:
      the patterns match a command's start and words, the hook its whole
      text. It fails closed.
- **git over HTTPS** with the agent's token (`gh auth setup-git`), in
  both clones, so the agent's pushes are its own account's: GitHub would
  not let the owner approve a push made with the owner's SSH key.
- **The agent's memory:** it pushes branches and opens pull requests, no
  longer pushes to main; admin tasks go through `gh-owner`.

**With `gh-owner`,** the first uses of it, each confirmed:

- **Settings, both repositories:** auto-merge allowed; squash merges
  only, with the pull request's title and description as the message;
  branches deleted after merge.
- **A ruleset on main, both repositories,** replacing tiny-test-harness's
  "Protect main": a pull request with one approval; approvals dismissed
  by a push; the last push approved by someone other than its pusher;
  conversations resolved; squash only; linear history; no deletion, no
  force push; no bypass. Required checks: lean-c-iot-client's `check`
  and `emqx`; tiny-test-harness's seven present ones.

**In pull requests,** the first ones under the new rules, approved on
the phone:

- **The watcher:** a scheduled workflow and the expected rules and
  settings, in each repository; the comparison is this repository's
  action `settings/compare` ([settings/README.md](../settings/README.md)). Checked on 2026-12-19: a public
  repository's rulesets can be read by anyone, without their bypass
  lists; the merge settings need a token with contents write, which
  Actions' own token can have. Whether that token also sees the bypass
  lists is tried when the watcher is built; if not, the watcher shows
  them as unknown, and an empty list is checked by the owner once.
  **Tried on 2026-12-20,** on dev-process's first pull request: with
  `contents: read`, Actions' token sees the rulesets, the collaborators
  and vulnerability reporting, but neither the bypass lists nor the
  merge settings. The watcher stays read-only and names both as not
  checked: the ruleset already allows only squash merges of approved
  pull requests, so no merge setting can let a change through
  ([settings/README.md](../settings/README.md)).
- **The written rules:** `CONTRIBUTING.md` and maintaining.md, in both,
  say how a change and a release go now; each pull request begins with
  `Intent:`; at most three are open at a time. lean-c-iot-client gets a
  `CLAUDE.md` with them, so every session follows them.

The evidence job, the tag ruleset and the release workflow come in later
phases. Until then, a pull request's description and CI are the
evidence, and the agent tags an approved release as maintaining.md says.

### 13.4 Done when

- A pull request by the machine user, approved by the owner on the
  phone, merges by itself.
- The same pull request, unapproved, or pushed to after its approval,
  doesn't.
- A push to main is refused, by the agent's account and by the owner's.
- `gh-owner` asks before it runs, and logs; `gh-owner pr review` is
  refused.
- A changed setting makes the watcher open an issue.

### 13.5 The tests, on 2026-12-19 and 2026-12-20

Done on this plan's own pull request, lean-c-iot-client #1:

- **Settings and rulesets** applied through `gh-owner`, each after the
  owner's confirmation; tiny-test-harness's ruleset was updated in place,
  so its main was never unprotected.
- **A push to main by the agent's account was refused:** "Changes must be
  made through a pull request". Not tried with the owner's account: the
  ruleset has no bypass, so it binds the same way.
- **The agent's account can't change a ruleset:** writing the same
  ruleset back answered 404.
- **`gh-owner`** logged its uses, and the hook refused `gh-owner auth`.
- **The owner's approval didn't count while the owner was the last
  pusher:** the branch had been pushed with the owner's SSH key, before
  the clones moved to the agent's token, and GitHub kept the pull
  request at "review required" with the owner's approval on it. The rule
  that the last push be approved by someone else works as planned.
- **The rest,** after the agent's push of this section: the push
  dismisses the approval; unapproved, the pull request waits; approved
  on the phone, it merges by itself. Its merging is the last item.
- **The watcher** came in pull requests of its own, tested below.

What the test changed:

- **The agent requests the owner's review** on each pull request
  (section 4): without it, GitHub's Android app didn't list the pull
  request. `gh pr edit --add-reviewer` needs the `read:org` scope, which
  the agent's token leaves out, so the agent uses the REST API.
- **A deny rule was too broad:** `Bash(gh-owner api *merge*)` refused
  setting `allow_auto_merge`. The owner narrowed it, and its pair, to
  `pulls/*/merge` and `pulls/*/reviews`; the hook already covers both.
- **The hook reads all of a command's text,** a heredoc's included: a
  pull request's description that mentioned the owner's login was
  refused. The agent writes such text to a file instead; the hook stays
  as strict.
- **Found on the way, not caused by this change:** two system tests
  failed in CI, `test_a_clean_stop_sends_no_will` on EMQX and
  `test_sigterm_disconnects_and_exits_cleanly` on Mosquitto: the device
  logged its DISCONNECT sent, but the server never had it, and EMQX
  published the will. The cause was in tiny-test-harness, not the client:
  when the server was still sending to the device as it closed, writing
  to the device failed, and the harness's proxies closed both sides at
  once, dropping the device's last bytes unread (58 of them missing in
  the failing run's count). A script through the real `TcpProxy` lost
  them 29 times in 300. Fixed in tiny-test-harness 0.10.1 (its #28), the
  first change and release made under this process; the Containerfile
  uses it. It was most likely the flake of 0.4.0's release
  (lean-c-iot-client's api-design.md, section 32.12).

**The watcher, on 2026-12-20,** on dev-process, made for it that day
(its #1), and then in both projects (lean-c-iot-client #3,
tiny-test-harness #30), each approved on the phone and merged by itself:

- **What Actions' token sees,** on dev-process #1's first run: the
  rulesets, the collaborators and vulnerability reporting, but neither
  the bypass lists nor the merge settings. The watcher counted those as
  differences and failed, as it should with what it can't read; they are
  now allowed to be hidden, and named in each report as not checked
  (13.3).
- **A changed rule opens an issue:** through `gh-owner`, after the
  owner's confirmation, dev-process's ruleset was made stricter, a branch
  having to be up to date before it merges: a change that weakens
  nothing, even for the minutes of the test. The watcher, run by hand,
  failed, and opened an issue (dev-process #2) naming the one setting,
  expected and now, and mentioning the owner.
- **Run again, unchanged,** it added no comment.
- **Put back,** through `gh-owner`, the ruleset matched again; the
  watcher passed and closed the issue, "They match again".
- **It reached the owner's phone,** as a GitHub notification; the owner
  confirmed it.

What it changed:

- **A merge setting can't be the test:** switching off "delete branches"
  was the plan, but the watcher can't see it with Actions' token.
- **The hook refused reading `gh-owner`'s log** (`tail` on it), taking it
  for a change. The command was not reworded; the owner reads the log
  for now, and the hook stays as strict unless the owner widens it.
- **`gh pr edit` and `gh pr view`** need the `read:org` scope too, like
  `--add-reviewer`; the agent edits a pull request's description through
  the REST API.

Section 13.4 is met but for two items: a push to main with the owner's
account, refused by the ruleset as it has no bypass, but not tried; and
the owner's confirmations reaching the Claude app through Remote
Control, not tried yet.

## 14. Phase 2: the first evidence pack

The plan of rollout phase 2 (section 11), for the owner's approval. It
builds the first part of section 6's pack, on tiny-test-harness only:
the card, the change map without its diagram, the intent check, the
verification, and the check of the agent's explanation. The contract,
boundaries and security come in phases 3 and 4, and the card shows them
as not yet computed until then.

### 14.1 What the pack shows

**The card,** at the top of a single comment on the pull request:

```
Intent: docs/maintaining.md, section 5 (the 0.11.0 row)    risk: normal
Areas: proxy ▲ tests ▲ docs ▲          outside the plan: none
🟢 gates 8/8         ⚪ contract  ⚪ boundaries  ⚪ security
Flags: 1 amber, 0 red             explained: 1/1
```

Below the card, folded away:

- **The change map:** a table per area of the files, lines added and
  removed, and the area's markers: sensitive (TLS, PKCS#11, the TPM,
  what parses the network's data), process (the workflows, `check.sh`,
  the coverage floors, the evidence configuration), the public API.
  The Mermaid diagram of section 6.1 waits for the boundary delta of
  phase 4, which gives it its edges.
- **The intent:** the plan the description names, the areas it names,
  and each commit, by its message.
- **The verification:** each required check of the head commit, with
  its result; what CI can't test, when the change touches its area
  (real boards, arm64, a real TPM); and the blind spots the agent lists.
- **The flags,** each with an ID, a light and a line on why.

**The risk tier,** computed from the areas: **low** for documents only;
**normal**; **high** when a sensitive area is touched; **process** when
a process area is. Changes to tests count as normal, not low, until the
gate log of phase 3 can tell a test added from a test weakened.

**The flags of phase 2:**

| ID | Light | When |
|---|---|---|
| I1 | red | The description doesn't begin with `Intent:` |
| I2 | amber | The intent names no areas, so nothing can be outside the plan |
| I3 | amber | An area touched that the intent doesn't name |
| A1 | amber | A changed path in no area of the area map |
| P1 | amber | A process area touched (the tier is process) |
| S1 | amber | A sensitive area touched (the tier is high) |
| V1 | red | A required check failed |
| V2 | amber | A required check hasn't finished; the pack is computed again when it does |
| V3 | amber | The change touches an area CI can't test |
| E1 | red | The explanation doesn't name an amber or red flag |

### 14.2 What the agent writes

The description, as now, with two additions the pack reads:

```
Intent: <the plan>
Areas: proxy, tests, docs

... what changed, how it was checked ...

## Explanation

- I3: <why the change touches an area the plan didn't name>
- V3: <what was checked instead of a real board>

Blind spots: <what the agent couldn't check, or "none">
```

`Areas:` comes from the plan, which names the areas it expects to touch
(section 4). The explanation names every amber and red flag but E1,
whose rule is that the others are named. A flag can be explained,
never removed: only the owner's approval accepts it.

### 14.3 How it runs

- **In dev-process:** `evidence/pack.py`, which computes the pack from
  the base and head commits and the pull request's description, and
  writes the comment, the job summary and a JSON file; its unit tests;
  and an action, `evidence/compute`, as `settings/compare` is one.
  Python's standard library only, as the watcher.
- **In tiny-test-harness:** `.github/evidence.toml`, the adapter: the
  areas as paths, their markers, and what CI can't test. And
  `.github/workflows/evidence.yml`, which uses the action pinned to a
  commit.
- **Main's scripts, never the pull request's** (principle 3): the
  workflow runs on `workflow_run`, which takes the workflow, its pin and
  the adapter from main. A tiny workflow on `pull_request`,
  `evidence-trigger`, with no permissions and no steps of substance,
  runs at each push and each edit of the description; when it
  completes, and when CI completes, main's evidence workflow runs. The
  pull request's commits are read as data only, through the API; no code
  from them runs, so the job may safely write its comment and its commit
  status, and nothing else. A pull request that changes or removes the
  trigger stops only its own pack: `evidence` stays missing, which blocks
  it once the check is required. A change to the evidence, its adapter
  or its workflows is a process change (P1), and takes effect only once
  merged.
- **Where:** one comment on the pull request, edited in place rather
  than added, so a push doesn't notify the owner twice; the job's
  summary; the JSON as an artifact. The pack names the commit it was
  computed for.
- **A required check, `evidence`:** a commit status on the head commit.
  It fails on I1, and on E1, that is, on any flag, amber or red, the
  explanation doesn't name. It doesn't fail on flags explained: those
  are for the owner to read and decide. (A failed CI check, V1, stays
  red in CI's own required check whatever the explanation says.) Added to tiny-test-harness's ruleset
  through `gh-owner` once the trial (14.4) is done.

### 14.4 Testing it

1. **Unit tests in dev-process,** on made-up changes: each flag, each
   tier, an empty description, a path in no area, a huge diff.
2. **Calibration on tiny-test-harness's history:** the pack computed for
   its last ten merged pull requests (#20 to #30), run locally, so the
   area map and the tiers are adjusted before the first live one. Those
   that came before the process will show I1, as they should.
3. **The phone:** a pack on a real pull request, read in GitHub's Android
   app: whether the card's emoji, the tables and the folded sections show
   as on the site (section 11 left it unverified). The layout is changed
   until it reads well there.
4. **Advisory first:** the check runs on three pull requests before it
   becomes required.

### 14.5 Done when

- tiny-test-harness's pull requests get a pack, computed with main's
  scripts, that reads well on the phone.
- A missing `Intent:`, a failed check, and an unexplained flag each turn
  `evidence` red; explaining the flag turns it green.
- A pull request that changes the evidence's workflow is computed with
  main's version, and shows P1.
- `evidence` is a required check of tiny-test-harness's ruleset, and its
  watcher's file says so.

### 14.6 Questions for the owner

- **E. The trigger:** `pull_request_target`, or `workflow_run`.
  **Decided with the plan:** `pull_request_target`. **Changed on
  2026-12-20,** by the owner, to `workflow_run` after a trigger workflow
  without permissions (14.3): the first live run showed that GitHub
  blocks `pull_request_target` on public repositories by default, and
  allowing it takes an Actions policy that lists every event any
  workflow uses, and lifts the protection for all of them. With
  `workflow_run`, GitHub's protection stays, no admin step is needed,
  and main's workflow still computes the pack.
- **F. The description edited after approval:** an edit doesn't dismiss
  an approval on GitHub, and the squash takes the description as its
  message. The pack is computed again, and names the edit (it compares
  the time of the description's last edit with the approval's), but the
  approval stands. **Recommended:** accept it for now, with the agent's
  rule not to edit an approved description; the release workflow of
  phase 5 can compare the approved and the merged text.
- **G. Dependabot's pull requests,** which can't write an intent:
  **recommended:** the pack treats them as process-tier changes with
  the intent "a dependency update", and their own I1 doesn't apply.

### 14.7 Not in phase 2

The contract delta and the gate log (phase 3), the boundary and security
deltas and the diagram (phase 4), the trends and the release automation
(phase 5), the weekly digest (section 8), the second opinion for high
and process tiers (section 7), changed lines no test runs (section 6.5;
it needs CI's coverage data as an artifact, which phase 3 brings for the
gate log), lean-c-iot-client (once the pack works on tiny-test-harness).

### 14.8 The trial, on 2026-12-20

- **The calibration** on tiny-test-harness #20 to #30, run locally with
  the area map: every changed path in an area; release pull requests
  normal, the proxy and MQTT changes high, the workflow changes process.
  All would have failed, on I1 or E1, as none had an explanation.
- **`pull_request_target` was blocked** on the first live run (#32,
  `startup_failure`): GitHub blocks it on public repositories by
  default. Decision E changed to `workflow_run` after a trigger without
  permissions (dev-process #6).
- **A server error lost a pack:** #33's run got a 503 from the API and
  posted nothing, as it should when it can't compute. Reads are now
  tried again (dev-process #7).
- **Three packs ran, and passed, each as expected:** #32, documents
  only, low, no flags; #34, the workflows' pins, process, P1 explained,
  computed with main's version of the workflow it changed; #35, the
  Mosquitto reload, high, S1 explained. Each appeared within a minute
  from the trigger, with V2 while CI ran, and was edited in place to
  green when CI completed.
- **On the phone:** the owner read #32's pack in GitHub's Android app;
  the emoji, the folded sections and the tables read well.
- **Required:** `evidence` joined tiny-test-harness's ruleset through
  `gh-owner`, after the owner's confirmation, tied to GitHub Actions'
  app, so a status the agent posted with its own token wouldn't count;
  the watcher's file followed in #36.

Section 14.5 is met but for one part: a missing `Intent:`, a failed
check and an unexplained flag turning `evidence` red were shown by the
unit tests and the calibration, not yet by a live pull request; the
first that has one will show it.

## 15. Phase 3: the gate log and the contract delta

The plan of rollout phase 3 (section 11), for the owner's approval. It
adds two lights to the card that phase 2 left grey: **gates**, from
section 6.4's gate log (principle 6: a weakened gate is always red),
and **contract**, from section 6.2's contract delta. It brings
lean-c-iot-client under the pack. Boundaries and security stay grey
until phase 4.

### 15.1 The gate log

Computed from the change's diff and, where a line can't tell, from the
file before and after, read through the API as phase 2 reads
everything. Each flag is red; each names the file and the line.

| ID | When | tiny-test-harness | lean-c-iot-client |
|---|---|---|---|
| G1 | A test removed | a `def test_…` gone, a test file deleted | a `RUN_TEST(…)` or `void test_…` gone; a system test as tiny-test-harness |
| G2 | A test skipped, or marked to fail | `pytest.mark.skip`, `skipif`, `xfail`, `pytest.skip(` added | `TEST_IGNORE`, and pytest's as tiny-test-harness |
| G3 | A coverage floor lowered | `TARGET` or an `EXCEPTIONS` floor in `scripts/check_coverage.py` | a figure in `scripts/coverage_floors.txt` |
| G4 | A suppression added | `noqa`, `type: ignore`, `pragma: no cover`, a ruff ignore or a mypy setting relaxed in `pyproject.toml` | `cppcheck-suppress`, `NOLINT`, a `.clang-tidy` check disabled |
| G5 | A warning or sanitizer flag removed | — | `-Werror`, `-Wall`, `-Wextra`, `-fsanitize=…` gone from `CMakeLists.txt` or `CMakePresets.json` |
| G6 | A check removed | a step gone from `scripts/check.sh`, a job gone from a workflow, a required check gone from `.github/settings-expected.json` | the same |

The patterns are the adapter's, in `.github/evidence.toml`, beside the
areas: what each project calls a test, a floor or a suppression. A
pattern that a change touches is itself a process change (P1).

A gate made stronger (a floor raised, a test added) is listed under the
light, in green, with no flag: the owner sees the gates move both ways.

**As built** (evidence/README.md, "The gate log"): the rules are
`[[gates]]` entries, each a pattern whose matches weaken a gate when
removed, added or lowered. Two additions to the plan: a test renamed in
place (removed and added in the same block of changed lines, paired in
order) is listed as renamed, not red, where the rule allows it; and a watched file
whose diff GitHub doesn't give is flagged G7, amber, as not read.
Calibrated on tiny-test-harness #1 to #39: G2 in #12, G4 in #17, #18,
#20 and #22, G6 in #33 (the trigger `pull_request_target` removed), and
#13's renamed test listed as renamed. The pairing was first one to one;
lean-c-iot-client's 0.4.0 renamed two `RUN_TEST` lines in one block and
added a third, and showed two tests removed, so it pairs in order now.
Until decision D's acknowledgement
is built (15.4), a G flag needs the explanation, as the other flags do.

### 15.2 The contract delta

The public API as each project's maintaining.md defines it, extracted
from the files before and after the change, and compared. Each item:
added, changed or removed, and whether it breaks a user.

**tiny-test-harness** (its maintaining.md, section 1), with Python's
own `ast` module, which reads the source as text and runs none of it:

- the names in `__all__`, and for each public class and function its
  signature: parameters, their kinds and defaults; a parameter removed
  or made required breaks, one added with a default doesn't;
- `SCHEMA_VERSION` of the journal, and the record types the code emits;
- the plugin's options (`parser.addoption`) and the command line's
  arguments (`add_argument`).

**lean-c-iot-client** (its maintaining.md, section 1):

- `include/iotc/`: the declarations of functions, types, struct fields
  and enums, and the macros, read by a small parser of declarations,
  not a compiler; a change it can't read is flagged as such, not passed;
- `iotc_config.h`'s settings and their defaults;
- the schemas in `api/schemas/` and the AsyncAPI documents: properties,
  `required`, enums and types, compared as JSON;
- the log events of `docs/log-events.md`.

**The flags:**

| ID | Light | When |
|---|---|---|
| C1 | amber | The public API changed without breaking: something added |
| C2 | red | A breaking change, listed under "Breaking" in the CHANGELOG's Unreleased section |
| C3 | red | A breaking change with no "Breaking" entry; `evidence` fails whatever the explanation says (section 6.2) |
| C4 | amber | A public file changed in a way the extractor can't read |

**As built for Python** (evidence/README.md, "The contract delta"):
`evidence/contract.py`, with the adapter's `[contract.python]`. Two
additions to the plan: the files the change didn't touch are read at
the head when needed, so a method moved to a base class, a name
re-exported from another module, or a record type emitted elsewhere
isn't taken for removed; and a member whose base class can't be read
may be inherited, so it is listed, not counted as breaking.
Calibrated on tiny-test-harness #1 to #40: `TpmToken` in #20, the
schema's version 3 → 4 in #22, `Mosquitto.reload` and its two record
types in #35, all C1. One break: #10 made `Request.__init__` take a
required `body`. Only the harness creates requests, but by the rule it
breaks, so it would have needed a Breaking entry. #17 moved
`DutProcess`'s log methods to a base class and `LogEvent` to another
module, and shows neither as removed.

**Two gaps closed on 2026-12-27.** #101 renamed 38 attributes that
constructors set, and the pack showed one. It reads now what a class's
methods set on `self`, and the `__all__` of a public module. Tried on
the harness's `main` up to #100, and on #101: all 38 in #101, and none in
#100, which changed only descriptions. #99, which gave the public modules
their `__all__`, shows 73 names left out of them. In the changes before
that, only additions differ, and no break is new.

**As built for C** (evidence/README.md, "For a C project"):
`evidence/contract_c.py`, with the adapter's `[contract.c]`. The YAML is
read by a reader of the subset interface documents use, as the standard
library has none; on lean-c-iot-client's three AsyncAPI documents it
gives the same contract paths as PyYAML. Calibrated on
lean-c-iot-client's releases, each against its CHANGELOG's Breaking
section:

- 0.1.0 → 0.2.0: the configuration domains taken out of the
  registration: the channels, messages and fields removed.
- 0.2.0 → 0.2.1: `recon_head_t`'s fields moved: record format 2.
- 0.2.1 → 0.3.0: with `abi`, exactly the two entries:
  `iotc_fwd_stats_t`'s arrays sized by `IOTC_FWD_STALLS` 4 → 5, and
  `iotc_conn_info_t`'s three new fields. Without `abi`, neither: the
  project counts the layout, hence the setting.
- 0.3.0 → 0.4.0: the fields its entry names (`iotc_sub_t`'s
  `while_held`, `iotc_stats_t`'s `gated`, `iotc_module_t`'s private
  field, the record format), and others in the modules' storage types
  (`iotc_recon_t`, `iotc_cfg_simple_t`): whether those are the API is
  the adapter's `opaque`, decided with it (15.3).

Two defects found on the way and fixed: a struct field inserted made
every later field an item, now one for the type; and a list whose
symbol repeats, the log's vocabularies, lost all but its last item.

### 15.3 lean-c-iot-client under the pack

Its adapter (`.github/evidence.toml`): the areas of section 6.1 (the
core, each module, each PAL, TLS and identity, the reference app, the
firmware, the tests by kind, the documents, the contract, the scripts,
the pins and patches), their markers, and what CI can't test (real
boards, AWS IoT Core, a real TPM). Calibrated on its last pull requests
before it lands, as tiny-test-harness's was. `evidence` became
required after three passing packs, as in phase 2: on 2026-12-21
(15.5).

### 15.4 Acknowledging red items (decision D)

Decision D: for the process tier, the approval names the red items it
accepts. The owner writes them in the review's comment, on the phone:
`ack G1, C2`. A workflow on `pull_request_review`, through the same
trigger as phase 2, computes the pack again; for a process-tier change
with red flags, `evidence` stays red until the latest approval of the
head commit names each of them. GitHub merges only once `evidence` is
green, so an approval that doesn't name them doesn't merge. Other
tiers' red flags need the explanation, as now.

**As built** (evidence/README.md, "The acknowledgement"): flag D1. The
flags needing it are G1 to G6 and C2; C3 fails anyway. Who can
acknowledge is the review's `author_association`, from the adapter,
the repository's owner by default, so it needs no extra permission or
API call. The trigger runs on `pull_request_review` (submitted, edited,
dismissed), and the evidence workflow accepts runs from that event.

### 15.5 Testing it

1. **Unit tests in dev-process,** on made-up diffs and files: each G
   and C flag, a gate made stronger, an extractor that can't read a
   change, the acknowledgement named and not.
2. **Calibration:** tiny-test-harness #20 to #38, and lean-c-iot-client
   #1 to #5, computed locally. Known cases: tiny-test-harness #35 adds
   `Mosquitto.reload` (C1); #20, `TpmToken` (C1).
3. **A change made on purpose,** on a branch never merged: a skipped
   test, a lowered floor and a removed check, to see G2, G3 and G6
   red, and the acknowledgement work, on the phone.

**The record, for tiny-test-harness** (2026-12-20):

- **Unit tests:** 130 in dev-process, after #11 (gate log), #12
  (contract delta) and #13 (acknowledgement).
- **Calibration:** on tiny-test-harness #1 to #40, recorded in 15.1 and
  15.2, "As built". lean-c-iot-client's comes with 15.3.
- **Live:** the gate log and the contract delta in tiny-test-harness
  from #40 and #41; the acknowledgement from #42. #42 was the first pack
  to show both lights: "0 weaker, 1 stronger", "contract unchanged".
- **The deliberate change,** tiny-test-harness #44, closed unmerged with
  its branch deleted, auto-merge off:
  1. Opened: G2 (`pytest.mark.skip`, tests/test_checks.py:49), G3
     (`TARGET` 90 → 85) and G6 (`package` out of `check.sh`'s `ci`
     group) red, each with its file and line; D1 asked for
     `ack G2, G3, G6`; `evidence` failed, "awaits the approval with
     `ack G2, G3, G6`".
  2. The owner approved on the phone without a comment: the review ran
     the trigger, the pack followed within seconds, and D1 stayed red,
     "The approval by mmikki doesn't name: G2, G3, G6".
  3. The owner approved with `ack G2, G3, G6`: D1 went, `evidence`
     passed, "Acknowledged by mmikki: G2, G3, G6", and the gates light
     stayed 🔴 "3 weaker", so the weakening stays in view.
- **Seen on the way:** once acknowledged, the pull request was
  mergeable; with auto-merge on, as usual, the approval with `ack`
  merges it, which is the design: the acknowledgement is the approval.
  And a CI flake on #42, a timing bound in the sample suite that counts
  key generation in the token, found through V1: tiny-test-harness #43.

**The record, for lean-c-iot-client** (2026-12-21):

- **The pack's first passes:** lean-c-iot-client #9, #10 and #11, after
  the pack arrived in #6. Two had failed first, each for a good reason:
  - #9's first push added a field to a public struct with no Breaking
    entry (C3), and its Explanation named neither S1 nor C1 (E1). The
    field became an out-parameter, and the Explanation named both.
  - #10's first run met a CI failure that wasn't explained (V1, then
    E1): a real bug, a log line cut short by a kill, fixed in the same
    pull request.
  - #11 passed with no flags.
- **Required:** the owner's token added `evidence` to the ruleset
  "Protect main", from GitHub Actions (app 15368) like `check` and
  `emqx`. `evidence` is a commit status, not a check run. GitHub still
  matches it to that app: #12, the first pull request merged with it
  required, went through once approved. Its approval said `ack C2`,
  which a change outside the process tier doesn't need (15.4); #10's
  C2 merged without one. The watcher's file followed in #13, whose
  pack showed the check added (G6, green) and whose `compare` passed.

### 15.6 Done when

- Both projects' packs show the gates and contract lights, from main's
  scripts.
- The deliberate change in 15.5 shows its red flags, and a process-tier
  one merges only after an approval that names them.
- `evidence` is required in lean-c-iot-client, and its watcher's file
  says so. Done on 2026-12-21 (15.5).

### 15.7 Questions for the owner

- **H. The acknowledgement's form:** `ack G1, C2` in the review
  comment, as above, or a checkbox list the pack writes into its own
  comment, ticked by the owner. **Recommended:** the review comment: it
  is part of the approval, bound to the commit, and a checkbox in the
  pack's comment could be ticked by anyone who can edit it, the agent
  included.
- **I. The extractors:** written here, with the standard library (`ast`
  for Python, a small parser for C declarations), or established tools
  (griffe for Python, clang for C), installed in the evidence job.
  **Recommended:** written here: nothing to install into a job whose
  token can write, nothing that reads the pull request's code but our
  own; clang's accuracy can come later if the small parser misses too
  much (C4 says so when it does).
- **J. lean-c-iot-client now or later:** in this phase, as above, or
  after the gate log and contract settle on tiny-test-harness.
  **Recommended:** in this phase, but after tiny-test-harness's part
  works, so each step is tried on one project first.

### 15.8 Not in phase 3

The boundary and security deltas and the diagram (phase 4), the trends
and release automation (phase 5), the weekly digest, the second
opinion, and changed lines no test runs (deferred from phase 2: it needs
CI's coverage data as an artifact from the pull request's own run,
which is untrusted data; worth its own plan in phase 4).
