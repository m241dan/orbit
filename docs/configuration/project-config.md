---
type: concept
title: .orbit/config.toml
description: The project's own configuration file, what it can change, its [habitat] and [spec] tables, when orbit reads it and how it refuses an invalid one.
covers:
  - src/orbit/agent/domain/config.py
  - src/orbit/agent/domain/config_errors.py
  - src/orbit/agent/domain/skipped_settings.py
  - src/orbit/agent/domain/known_skills.py
  - src/orbit/agent/domain/habitat_settings.py
  - src/orbit/agent/external/config_file.py
---

# `.orbit/config.toml`

Each project brings its own verification steps, checkout setup, roles and limits in its
`.orbit/config.toml`; without one, nothing is verified and no setup runs. A project can change its
roles (see [A project's own roles](project-roles.md)), orbit's limits, its verification steps (see
[Verification steps](../verification/steps.md)), its checkout setup (see
[Where tasks run](../tasks/worktree.md)), its triggers (see [Changing and adding triggers](../triggers/configuring.md)),
its skills (see [A project's skills](../skills/project-skills.md)) and the MCP servers its roles may use (see
[MCP servers](../runtimes/mcp-servers.md)) there.

Every setting a project can change, with its default and what it does, is in orbit's reference
config, which `orbit init` writes to `.orbit/config.toml`, every setting commented out at its
default for you to uncomment what you change (see [The reference config](reference-config.md)).
Orbit's own [`.orbit/config.toml`](../../.orbit/config.toml) is the worked example: the reference
with orbit's six task checks, its Benchmarks and Web benchmarks steps in the `bench` check set and its full-stack
test in the `stack` set, each run by its trigger, the `stack-report` trigger reporting a failed run to the `tests-reviewer`, and its setup (`sh tools/setup-worktree.sh`, syncing
Python's and the web app's packages and fetching headless Chromium) filled in, and its `[triggers.knowledge-review]` firing every 30
landings (`every = 30`) and its `[triggers.knowledge-sweep]` every 300 (`every = 300`), under their own comments on why.

Some settings belong to your machine rather than the project: your own `config.toml` sets the
model, effort and runtime of orbit's roles (see
[Your machine's model, effort and runtime](user-layer.md)) and how an MCP server is reached (see
[Your machine's MCP servers](../runtimes/user-mcp-servers.md)), and `[runtimes]` is yours alone: a
project's `.orbit/config.toml` setting it has it skipped with a warning (see
[Settings Orbit doesn't know](#settings-orbit-doesnt-know)), never applied.

## The habitat

The optional `[habitat]` table says which of the repository's own Dockerfiles makes its habitat,
the container image its work runs in (see [Habitats](../habitats/index.md)). `dockerfile`,
`target` and `allowed_hosts` are used as orbit detects the habitat (see
[Habitat records](../habitats/records.md#detection)), and `inputs` in deciding when a landing
calls for a rebuild (see
[Inputs and staleness](../habitats/records.md#inputs-and-staleness)).

```toml
[habitat]
dockerfile = "deploy/Containerfile"   # by default a root Containerfile, then Dockerfile
target = "toolchain"                  # the build stage; by default the last
inputs = ["tools/setup-worktree.sh"]  # more paths whose changes mean a rebuild
allowed_hosts = ["cdn.playwright.dev"]
```

- `dockerfile`: the habitat's Dockerfile, a path in the repository.
- `target`: the build stage to use; not empty when given.
- `inputs`: more paths whose changes mean the habitat is rebuilt, beside lockfiles, the habitat's
  Dockerfile and tool-version files.
- `allowed_hosts`: hosts the habitat's builds and runs may reach beyond the public registries
  every repository may; each new one needs the owner's approval.
- `test_podman`, default `false`: whether the repository's check containers (its verification
  steps, `run_check`s and habitat proofs, never its agents' turns) get the runner's test Podman,
  for tests that need a real Podman (see [The test Podman](../habitats/runner.md#the-test-podman)).
  It's for Orbit's own repository, whose tests drive a Podman; the habitat builder can't set it.
  It hands the checks a Podman outside the egress allow-list: a container started through it
  that asks for a network, and its builds, reach the internet past the gateway and
  `allowed_hosts`. It's shared across tasks too, one socket and one scratch for every check of
  every task, so one task's check can see and change another's test containers and files.
- `check_tmp_mb`, unset by default: the size, in MB, of an in-memory `/tmp` in each of the
  repository's check containers (its verification steps, `run_check`s, the recheck, named sets,
  tree setup, paired tasks' integration checks and habitat proofs, never its agents' turns),
  mounted with `exec`, mode 1777 and `nosuid,nodev` (see
  [An in-memory /tmp](../habitats/runner.md#an-in-memory-tmp)). A check that fills it fails with
  its program's own "No space left on device". Its files are memory, so they count towards
  `[habitats] memory_mb`, the checks' memory limit (see
  [Habitat settings](../habitats/settings.md)), which stays as it is. The habitat builder can't
  set it. Like `test_podman`, it's read as the workspace opens, so a landed change takes effect
  the next time the workspace opens. A value that isn't a positive whole number is refused
  (`habitat.check_tmp_mb: Input should be greater than 0`), and so is one that isn't below the
  user config's `[habitats] memory_mb`, as the project's config is read, prefixed with the
  file's path: `habitat.check_tmp_mb: 4096 MB isn't below habitats.memory_mb, 4096 MB, the
  memory limit the checks run with; files in the in-memory /tmp count towards it`. With
  `memory_mb = 0`, no limit, any positive size is accepted. So `orbit serve` adding the
  workspace, an in-process backend starting and `orbit config show` all refuse it.

`dockerfile` and `inputs` are refused, as `[setup] watch` is, when absolute or with a `..` part
(`habitat.dockerfile: Value error, '../x' isn't a relative path inside the project`), each of
`allowed_hosts` when it isn't a plain host name of letters, digits, `-` and `.`, with no scheme,
port or path (`'x.com:443' isn't a host name, without a scheme, port or path`). An unknown key
such as `habitat.foo` is skipped with the usual warning (see
[Settings Orbit doesn't know](#settings-orbit-doesnt-know)). Orbit's own file sets `dockerfile = ".orbit/Containerfile"`,
`target = "toolchain"`, `allowed_hosts = ["cdn.playwright.dev", "release-assets.githubusercontent.com",
"storage.googleapis.com"]` (see [Orbit's own habitat](../habitats/orbits-own.md)), the hosts its build and setup download from beyond the public registries
(Playwright's CDN, which redirects to `storage.googleapis.com` for Chromium, and where GitHub keeps
the release files `podman-remote` comes from), and `test_podman = true`.

## The spec folder

The optional `[spec]` table's `folder` names the folder at the project's top level that holds
Orbit's proofs (see [The spec folder](../reviews/proofs.md#the-spec-folder)); unset, it's `spec`,
or `orbit-spec` when the project has a spec folder of its own. It must be one folder name: a
slash, an empty name, `.`, `..` or `.git` is refused, naming the key (`spec.folder: Value error,
'a/b' isn't one folder name, without a slash, other than .git`). Orbit reads it at startup, as
it opens the workspace. Orbit's own file leaves it commented out.

```toml
[spec]
folder = "checks"
```

Beside `fix_attempts` at the top of the file, `habitat_attempts` (default 3, at least 1; `0` is
refused, `habitat_attempts: Input should be greater than or equal to 1`) is how many proposals
the habitat builder may make for one task before the habitat is broken, each failing one counted
and the last breaking it (see [The habitat builder's attempts](../habitats/builder.md#attempts)).
Beside it, `contract_revisions` (default 3, at least 1) is how many changes a paired task's
contract may have after its first version, the change that reaches it escalating the pair to
its owner rather than being applied, so by default two apply and the third escalates (see
[Paired tasks](../habitats/pairs.md#contract_revisions)). The planner proposes pairs, with
`propose_paired_task` (see
[Proposing a pair](../habitats/pairs.md#proposing-a-pair)).

Beside `review_slots`, `scenario_slots` (default 1, at least 1; `0` is refused,
`scenario_slots: Input should be greater than 0`) is how many scenario writers run at once, in
their own lane, so writing a phase's hidden scenarios never takes a coder's slot (see
[Lanes](lanes.md) and [Hidden scenarios](../verification/scenarios.md)).

## Reading it

`orbit serve` reads `.orbit/config.toml` at startup and as a frontend
adds a workspace, and an orbit running its backend in-process at startup; each refuses an invalid one, naming each problem by its key, with list entries
counted from 1 as in `orbit config show` (for example `roles.coder.tools.workspace: Input should be
'none', 'read', 'write' or 'shell'`, or `verification.steps.1.command: Field required` for a first
step without a command). An invalid one stops an orbit running its backend in-process with status 2, and makes a workspace
`orbit serve` can't open. Resetting the planner reads its role again (see
[Resetting the planner](../planning/resetting.md)), and a landed change to the steps, sets, test paths, setup
and triggers applies from the next task on (see
[Checks reloaded on landing](../verification/reloading-checks.md)). A coder's claim whose work
changes the file reads it the same way, failing when it doesn't load, and runs the task checks it
adds or edits (see [A check the work adds](../verification/steps.md#a-check-the-work-adds)).

## Settings Orbit doesn't know

A key in `.orbit/config.toml` that no setting of this version of orbit has, at any level, is
skipped, and everything else in the file applies: a misspelled setting, one a newer version of
orbit added, or a later version's table such as `[models.local]`. Each skipped key gives one
warning, naming it as errors do, with list entries counted from 1 (`verification.steps.2.run`,
`roles.coder.tools.mcp.1.tols`), shown to every frontend among the workspace's startup notes:
`.orbit/config.toml: Orbit doesn't know verification.new_setting, so it's skipped. Check the spelling, or update Orbit if a newer version added it.`
A role table for a role Orbit doesn't have and without `instructions`, and a trigger table for a
trigger Orbit doesn't ship and without `on`, are skipped whole, named by their key
(`roles.made-up`, `triggers.made-up`), and a role name Orbit doesn't know in a project role's
`consults` or a trigger's `role` or `when.role` is dropped, named as `"made-up" in
roles.coder.consults` (see [A project's own roles](project-roles.md#a-role-orbit-doesnt-know)
and [Changing and adding triggers](../triggers/configuring.md#roles-orbit-doesnt-know)). The
warnings come with the skipped tables first, then the keys in the order found, then the dropped
role names, then the skill names dropped from a role's `skills` or a `[[skills]]` entry's `use`,
named as `"made-up" in skills.2.use` (see [Mapping paths to skills](../skills/mapping.md#how-theyre-checked)
and [A role's fields](role-fields.md)), ahead of the configuration's other startup notes, and suggest no spelling. A key skipped in an
`[mcp.<name>]` table, or in a role's grant of that server, holds every call to it for your approval
and adds a sentence saying so (see
[MCP servers](../runtimes/mcp-servers.md#settings-orbit-doesnt-know)). Only the project's file is read
this way: your machine's own `config.toml`, the personal roles and the roles and triggers orbit
ships still refuse what they don't know. A known setting with a bad value is still refused, as
above, even beside a skipped key, as are a removed setting and a retired role, which are checked
first. When the file is refused after keys were skipped, the error lists each skipped key's
warning after its problems, so a misspelt required setting, such as `comand` for a step's
`command`, is named beside the `Field required` or `has no command` it causes. A refusal that
skipped nothing, or one of your machine's config or personal roles, is worded as before. A habitat builder's proposal skips an unknown `[habitat]` key the same way when it checks
that the config finds its habitat again (see
[The habitat builder](../habitats/builder.md)). A landing that adds a skipped item warns of it
once, and one that skips something and leaves no task checks keeps the checks from before (see
[Checks reloaded on landing](../verification/reloading-checks.md)).

`orbit config show` prints every setting in effect and where it came from, and each skipped item's
warning on stderr (see [Seeing the configuration in effect](config-show.md#settings-orbit-doesnt-know)).
