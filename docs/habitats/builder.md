---
type: concept
title: The habitat builder
description: The built-in habitat-builder role, its lane, workspace and instructions, the propose_habitat tool and how its arguments are checked, and the habitat_attempts setting.
covers:
  - src/orbit/agent/domain/habitat_proposals.py
  - src/orbit/agent/external/instructions/habitat-builder.md
---

# The habitat builder

A habitat's Dockerfile lives in the repository (see [The project's habitat
table](../configuration/project-config.md#the-habitat)), and one built-in role changes it: the
`habitat-builder`. It writes a Dockerfile where there is none, fixes one that can't run the
checks, and adds what coders find missing. Nothing queues its tasks yet; a later step of the
habitat work queues them, and builds, proves and lands what it proposes.

## The role

The `habitat-builder` (see [Roles](../configuration/roles.md)) runs in its own lane, `habitat`,
so it can run while the `work` lane waits for it. It works in a `copy`, a throwaway copy of the
project at the base, rather than the coder's worktree, which may hold a coder's work. It has
shell tools and the web, gets the coder's skills, `code-style` and `security`, and neither
verifies nor merges its own work. Its orbit tools are `get_task`, `propose_habitat`,
`report_progress` and `give_up`, with `read_skill` as every role has.

Its instructions, `habitat-builder.md`, tell it to:

- read the repository's manifests, lockfiles, CI config, `devcontainer.json` and tool-version
  files, and install the versions they pin;
- edit the habitat Dockerfile, or create a root `Containerfile` where there is none;
- when the repository's Dockerfile builds its production image, add a dev stage or a separate dev
  Dockerfile and point `[habitat]` at it, rather than putting dev tools into production;
- keep an existing Dockerfile's base, and base a new one on a Chainguard `-dev` image or
  `wolfi-base`, Debian slim when none fits;
- inline helper scripts as `RUN` steps rather than `COPY`ing new files;
- never put orbit's runtimes, users or proxy settings in it, as orbit adds them;
- propose its work with `propose_habitat`, which ends its turn.

## `propose_habitat`

`propose_habitat(dockerfile_path, target, verify, allowed_hosts, notes)` ends the builder's turn,
as `complete_task` ends a coder's:

- `dockerfile_path`: the habitat Dockerfile, relative to the repository's root.
- `target`: its build stage; left out for the last.
- `verify`: verification steps, each a `name` and a `command` (a list of arguments), used only
  when the repository configures no task checks, proposed from its CI config.
- `allowed_hosts`: hosts beyond the configured ones its builds and runs must reach.
- `notes`: a few lines for the owner, cut to 4000 characters.

Orbit reads the arguments as they arrive (`read_habitat_proposal` in
`orbit.agent.domain.habitat_proposals`) and refuses a call, as a tool error naming the argument,
with the agent's turn going on: a `dockerfile_path` that's absolute or has a `..` part
(`Proposal refused: dockerfile_path: Value error, '../x' isn't a relative path inside the
project`), an empty `target`, a host with a scheme, port or path, as `[habitat] allowed_hosts`
refuses it, and a verify step without a name, command or program, or with another's name. A
valid proposal is held on the agent's run, and its task ends unverified, as a completion that's
awaiting verification does, until orbit builds and proves proposals.

## Attempts

A project's `habitat_attempts` (default 3, at least 1), beside `fix_attempts` in
`.orbit/config.toml`, is how many proposals the builder may make for one task before the habitat
is broken; nothing counts them until orbit builds and proves proposals.
