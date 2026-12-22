# Runtimes

- [How agents reach orbit](reaching-orbit.md): orbit's MCP server and each agent's token.
- [Running agents on Claude Code](claude.md): the flags and variables the `claude` CLI is started
  with.
- [Workspace levels and web access](workspace-levels.md): `none`, `read`, `write` and `shell`,
  web access, the older tool access, and picking them for a session.
- [What a role's agents may use](role-tools.md): a role's tools table, orbit's tools, the
  workspace level, web access and MCP servers.
- [The ACP client](acp-client.md): JSON-RPC requests, notifications and messages with an agent
  that speaks the Agent Client Protocol.
- [Running agents on Kiro](kiro.md): putting roles on Kiro, running each turn over ACP, Kiro's
  updates and its credits.
- [Running Kiro over ACP](kiro-acp-runner.md): a Kiro agent's turn as a new `kiro-cli acp`
  session, waiting for orbit's MCP server before prompting.
- [Kiro's ACP updates](kiro-acp-updates.md): Kiro's V3 notifications and prompt result as orbit's
  events, with the turn's credits.
- [Kiro's agent configs](kiro-agent-configs.md): the V3 config written for each Kiro agent's run,
  and the selectors and permission rules each level gives.
- [Kiro's models and effort](kiro-models.md): Kiro's aliases and full ids, and effort its models
  ignore.
- [Kiro's limits and errors](kiro-errors.md): which errors pause the run, the hourly retry, and
  which fail the task.
- [MCP servers](mcp-servers.md): the external servers a project declares for its roles, and what's
  refused.
- [MCP credentials](mcp-credentials.md): the variables servers reference, from orbit's environment
  or a private `credentials.toml`.
- [Proxied tools](proxied-tools.md): how agents see and call servers' tools, the connections, and
  failures.
- [Approving calls](approving-calls.md): calls held until you allow or deny them.
- [Your machine's MCP servers](user-mcp-servers.md): pointing a declared server at your machine's
  copy.
