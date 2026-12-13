# Habitats

- [Habitat settings](settings.md): `[habitats] enabled` in your `config.toml`, the experimental
  switch, off by default, that will run agents' work in trees made from a mirror of each
  repository.
- [Mirrors and checkouts](mirrors.md): each workspace's bare mirror in orbit's state directory
  and the shared checkouts made from it, their refs under `refs/orbit`, and the alternates
  check.
- [The runner](runner.md): `orbit runner`, the one process that talks to Podman: its options, its
  socket and who may open it, the requests it serves, every refusal, and the leftovers it removes
  as it starts.
