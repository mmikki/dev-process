# The watcher

Compares a repository's settings and rulesets on GitHub with the file
that says what they should be, `.github/settings-expected.json`, and
opens an issue for the owner when they differ: a weakened rule doesn't
go unnoticed ([release-process.md](../docs/release-process.md),
section 13).

**What it checks:** the merge settings, visibility, the collaborators and
their roles, private vulnerability reporting, and every ruleset: its
enforcement, conditions and rules, each required check included.

**What Actions' token can't see,** found on dev-process's first pull
request, on 2026-12-20: a ruleset's bypass list, and the merge settings
(auto-merge, the merge methods, the squash message, deleting branches),
which GitHub shows only to a token that can write. The file's
`may_be_hidden` lists them: they are checked when the token sees them,
as when run locally with the agent's token, and otherwise the report
names them as not checked. The watcher's token stays read-only rather
than gain write access to see them: the ruleset already allows only
squash merges of approved pull requests, so a changed merge setting
can't let a change through. Look at the bypass list on GitHub after each
change to a ruleset. Nor does it see the security settings only an admin
can read, such as secret scanning.

## In a project

1. Copy [workflow.yml](workflow.yml) as `.github/workflows/settings.yml`,
   and replace `COMMIT` with the full commit of dev-process to use.
2. Write `.github/settings-expected.json` from the settings as they are,
   and read it before committing it:

   ```sh
   GH_TOKEN=$(gh auth token) python3 -I settings/watch_settings.py --repo OWNER/REPO --snapshot
   ```

   The snapshot shows the bypass list as hidden: write `[]` there (or the
   list as it is on GitHub). Copy `may_be_hidden` from this repository's
   own file.
3. Open the pull request: it runs the comparison, against GitHub, before
   the file lands.

**To change a setting on purpose,** change it on GitHub, then the file to
match, in a pull request. Until it merges, the watcher's issue stays
open.

## The parts

| Part | What |
|---|---|
| [watch_settings.py](watch_settings.py) | The comparison: 0 when the settings match, 1 when they differ, 2 when it can't read them. Only Python's standard library. |
| [compare/action.yml](compare/action.yml) | The action that runs it, reading the file through the API at the commit the workflow runs on; needs `contents: read` |
| [workflow.yml](workflow.yml) | The workflow each project copies: the comparison, then the issue in a job of its own with `issues: write` |
