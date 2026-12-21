---
type: concept
title: Bundles
description: The one tar orbit certs client --bundle writes with all a client machine needs, and unpacking it there.
covers:
  - src/orbit/cli/certs.py
  - src/orbit/agent/domain/client_bundle.py
  - src/orbit/agent/domain/bundle_target.py
---

# Bundles

`--bundle <file>` writes, besides the pair, one tar holding all the client machine
needs, readable by you alone: `ca.pem`, `laptop.pem`, `laptop-key.pem` (readable by its owner
alone in the tar too) and `remote.toml`, the lines that name the server in the client's
`config.toml`, with the files where they're unpacked, in `~/.config/orbit/certs/laptop/`:

```sh
orbit certs client laptop --bundle laptop.tar
```

```toml
# Add these lines to ~/.config/orbit/config.toml, then connect with orbit-tui chat --remote laptop.
[remotes.laptop]
url = "wss://orbit.example.lan:7433"
ca = "~/.config/orbit/certs/laptop/ca.pem"
cert = "~/.config/orbit/certs/laptop/laptop.pem"
key = "~/.config/orbit/certs/laptop/laptop-key.pem"
```

`url` is `wss://` with the server certificate's first name (the first name given to `init` or
`server`) and `port` in `[server]` (7433 unless set), or the `wss://` URL `--url` gives, such as
`--url wss://orbit.example.com:9000` for a proxy in front. These stop it with status 2 before
anything is issued: no `server.pem` without `--url` (naming `--url`), `--url` without
`--bundle`, a `--url` that isn't `wss://` (`ws://` too, as the client certificate works over TLS
alone), an invalid `config.toml`, and a file already at the bundle's path, which `--force`
replaces (issuing a new certificate for a client that has one, as in
[Client certificates](client-certificates.md)). A bundle that can't be
written stops it with status 2 once the pair is written, naming the file. Copy the bundle to the
client machine over a trusted channel, unpack it into the directory its `remote.toml` names,
keeping the files' permissions (`tar -p`), add its lines to the client's `config.toml`, and
connect by the remote's name:

```sh
scp laptop.tar laptop.lan:                      # on the server, to the laptop
# On the laptop.
mkdir -p -m 700 ~/.config/orbit/certs/laptop
tar -xpf laptop.tar -C ~/.config/orbit/certs/laptop && rm laptop.tar
cat ~/.config/orbit/certs/laptop/remote.toml >> ~/.config/orbit/config.toml
orbit-tui chat --remote laptop
```

The bundle holds the client's key, so remove it from both machines once it's unpacked.

The [orbit certs plan](../plans/00026-feature-orbit-certs.md) records the requirements.
