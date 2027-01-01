---
type: concept
title: Redacting and cutting telemetry text
description: The pure functions in orbit.tracing.redaction that replace secrets with [redacted:<kind>], cut long text to its head and tail, and replace a log record over 1 MB with a small oversize one before it's sent as telemetry.
covers:
  - src/orbit/tracing/redaction.py
---

# Redacting and cutting telemetry text

`orbit.tracing.redaction`, on the standard library, the rest of `orbit.tracing` and
`orbit.wording` (the one module of `orbit.tracing` that imports it), holds the pure functions that make text safe and small enough to send as telemetry. The log pipeline
applies `prepare_record` to every log record, preparing its body with `prepare_body`, with
`log_field_kb` as its limit and the OTLP headers' values as known secrets (see
[Exporting and warnings](exporting.md)); the
[agent-analysis plan](../plans/00058-feature-agent-analysis-telemetry.md) describes the rest.

## Redaction

`redact_text(text, secrets)` replaces each secret with `[redacted:<kind>]`:

- **Known secrets**: the keys of `secrets`, each mapped to its kind, such as `orbit-token` or
  `otlp-header`. One shorter than 8 characters, or empty, is ignored, so a short header value
  doesn't blank common text. Longer ones are matched first, so a secret inside another doesn't
  leave a part behind.
- **Prefix-anchored patterns**, each prefix only where it starts a token: at the start of the
  text, after anything but a letter, digit, `_` or `-`, or after an escape such as `\n`, `\t`,
  `\r`, `\"`, `\'` or `%3D`, so `risk-assessment-framework-v2` or
  `task-management-service-api` stays as it is but a token inside escaped JSON, a repr or a
  URL-encoded query doesn't:

  | Pattern | Kind |
  |---|---|
  | `sk-ant-…` | `anthropic-key` |
  | `sk-` and 20 or more of `[A-Za-z0-9_-]` | `openai-key` |
  | `ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`, `github_pat_` tokens | `github-token` |
  | `AKIA` and 16 of `[0-9A-Z]` | `aws-access-key` |
  | `xoxb-`, `xoxp-` tokens | `slack-token` |
  | the userinfo of a URL with a password, `scheme://user:password@`, anchored on the `://` before it and the `@` after it, also inside JSON or an error message; the user is replaced too, as it can be a token, so `https://alice:pw@host/r` becomes `https://[redacted:url-credential]@host/r`. The user and password may hold `,` and `;`, as RFC 3986 allows unencoded, and the password an unencoded `@`, running to the last `@` before the next `/`, whitespace, `?` or `#`, so `https://u:pa,ss@host/r` and `https://u:p@ss@host/r` are redacted whole. Neither holds a quote, `<`, `>`, a bracket (`()`, `[]`, `{}`) or a backslash, which RFC 3986 doesn't allow unencoded and which close a URL in JSON, markup or prose, so in `{"url":"https://u:p@h","email":"me@x.org"}` the host and the next field stay. A marker an earlier pattern left in the userinfo, such as the user's `[redacted:github-token]`, is replaced with the rest. A URL with no password, such as `ssh://git@host/repo`, `git@host:path` or `https://host/repo`, and `a:b@c` without `://` before it stay as they are | `url-credential` |
  | a `-----BEGIN … PRIVATE KEY-----` line to the next `-----END … PRIVATE KEY-----` line, or with none, to the end of the base64 and header lines after it | `private-key` |
  | the credential after `Authorization: Bearer `, any case, also written as JSON (`"Authorization": "Bearer …"`), a Python repr, with backslash-escaped quotes (`{\"Authorization\": \"Bearer …\"}`) or with `=`, up to whitespace, a quote, a backslash, `,` or `;` | `bearer-token`, keeping the header and its quotes |

A private key cut short, by the store's head-and-tail cut, `head id_rsa` or a streamed chunk,
still has its body redacted: without an END line, redaction stops at a blank line or at a line
holding anything but base64, spaces and `:,-`. An escaped line break, a literal `\n` or `\r\n`
as in a JSON `private_key` field, counts as a line break, so an escaped key's body is redacted
too. END lines are found once for the whole text, so
megabytes of BEGIN lines without one take linear time.

There are no shape or entropy rules, so commit SHAs, UUIDs and ordinary words stay as they are.

A `Bearer <x>` without an `Authorization` header before it stays as it is in telemetry.
`redact_bare_bearer(text)` redacts that too: the credential after every `bearer`, any case, up to
whitespace, a quote, `,` or `;`, header or not. Both write the one mark `BEARER_MARK`,
`[redacted:bearer-token]`. The Domain's wording of Kiro's MCP error cleans Kiro's reason with
both (see [Kiro's limits and errors](../runtimes/kiro-errors.md#when-orbits-tools-cant-be-reached)),
the one Domain module importing this one, by an ignored import in the "Neither the domain nor the
protocol traces" and "Domain does no I/O" contracts.

## Cutting

`cut_text(text, limit_bytes, setting)` returns `text` whole if it's no longer than `limit_bytes`
in UTF-8, or if the limit is 0. Otherwise it keeps the first and last half of the limit around
`… 172 KB cut by orbit's <setting> …` on a line of its own, dropping a character split at either
end rather than garbling it. The cut, its marker and its size wording come from `orbit.wording`'s
`keep_ends` and `join_ends`, which `cut_text` and the slice cut under [Bodies](#bodies) both use,
as the store's `tool_output_kb` cut does, so the two markers have the same shape.

`cut_span_text(text)` makes text safe for a span's error, which no log record's limit reaches: it
redacts and cuts `text` as a body's string is (see [Bodies](#bodies)), to `LONGEST_SPAN_TEXT`
(4 KB), its marker naming orbit's `span text limit`. A background round's broken reason goes on
its span that way (see [Check spans](check-spans.md#background-rounds)).

## Bodies

`prepare_body(value, limit_bytes, secrets, setting)` takes a JSON-able value and redacts, then
cuts, every string in it, however deeply nested in mappings and sequences, so a command's argv
tuple or a `MappingProxyType` is redacted as a list or dict would be. It returns a tuple for a
tuple, a dict for any other mapping and a list for any other sequence; numbers, bools and
`None` stay as they are, and so do dict keys JSON allows (strings, numbers, bools and `None`). Redacting first means a secret straddling the cut is never
half kept.

A string far longer than the limit, at least twice half the limit plus 8192 characters, has
only a head and a tail slice redacted, so a several-MB tool result costs about what one of
128 KB does (about 30 ms, where redacting it whole took a second). Each slice keeps
4096 characters past half the limit and ends, or starts, at an edge no secret can straddle: a
comma or a semicolon not inside a URL's userinfo (after a `://` and before an `@`, with no `/`, whitespace, `?`, `#`, quote, `<`, `>`, bracket or backslash between; each is looked for within 4096 characters, and a side whose 4096 characters hold none of those, with text beyond them, counts as reaching one, as a password may be longer), or whitespace that doesn't follow `authorization`, `bearer`, `:`, `=` or a
quote, where no occurrence of a known secret holds the character there or the one before. When
redaction leaves a slice under half the limit, its edge moves on past the shortfall, at most
eight times. The result is the cut that redacting the whole string gives, except the marker
counts the middle as it was, unredacted. The whole string is redacted as before when
there's no such edge within 4096 characters, when a slice stays short, or when a
`-----BEGIN` line comes before the tail, as a private key may run from it into the tail.
Known secrets are compiled once for each set of secrets, not again for every string.

It fails closed in five more ways, as it's the last barrier before log records leave the machine:

- **Structured `Authorization` headers**: a value under a mapping key, or second in a
  two-item sequence whose first item is, `authorization` or `proxy-authorization`, any case, as
  a string or as `bytes` (such as ASGI raw headers, `[(b"authorization", b"Bearer eyJ…")]`), has
  its credential redacted. The value may be a string, `bytes` (decoded as UTF-8 and sent as a
  string), or a list or tuple of them, as a multi-valued header is. The credential is the first
  token after any leading whitespace and one scheme word, up to whitespace, a quote, `,` or `;`;
  the scheme word and the rest stay as written. After `Bearer`, any case, it becomes
  `[redacted:bearer-token]`; after another scheme, such as `Basic`, or with no scheme at all,
  `[redacted:authorization-credential]`. So `{"headers": {"Authorization": "Bearer eyJ…"}}`,
  `{"Authorization": ["Bearer eyJ…"]}`, `{"Authorization": " Basic dXNl…"}` and a bare
  `{"Authorization": "eyJ…"}` don't keep an opaque credential no pattern knows. `"Bearer …"`
  under any other key, and a three-item sequence, stay.
- **Bytes**: a `bytes` or `bytearray` value becomes a marker naming its type,
  `[unserialisable: bytes]`, never its repr, as a secret written with escapes in a repr could
  slip past redaction.
- **Other keys**: a dict key JSON can't hold, such as a tuple or bytes, becomes the same kind of
  marker, `[unserialisable: tuple]`, rather than being skipped, so the record still shows the
  field was there. A marker that is already a key, from an earlier key of the same type or a
  string key equal to it, takes the first free number after its type, such as
  `[unserialisable: tuple #2]`, so every field keeps its value; string keys stay as they are.
- **Sets and dataclasses**: a `set` or `frozenset` becomes a list of its items, each prepared
  like any value and sorted by its JSON text, so the same set always gives the same list. A
  dataclass instance becomes a mapping of its fields' names to their values, prepared like any
  mapping, leaving out `field(repr=False)` fields as its repr would, the usual way to keep a
  credential out of text. Bytes they hold become the marker, as their repr would escape a secret
  past redaction.
- **Cycles**: a mapping, sequence, set or dataclass instance met again inside itself, such as a
  dict holding itself or a dataclass whose `parent` is itself, becomes a marker naming its type,
  `[cycle: dict]`, so preparing never recurses without end. The same value twice side by side,
  as in `[x, x]`, is prepared both times.
- **Other types**: any other object becomes its `str` and is redacted and cut like any string,
  so a secret it holds is never passed through unseen.

## Records

`prepare_record(name, body, attributes, limit_bytes, secrets)` returns a `PreparedRecord`: the
event name, the JSON body text and the attributes to send. The body is `body` prepared as
`prepare_body` says, under `log_field_kb`, as JSON. Serialising never raises: an attribute of a
type the port doesn't allow is sized by its marker, so an odd payload can't fail the workflow
being recorded. When the body's text and the attributes'
JSON take over `LARGEST_RECORD` (1 MB) together, exactly 1 MB being sent whole, it returns a
`RecordName.OVERSIZE` (`orbit.log.oversize`) record instead: an empty body, `orbit.log.name` and
`orbit.log.size` (the original name and size in bytes), and of the original attributes only the
ids: bools, numbers and strings of at most 256 bytes in UTF-8. Longer strings and sequences are
left out, so the replacement stays small even when a large attribute made the record too large.
