---
name: layers
description: Orbit's map of code types — which packages hold Domain, Application, External, Execution and Entry code, where ports, adapters, wire models and tests go, and the import contracts that keep them apart. Use when placing or reviewing code in Orbit.
---

# Orbit's code types

| Type | Where it lives |
|---|---|
| Domain | `orbit.agent.domain`; `orbit.headless.overview_progress` (what `orbit overview` makes of events); `orbit.headless.overview_policy` (what `orbit overview` may do with its options); `orbit.headless.bundle_progress` (how `orbit overview` bootstraps the docs bundle); `orbit.headless.task_landing` (when a task `orbit overview` follows has settled); `orbit.headless.batch_status` (what `orbit batch status` says of the batches); `orbit.headless.batch_progress` (what `orbit batch` makes of the control plane's answers); `orbit.headless.habitat_progress` (what `orbit habitat` shows of the habitats and makes of a build's events); `orbit.headless.exchange_progress` (what `orbit batch`, `orbit habitat` and `orbit status` make of the greeting, refusals, the link and the events ending, with the one `Failed` the headless jobs share and the interrupted exit code 130); `orbit.headless.status_progress` (what `orbit status` makes of the control plane's answers); `orbit.headless.status_report` (what `orbit status` reports and how it prints it); `orbit.headless.drive_progress` (what the driving-orbit skill's driver says of sessions, tasks and events, which of them are working or wait for the owner, and its exit codes); `orbit.tracing.redaction` (what telemetry text may carry: redaction and cutting; its head-and-tail cut and marker are `orbit.wording`'s `keep_ends` and `join_ends`, which `orbit.agent.domain.storage` cuts stored events with too); `orbit.web.rules` (what each request to the web relay gets, from its `Host`, route, `Origin` and method, the file a request path names and how it's sent, and the code and reason a browser's WebSocket closes with); `orbit.web.closes` (the web relay's close codes, a contract shared with the web app's `web/src/link/closes.ts`); `orbit.protocol` (wire models, and in `orbit.protocol.batches` the pure rules and wording both sides share for a batch: `read_batch`, `put_batch` and `drop_batch`, the `word_*` functions and `find_batch`; and in `orbit.protocol.attachments` those for attaching files: `check_attachments`, `check_names_and_sizes`, `check_pages`, `check_role`, `sniff_kind`, `find_kind_by_name`, `find_media_type`, `word_size` and `word_no_attachments`, mirrored by the web app's `web/src/link/attachments.ts` through `attachments.cases.json`; and in `orbit.protocol.habitats` why a habitat's build, its confirmation or a task's work is refused, and how a habitat pause is worded: the `HabitatRefusal`, `ConfirmRefusal` and `WorkRefusal` reasons, `word_habitat_refusal`, `find_habitat_refusal_code`, `word_confirm_refusal`, `find_confirm_refusal_code`, `word_work_refusal`, `find_work_refusal_code` and `word_habitat_pause`; and in `orbit.protocol.scenarios` which scenario titles wait for the owner's approval, `is_waiting_for_approval`, and the name a scenario goes by, `SCENARIO_PREFIX`, `name_scenario` and `parse_scenario_name`, mirrored by the web app's `web/src/link/scenarios.ts` (`isWaitingForApproval`, `SCENARIO_PREFIX` and `nameScenario`) through `scenarios.cases.json`; and in `orbit.protocol.command_replies` the opening of a `run_command` reply, `word_exit_status`, mirrored by the web app's `web/src/link/commandReplies.ts` (`readExitStatus`) through `command_replies.cases.json`; and in `orbit.protocol.edits` why a task can't be edited, `edit_refusal` and `is_orbit_review`, mirrored by the web app's `web/src/view/edits.ts` (`findEditRefusal`, `isOrbitReview` and `quoteId`) through `edits.cases.json`, which also holds `orbit.protocol.models`' `ACTIVE_STATUSES` for `web/src/view/tasks.ts`' `ACTIVE_STATUSES`; and in `orbit.protocol.privacy` whether a secret file and the directories above it keep others out, for the backend, the client and telemetry alike: `is_too_open`, `can_others_write`, `can_others_swap`, `is_foreign` and `check_private_path`, with every file and directory mode orbit applies: `PRIVATE_FILE`, `PRIVATE_DIRECTORY`, `READABLE_FILE`, `EXECUTABLE_FILE`, `SHARED_FILE` and `SHARED_DIRECTORY`, where a new mode goes too) |
| Application | `orbit.agent.application`, with its ports and their exceptions in `application/ports.py`; the workflows in `orbit.headless`, with their `Connection` port |
| External | `orbit.agent.external`, one adapter per outside system; `orbit.telemetry`; `orbit.client`; `orbit.web.relay` (the web relay's server and its upstream opener) |
| Execution | `orbit.execution`: cancelling and shielding, `Background`, `SideBySide`, `TurnSlot`, `ThreadedSession`, `KeyedJobs` (at most one task per key), `PendingWrites` (readers of a key wait for the open writes naming it), `Crew` (many tasks owned together, each forgotten as it ends, all stopped on close), `Slots` and its `Seat` (a capped first-come, first-served line), racing (`read_next_before`: the next item of an async iterator before a pending future settles; `run_unless`: a piece of work, unless an interrupt ends first; `expire_when`: a block timed out once an interrupt ends), sleeping (`sleep_for`, through a port tests replace), readiness (`wait_until_ready`: a started process's probes, up to a number of tries an interval apart, until it's `Ready`, `Exited` or `TimedOut`), binding (`strip_bind_address`: a failed bind's `OSError` with the OS's bare reason, without the address `socket.create_server` and asyncio wrap it in), `ignore_change`, the shared no-op for any sync callback no one watches, and `ignore_awaited`, its async twin for any awaited callback no one watches, both taking whatever arguments they're called with. It imports no orbit package; a new generic helper goes here. |
| Entry | `orbit.cli` and `orbit.__main__` |
| Tools | `tools/`: development scripts run by checks and background sets (`affected_tests`, `mutation_round`, `fuzz_round`, `fuzz_profile`, `background_round`, `spec_checks`), outside the `orbit` package. Each script keeps the five types apart inside it: its rules are pure functions taking file contents, the project's pyproject and the clock as parameters; its reads of git, the disk and subprocesses sit in a few thin functions its entry wires. A fact `src`, `pyproject.toml` or another script already holds is read or imported from there, never copied; plumbing two scripts share goes in one module both import. |
| Round scripts | `tools/`: the scripts that run orbit's background rounds (`background_round.py`, `mutation_round.py`, `fuzz_round.py` and its pytest plugin `fuzz_profile.py`), narrow a test run to what a change affects (`affected_tests.py`) and run the spec folder's checks (`spec_checks.py`). Of `orbit` they import only `orbit.agent.domain`, the modules they use today being `background_findings`, `background_tests`, `mounts`, `proofs`, `spec_folder` and `verification`, and `orbit.wording`; the "Tools import only the domain and the shared wording" contract holds them to it. |
| The backend's door | `orbit.agent.api`: the names of the backend's three layers the CLI wires and runs, gathered in one module; the CLI's only way into `orbit.agent`. A name the CLI newly needs is added here. Tests import names from their defining modules. |
| Ports and tools | `orbit.tracing` (the tracing port, standard library and `orbit.wording` only, with the Domain rules of `orbit.tracing.redaction` beside it, and `orbit.tracing.names`, telemetry's span names and attribute keys, written once) and `orbit.profiling` (wired in by the CLI) |
| Shared wording | `orbit.wording`: pure helpers for words both the backend's domain and a frontend's view use, such as `join_in_words`. Standard library only. A new shared word goes here when it needs only the standard library, and in the protocol module beside the wire model it words when it words one, as `orbit.protocol.batches`' and `orbit.protocol.attachments`' `word_*` functions do. |

## What the import contracts hold

`pyproject.toml`'s import contracts, checked by `lint-imports`, keep this shape:

- The backend (`orbit.agent`) and the frontend in this repository (`orbit.headless`, which runs
  jobs such as `orbit overview` without a user interface) are independent; the terminal frontend
  is the `orbit-tui` repository's, which depends on this one. They meet only in
  `orbit.cli`, through `orbit.protocol`, which imports none of them. `orbit.headless` uses
  neither `orbit.client` nor a UI library, and its rules (`overview_progress`,
  `overview_policy`, `bundle_progress`, `task_landing`, `batch_status`, `batch_progress`,
  `habitat_progress`, `exchange_progress`, `status_progress`, `status_report`,
  `drive_progress`) do no
  I/O; each new
  headless rules module joins that contract's `source_modules` and the "Domain modules"
  contract's, and is named in the Domain row above.
- Which modules are Domain is written once, as the `source_modules` of the "Domain modules"
  contract in `pyproject.toml`, which holds them to no `orbit.execution`, CLI, client,
  telemetry, profiling, `asyncio`, `subprocess`, `uuid` or `time`. The mutation round's
  `list_domain_modules` reads that list from the checkout it mutates. A new Domain module outside
  `orbit.agent.domain` joins that contract, and is named in the Domain row above.
- The backend is layered external > application > domain, and uses no UI library (textual,
  rich, typer).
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
- The domain and the protocol record no telemetry. Tracing goes through `orbit.tracing`, and only
  `orbit.agent.domain.agent_errors` imports any of it, its Domain rules `orbit.tracing.redaction`,
  to clean any untrusted error an agent reports, such as Kiro's MCP error or a planner's failure
  (an ignored import in that contract and "Domain does no I/O"). Only
  the CLI uses `orbit.telemetry` (but for `orbit.agent.external.user_reference`, which reads its
  `TelemetrySettings`) and `orbit.profiling`; only the CLI and `orbit.web` use
  `orbit.client`.
- `orbit.execution` imports no orbit package, and neither the domain nor the protocol imports it.
- `orbit.wording` imports no orbit package, so the domain and the view may both use it.
- `tools/` imports of `orbit` only `orbit.agent.domain` and `orbit.wording`, directly; what
  those import in turn is theirs (`allow_indirect_imports`). `lint-imports` reads `tools` as a
  second root package beside `orbit`.
- `orbit.web`, the relay carrying the web frontend's WebSocket to the control plane, may use
  `orbit.client`, `orbit.protocol`, `orbit.execution`, the standard library and websockets, and
  not `orbit.agent`, `orbit.headless`, `orbit.cli`, telemetry, tracing, profiling,
  textual, rich or typer; only `orbit.cli` imports it. Its rules, `orbit.web.rules`, import no
  orbit package but `orbit.web.closes` and `orbit.wording`, and do no I/O (no `os`, `pathlib`, `json` or
  `mimetypes`); `orbit.web.closes` has its own contract holding it to no orbit package and none
  of those modules.

A change that adds a package or an outside dependency adds its contract.

## Where new things go

- **A Domain module** outside `orbit.agent.domain`: the "Domain modules" contract's
  `source_modules` in `pyproject.toml`, the one list the mutation round reads, and the Domain
  row above.
- **A port**: `application/ports.py`, with its exceptions. A one-function port is a documented
  `Callable` alias there.
- **An adapter**: `orbit.agent.external`, named technology first. The CLI chooses and wires the
  adapters.
- **Start-up recovery, opening workspaces and policy**: the backend. The CLI only builds and
  starts.
- **A message between frontend and backend**: a model in `orbit.protocol`. A contract both sides
  share is written there once, so neither side guesses.
- **Wording a frontend and `orbit status` share**: `orbit.protocol.status_words`.
- **A development script or its helpers**: `tools/`, under the Tools row; it follows the same
  naming, functional and docstring rules as `src`.
- **Tests**: flat in `tests/`, with helpers in helper modules. Test modules never import each
  other; `tests/test_contracts.py` holds that.
