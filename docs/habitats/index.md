# Habitats

- [Habitat settings](settings.md): `[habitats]` in your `config.toml`, where agents' work always
  runs, in containers, in trees made from a mirror of each repository, and the runner every
  command that runs agents needs.
- [The project's habitat table](../configuration/project-config.md#the-habitat): `[habitat]`
  in a project's `.orbit/config.toml`, naming the Dockerfile and build stage its habitat is built
  from, the paths whose changes mean a rebuild and the hosts its builds and runs may reach.
- [Habitat records](records.md): the record kept of each workspace's habitat, its sources and
  states, stored per workspace with its proofs and deleted when the workspace is purged.
- [Mirrors and checkouts](mirrors.md): each workspace's bare mirror in orbit's state directory
  and the shared checkouts made from it, their refs under `refs/orbit`, and the alternates
  check.
- [A run's mounts](mounts.md): what each role workspace kind becomes,
  checkouts of the mirror bound at their own paths, read-only or writable, with the mirror bound
  read-only, the planner's uploads at `/work/.orbit-uploads`, and a run's own checkouts dropped
  after it.
- [An identity's runtime state](identity.md): `<state>/homes/<identity>/<runtime>/`, the
  runtime's login every turn binds, Claude Code's credentials and Kiro's database, never Kiro's
  whole data directory, seeded by copying your own login once; each conversational role's own
  conversations under `conversations/<workspace-id>/<role>/<runtime>/`, each other run's under
  `runs/<orbit-id>/<workspace-id>/<run-id>/<runtime>/` until it ends; and the home files written fresh into each container.
- [Keeping agent roles apart](separation.md): what is kept from whom among agents, by what
  each container mounts under the one identity `orbit-agent`, a role's conversations its own per
  workspace, the gaps accepted, and the rules later features follow.
- [Building and proving habitats](building.md): when a workspace's habitat is built, the build
  context and the agent slice, the proof run in fresh containers holding a check slot, what's
  recorded, failures, progress, and how it does the job the startup check once did.
- [The bootstrap image and work before a proven habitat](bootstrap.md): the `bootstrap` stage
  every `none`-, `read`- and `write`-level role and every habitat-builder run runs in, as the
  planner and any other exempt `shell`-level role do before the habitat is proven, `choose_run_start`, and
  the `habitat_not_ready` refusal of other roles' work, whose queued tasks wait instead.
- [How a turn runs in a container](runs.md): every agent turn in a fresh container of its own,
  from its role's run image, as the mapped user, with its checkout, its
  runtime's state and its home files, on the run network, reaching orbit through the gateway
  with an allow-listed environment, removed once the turn ends, and shown in the agents pane;
  and the run containers a previous orbit left, which a restarted `orbit serve` removes.
- [The habitat builder](builder.md): the built-in `habitat-builder` role, which writes and fixes
  the habitat's Dockerfile in a throwaway copy, in its own `habitat` lane, and ends its task with
  `propose_habitat`, checked as it arrives.
- [Paired tasks](pairs.md): pairs of tasks in two workspaces that land together, proposed by
  the planner with `propose_paired_task`, accepted and removed together and their contract
  edited with `EditContract` while they're drafts, their versioned contract and how it's checked,
  the contract in each paired coder's brief and mounted read-only, the mail its coders send with
  `send_to_peer` and read with `check_peer`, the contract changes they ask the planner for with
  `request_contract_change` and it makes with `revise_contract`, `contract_revisions` and the
  escalation that meets the change reaching it, and how they're stored and deleted when either
  side's workspace is purged.
- [Orbit's own habitat](orbits-own.md): `.orbit/Containerfile`, the image Orbit's own agents and
  checks run in, built apart from the images orbit ships as, and what it holds.
- [Habitat needs](needs.md): the coder's `needs_habitat`,
  which pauses the work lane until the habitat is proven anew, asks the builder, and reruns the
  task on the work it left.
- [The habitat commands](commands.md): `orbit habitat status`, which prints each served
  workspace's habitat, `orbit habitat build`, which asks for a build and follows it until
  it's proven or broken, `orbit habitat confirm`, which confirms the change awaiting, and
  `orbit habitat memory`, which lists each role's turns, typical and highest memory use, size
  held and kills.
- [Image registries](images.md): `[images]` in your `config.toml`, `chainguard` and `mirrors`;
  the `registries.conf.d` drop-in `orbit serve` has the runner write as it starts,
  each public registry's mirrors, and in `mirrors-only` the well-known public registries not
  named blocked; the refusal of a runner reaching a remote Podman; and the registry logins
  compose mounts into the runner from `ORBIT_REGISTRIES_AUTH`, their one setting.
- [The runner](runner.md): `orbit runner`, the one process that talks to Podman: its options, its
  socket and who may open it, the requests it serves, image builds and the agent slice, every
  refusal, and the leftovers it removes as it starts.
- [The gateway](gateway.md): the runner's gateway container, relaying the MCP requests of runs on
  a workspace's internal run network to `orbit serve` with `orbit egress`; its HTTPS `CONNECT`
  proxy, which carries on only the hosts its run network's list allows; the allow file the
  runner writes into it; the refusals it reports to `orbit serve`; the egress and run networks
  and their subnets, and how `orbit serve` listens for it.
- [Network modes and allowed hosts](network.md): `[habitats] network`, `open`, `allow-list` or
  `mirrors-only`, and the rules choosing the hosts each workspace's runs may reach: the
  runtimes' exact hosts, the registries, the habitat's hosts or the mirrors, the `https` origin's
  host and `open_network`; the gateway's proxy applies them, as runs, checks, proofs and builds
  go through it with each runtime kept quiet, the mirrors named in `mirrors-only`, where a
  proposal naming a public host is refused; and `fetch_page`, fetching pages in `orbit serve` for
  roles with web access in place of the runtimes' own fetching, its limits and refusals, the
  `fetch_blocked` hosts among them.
