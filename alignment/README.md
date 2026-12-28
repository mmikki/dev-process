# The comparison

Shows where the IoT platform's repositories
([iot-platform.md](../docs/iot-platform.md)) have drifted apart, before
work that spans them:

```sh
python3 -I dev-process/alignment/compare.py
```

**What it compares:**

- **The pins:** this repository's tools, tiny-test-harness and
  lean-c-iot-client, each against the newest. For the tools, that is the
  last commit that changed them; for the others, the latest release.
- **ruff's version,** where a project uses it, and the commit of each GitHub
  action.
- **The standard files,** such as `SECURITY.md`. What a repository goes
  without on purpose is listed in the script, with the reason.
- **The workflows copied from here,** but for the pin and the name of the
  project's CI workflow.

It ends with a list of what to align, and with 0 if there is nothing, 1 if
there is, or 2 if a clone is missing. **It guards nothing:** no workflow
runs it, and a difference isn't always a fault.

**It reads each clone's `origin/main` as last fetched,** so run `git fetch`
in them first. It changes nothing and uses no network.

**It doesn't read** what the documents say, such as the READMEs' related
projects, nor the settings on GitHub, which [the watcher](../settings/README.md)
compares.
