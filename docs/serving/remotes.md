---
type: concept
title: Named remotes
description: The [remotes.<name>] tables of your config.toml, and --remote, by which a frontend joins the control plane one names.
covers:
  - src/orbit/agent/domain/remotes.py
  - src/orbit/agent/external/user_config.py
  - src/orbit/cli/finding.py
  - src/orbit/cli/joining.py
---

# Named remotes

Each `[remotes.<name>]` table in your `config.toml` names a control plane, and
`--remote <name>`, which `orbit web` and `orbit status` take, as `orbit-tui chat` does, connects
to it as `--connect` would with its settings:

```toml
[remotes.work]
url = "wss://orbit.example.lan:7433/"  # wss://, or ws:// to loopback
ca = "tls/work-ca.pem"                  # verifies the server (default: the system's trusted CAs)
token_file = "work-token"               # the token to show (default: token in the config directory)
# or, for a server serving mTLS, a client certificate rather than the token:
# cert = "tls/laptop.pem"
# key = "tls/laptop-key.pem"            # chmod 600
```

A relative path is taken from the config directory, and `~` is expanded. `--ca` given beside
`--remote` replaces the remote's `ca`, and `--token-file`, or `--cert` and `--key`, its token or
certificate. A remote not configured stops it with status 2, listing the names that are (or saying
none are); so do an unknown key in a remote, a `url` that isn't `wss://` or `ws://`, `cert`
without `key` or the reverse, or `cert` and `key` with `token_file`, each naming the file and the
key. `--remote` can't go with `--connect`, and `--state-dir` stops it, as it does with
`--connect`.

The [TLS, mTLS and named remotes plan](../plans/00011-feature-tls-and-remotes.md) records the
requirements.
