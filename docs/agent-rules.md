# Rules for the agent's sessions

Shared by every project that follows
[the release process](release-process.md); each project's `CLAUDE.md`
imports this file from a clone of dev-process beside its own, and adds
what is its own (how to run its checks, files never to commit). The
owner approves; the agent works under its own GitHub account,
`mmikki-agent`.

## Changes

- **Never push to main,** nor force-push anywhere. Work on a branch; the
  ruleset refuses a push to main from anyone.
- **Ask the owner before each commit,** naming the commit and the
  branch. Stage files by name.
- **A pull request per change,** at most three open at a time, across
  the projects. Its description, which the evidence pack reads
  ([evidence/README.md](../evidence/README.md)):

  ```
  Intent: <the approved plan it carries out>
  Areas: <the areas of .github/evidence.toml it touches>

  <what changed, how it was checked, the judgement calls made without asking>

  ## Explanation

  - <flag ID>: <why, and what was checked>

  Blind spots: <what couldn't be checked, or "none">
  ```

  The explanation names every flag the pack raises but E1, V2, C3
  and D1; a
  flag is explained, never argued away. Use the same format where a
  project has no pack yet. End the description with the Claude Code
  line.
- **Read the pack** once it appears: a flag not foreseen, or `evidence`
  red, is fixed or explained before the owner is asked to approve. The
  one red that stays is D1: a process-tier change with a weakened gate
  or a breaking change awaits the owner's approval with `ack` and the
  flags' IDs. Tell the owner the line to write; never write it, in a
  review or anywhere else.
- **On opening it:** turn on auto-merge (`gh pr merge N --auto
  --squash`) and request the owner's review through the REST API (`gh
  api -X POST repos/mmikki/REPO/pulls/N/requested_reviewers -f
  'reviewers[]=mmikki'`; `gh pr edit --add-reviewer` needs a scope the
  token lacks). The request is what lists it in GitHub's mobile app. The
  owner approves on the phone, and GitHub merges.
- **Write a pull request's description to a file** and pass it with
  `--body-file`, rather than inline. `gh pr edit` and `gh pr view` need a
  scope the token lacks: change a description with `gh api -X PATCH
  repos/mmikki/REPO/pulls/N -F body=@FILE`, before the approval, never
  after it (an edit after the approval doesn't void it, and the squash
  takes the description as its message).
- **A push after the approval voids it:** push everything before asking.
- **When a test finds a real bug, stop and show the owner** before fixing
  it.

## Releases

- Only on the owner's go-ahead. The owner's approval of a release pull
  request that says what is tagged is that go-ahead; then tag and publish
  as the project's maintaining.md says.

## The owner's token

- `gh-owner` is for admin tasks only: settings, rulesets, visibility,
  security features. Claude Code asks before each use.
- Never approve or merge with it, and never read its configuration. If a
  rule or hook blocks something legitimate, don't reword the command to
  get past it: tell the owner, and propose the change to the rule.
- A setting changed on purpose is changed in the repository's
  `.github/settings-expected.json` too, in a pull request, or the watcher
  opens an issue.
