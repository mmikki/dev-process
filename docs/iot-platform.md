# Working on the IoT platform

These repositories are one platform: a device, a way to the cloud, a cloud,
and the means to test them. Think of the whole before changing a part. Each
repository's own `CLAUDE.md` has its checks and its rules, and is read
before anything is changed in it.

The repositories are cloned beside each other in one directory, whose own
`CLAUDE.md` imports this file. The paths below start from that directory.

The rules for commits, pull requests and releases, in every repository:

@agent-rules.md

## The parts

| Directory | What it is | It decides |
|---|---|---|
| `lean-c-iot-client` | The client in the device, in C, on Linux and FreeRTOS | **The device–cloud contract**, and what a cloud must do |
| `lean-iot-gateway` | A reference MQTT server in Rust, with PostgreSQL. No back end | How devices are let in, limited and reached |
| `lean-iot-cloud-demo` | A whole small cloud, with EMQX as its broker. For demonstration only, and it must say so | How a back end can do its duties |
| `tiny-test-harness` | Tests embedded applications from the outside. A general tool: nothing in it may be only for this platform | How tests play a device's peers and record them |
| `dev-process` | The process and its tools: the agent's rules, the evidence pack, the settings watcher | How a change reaches `main` |
| `tls-handshake-lab` | For learning TLS. Uses the harness; the platform doesn't use it | |

The gateway and the demo's EMQX are two ways to do the same job. The demo
doesn't run on the gateway today.

## Where the truth is

- **The contract:** `lean-c-iot-client/api/` (AsyncAPI and schemas). The demo's
  `contract/schemas/` and `recon/` are copies, never edited by hand.
- **What a cloud must do:** `lean-c-iot-client/docs/cloud-guide.md`. The demo's
  answer is its `docs/duties.md`, the gateway's its `docs/compatibility.md`. If
  they disagree with the client, the client is right.
- **What is left to do:** `lean-c-iot-client/docs/api-design.md`, section 10.1,
  also for what the demo teaches about the client; the gateway's
  `docs/compatibility.md`; the harness's `docs/maintaining.md`, section 5. The
  pull request that changes an item updates its line. The owner sets the
  priorities.

## Who uses which version of whom

Read the pins, don't trust memory. Nothing moves by itself: each is moved in
a pull request of its own. After a `git fetch` in each repository,
`python3 -I dev-process/alignment/compare.py` shows the pins, and what else
differs between the repositories.

| Pinned | In |
|---|---|
| The client, in the demo | `device/Containerfile`: `LEAN_REF`, with `recon/` and `contract/schemas/` |
| The client, in the gateway | `scripts/check.sh`: `client=`, with `docs/compatibility.md` |
| The harness | `Containerfile` in the client and the gateway, `scripts/setup.sh` in the lab |
| dev-process's tools | `.github/workflows/evidence.yml` and `settings.yml` in each |

The gateway's `real-client`, `health` and `firmware` checks build their devices
from `../lean-iot-cloud-demo/device`: a change there can break them. GitHub
runs them every week only, with both `main` branches, and with the pinned
client and its latest code (the gateway's `weekly.yml`). It opens an issue
when they fail. So run them here before such a change is merged.

## A change that spans repositories

1. **Begin with the whole.** Before any code, tell the owner in one short plan: what
   changes for the device, on the wire, in the gateway, in the back end and for the
   operator; which repositories it touches, and which it leaves alone and why.
2. **Ask these of it:**
   - What if only one side is updated? Devices and clouds never change together.
   - What if the device, the gateway, the database or the connection fails in the
     middle, and who notices?
   - Who could misuse it: with nothing, with a device's certificate, or with a
     service's token? What limits them?
   - Can it be undone from afar?
3. **Go in this order:** the harness, if a test needs something new; the client, contract
   and cloud guide first; a release of the client; then the demo and the gateway, which move
   their pins. Say which steps wait for a release or an approval.
4. **Finish it:** the demo's `docs/duties.md`, the gateway's `docs/compatibility.md`, the
   open work, the changelogs, and the READMEs where they describe each other. Or say what is left.

A fault found in one repository may be in another, such as a test that doesn't wait for
the broker to notice a disconnect. Look, and say what you found.

## What every part keeps to

- **Security first,** where the cost in operations is reasonable: secure by design, closed when
  something fails, and proven by tests. Judge each interface as if the other side were hostile.
- **Nothing done remotely is irreversible,** and no single part is trusted alone.
- **Small enough for small devices:** say what a change to the client costs in RAM and flash.
- **Honest status:** what is untested, missing or only for demonstration is said where people look first.
- **The repositories are kept aligned:** the same identity for commits
  (`mmikki-agent`, its GitHub noreply address), the same standard files, and READMEs that
  describe each other in the same words. If they differ, it is on purpose and said.

## Working here

- **Look before you start:** `git status` and the branch in each repository. Other sessions
  work here too. Don't switch a branch or touch uncommitted work that isn't yours: use a
  worktree beside the repository, and offer to remove it when its pull request is merged.
- **`git fetch` first:** a local `main` is often behind.
- **At most three open pull requests, over all repositories.** Work longer on a local branch,
  test there what the change touches, and put small related changes in one pull request.
- **Never two `check.sh` at once,** in any worktree. Tests and their tools run in Podman, not on the host.
- **A failed check is read before it is run again.** Say whether the fault is in the
  test or the product, and what isn't known.
