# The watcher

Compares a repository's settings and rulesets on GitHub with the file
that says what they should be, `.github/settings-expected.json`, and
opens an issue for the owner when they differ: a weakened rule doesn't
go unnoticed ([release-process.md](../docs/release-process.md),
section 13).

**What it checks:** the merge settings, visibility, the collaborators and
their roles, private vulnerability reporting, and every ruleset: its
enforcement, conditions and rules, each required check included.

**What it can't:** a ruleset's bypass list, which Actions' token doesn't
see; the file's `may_be_hidden` lists it, and the report says it wasn't
checked. Look at it on GitHub after each change to a ruleset. Nor the
security settings only an admin can read, such as secret scanning.

## In a project

1. Copy [workflow.yml](workflow.yml) as `.github/workflows/settings.yml`,
   and replace `COMMIT` with the full commit of dev-process to use.
2. Write `.github/settings-expected.json` from the settings as they are,
   and read it before committing it:

   ```sh
   GH_TOKEN=$(gh auth token) python3 -I settings/watch_settings.py --repo OWNER/REPO --snapshot
   ```

   The snapshot shows the bypass list as hidden: write `[]` there (or the
   list as it is on GitHub), and list its path under `may_be_hidden`, as
   in this repository's own file.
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
