# dev-process

The development and release process shared by mmikki's projects, and the
tools that enforce it. The projects are
[lean-c-iot-client](https://github.com/mmikki/lean-c-iot-client),
[lean-iot-gateway](https://github.com/mmikki/lean-iot-gateway),
[lean-iot-cloud-demo](https://github.com/mmikki/lean-iot-cloud-demo),
[tiny-test-harness](https://github.com/mmikki/tiny-test-harness) and
[tls-handshake-lab](https://github.com/mmikki/tls-handshake-lab).

The idea: changes are made by an AI agent under its own account, and
approved by the owner, on the phone, from evidence. The approval counts,
not pressing a button: GitHub merges an approved, green pull request by
itself, and nothing reaches main otherwise.

| What | Where |
|---|---|
| The process, why it is built so, and its rollout | [docs/release-process.md](docs/release-process.md) |
| The rules for the agent's sessions, which each project's `CLAUDE.md` imports | [docs/agent-rules.md](docs/agent-rules.md) |
| How the IoT platform's repositories fit together, for sessions that work across them | [docs/iot-platform.md](docs/iot-platform.md) |
| The watcher: an issue when a repository's settings or rulesets change | [settings/](settings/README.md) |
| The evidence pack: what a pull request changes, as one comment, and the status `evidence` | [evidence/](evidence/README.md) |
| The comparison: where the projects' pins, files and workflows differ, on the developer's computer | [alignment/](alignment/README.md) |

Projects use the tools pinned to a full commit of this repository, and
move the pin in a pull request of their own; a change here reaches no
project by itself.

This repository follows the process too: changes come as pull requests,
approved by the owner, and its own settings are watched
([.github/settings-expected.json](.github/settings-expected.json)).

Licensed under Apache-2.0 ([LICENSE](LICENSE)).
