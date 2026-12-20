# The evidence pack

What a pull request changes, computed by a script before anyone explains
it, and kept as one comment on the pull request, so that the owner can
approve on the phone from evidence ([release-process.md](../docs/release-process.md),
sections 6 and 14). Phase 2 computes the card, the change map, the
intent, the verification and the flags; the contract, boundaries and
security come in later phases, and show as ⚪ until then.

## What the pull request's description holds

```
Intent: <the plan it carries out>
Areas: proxy, tests, docs

... what changed, how it was checked ...

## Explanation

- S1: <why the sensitive area is touched, and what was checked>
- V3: <what was checked instead of a real board>

Blind spots: <what couldn't be checked, or "none">
```

- **`Intent:`** must be the first line (I1).
- **`Areas:`** names the areas of the adapter the plan expects to touch;
  any other area touched is outside the plan (I3).
- **`## Explanation`**, up to the next `## ` heading, names every flag by
  its ID, except E1 and V2. A flag can be explained, never removed: the
  owner decides.

## The flags

| ID | Light | When |
|---|---|---|
| I1 | red | The description doesn't begin with `Intent:` |
| I2 | amber | The intent names no areas |
| I3 | amber | An area touched that the intent doesn't name |
| A1 | amber | A changed path in no area of the adapter |
| P1 | amber | A process area touched; the tier is process |
| S1 | amber | A sensitive area touched; the tier is high |
| V1 | red | A required check failed |
| V2 | amber | A required check hasn't finished; computed again when CI does |
| V3 | amber | The change touches what CI can't test |
| E1 | red | The explanation doesn't name a flag |

**The status `evidence`** fails on I1 and on E1, and passes otherwise:
the flags explained are the owner's to read. **The risk tier:** process
when a process area is touched (or for Dependabot), high when a
sensitive one is, low when only areas marked docs are, normal otherwise.

**Dependabot's pull requests** have the intent "a dependency update",
and need neither areas nor an explanation.

## In a project

1. **The adapter,** `.github/evidence.toml`: the areas, in order (the
   first whose paths match a file wins), their markers (`docs`,
   `process`, `sensitive`, `api`), and what CI can't test:

   ```toml
   [areas.process]
   paths = [".github/**", "scripts/**"]
   markers = ["process"]

   [areas.proxy]
   paths = ["src/pkg/tcp_proxy.py"]
   markers = ["sensitive"]

   [areas.docs]
   paths = ["docs/**", "*.md"]
   markers = ["docs"]

   [cant_test]
   "real boards" = ["src/pkg/device.py"]
   ```

   `*` matches within a directory, `**` across them. Try it on past pull
   requests before it lands:

   ```sh
   GH_TOKEN=$(gh auth token) python3 -I evidence/pack.py --repo OWNER/REPO --pr N --config-file evidence.toml
   ```

2. **The workflows:** copy [trigger.yml](trigger.yml) as
   `.github/workflows/evidence-trigger.yml`, and [workflow.yml](workflow.yml)
   as `.github/workflows/evidence.yml`; in the latter, put the project's
   CI workflow's name in `workflows:` beside `evidence-trigger`, and
   replace `COMMIT` with the full commit of dev-process to use.
3. **The first pack** comes on the pull request after the one that adds
   them: on `workflow_run`, a workflow runs as main has it.
4. **The required check:** after a trial, add `evidence` to the ruleset
   on main, and to `.github/settings-expected.json`.

## The parts

| Part | What |
|---|---|
| [pack.py](pack.py) | Computes the pack through the API, writes it as Markdown and JSON, and keeps the comment and the status. 0 passes, 1 fails, 2 couldn't compute. Only Python's standard library. |
| [compute/action.yml](compute/action.yml) | The action that runs it; finds the pull request on `workflow_run`; keeps the JSON as an artifact |
| [trigger.yml](trigger.yml) | The workflow without permissions that runs on each push and edit, so that the evidence workflow follows |
| [workflow.yml](workflow.yml) | The evidence workflow each project copies, on `workflow_run` |

**Why it runs on `workflow_run`:** a workflow on `workflow_run` runs as
main has it, with a token that can write, for any pull request, a
stranger's included, so the pull request can't change what judges it.
That would be dangerous if the job checked out the pull request and ran
it; this one checks out nothing and runs nothing the pull request wrote:
it reads the pull request through the API, as text, and its token may
write a comment and a commit status, nothing else. A change that adds a
checkout or a step to this workflow is a process change, flagged P1, and
needs the owner's approval like any other. `pull_request_target` would
do the same in one workflow, but GitHub blocks it on public
repositories by default, and allowing it lifts that protection for every
workflow (release-process.md, section 14.6, E).
