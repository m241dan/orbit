"""Telemetry's vocabulary: the names of orbit's spans, log records and span events, the keys of
their attributes, OpenTelemetry's ``gen_ai.`` keys and ``error.type`` among them, and the
values a command's outcome takes, each written once.

Every module that records telemetry, in the backend, ``orbit.telemetry`` and the TUI, writes
them and the metrics read them back, so a rename here renames both sides; spelled as literals in
each, a rename on one side would silently zero a metric. Dashboards and log queries name them
too, so each stays as it is. Metric instruments' names, such as ``orbit.tasks``, are not here:
each is written once, where its instrument is created.
"""

from typing import Final


class SpanName:
    """The names of orbit's spans."""

    COMMAND: Final = "orbit.command"
    CONNECTION: Final = "orbit.connection"
    TASK: Final = "orbit.task"
    TASK_WAIT: Final = "orbit.task.wait"
    TASK_RUN: Final = "orbit.task.run"
    AGENT_PROCESS: Final = "orbit.agent.process"
    AGENT_TURN: Final = "orbit.agent.turn"
    AGENT_REQUEST: Final = "orbit.agent.request"
    TOOL_CALL: Final = "orbit.tool.call"
    VERIFY_STEP: Final = "orbit.verify.step"
    PLANNER_TURN: Final = "orbit.planner.turn"
    CONSULTATION: Final = "orbit.consultation"
    REVIEW: Final = "orbit.review"
    CHECK_SET: Final = "orbit.check_set"
    STARTUP_CHECK: Final = "orbit.startup_check"
    HABITAT_DETECTION: Final = "orbit.habitat.detection"
    HABITAT_BUILD: Final = "orbit.habitat.build"
    HABITAT_PRUNE: Final = "orbit.habitat.prune"
    HABITAT_REGISTRIES: Final = "orbit.habitat.registries"
    HABITAT_GATEWAY: Final = "orbit.habitat.gateway"
    BATCH_STAGE: Final = "orbit.batch.stage"
    PAIR_INTEGRATION: Final = "orbit.pair.integration"
    PAIR_REOPEN: Final = "orbit.pair.reopen"
    MCP_CALL: Final = "orbit.mcp.call"
    EGRESS_REFUSAL: Final = "orbit.egress.refusal"
    TUI_ACTION: Final = "orbit.tui.action"


class RecordName:
    """The names of orbit's log records."""

    EVENT: Final = "orbit.event"
    COMMAND: Final = "orbit.command"
    AGENT_LAUNCH: Final = "orbit.agent.launch"
    LOG_LINE: Final = "orbit.log"
    OVERSIZE: Final = "orbit.log.oversize"


class SpanEventName:
    """The names of the events orbit records on its spans."""

    VERIFY_STEP: Final = "orbit.verify.step"
    TASK_GAVE_UP: Final = "orbit.task.gave_up"
    HABITAT_NEEDED: Final = "orbit.task.habitat_needed"
    MERGE_CONFLICT: Final = "orbit.merge.conflict"
    TRIGGER_PATHS_FAILED: Final = "orbit.trigger.paths_failed"
    TRIGGER_BUNDLE_FAILED: Final = "orbit.trigger.bundle_failed"
    TRIGGER_BUNDLE_UNREAD: Final = "orbit.trigger.bundle_unread"
    MCP_REFUSED: Final = "orbit.mcp.refused"
    HABITAT_CLEANUP_FAILED: Final = "orbit.habitat.cleanup_failed"
    HABITAT_CAPACITY_UNREAD: Final = "orbit.habitat.capacity_unread"
    EGRESS_REFUSED: Final = "orbit.egress.refused"
    FETCH_PAGE: Final = "orbit.fetch_page"


class AttributeKey:
    """The keys of the attributes orbit records on its spans, log records and metrics."""

    # Who and what for, shared across spans and records.
    WORKSPACE_ID: Final = "orbit.workspace.id"
    SESSION_ID: Final = "orbit.session.id"
    TASK_ID: Final = "orbit.task.id"
    AGENT_ID: Final = "orbit.agent.id"
    TURN_ID: Final = "orbit.turn.id"
    CLIENT: Final = "orbit.client"
    ROLE: Final = "orbit.role"
    RUNTIME: Final = "orbit.runtime"
    TRIGGER: Final = "orbit.trigger"
    LENS: Final = "orbit.lens"

    # Commands and events.
    COMMAND_TYPE: Final = "orbit.command.type"
    COMMAND_ID: Final = "orbit.command.id"
    COMMAND_OUTCOME: Final = "orbit.command.outcome"
    COMMAND_CODE: Final = "orbit.command.code"
    ATTACHMENTS_COUNT: Final = "orbit.attachments.count"
    ATTACHMENTS_BYTES: Final = "orbit.attachments.bytes"
    CONSULTATION_ID: Final = "orbit.consultation.id"
    TOOL_CALL_ID: Final = "orbit.tool_call.id"
    DECISION: Final = "orbit.decision"
    EVENT_TYPE: Final = "orbit.event.type"
    SEQ: Final = "orbit.seq"
    PROTOCOL_VERSION: Final = "orbit.protocol_version"

    # Tasks.
    TASK_TITLE: Final = "orbit.task.title"
    TASK_STATUS: Final = "orbit.task.status"
    TASK_REASON: Final = "orbit.task.reason"
    TASK_FIXES: Final = "orbit.task.fixes"
    TASK_WAIT_MS: Final = "orbit.task.wait_ms"
    FIX_ATTEMPTS: Final = "orbit.task.fix_attempts"
    CHECK_RUNS: Final = "orbit.task.check_runs"
    WAIT_POSITION: Final = "orbit.wait.position"
    WAIT_SLOTS_BUSY: Final = "orbit.wait.slots_busy"
    MERGE_RESULT: Final = "orbit.merge.result"
    FINDINGS_PREFIX: Final = "orbit.findings."
    FINDINGS_FIXED: Final = "orbit.findings.fixed"
    FINDINGS_GIVEN_UP: Final = "orbit.findings.given_up"
    CHECKS_CONFIG_CHANGED: Final = "orbit.checks.config_changed"
    CHECKS_RELOADED: Final = "orbit.checks.reloaded"
    CHECKS_TASK_CHECKS: Final = "orbit.checks.task_checks"

    # Verification.
    VERIFY_RESULT: Final = "orbit.verify.result"
    VERIFY_FAILED_STEP: Final = "orbit.verify.failed_step"
    VERIFY_SET: Final = "orbit.verify.set"
    VERIFY_STEP_NAME: Final = "orbit.verify.step.name"
    VERIFY_STEP_RESULT: Final = "orbit.verify.step.result"
    STARTUP_FIX_ADDED: Final = "orbit.startup_check.fix_added"

    # Habitats.
    HABITAT_SOURCE: Final = "orbit.habitat.source"
    HABITAT_STATE: Final = "orbit.habitat.state"
    HABITAT_CHANGED: Final = "orbit.habitat.changed"
    HABITAT_BUILD_REASON: Final = "orbit.habitat.build.reason"
    HABITAT_BUILD_OUTCOME: Final = "orbit.habitat.build.outcome"
    HABITAT_SLICE_OUTCOME: Final = "orbit.habitat.slice.outcome"
    HABITAT_PROOF_OUTCOME: Final = "orbit.habitat.proof.outcome"
    HABITAT_DIGEST: Final = "orbit.habitat.digest"
    HABITAT_SLICE_DIGEST: Final = "orbit.habitat.slice_digest"

    # The gateway's proxy's refusals.
    EGRESS_HOST: Final = "orbit.egress.host"
    EGRESS_CLIENT: Final = "orbit.egress.client_address"

    # fetch_page's calls.
    FETCH_URL: Final = "orbit.fetch.url"
    FETCH_OUTCOME: Final = "orbit.fetch.outcome"
    FETCH_BYTES: Final = "orbit.fetch.bytes"

    # Agents, their turns, tool calls and requests.
    AGENT_SKILLS: Final = "orbit.agent.skills"
    AGENT_SKILL_FILES: Final = "orbit.agent.skill_files"
    AGENT_EXIT_REASON: Final = "orbit.agent.exit_reason"
    AGENT_TURNS: Final = "orbit.agent.turns"
    AGENT_TOOL: Final = "orbit.agent.tool"
    AGENT_TOOL_NAMES: Final = "orbit.agent.tool_names"
    AGENT_TOOL_COUNTS: Final = "orbit.agent.tool_counts"
    AGENT_TOOL_CALLS_TOTAL: Final = "orbit.agent.tool_calls_total"
    REQUEST_ERROR: Final = "orbit.agent.request.error"
    SKILL_NAME: Final = "orbit.skill.name"
    SKILL_FILE: Final = "orbit.skill.file"
    TURN_REASON: Final = "orbit.turn.reason"
    TOOL_OUTCOME: Final = "orbit.tool.outcome"
    TOOL_PROGRAM: Final = "orbit.tool.program"
    PERMISSION_REJECTED: Final = "orbit.agent.permission_rejected"

    # Proxied MCP calls.
    MCP_SERVER: Final = "orbit.mcp.server"
    MCP_TOOL: Final = "orbit.mcp.tool"
    MCP_OUTCOME: Final = "orbit.mcp.outcome"
    MCP_APPROVAL: Final = "orbit.mcp.approval"
    MCP_APPROVAL_WAIT_MS: Final = "orbit.mcp.approval_wait_ms"

    # The planner and its consultations.
    PLANNER_DRAFTS: Final = "orbit.planner.drafts"
    PLANNER_END_REASON: Final = "orbit.planner.end_reason"
    CONSULTATION_ASKER: Final = "orbit.consultation.asker"
    CONSULTATION_CONSULTANT: Final = "orbit.consultation.consultant"
    CONSULTATION_WAIT_MS: Final = "orbit.consultation.wait_ms"
    CONSULTATION_OUTCOME: Final = "orbit.consultation.outcome"

    # Reviews.
    REVIEW_COMMITS: Final = "orbit.review.commits"
    REVIEW_ROUND: Final = "orbit.review.round"
    REVIEW_BATCH: Final = "orbit.review.batch"
    REVIEW_CAP: Final = "orbit.review.cap"
    REVIEW_FINDINGS: Final = "orbit.review.findings"
    REVIEW_SUGGESTIONS: Final = "orbit.review.suggestions"
    REVIEW_REFUSED: Final = "orbit.review.refused"
    REVIEW_OUTCOME: Final = "orbit.review.outcome"

    # Batches.
    BATCH_NAME: Final = "orbit.batch.name"
    BATCH_STAGE: Final = "orbit.batch.stage"
    BATCH_OUTCOME: Final = "orbit.batch.outcome"

    # Paired tasks.
    PAIR_ID: Final = "orbit.pair.id"

    # The TUI's actions.
    ACTION: Final = "orbit.action"

    # Orbit's own log lines, and the records sent in place of those too large to send.
    LOGGER: Final = "orbit.logger"
    LOG_NAME: Final = "orbit.log.name"
    LOG_SIZE: Final = "orbit.log.size"

    # What work cost.
    COST_USD: Final = "orbit.cost.usd"
    COST_CREDITS: Final = "orbit.cost.credits"

    # OpenTelemetry's GenAI conventions: the model, tool calls and tokens.
    GEN_AI_REQUEST_MODEL: Final = "gen_ai.request.model"
    GEN_AI_OPERATION_NAME: Final = "gen_ai.operation.name"
    GEN_AI_TOOL_NAME: Final = "gen_ai.tool.name"
    GEN_AI_TOOL_CALL_ID: Final = "gen_ai.tool.call.id"
    GEN_AI_TOKEN_TYPE: Final = "gen_ai.token.type"
    GEN_AI_INPUT_TOKENS: Final = "gen_ai.usage.input_tokens"
    GEN_AI_OUTPUT_TOKENS: Final = "gen_ai.usage.output_tokens"
    GEN_AI_CACHE_CREATION_TOKENS: Final = "gen_ai.usage.cache_creation.input_tokens"
    GEN_AI_CACHE_READ_TOKENS: Final = "gen_ai.usage.cache_read.input_tokens"

    # OpenTelemetry's general conventions.
    ERROR_TYPE: Final = "error.type"


class CommandOutcomeValue:
    """The values of ``orbit.command.outcome``."""

    ACCEPTED: Final = "accepted"
    REFUSED: Final = "refused"
