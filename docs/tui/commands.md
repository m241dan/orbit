---
type: concept
title: The command line
description: Every orbit command, from orbit chat and orbit serve to orbit overview, orbit batch's seven subcommands and orbit habitat's three, with the flags they take most often.
covers:
  - src/orbit/cli/__init__.py
  - src/orbit/cli/options.py
  - src/orbit/cli/overview.py
  - src/orbit/cli/batch.py
  - src/orbit/cli/habitat.py
  - src/orbit/cli/errors.py
---

# The command line

```sh
uv run orbit chat                              # interactive agent session
uv run orbit chat -C ~/code/other              # work on another project
uv run orbit chat --new                        # start a new session rather than picking one
uv run orbit chat --name "auth rework"         # start a new session with that name
uv run orbit chat --model opus --tools shell   # planner's model, new tasks' level (over saved)
uv run orbit chat --tools write --no-web       # new tasks edit files, without the web
uv run orbit chat --runtime kiro               # run roles not naming their own runtime on kiro
uv run orbit chat --no-review                  # don't review landed work
uv run orbit chat --no-worktree                # tasks edit the current checkout; nothing is committed
uv run orbit chat --no-usage                   # don't show usage limits
uv run orbit chat --profile /tmp/orbit-prof    # record what slows orbit down
uv run orbit chat --state-dir /tmp/orbit-state # keep saved sessions somewhere else
uv run orbit db backup ~/orbit-backup.db       # back up the saved sessions (--force replaces)
uv run orbit db forget ~/code/old              # delete everything orbit keeps of a workspace
uv run orbit serve --add . --add ~/code/other  # run the control plane on its own, serving both
uv run orbit serve                             # serve the projects added before again
uv run orbit serve --port 0                    # on a port the system chooses
uv run orbit serve --tls tls --cert server.pem --key server-key.pem --host 0.0.0.0  # over TLS
uv run orbit chat --connect ws://127.0.0.1:7433/  # join the orbit serve running there
uv run orbit chat --connect wss://orbit.example.lan:7433/ --ca ca.pem  # over TLS
uv run orbit chat --remote work                # connect to the control plane [remotes.work] names
uv run orbit chat --local                      # run in-process even with orbit serve running
uv run orbit web                               # serve the web app, relaying to the orbit serve here
uv run orbit web --remote work --listen 127.0.0.1:8433  # to [remotes.work], on this address
uv run orbit web --allow-host orbit.lan --assets web/dist  # another host name; other built assets
uv run orbit runner --socket runner.sock --checkouts ~/checkouts  # the one process holding Podman
uv run orbit egress --listen 0.0.0.0:8080 --upstream http://orbit:18779/mcp  # the gateway's relay
uv run orbit status                            # what the orbit serve running here is doing
uv run orbit status --remote work --json       # the same of another, as one JSON object
uv run orbit init                              # start .orbit/config.toml from the reference config
uv run orbit init --update                     # add the settings it doesn't mention, commented out
uv run orbit init --force                      # replace it, keeping the old one as a backup
uv run orbit init --roles                      # copy the built-in roles' instructions to edit
uv run orbit init --skill python               # copy orbit's python skill to .orbit/skills/ to edit
uv run orbit init --user                       # start your own config.toml from the user reference
uv run orbit init --user --update              # add the user settings it doesn't mention
uv run orbit config show                       # every setting in effect here, and where it's from
uv run orbit config show roles.reviewer --full # one role's, with its instructions whole
uv run orbit config show --skills              # which agents get each skill, and from where
uv run orbit token rotate                      # replace the token frontends show orbit serve
uv run orbit token ensure                      # make the token unless there's one
uv run orbit certs init orbit.example.lan      # make a CA and a server certificate for TLS
uv run orbit certs server orbit.example.lan    # renew the server certificate
uv run orbit certs server --keep orbit         # add a name to it, keeping those it holds
uv run orbit certs client laptop               # issue a client certificate for mutual TLS
uv run orbit certs client desktop --bundle desktop.tar  # the same, bundled to copy to the desktop
uv run orbit certs list                        # each certificate's expiry and fingerprint
uv run orbit overview                          # write or update docs/overview.html, and wait
uv run orbit overview -C ~/code/other          # the same for another project
uv run orbit overview --no-commit              # write it into the working tree, uncommitted
uv run orbit overview --no-bundle              # without a docs bundle, write it from the code
uv run orbit overview --convert-docs           # bootstrap the bundle converting the existing docs
uv run orbit batch init batch.toml             # write a batch file template, and a repos.txt
uv run orbit batch check batch.toml            # check a batch file here, without a server
uv run orbit batch start batch.toml            # start (or update) the batch on orbit serve
uv run orbit batch start batch.toml --follow   # and stay, a line per repository, until it finishes
uv run orbit batch status                      # a line for each batch orbit serve keeps
uv run orbit batch status bug-sweep --follow   # one batch's repositories, followed to the end
uv run orbit batch stop bug-sweep              # stop it, letting running phases finish (--now cancels)
uv run orbit batch resume bug-sweep            # carry on, retrying its failed repositories
uv run orbit batch delete bug-sweep            # delete a stopped or finished batch, keeping sessions
uv run orbit habitat status                    # each served workspace's habitat: state, digest, failure
uv run orbit habitat build                     # build and prove this workspace's habitat, and follow it
uv run orbit habitat confirm                   # confirm the habitat change awaiting in this workspace
uv run orbit version                           # show the installed version
```

With orbit installed as a tool, drop the `uv run`.

A command that finds orbit's configuration invalid prints `Invalid orbit configuration: ` and the
error to stderr, and exits with status 2.

How `orbit serve`, `--connect`, `--remote`, `orbit web`, `orbit status`, `orbit token` and `orbit certs` work is in
[Serving](../serving/index.md); `orbit db` in [Backing up the store](../storage/backup.md) and
[Forgetting a workspace](../storage/forgetting.md); `orbit init` and `orbit config show` in
[The reference config](../configuration/reference-config.md) and
[Seeing the configuration in effect](../configuration/config-show.md); `orbit overview` in
[orbit overview](../tasks/overview-command.md); `orbit batch` in
[Batch files](../batches/batch-files.md) and [Running batches](../batches/running-batches.md);
`orbit habitat` in [The habitat commands](../habitats/commands.md); and `--profile` in
[Profiling](../development/profiling.md).
