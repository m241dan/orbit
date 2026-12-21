---
type: concept
title: Two machines
description: A worked example of the control plane on a server and a chat on a laptop, under mutual TLS or TLS.
---

# Two machines

To run the control plane on a server, `orbit.example.lan` (192.168.1.20), and
chat from a laptop under mutual TLS: on the server, make the CA, the server's certificate and the
laptop's bundle with `orbit certs` (see [Certificates](certificates.md) and [Bundles](bundles.md)):

```sh
# On the server.
orbit certs init orbit.example.lan 192.168.1.20
orbit certs client laptop --bundle laptop.tar
```

put the `[server]` lines `init` printed in its `config.toml`, listening beyond loopback:

```toml
# The server's ~/.config/orbit/config.toml
[server]
host = "0.0.0.0"
tls = "mtls"
cert = "/home/me/.config/orbit/certs/server.pem"
key = "/home/me/.config/orbit/certs/server-key.pem"
client_ca = "/home/me/.config/orbit/certs/ca.pem"
```

and run `orbit serve`. Then fetch the bundle to the laptop over a trusted channel, unpack it,
keeping its permissions, add its remote to the laptop's `config.toml` and connect:

```sh
# On the laptop.
scp orbit.example.lan:laptop.tar . && ssh orbit.example.lan rm laptop.tar
mkdir -p -m 700 ~/.config/orbit/certs/laptop
tar -xpf laptop.tar -C ~/.config/orbit/certs/laptop && rm laptop.tar
cat ~/.config/orbit/certs/laptop/remote.toml >> ~/.config/orbit/config.toml
orbit-tui chat --remote laptop
```

The remote is named `laptop`, for the certificate; rename its table, `[remotes.laptop]`, in the
laptop's `config.toml` to connect by another name, such as `orbit-tui chat --remote work`.

Under `tls` instead (`tls = "tls"`, with `ca` in place of `client_ca`), there are no client
certificates or bundles: `orbit serve` makes the token on first start, and you copy `ca.pem` and
the token to the laptop over a trusted channel, keeping both readable by you alone, and name them
in a remote:

```sh
# On the laptop.
mkdir -p ~/.config/orbit/tls && chmod 700 ~/.config/orbit
scp orbit.example.lan:.config/orbit/certs/ca.pem ~/.config/orbit/tls/work-ca.pem
scp orbit.example.lan:.config/orbit/token ~/.config/orbit/work-token
chmod 600 ~/.config/orbit/work-token
```

```toml
# The laptop's ~/.config/orbit/config.toml
[remotes.work]
url = "wss://orbit.example.lan:7433/"
ca = "tls/work-ca.pem"
token_file = "work-token"
```

and connect with `orbit-tui chat --remote work`. In all, the server keeps `ca.pem`, `server.pem` and
`server-key.pem`, and the token under `tls` (`ca-key.pem` is best moved off it once the laptop's
certificate is made, see [Keeping the CA's key offline](ca-key-offline.md)); the laptop keeps its copy of
`ca.pem`, with `laptop.pem` and `laptop-key.pem` under `mtls`, or the token's copy under `tls`.
