---
type: concept
title: Kiro's limits and errors
description: Which of a Kiro agent's errors pause the run as an outage or its usage limit, the hourly retry, and which fail the task.
covers:
  - src/orbit/agent/domain/agent_errors.py
  - src/orbit/agent/domain/usage_limits.py
  - src/orbit/agent/external/kiro_acp_runner.py
---

# Kiro's limits and errors

An agent's error carries Kiro's message, followed by the types Kiro's ACP error gives in
parentheses (`Kiro could not load the available models. Please try again.
(ModelRegistryUnavailableError, SERVER_ERROR)`, see [Kiro's ACP updates](kiro-acp-updates.md#errors)).
It is Kiro's API not answering when it is labelled `SERVER_ERROR`, whatever its words, or when it
names a
connection failure (`dispatch failure`, as Kiro says when it can't reach its service), an HTTP
server error (`HTTP 503`, `status code: 500`) or an overload, which pauses the run as an outage
does (see [API outages](../tasks/api-outages.md)), and ends a conversational role's turn in error
(`Kiro's API isn't answering, so the planner couldn't reply; send your message again later.`);
otherwise it's Kiro's usage limit when it mentions a limit, a quota or credits (`Monthly credit
limit reached`), which pauses the run too. Kiro's limits reset monthly and its errors give no
reset time, so a run its limit stopped tries again every hour (see
[Usage limits](../tasks/usage-limits.md)). Any other error fails the task with Kiro's own message.

The `SERVER_ERROR` label always makes an error an outage, even one that mentions a limit; only an
error not labelled `SERVER_ERROR` and naming no outage is a usage limit when it mentions a limit, a
quota or credits. Kiro's wordings for its limits and outages are mostly guessed, so if one of
them fails a task rather than pausing the run, or an error that's neither pauses it, please report
its message. `Kiro couldn't connect to orbit's MCP server at <url>` is orbit's own failure, not
Kiro's, so it never pauses the run, whatever the reason Kiro gave after it (`: fetch failed`, or a
`HTTP 503` from orbit's side) says. Which runtime's work a pause stops is in [Pauses](../tasks/pauses.md).

## When orbit's tools can't be reached

`word_mcp_unreachable(url, reason, token)` in `orbit.agent.domain.agent_errors` words that error
in full, beside the `KIRO_MCP_UNREACHABLE` prefix `kiro_failure` looks for and
`clean_agent_error`, which cleans any untrusted error an agent reports:
`Kiro couldn't connect to orbit's MCP server at <url>: <reason>`, without `: <reason>` when Kiro
gave none or it cleans to nothing. Kiro's reason is untrusted, so it's cleaned first: the agent's
`token` and [known secrets](../telemetry/redaction.md) redacted by `redact_text`, any `Bearer <x>`,
with or without `Authorization:` before it, by `redact_bare_bearer`, both from
`orbit.tracing.redaction` and writing its one `[redacted:bearer-token]` mark, control characters
dropped and line breaks made spaces, and cut to 300 characters (`LONGEST_MCP_ERROR`) with `…`.
[Running Kiro over ACP](kiro-acp-runner.md) raises it, with the translation's `mcp_error` as the
reason.

The [Kiro runtime plan](../plans/00032-feature-kiro-runtime.md) records the requirements.
