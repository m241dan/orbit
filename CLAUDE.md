# Orbit

Orbit is a backend (`orbit.agent`), with a web app (`web/`) and command-line frontends over its
protocol, that runs coding agents
through its own MCP server, in habitat containers it starts through `orbit runner`, and verifies
their work. The terminal frontend lives in its own repository, `orbit-tui`. README.md covers
installing it and a quick start; `docs/index.md`, the root of the docs bundle, describes how it
works, and its `docs/development/` area how orbit's code is laid out and checked.

Orbit's conventions live in skills, which orbit gives its own agents in their instructions.
Before changing code in a session outside orbit, read these, and the files their sections
point to:

- `src/orbit/agent/external/skills/code-style/SKILL.md`: how code is built here.
- `src/orbit/agent/external/skills/python/SKILL.md`: the Python tools and conventions.
- `src/orbit/agent/external/skills/application/SKILL.md`: what an application's code types
  hold.
- `.orbit/skills/layers/SKILL.md`: where each code type lives in Orbit, and the import
  contracts.
- `.orbit/skills/orbit/SKILL.md`: Orbit's own rules for agents, git, modes, the protocol,
  telemetry and tests.
- `.orbit/skills/lessons/SKILL.md`: the questions to settle before writing tests, and to check a
  diff against before the final check run.

`.orbit/config.toml` lists the checks every change must pass. Run everything through uv, such
as `uv run pytest tests/test_roles.py`.
