# Serving

- [Running orbit serve](orbit-serve.md): the control plane on its own, its flags, what it prints,
  one per state directory, and stopping it.
- [The default user config](default-user-config.md): the `config.toml` `orbit serve` writes when
  there's none.
- [The server settings](server-settings.md): the `[server]` table, browsing, and its paths and
  errors.
- [Cloning](cloning.md): adding a workspace by URL, and the server account's git credentials.
- [Purging](purging.md): removing a workspace with its records, and when that's refused.
- [Health checks](health-checks.md): `/healthz` and `/readyz`.
- [The token](token.md): what frontends show to connect, and rotating it.
- [TLS](tls.md): the three modes, and the checks on the certificate and key.
- [Certificates](certificates.md): `orbit certs init`, `server` and `list`.
- [Client certificates](client-certificates.md): mutual TLS and `orbit certs client`.
- [Bundles](bundles.md): one tar with all a client machine needs.
- [Revoking a client certificate](revoking.md): `revoked`, read for each new connection.
- [Keeping the CA's key offline](ca-key-offline.md): moving `ca-key.pem` off the server.
- [Certificates with openssl](openssl.md): making them all by hand.
- [TLS and connection errors](connection-errors.md): every message, and its fix.
- [Connecting](connecting.md): `--connect`, what a frontend verifies, and reconnecting.
- [Finding the server](finding-the-server.md): how a frontend finds the `orbit serve` running
  here, and what it does with none.
- [Named remotes](remotes.md): `[remotes.<name>]` and `--remote`.
- [Running orbit web](orbit-web.md): the web app's relay to an `orbit serve`, its flags, its
  `Host` and `Origin` rules, its close codes, and the SSH tunnel to it.
- [Checking on a server](status.md): `orbit status`, and the control-plane stream.
- [Driving orbit from an assistant](driving-skill.md): the `driving-orbit` skill, and its `drive`
  commands for sessions, messages, tasks and following work from a terminal.
- [Two machines](two-machines.md): a server and a laptop, end to end.
- [Hosting in a container](container.md): `deploy/Containerfile`, `deploy/compose.yaml` and
  `deploy/setup.sh`, behind nginx on loopback, your projects folder, importing your sessions,
  logging Claude in, connecting a terminal client on the server or over SSH, and what it protects.
- [Running the stack on podman](podman.md): rootless podman and podman-compose, what they do
  differently, reboots, and Ubuntu's AppArmor profile for pasta.
- [The container smoke test](smoke-test.md): `deploy/smoke.sh`.
