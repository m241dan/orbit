---
type: concept
title: Code types
description: The five code types, where each lives in orbit, and the import contracts that keep them apart.
covers:
  - pyproject.toml
  - .orbit/skills/layers/SKILL.md
  - tests/test_contracts.py
  - tests/function_names.toml
---

# Code types

Every piece of orbit's code is one of five types, each with its own rules and tests, as the
`code-style` skill sets out: Domain holds the rules, Application the workflows, External one
adapter per outside system, Execution how work runs, and Entry builds and starts everything.
Imports point down: Entry, then External, then Application, then Domain, with Execution beside
Domain at the bottom.

| Type | Where it lives |
|---|---|
| Domain | `orbit.agent.domain`; `orbit.headless.overview_progress` (what `orbit overview` makes of events); `orbit.headless.overview_policy` (what `orbit overview` may do with its options); `orbit.headless.bundle_progress` (how `orbit overview` bootstraps the docs bundle); `orbit.headless.task_landing` (when a task `orbit overview` follows has settled); `orbit.headless.batch_status` (what `orbit batch status` says of the batches); `orbit.headless.batch_progress` (what `orbit batch` makes of the control plane's answers); `orbit.headless.habitat_progress` (what `orbit habitat` shows of the habitats and makes of a build's events); `orbit.headless.exchange_progress` (what `orbit batch`, `orbit habitat` and `orbit status` make of the greeting, refusals, the link and the events ending, with the one `Failed` the headless jobs share and the interrupted exit code 130); `orbit.headless.status_progress` (what `orbit status` makes of the control plane's answers); `orbit.headless.status_report` (what `orbit status` reports and how it prints it); `orbit.headless.drive_progress` (what the driving-orbit skill's driver says of sessions, tasks and events, which of them are working or wait for the owner, and its exit codes); `orbit.tracing.redaction` (what telemetry text may carry: redaction and cutting; its head-and-tail cut and marker are `orbit.wording`'s `keep_ends` and `join_ends`, which `orbit.agent.domain.storage` cuts stored events with too); `orbit.web.rules` (what each request to the web relay gets, from its `Host`, route, `Origin` and method, the file a request path names and how it's sent, and the code and reason a browser's WebSocket closes with); `orbit.web.closes` (the web relay's close codes, a contract shared with the web app's `web/src/link/closes.ts`); `orbit.protocol` (wire models, and in `orbit.protocol.batches` the pure rules and wording both sides share for a batch: `read_batch`, `put_batch` and `drop_batch`, the `word_*` functions and `find_batch`; and in `orbit.protocol.attachments` those for attaching files: `check_attachments`, `check_names_and_sizes`, `check_pages`, `check_role`, `sniff_kind`, `find_kind_by_name`, `find_media_type`, `word_size` and `word_no_attachments`, mirrored by the web app's `web/src/link/attachments.ts` through `attachments.cases.json`; and in `orbit.protocol.habitats` why a habitat's build, its confirmation or a task's work is refused, and how a habitat pause is worded: the `HabitatRefusal`, `ConfirmRefusal` and `WorkRefusal` reasons, `word_habitat_refusal`, `find_habitat_refusal_code`, `word_confirm_refusal`, `find_confirm_refusal_code`, `word_work_refusal`, `find_work_refusal_code` and `word_habitat_pause`; and in `orbit.protocol.scenarios` which scenario titles wait for the owner's approval, `is_waiting_for_approval`, and the name a scenario goes by, `SCENARIO_PREFIX`, `name_scenario` and `parse_scenario_name`, mirrored by the web app's `web/src/link/scenarios.ts` (`isWaitingForApproval`, `SCENARIO_PREFIX` and `nameScenario`) through `scenarios.cases.json`; and in `orbit.protocol.command_replies` the opening of a `run_command` reply, `word_exit_status`, mirrored by the web app's `web/src/link/commandReplies.ts` (`readExitStatus`) through `command_replies.cases.json`; and in `orbit.protocol.edits` why a task can't be edited, `edit_refusal` and `is_orbit_review`, mirrored by the web app's `web/src/view/edits.ts` (`findEditRefusal`, `isOrbitReview` and `quoteId`) through `edits.cases.json`, which also holds `orbit.protocol.models`' `ACTIVE_STATUSES` for `web/src/view/tasks.ts`' `ACTIVE_STATUSES`; and in `orbit.protocol.privacy` whether a secret file and the directories above it keep others out, for the backend, the client and telemetry alike: `is_too_open`, `can_others_write`, `can_others_swap`, `is_foreign` and `check_private_path`) |
| Application | `orbit.agent.application`, with its ports and their exceptions in `application/ports.py`; the workflows in `orbit.headless`, with their `Connection` port |
| External | `orbit.agent.external`, one adapter per outside system; `orbit.telemetry`; `orbit.client`; `orbit.web.relay` (the web relay's server and its upstream opener) |
| Execution | `orbit.execution` (see [Execution](execution.md)) |
| Entry | `orbit.cli` and `orbit.__main__` |
| Round scripts | `tools/`: the scripts that run orbit's background rounds (`background_round.py`, `mutation_round.py`, `fuzz_round.py` and its pytest plugin `fuzz_profile.py`), narrow a test run to what a change affects (`affected_tests.py`) and run the spec folder's checks (`spec_checks.py`). Of `orbit` they import only `orbit.agent.domain`, the modules they use today being `background_findings`, `background_tests`, `mounts`, `proofs`, `spec_folder` and `verification`, and `orbit.wording`; the "Tools import only the domain and the shared wording" contract holds them to it. The project's skills, `layers` and `lessons` among them, apply under `tools` as under `src`, as `.orbit/config.toml`'s `[[skills]]` entry says, so each script keeps the five types apart inside it: its rules are pure functions taking file contents, the project's pyproject and the clock as parameters, and its reads of git, the disk and subprocesses sit in a few thin functions its entry wires. A fact `src`, `pyproject.toml` or another script already holds is read or imported from there, never copied, and plumbing two scripts share goes in one module both import. |
| The backend's door | `orbit.agent.api`: the names of the backend's three layers the CLI wires and runs, gathered in one module; the CLI's only way into `orbit.agent`. A name the CLI newly needs is added here. Tests import names from their defining modules. |
| Ports and tools | `orbit.tracing` (the tracing port, standard library and `orbit.wording` only, with the Domain rules of `orbit.tracing.redaction` beside it, and `orbit.tracing.names`, telemetry's span names and attribute keys, written once) and `orbit.profiling` (wired in by the CLI) |
| Shared wording | `orbit.wording`: pure helpers for words both the backend's domain and a frontend's view use, such as `join_in_words`. Standard library only. A new shared word goes here when it needs only the standard library, and in the protocol module beside the wire model it words when it words one, as `orbit.protocol.batches`' and `orbit.protocol.attachments`' `word_*` functions do. |

The project's `layers` skill, in `.orbit/skills/layers/SKILL.md`, is this map as orbit's agents
get it, with the round scripts as its Tools row, and with where new ports, adapters, messages,
scripts and tests go.

## The import contracts

`pyproject.toml`'s import contracts, checked by `lint-imports`, keep this shape:

- The backend (`orbit.agent`) and the frontend in this repository (`orbit.headless`, which runs
  jobs such as `orbit overview` without a user interface) are independent; the terminal frontend
  is the `orbit-tui` repository's, which depends on this one. They meet only in
  `orbit.cli`, through `orbit.protocol`, which imports none of them. `orbit.headless` uses
  neither `orbit.client` nor a UI library, and its rules (`overview_progress`,
  `overview_policy`, `bundle_progress`, `task_landing`, `batch_status`, `batch_progress`,
  `habitat_progress`, `exchange_progress`, `status_progress`, `status_report`, `drive_progress`)
  do no I/O; each new headless rules module joins that contract's `source_modules` and the
  "Domain modules" contract's.
- Which modules are Domain is written once, as the `source_modules` of the "Domain modules"
  contract in `pyproject.toml`, which holds them to no `orbit.execution`, CLI, client,
  telemetry, profiling, `asyncio`, `subprocess`, `uuid` or `time`. The mutation round's
  `list_domain_modules` reads that list from the checkout it mutates. A new Domain module outside
  `orbit.agent.domain` joins that contract, and is named in the Domain row above.
- The backend is layered external > application > domain, and uses no UI library (textual,
  rich, typer). The domain does no I/O.
- `orbit.agent.domain.habitats` doesn't import `orbit.agent.domain.spec_folder`: the habitat's
  landing rule reads what a landing changed, `ChangedFiles`, never the spec folder's state.
- `orbit.cli` imports `orbit.agent` only through `orbit.agent.api`, never `orbit.agent.domain`,
  `orbit.agent.application` or `orbit.agent.external` directly; tests import names from their
  defining modules. `orbit/agent/__init__.py` imports nothing, so a module of one layer loads
  only what it imports.
- `orbit.agent.external` is the only place that uses mcp, uvicorn, starlette, httpx or httpx2, and the
  only place that reads PDFs, with pypdf, through `pypdf_reader`.
- `orbit.agent.external` is the only place that turns HTML into Markdown, with markdownify and
  BeautifulSoup (`bs4`), through `page_fetcher`.
- Only `orbit.agent.external` and the CLI, through `orbit.agent.api`, import the runner's modules
  (`runner_wire`, `runner_server`, `runner_client`, `podman_runner`, `gateway_wire`); the rest
  reach it through `HabitatRuntime`.
- The domain and the protocol record no telemetry. Tracing goes through `orbit.tracing`, which
  imports no orbit package but `orbit.wording`; only `orbit.agent.domain.agent_errors` imports any
  of it, its Domain rules `orbit.tracing.redaction`, to clean any untrusted error an agent reports,
  such as Kiro's MCP error or a planner's failure (an ignored import
  in that contract and "Domain does no I/O"); only `orbit.telemetry` uses OpenTelemetry, and only the CLI uses
  `orbit.telemetry` (but for `orbit.agent.external.user_reference`, which reads its
  `TelemetrySettings`) and `orbit.profiling`; only the CLI and `orbit.web` use `orbit.client`, which
  imports no orbit package but the protocol, `orbit.execution` and `orbit.wording`.
- `orbit.execution` imports no orbit package, and neither the domain nor the protocol imports it.
- `orbit.wording` imports no orbit package, so the domain and the view may both use it.
- `tools/` imports of `orbit` only `orbit.agent.domain` and `orbit.wording`, directly; what
  those import in turn is theirs (`allow_indirect_imports`). `lint-imports` reads `tools` as a
  second root package beside `orbit`.
- `orbit.web`, the relay carrying the web frontend's WebSocket to the control plane, may use
  `orbit.client`, `orbit.protocol`, `orbit.execution`, the standard library and websockets, and
  not `orbit.agent`, `orbit.headless`, `orbit.cli`, telemetry, tracing, profiling,
  textual, rich or typer; only `orbit.cli` imports it. Its rules, `orbit.web.rules`, import no
  orbit package but `orbit.web.closes` and `orbit.wording`, and do no I/O; `orbit.web.closes` has its own contract
  holding it to no orbit package and no I/O.

A change that adds a package or an outside dependency adds its contract. Test modules never
import each other, which `tests/test_contracts.py` holds.

## Function names

Functions are named with verbs and predicates as questions, as the `code-style` skill says. A
ratchet in `tests/test_contracts.py` holds every function under `src/orbit`, `tools`, `scripts`
and `benchmarks`, read with `ast`, to
a name whose first word, past any leading underscores, is one of the verbs in
`tests/function_names.toml`, or that starts with `is_`, `has_` or `can_`. A name whose last
word is one of the file's `result_nouns` (`refusal`, `losses`, `note`, `label` and the like)
must start with one of its `result_verbs` (`word_`, `find_`, `build_` and the like), so
`purge_refusal`, whose first word happens to be a verb, counts as a noun and
`word_purge_refusal` as a verb. Dunder methods,
properties, methods marked `@override`, pytest fixtures, and the hooks a framework calls by name
(`on_*`, `watch_*`, `action_*`, pytest's `pytest_*` and `test_*`, `compose` and the like,
`tzinfo`'s methods, `main`) are exempt. The same file's `nouns` are the
baseline of the noun names orbit had when the ratchet began, each keyed by module and qualified
name, as `orbit.agent.application.browsing:Browsing.listing`, so a name baselined for one function lets no
other function of that name through: a new noun-named function fails, and so does a baseline key
no noun-named function has any more, so the baseline only shrinks as functions are renamed.
`NOUN_BASELINE_SIZE` in the same test module pins how many entries the baseline holds: a list
longer than it fails, asking for the new function to be named as a verb, and a shorter one fails
until the constant is lowered to match. The web app's functions are held to the same verbs, with
their own baseline, `web_nouns`, as [the web app's code](web-frontend.md#names) says.

## Picking events in tests

Tests pick the events of a kind with `list_events_of(kind, events)` in `tests/agent_fakes.py`,
typed to the kind, with `sole(kind, events)` and `last_of(kind, events)` built on it and
`payloads_of(kind, envelopes)` beside them, all taking the kind first. The inline
`[e for e in events if isinstance(e, Kind)]` copies still in the tests are counted by a contract
in `tests/test_contracts.py`: `INLINE_FILTER_BASELINE_SIZE` pins the count, so a new copy fails,
and moving one onto the helper fails until the constant is lowered to match.

## Duration constants

Units live in types, as the `code-style` skill says, so a module-level duration is a
`timedelta` named for what it is, such as `PING_INTERVAL` or `STOP_GRACE`, and a call that takes
a float of seconds passes its `.total_seconds()`. A contract in `tests/test_contracts.py` fails on
a module-level constant under `src/orbit` named `*_SECONDS` or `*_MS`, asking for a timedelta. A
duration another program reads as a plain number is converted where it crosses, as
`SILENT_CALL_TIMEOUT` is, which the Claude CLI reads in milliseconds.

## Cap constants

A module-level cap is named `MAX_<thing>_<unit>`, such as `MAX_REPORT_BODY_BYTES` or
`MAX_MCP_LINE_BYTES`, or `MAX_<things>` for a count, such as `MAX_QUEUED_EVENTS` or
`MAX_PHASES`. A contract in `tests/test_contracts.py` fails on a module-level constant under
`src/orbit` named `*_LIMIT`, `*_LENGTH` or `*_CAP` that is assigned an integer expression,
naming each; its allow-list, `NON_CAP_NAMES`, holds the few that are fixed lengths rather than
caps, such as `SHORT_COMMIT_LENGTH` and `NETWORK_PREFIX_LENGTH`. String constants such as the
protocol's `PAUSED_FOR_USAGE_LIMIT` are not caps and pass.

## No comments

Code explains itself, as the `code-style` skill says, so two contracts in
`tests/test_contracts.py` keep it free of comments, each naming every `path:line` it finds. One
reads every `.py` file under `src/`, `tests/`, `benchmarks/`, `scripts/` and `tools/` with `tokenize`, so
text inside strings is never taken for a comment, and fails on a `#` comment other than a
shebang on line 1, an encoding line, or a tool's directive: `noqa`, `type:`, `pragma:`, `fmt:`,
`#lizard`, `ruff:`, `mypy:`, `pyright:` or `isort:`. The other reads the web app's `.ts`, `.tsx`,
`.js`, `.mjs` and `.css` files under `web/`, outside `node_modules/` and its build and report
directories, with a small scanner that skips strings, template literals (with their `${…}`) and
regular expressions, and in `.tsx` files JSX text (an element's text between its tags and `{…}`
children, where an apostrophe opens no string), reading the `/` of a closing tag `</b>` or a
self-closing `/>` as the tag's own, and a generic's `<` (a name followed by `,` or `extends`,
or by `>(` whose parentheses close before `=>` or `:`, as in `<T,>(x: T) => x`, never in an
element's text, so `<small>(optional)</small>` stays a tag) as no tag, and fails on a `//` comment or a `/* */` comment other than a `/** */` block,
a `/// <reference …/>`, a shebang, or a tool's directive: `biome-ignore`, `@ts-expect-error`,
`@ts-ignore`, `@vitest-environment`, `istanbul ignore`, `v8 ignore` or `c8 ignore`. CSS has only
`/* */` comments. Docstrings and `/** */` blocks stay; configuration files, shell scripts,
Containerfiles and Markdown aren't read.
