---
type: concept
title: The server settings
description: The [server] table of your config.toml, which sets where orbit serve listens, its message limit, TLS, clones, the coder and check caps, the OOM killer and browsing.
covers:
  - src/orbit/agent/domain/server.py
  - src/orbit/agent/external/user_config.py
  - src/orbit/agent/application/browsing.py
  - src/orbit/agent/external/directory_lister.py
  - src/orbit/agent/external/processes.py
---

# The server settings

The `[server]` table in your `config.toml` sets where it listens, the largest message either
way, how it serves TLS, where it clones repositories added by URL, how many coders and how many
check runs go at once and what frontends may browse; the flags override it. The server enforces `max_message_mb` on what
it accepts and on what it sends, and chats take whatever size their server sends, so raising it
on the server is enough:

```toml
[server]
host = "127.0.0.1"   # beyond loopback only with TLS
port = 7433          # 0 lets the system choose
max_message_mb = 64  # a larger message closes the connection
tls = "off"          # "off", "tls" or "mtls" (--tls)
cert = "/home/me/.config/orbit/tls/server.pem"      # the server certificate (--cert)
key = "/home/me/.config/orbit/tls/server-key.pem"   # its private key, chmod 600 (--key)
client_ca = "/home/me/.config/orbit/tls/ca.pem"     # signs client certificates, for mtls (--client-ca)
ca = "/home/me/.config/orbit/tls/ca.pem"            # the CA that signed cert
revoked = []         # SHA-256 fingerprints of client certificates refused under mtls
local_client_cert = "/home/me/.config/orbit/tls/local.pem"      # shown by chats here, under mtls
local_client_key = "/home/me/.config/orbit/tls/local-key.pem"   # its private key, chmod 600
clone_dir = "/srv/orbit/workspaces"  # where repositories added by URL are cloned
max_coders = 4       # coders running at once across the workspaces; 0 for no cap
max_checks = 2       # check runs going at once across the workspaces; 0 for no cap
max_background_tests = 0  # background tests running at once across the workspaces; 0 for no cap
background_tests = true   # false: no background test starts anywhere, and every run asked for is refused
browse_root = "/srv/repos"  # the one tree frontends may browse and add from; unset: anywhere
```

The keys about TLS are described in [TLS](tls.md), [Client certificates](client-certificates.md),
[Revoking a client certificate](revoking.md) and [Finding the server](finding-the-server.md);
`clone_dir` in [Cloning](cloning.md); and `max_coders`, 4 unless set and 0 for no cap, and
`max_checks`, 2 unless set and 0 for no cap, which caps tasks' verifications, agents'
`run_check` calls and check-set runs together, beside `[habitats] local_pods`, in [Taking turns](../tasks/taking-turns.md).
`max_background_tests`, 0 unless set and meaning no cap, and `background_tests`, true unless set,
are the settings of [Background sets](../verification/background-sets.md); a negative
`max_background_tests` is refused naming `server.max_background_tests`. Both take effect under
`orbit serve` only, the only one that runs background tests: `orbit overview`'s in-process backend
runs none.

`min_free_memory_gb`, which once gated runs on the machine's free memory, is accepted and
ignored, so older config files still load: a number never negative, it starts no warning and
changes nothing, and the reference config no longer lists it. Containers' memory limits are gated
instead, as [Taking turns](../tasks/taking-turns.md#containers-memory-limits) says.

## Memory and the OOM killer

Agents and verification steps run in containers through the runner, each limited to its
`[habitats]` memory size, `memory_mb` for a step and its level's for a turn (see [How a turn runs in a container](../habitats/runs.md)), so one that
runs out of memory is killed inside its container, and stopping the container as its turn or
step ends stops everything it started. On Linux, every process orbit starts itself (git, MCP
servers, and the runner's Podman commands) gets an
`oom_score_adj` of 1000 before its program runs, and what those start in turn, such as builds
and test runners, inherits it, even what they start at once, so when memory runs out the kernel
kills a build or an agent rather than `orbit serve`. Each program is started through a one-line
script run by `/bin/sh`, which sets its own score and then execs the program in
its place, with the same arguments, directory and session, and the same environment but for what
a shell adds (`PWD`, and `SHLVL` in some shells); this costs about 1ms a
process, where the interpreter orbit used before cost a dozen for each of the thousands of git
commands a task runs. That holds for the programs orbit runs while blocking too, such as `git status` when
listing workspaces, which go through `run_first_to_kill`, the
blocking twin of the async start. orbit looks for the program first, where the system would, so one that's missing or can't be run raises the same error as before; a file that is executable but no program is run as a shell script, as the system's own search would. orbit's own
score is left as it was, and where the score can't be set (not Linux) the program runs as
before. With `max_checks` and the gate on containers' memory limits holding back check runs and
coders, this keeps a server from running out of memory.

## Browsing

Frontends can list the directories on the server's host, as its account sees
them, to find a repository to add (the protocol's `ListDirectory`, see
[Browsing the server's directories](../protocol/browsing.md)): repositories first, each marked, and the
workspace served at each, if any; the listing comes from the server, so it's the server's
filesystem a frontend on another machine browses. With `browse_root` set, an absolute directory,
frontends may browse and add workspaces by path within it alone, symlinks followed, so a link
inside it can't lead out, nor a path in a repository whose top level is outside it, and clone a repository on the server's host (an absolute path or a
`file://` URL) from within it alone too; remote URLs aren't fenced, and clones still go to
`clone_dir`. Unset, the server's account may browse
whatever it can read. Browsing starts in the directory holding the workspace added last (by
`AddWorkspace`, `--add` or a clone), if it's still there and inside `browse_root`; else at
`browse_root`, if set, else the server account's home directory. A local `orbit-tui chat` refuses browsing.

## Paths and errors

Paths in `[server]` may start with `~`, and a relative one is taken from the config directory,
so `cert = "tls/server.pem"` names `~/.config/orbit/tls/server.pem`; relative `--cert`, `--key`
and `--client-ca` are taken from the directory `orbit serve` starts in. `browse_root` is the
exception: it must be an absolute path to a directory.

An unknown key in `[server]`, or a value of the wrong type or out of range, stops `orbit serve`
with status 2 and a message naming the file and the key.
