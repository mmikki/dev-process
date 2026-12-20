# Working in dev-process

@docs/agent-rules.md

## This repository

- **Its checks:** `python3 -m unittest discover -s tests`; CI's job
  `check` runs them.
- **A change here reaches a project only** when the project's pin moves
  to it, in a pull request of the project's own. Say in this repository's
  pull request which projects should move, and open those afterwards.
