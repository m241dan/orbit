---
type: concept
title: Redacting and cutting telemetry text
description: The pure functions in orbit.tracing.redaction that replace secrets with [redacted:<kind>] and cut long text to its head and tail before it's sent as telemetry.
covers:
  - src/orbit/tracing/redaction.py
---

# Redacting and cutting telemetry text

`orbit.tracing.redaction`, standard library only like the rest of `orbit.tracing`, holds the
pure functions that make text safe and small enough to send as telemetry. The log pipeline
applies `prepare_body` to every log record's body, with `log_field_kb` as its limit and the OTLP
headers' values as known secrets (see [Exporting and warnings](exporting.md)); the
[agent-analysis plan](../plans/00058-feature-agent-analysis-telemetry.md) describes the rest.

## Redaction

`redact_text(text, secrets)` replaces each secret with `[redacted:<kind>]`:

- **Known secrets**: the keys of `secrets`, each mapped to its kind, such as `orbit-token` or
  `otlp-header`. One shorter than 8 characters, or empty, is ignored, so a short header value
  doesn't blank common text. Longer ones are matched first, so a secret inside another doesn't
  leave a part behind.
- **Prefix-anchored patterns**, each prefix only where it starts a token: at the start of the
  text or after anything but a letter, digit, `_` or `-`, so `risk-assessment-framework-v2` or
  `task-management-service-api` stays as it is:

  | Pattern | Kind |
  |---|---|
  | `sk-ant-…` | `anthropic-key` |
  | `sk-` and 20 or more of `[A-Za-z0-9_-]` | `openai-key` |
  | `ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`, `github_pat_` tokens | `github-token` |
  | `AKIA` and 16 of `[0-9A-Z]` | `aws-access-key` |
  | `xoxb-`, `xoxp-` tokens | `slack-token` |
  | a `-----BEGIN … PRIVATE KEY-----` line to the next `-----END … PRIVATE KEY-----` line, or with none, to the end of the base64 and header lines after it | `private-key` |
  | the credential after `Authorization: Bearer `, any case, also written as JSON (`"Authorization": "Bearer …"`), a Python repr or with `=`, up to whitespace, a quote, `,` or `;` | `bearer-token`, keeping the header and its quotes |

A private key cut short, by the store's head-and-tail cut, `head id_rsa` or a streamed chunk,
still has its body redacted: without an END line, redaction stops at a blank line or at a line
holding anything but base64, spaces and `:,-`. END lines are found once for the whole text, so
megabytes of BEGIN lines without one take linear time.

There are no shape or entropy rules, so commit SHAs, UUIDs and ordinary words stay as they are.

## Cutting

`cut_text(text, limit_bytes, setting)` returns `text` whole if it's no longer than `limit_bytes`
in UTF-8, or if the limit is 0. Otherwise it keeps the first and last half of the limit around
`… 172 KB cut by orbit's <setting> …` on a line of its own, dropping a character split at either
end rather than garbling it. The marker has the same shape as the store's `tool_output_kb` cut.

## Bodies

`prepare_body(value, limit_bytes, secrets, setting)` takes a JSON-able value and redacts, then
cuts, every string in it, however deeply nested in mappings and sequences, so a command's argv
tuple or a `MappingProxyType` is redacted as a list or dict would be. It returns a tuple for a
tuple, a dict for any other mapping and a list for any other sequence; dict keys, numbers,
bools, `None`, `bytes` and `bytearray` stay as they are. Redacting first means a secret straddling the cut is never half kept.
