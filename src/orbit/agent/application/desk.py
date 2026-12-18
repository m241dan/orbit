"""The desk every lane shares: it launches agents, routes their calls by token, and owns
the agent registry and the host they reach orbit through.

Whatever answers an agent's calls, a task's :class:`AgentRun` or the planner's conversation, is
a :class:`CallTarget` opened on the desk; :func:`dispatch` answers a call with the tools the
agent's role allows, among them those the desk answers for every target (:meth:`AgentDesk.tools`).
A call to a proxied tool, one of an MCP server's, goes to the desk's :class:`ToolProxy` instead.
"""

import asyncio
import uuid
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Collection,
    Iterator,
    Mapping,
    Sequence,
)
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from typing import Any, Protocol, runtime_checkable

from orbit.agent.application.agent_trace import AgentProcess, AgentTracing
from orbit.agent.application.container_memory import UNLIMITED, ContainerMemory
from orbit.agent.application.content_trace import AgentFacts, record_launch
from orbit.agent.application.failures import unexpected
from orbit.agent.application.gateway_link import GatewayLink, GatewayRoute
from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.application.page_fetching import PageFetching, build_fetch_page
from orbit.agent.application.ports import (
    AgentHost,
    AgentLaunch,
    AgentLauncher,
    CoderTree,
    ContainerScanner,
    Copies,
    FileNames,
    HostFailed,
    LiveProcesses,
    PdfReader,
    PlannerRoleReader,
    ProposePair,
    Publish,
    ReadChecks,
    ReadFailed,
    Reply,
    ReviseContract,
    RuntimeFailed,
    TakeProposal,
    TempDirs,
    Tool,
    ToolListing,
    Uploads,
)
from orbit.agent.application.run_mounts import RunMounts, RunPlace
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.skill_delivery import SkillDelivery
from orbit.agent.application.task_pairs import NO_PEER_MAIL, PeerMail
from orbit.agent.application.tool_call_approvals import ToolCallApprovals
from orbit.agent.application.tool_proxy import Caller, McpProxying, ToolProxy
from orbit.agent.application.turn_containers import (
    ContainedTurn,
    TurnContainers,
    TurnSite,
    enter_turn_container,
)
from orbit.agent.domain.agent_task import Limits, read_progress_note
from orbit.agent.domain.agents import Agent, AgentRegistry
from orbit.agent.domain.checks import ConfiguredChecks
from orbit.agent.domain.contract_changes import (
    add_contract_change,
    read_change_request,
    word_contract_change,
)
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.machine import Machine
from orbit.agent.domain.mcp_proxy import ProxiedTool, is_proxied, word_refusal
from orbit.agent.domain.merge_pass import Dismissal, ReviewSuggestion
from orbit.agent.domain.pair_proposals import PAIRS_UNAVAILABLE, PairProposed
from orbit.agent.domain.peer_mail import Pairing, add_mail_waiting, read_peer_text
from orbit.agent.domain.refusals import ArgumentsRefused, failed_to
from orbit.agent.domain.reviews import FindingReport, ReviewLimits
from orbit.agent.domain.roles import Role
from orbit.agent.domain.run_proxy import word_host_failure
from orbit.agent.domain.runtimes import ModelAliases, resolve_model
from orbit.agent.domain.skills import SkillLibrary, SkillMapping
from orbit.agent.domain.tools import (
    CHECK_PEER,
    FETCH_PAGE,
    ORBIT_TOOLS,
    PEER_TOOLS,
    READ_SKILL,
    REQUEST_CONTRACT_CHANGE,
    SEND_TO_PEER,
)
from orbit.agent.domain.triggers import Trigger
from orbit.execution.cancelling import cancel_and_wait
from orbit.protocol import (
    DEFAULT_PLANNER_DEPTH,
    INTERNAL,
    PLANNER,
    AgentContainer,
    AgentExited,
    AgentReply,
    AgentRequest,
    AgentStarted,
    ErrorOccurred,
    Event,
    OpenRequest,
    PlannerDepth,
    ProgressNoted,
    RunningAgent,
    Settings,
    TurnFinished,
    Usage,
)
from orbit.tracing import (
    AttributeKey,
    NoTelemetry,
    Span,
    Telemetry,
    current_span,
    no_span,
    use_span,
)
from orbit.wording import keep_head

# The refusal of a call from an agent that isn't running.
UNKNOWN_AGENT = Reply("Unknown or expired agent token.", is_error=True)

# The reply published for a call whose handling was cancelled, so it doesn't look unanswered.
STOPPED_HANDLING = Reply("Orbit stopped handling this call.", is_error=True)

# The kind log records name in place of an agent's token, redacted while the agent is open.
NO_GATEWAY = "Habitats are off, so contained runs have no gateway to reach orbit through."
"""Why there's no gateway URL while habitats are off."""

TOKEN_KIND = "orbit-token"

_NO_TELEMETRY = NoTelemetry()


def _completes(task_id: str) -> None:
    """No reason task ``task_id`` can't complete: without reviews, every task may."""


def _find_no_record() -> HabitatRecord | None:
    """No habitat record, as none was detected."""
    return None


async def _propose_no_pair(
    role: str, arguments: Mapping[str, Any]
) -> PairProposed | ArgumentsRefused:
    """Refuse a pair of tasks: no control plane keeps pairs here."""
    return ArgumentsRefused(PAIRS_UNAVAILABLE)


async def _revise_no_contract(role: str, arguments: Mapping[str, Any]) -> str | ArgumentsRefused:
    """Refuse a pair's contract revised: no control plane keeps pairs here."""
    return ArgumentsRefused(PAIRS_UNAVAILABLE)


async def _note_no_draft_removed(task_id: str) -> None:
    """Note nothing of draft ``task_id``'s removal: no pair has it as a side here."""


# Longest progress note shown; agents can be chatty.
NOTE_LIMIT = 200


def progress_note(text: str) -> str:
    """``text`` as a progress note: stripped, and cut short at :data:`NOTE_LIMIT`."""
    return keep_head(text.strip(), NOTE_LIMIT, "…")


async def dispatch(
    role_name: str,
    role: Role,
    tools: Mapping[str, Tool],
    tool: str,
    arguments: dict[str, Any],
) -> Reply:
    """Answer a call to ``tool`` from ``tools``, refusing a tool orbit lacks, or one ``role``
    (named ``role_name``) may not use or ``tools`` doesn't answer."""
    if tool not in ORBIT_TOOLS:
        return Reply(f"Orbit has no tool {tool!r}.", is_error=True)
    answer = tools.get(tool)
    if answer is None or tool not in role.granted_tools:
        return Reply(f"Your role ({role_name}) can't use {tool}.", is_error=True)
    return await answer(arguments)


def refuse_arguments(refused: ArgumentsRefused) -> Reply:
    """The error reply to a tool call refused for its arguments, saying ``refused``'s text."""
    return Reply(refused.text, is_error=True)


async def report_progress(
    publish: Publish, agent_id: str, task_id: str, arguments: dict[str, Any]
) -> Reply:
    """Publish agent ``agent_id``'s progress note on task ``task_id`` from ``arguments``."""
    note = progress_note(read_progress_note(arguments))
    await publish(ProgressNoted(agent_id=agent_id, task_id=task_id, note=note))
    return Reply("Noted.")


def make_process_tag() -> str:
    """A fresh tag for the processes of one launch."""
    return uuid.uuid4().hex


@dataclass(frozen=True)
class Agents:
    """How tasks are run through agents.

    ``host`` is where agents reach orbit, ``launchers`` start them, one for each runtime the
    roles run on, by its name, and ``new_token`` makes the unguessable tokens they identify
    themselves with. ``roles`` are the roles tasks can name, those named in ``personal`` defined
    whole in the user config. ``exit_grace`` is how long, in seconds, an agent may take to exit
    once its task is finished before it's stopped. ``tree`` is where they work and their work is
    merged from; without one they work in ``root`` and nothing is committed.
    With ``review`` (and a tree), landed work is reviewed, and the whole codebase super reviewed,
    within ``review_limits``. ``planner_role`` reads the planner's role from the project's config
    again when the planner is reset; without it, the planner keeps its role. ``read_checks`` reads
    the checks the project's config sets again when a landing changes the config; without it, the
    checks stay as the workspace opened with them. ``file_names`` lists the files in a
    directory, for moving a record a task names whose number another record took; without it,
    records keep the numbers tasks give them. ``root`` is the workspace's directory, the user's
    checkout, where agents work without a tree; ``temp_dirs`` makes the empty directories
    agents whose role works in none work in. ``pause`` times a run that a runtime's usage limit
    or outage stopped, until it starts again. ``copies`` makes the copies agents whose role
    works in a copy work in; without it, such a role's agents can't run. ``models`` are the
    models each runtime takes, by its name, which agents' models resolve through; a runtime
    without them is given models as they are. ``skill_library`` holds the skills agents can be
    given, and ``skill_mappings`` are the project's ``[[skills]]``, whose skills an agent is given
    along with its role's, in its instructions, besides any its task names.
    ``checks`` are the checks the project's config sets now: its task checks, named sets, setup
    and triggers, which turn events into tasks, by name, in order, each prompt its template's
    text; without triggers, nothing is queued on events, reviews included. ``mcp`` proxies the
    MCP servers roles allow to their agents; without it, agents are offered none. ``machine`` is
    the size of the machine orbit runs on, read when the workspace opens, which the planner hears
    with the verification steps and a trigger's ``{checks}`` tells; its size is unknown unless
    given.
    ``planner_depths`` are the texts the planner is told for each of its depths, by depth, the one
    in effect after its instructions; without them, it's told none. ``runtime_names`` are how the
    notes name each runtime, by its name, as its launcher describes it; a runtime without one
    goes by its name. ``uploads`` stores the files messages to the planner carry, in the
    workspace, and ``pdfs`` reads the PDFs among them. ``new_process_tag`` makes the tag every
    process a launch's agent starts carries, a fresh one for each launch, and ``live_processes``
    lists the live processes carrying a tag, for telling the processes an agent left running;
    without it, that can't be told. ``container_scanner`` makes the scan of a contained run's
    turn's container, every process in it; without it, a contained run's can't be told.
    ``mounts`` make each run's workspace from checkouts of the workspace's mirror while habitats
    are enabled; without them, runs work where their roles' workspaces say, on the host.
    ``gateway`` is how contained runs reach orbit, through the runner's gateway, while habitats
    are enabled; without it, there are no contained runs to reach it. ``containers`` run each
    agent turn in a fresh container of its own while habitats are enabled; without them, turns
    run on the host. ``pages`` fetch the pages agents ask for with ``fetch_page`` while habitats
    are enabled; without them, no agent is answered it.
    """

    host: AgentHost
    launchers: Mapping[str, AgentLauncher]
    new_token: Callable[[], str]
    roles: Mapping[str, Role]
    limits: Limits = field(default_factory=Limits)
    exit_grace: float = 10.0
    tree: CoderTree | None = None
    review: bool = False
    review_limits: ReviewLimits = field(default_factory=ReviewLimits)
    planner_role: PlannerRoleReader | None = None
    file_names: FileNames | None = None
    root: str = field(kw_only=True)
    temp_dirs: TempDirs = field(kw_only=True)
    uploads: Uploads = field(kw_only=True)
    pdfs: PdfReader = field(kw_only=True)
    pause: LimitPause = field(default_factory=LimitPause)
    personal: frozenset[str] = field(default=frozenset(), kw_only=True)
    models: Mapping[str, ModelAliases] = field(default_factory=dict, kw_only=True)
    copies: Copies | None = field(default=None, kw_only=True)
    skill_library: SkillLibrary = field(default_factory=SkillLibrary, kw_only=True)
    skill_mappings: tuple[SkillMapping, ...] = field(default=(), kw_only=True)
    checks: ConfiguredChecks = field(default_factory=ConfiguredChecks, kw_only=True)
    mcp: McpProxying | None = field(default=None, kw_only=True)
    machine: Machine = field(default_factory=Machine, kw_only=True)
    read_checks: ReadChecks | None = field(default=None, kw_only=True)
    planner_depths: Mapping[PlannerDepth, str] = field(default_factory=dict, kw_only=True)
    runtime_names: Mapping[str, str] = field(default_factory=dict, kw_only=True)
    new_process_tag: Callable[[], str] = field(default=make_process_tag, kw_only=True)
    live_processes: LiveProcesses | None = field(default=None, kw_only=True)
    container_scanner: ContainerScanner | None = field(default=None, kw_only=True)
    mounts: RunMounts | None = field(default=None, kw_only=True)
    gateway: GatewayLink | None = field(default=None, kw_only=True)
    containers: TurnContainers | None = field(default=None, kw_only=True)
    pages: PageFetching | None = field(default=None, kw_only=True)

    @property
    def triggers(self) -> Mapping[str, Trigger]:
        """The triggers, by name, in order: those of the checks configured now."""
        return self.checks.triggers

    def runtime(self, role: str) -> str | None:
        """The runtime role ``role``'s agents run on; none for a role they don't have."""
        found = self.roles.get(role)
        return None if found is None else found.runtime

    def word_runtime(self, runtime: str) -> str:
        """How the notes name the runtime ``runtime``: as :attr:`runtime_names` say, else by its
        name."""
        return self.runtime_names.get(runtime, runtime)

    def launcher(self, role: str) -> AgentLauncher:
        """What starts role ``role``'s agents: the launcher of the runtime it runs on. It must
        be one of the roles, on a runtime there's a launcher for."""
        return self.launchers[self.roles[role].runtime]

    def model_aliases(self, role: str) -> ModelAliases | None:
        """The models role ``role``'s agents may be given, those its runtime takes; none for a
        role they don't have, or a runtime without them."""
        runtime = self.runtime(role)
        return None if runtime is None else self.models.get(runtime)

    def launch_model(self, role: str, model: str | None) -> str | None:
        """The id role ``role``'s agents are given for ``model``: the one it resolves to among
        the models their runtime takes, or ``model`` as it is if there are none; none for none.

        Raises :class:`~orbit.agent.domain.runtimes.UnknownModel`, listing the aliases, if they
        don't resolve it.
        """
        models = self.model_aliases(role)
        if model is None or models is None:
            return model
        return resolve_model(models, model)

    @property
    def usage_unknown(self) -> frozenset[str]:
        """The names of the roles whose agents' usage is unknown: the launcher of the runtime
        each runs on says it doesn't report what their turns cost."""
        return frozenset(
            name
            for name, role in self.roles.items()
            if role.runtime in self.launchers
            and not self.launchers[role.runtime].capabilities.usage
        )


class CallTarget(Protocol):
    """Whatever answers an agent's calls: its run, or the planner's conversation."""

    async def handle(self, tool: str, arguments: dict[str, Any]) -> Reply: ...


@runtime_checkable
class GivesUp(Protocol):
    """A run whose task orbit can give up, stopping its agent, as a coder's can."""

    async def end_given_up(self, reason: str) -> bool: ...


class AgentDesk:
    """Answers agents' calls by passing them to their runs, publishing each call and reply.
    It launches agents for the workspace ``workspace_id``, in the session :attr:`session` says
    is open.

    Each call is traced with ``telemetry`` under the span of its agent's process, while that's
    traced (see :meth:`traced`), and otherwise under the span current. The calls to proxied
    tools that need the user's approval are held in ``tool_calls``; without them, they're
    declined."""

    def __init__(
        self,
        agents: Agents,
        publish: Publish,
        telemetry: Telemetry = _NO_TELEMETRY,
        workspace_id: str = "",
        tool_calls: ToolCallApprovals | None = None,
    ) -> None:
        self.agents = agents
        self._workspace_id = workspace_id
        self.session: Callable[[], str] = lambda: ""  # The id of the session open.
        # The depth the planner asks at now, as the settings of the session open say.
        self.planner_depth_in_effect: Callable[[], PlannerDepth] = lambda: DEFAULT_PLANNER_DEPTH
        self.registry = AgentRegistry(agents.new_token)
        self._publish = publish
        self._tracing = AgentTracing(telemetry)
        self._processes: dict[str, AgentProcess] = {}  # The agents' traced processes, by id.
        # Takes a review task's suggestions: its id, then the suggestion.
        self.suggest: Callable[[str, ReviewSuggestion], Awaitable[Reply]] | None = None
        # Takes a reviewing task's findings: its id, then the finding.
        self.report_finding: Callable[[str, FindingReport], Awaitable[Reply]] | None = None
        # Takes a merge pass's dismissals: its id, then the dismissal.
        self.dismiss_finding: Callable[[str, Dismissal], Awaitable[Reply]] | None = None
        # Why a task, by id, can't complete yet, such as a merge pass with findings undecided;
        # none if it can.
        self.completion_refusal: Callable[[str], str | None] = _completes
        # Builds, proves and lands a habitat the builder proposed; none while habitats can't
        # be built, when a proposal only ends the builder's task.
        self.take_proposal: TakeProposal | None = None
        # The record of the workspace's habitat as it stands now, which picks the image each
        # contained turn starts from; none until the host's detection is given.
        self.habitat_record: Callable[[], HabitatRecord | None] = _find_no_record
        # Where contained turns start their containers, shared with the workspace's step runs
        # and builds; none, and every turn on the host, until the host's is given.
        self.run_site: RunSite | None = None
        # The gate on containers' memory limits each contained turn holds its limit at; none
        # counts them until the host's is given.
        self.container_memory: Callable[[], ContainerMemory] = lambda: UNLIMITED
        # Proposes a pair of tasks with another workspace served, as the planner asks; refused
        # until the control plane serving the host gives its pairs.
        self.propose_pair: ProposePair = _propose_no_pair
        # Revises a working pair's contract, as the planner asks; refused until the control
        # plane serving the host gives its pairs.
        self.revise_contract: ReviseContract = _revise_no_contract
        # Told of each draft a conversational role removed, by id, so a pair has its other side
        # removed too; nothing until the host's pairs are given.
        self.draft_removed: Callable[[str], Awaitable[None]] = _note_no_draft_removed
        # Orbit's tools no role is granted here, such as the habitat's while habitats are off.
        self.withheld: frozenset[str] = frozenset()
        # The mail of the workspace's paired tasks, which finds each task's place in its pair;
        # none until the host's is given.
        self.peer_mail: PeerMail = NO_PEER_MAIL
        # The place in a working pair of each running agent's task, by agent id, as found when
        # it was last launched; an agent whose task is in none isn't here.
        self._pairings: dict[str, Pairing] = {}
        # The report tools as an agent in the role named calls them; none without a store.
        self.report_tools: Callable[[str], Mapping[str, Tool]] = lambda role: {}
        # The tools that read the session's task list; none until given.
        self.task_list_tools: Mapping[str, Tool] = {}
        self._runs: dict[str, CallTarget] = {}
        # The agents whose start was published and whose exit wasn't, so a snapshot shows what
        # the events have told the frontend.
        self._announced: set[str] = set()
        # The calls not yet answered, by request id, with the agent that made each.
        self._requests: dict[str, tuple[str, OpenRequest]] = {}
        # What each running agent's finished turns cost, by agent id.
        self._spent: dict[str, Usage] = {}
        self._starting: asyncio.Task[str] | None = None  # The host's start, shared by callers.
        # How each agent running was last launched, by its id.
        self._launches: dict[str, AgentLaunch] = {}
        # The container each agent's turn runs in, while one does, by its id.
        self._containers: dict[str, AgentContainer] = {}
        # What gives each agent its skills, its role's and its task's, and answers read_skill.
        self._delivery = SkillDelivery(
            agents.skill_library, agents.skill_mappings, self._processes.get
        )
        # What proxies MCP servers' tools to the agents; none without servers to proxy.
        self._proxy = (
            None if agents.mcp is None else self._proxying(agents.mcp, telemetry, tool_calls)
        )

    def _proxying(
        self, mcp: McpProxying, telemetry: Telemetry, tool_calls: ToolCallApprovals | None
    ) -> ToolProxy:
        """What proxies ``mcp``'s servers to the agents, as their roles stand at each call,
        publishing its notices, tracing its calls with ``telemetry`` and holding those that need
        the user's approval in ``tool_calls``."""
        return ToolProxy(mcp, lambda: self.agents.roles, self.publish, telemetry, tool_calls)

    async def publish(self, event: Event) -> None:
        """Publish ``event``, noting the agents it announces as started or exited and what the
        turns it finishes cost."""
        if isinstance(event, AgentExited):
            self._announced.discard(event.agent_id)
        if isinstance(event, TurnFinished) and event.agent_id and event.usage is not None:
            self._spent[event.agent_id] = self._spent.get(event.agent_id, Usage()) + event.usage
        await self._publish(event)
        if isinstance(event, AgentStarted):
            self._announced.add(event.agent_id)

    async def url(self) -> str:
        """Where agents reach orbit; starts the host the first time, or after a failed start."""
        if self._starting is None:
            # Detached: the host serves every later agent, not the task whose launch started it.
            with no_span():
                self._starting = asyncio.ensure_future(
                    self.agents.host.start(self.handle, self.list_tools, self.registry.is_issued)
                )
            self._starting.add_done_callback(self._started)
        # Shielded: one caller giving up doesn't cancel the start the others wait on.
        return await asyncio.shield(self._starting)

    async def find_gateway_route(self) -> GatewayRoute:
        """How contained runs reach orbit, through the runner's gateway, relaying to the host,
        which starts first if it hasn't, and every other host, through its proxy: asked of the
        runtime before every contained run and build, so a gateway that went away is started or
        reconnected, while a ready one, already told what the workspace's runs may reach, costs
        the runtime one look at it, waiting on no other workspace's, and told what runs may
        reach with the habitat as it stands and the runtimes the roles run on.

        Raises :class:`RuntimeFailed` when the runtime refuses or fails it, the host doesn't
        start, or there's no gateway, as habitats are off.
        """
        gateway = self.agents.gateway
        if gateway is None:
            raise RuntimeFailed(NO_GATEWAY)
        runtimes = {role.runtime for role in self.agents.roles.values()}
        return await gateway.find_route(
            await self._find_host_url(), self.habitat_record(), runtimes
        )

    async def _find_host_url(self) -> str:
        """Where the gateway relays to orbit, as :meth:`url` starts the host.

        Raises :class:`RuntimeFailed` when the host doesn't start, as its :class:`HostFailed`
        says.
        """
        try:
            return await self.url()
        except HostFailed as error:
            raise RuntimeFailed(word_host_failure(str(error))) from error

    async def find_run_env(self) -> Mapping[str, str]:
        """The variables a contained step or build gets, sending its traffic through the
        gateway's proxy, as :meth:`find_gateway_route` readies it; none without a gateway.

        Raises :class:`RuntimeFailed` when the runtime refuses or fails it.
        """
        if self.agents.gateway is None:
            return {}
        return (await self.find_gateway_route()).env

    def _started(self, starting: asyncio.Task[str]) -> None:
        """Forget ``starting`` if it failed, so the next call starts the host again."""
        failed = starting.cancelled() or starting.exception() is not None
        if failed and self._starting is starting:
            self._starting = None

    async def stop(self) -> None:
        """Stop proxying MCP servers, answering the calls to them in flight, then the host, if it
        was started, cancelling a start that's under way; a host whose start failed is left
        alone."""
        if self._proxy is not None:
            await self._proxy.close()
        starting, self._starting = self._starting, None
        if starting is None:
            return
        await cancel_and_wait(starting)
        # A start that failed left nothing to stop, though the desk may not have forgotten it yet.
        if starting.cancelled() or starting.exception() is None:
            await self.agents.host.stop()  # Also cleans up after a start cut short.

    async def launch(self, agent: Agent, prompt: str, settings: Settings, cwd: str) -> AgentLaunch:
        """How to start ``agent`` in its role: told ``prompt``, with ``settings`` (or its role's
        effort, if they set none), their model resolved to the id its runtime is given, in
        ``cwd``, in the session open, its instructions delivering the skills it's given, its
        role's and its task's, and, for the planner, followed by its depth's text.

        Raises :class:`~orbit.agent.domain.runtimes.UnknownModel` if their model doesn't
        resolve, as one saved before its alias was taken out of the user config doesn't.
        """
        role = self.agents.roles[agent.role]
        model = self.agents.launch_model(agent.role, settings.model)
        url = await self.url()
        await self._find_pairing(agent, role)
        own = role.launch_settings(settings).model_copy(update={"model": model})
        launch = AgentLaunch(
            agent,
            url,
            prompt,
            own,
            cwd,
            self._instructions(agent, role),
            self.grant_tools(role, agent.id),
            self._workspace_id,
            self.session(),
            process_tag=self.agents.new_process_tag(),
        )
        self._launches[agent.id] = launch
        return launch

    async def _find_pairing(self, agent: Agent, role: Role) -> None:
        """Note ``agent``'s task's place in a working pair, as :attr:`peer_mail` finds it, if
        ``role`` may be granted the peer tools here; forget any it had otherwise."""
        peers = PEER_TOOLS & set(role.granted_tools) - self.withheld
        pairing = await self.peer_mail.find_pairing(agent.task_id) if peers else None
        if pairing is None:
            self._pairings.pop(agent.id, None)
        else:
            self._pairings[agent.id] = pairing

    def find_pairing(self, agent_id: str) -> Pairing | None:
        """The place of agent ``agent_id``'s task in a working pair, as found when it was last
        launched; none if it's in none, or the agent isn't running."""
        return self._pairings.get(agent_id)

    def _instructions(self, agent: Agent, role: Role) -> str:
        """What ``agent``, in ``role``, is told: what its skills' delivery says, then, for the
        planner, after a blank line, the text of the depth in effect, as
        :attr:`planner_depth_in_effect` says, if there's one for it."""
        told = self._delivery.instructions(role, agent.id)
        if agent.role != PLANNER:
            return told
        depth = self.agents.planner_depths.get(self.planner_depth_in_effect())
        return told if depth is None else f"{told}\n\n{depth}"

    @asynccontextmanager
    async def enter_container(
        self, launch: AgentLaunch, place: RunPlace | None, turn_id: str
    ) -> AsyncIterator[tuple[AgentLaunch, AgentContainer | None]]:
        """``launch``, for turn ``turn_id`` of its agent working in ``place``, as it runs: in a
        fresh container of its own, as :func:`enter_turn_container` starts it and removes it on
        the way out, reaching orbit through the gateway, with that container, its memory
        limit held at :attr:`container_memory` for the agent's task in the session it was
        launched in while it lives, while there are containers to run turns in, a
        :attr:`run_site` and a place; else on the host, as it is, and no container. The
        container is the agent's, as :attr:`running` shows it, while the turn runs in it.

        Raises as :func:`enter_turn_container` does.
        """
        containment = self._find_containment(place)
        if containment is None:
            yield launch, None
            return
        containers, run_site, contained_place = containment
        agent = launch.agent
        runtime = self.agents.roles[agent.role].runtime
        memory = self.container_memory()
        hold = partial(memory.hold, launch.workspace_id, launch.session_id, agent.task_id)
        launcher = self.agents.launcher(agent.role)
        site = TurnSite(containers, run_site, launcher, self.find_gateway_route, hold)
        turn = ContainedTurn(launch, contained_place, turn_id, runtime, self.habitat_record())
        async with enter_turn_container(turn, site) as (contained, container):
            self._launches[agent.id] = contained
            self._containers[agent.id] = container
            try:
                yield contained, container
            finally:
                self._containers.pop(agent.id, None)

    def is_turn_contained(self, place: RunPlace | None) -> bool:
        """Whether a turn working in ``place`` runs in a container of its own, as
        :meth:`enter_container` runs it, rather than on the host."""
        return self._find_containment(place) is not None

    def _find_containment(
        self, place: RunPlace | None
    ) -> tuple[TurnContainers, RunSite, RunPlace] | None:
        """The containers a turn working in ``place`` runs in, the site they start at and that
        place, while there are containers to run turns in, a site and a place; none when it
        runs on the host."""
        containers, run_site = self.agents.containers, self.run_site
        if containers is None or run_site is None or place is None:
            return None
        return containers, run_site, place

    def launched(self, agent_id: str | None) -> AgentLaunch | None:
        """How agent ``agent_id``, if it's running, was last launched; none before it was."""
        return None if agent_id is None else self._launches.get(agent_id)

    def grant_tools(self, role: Role, agent_id: str | None = None) -> tuple[str, ...]:
        """The orbit tools an agent in ``role``, agent ``agent_id`` if given, may call here: its
        role's, but those :attr:`withheld`, and the peer tools unless its task is a side of a
        working pair."""
        withheld = self.withheld | (
            frozenset() if self.find_pairing(agent_id or "") else PEER_TOOLS
        )
        return tuple(tool for tool in role.granted_tools if tool not in withheld)

    def tools(self, role: str, agent_id: str | None) -> dict[str, Tool]:
        """The tools the desk answers for an agent in the role named ``role``, agent ``agent_id``
        once it's opened: ``read_skill``, as its skills' delivery answers it, in the role it has
        at each call, the report tools, the tools that read the session's task list,
        ``fetch_page``, while there are pages to fetch, and the peer tools, while its task is a
        side of a working pair."""
        read_skill = self._delivery.tool(lambda: self.agents.roles[role], agent_id)
        return {
            READ_SKILL: read_skill,
            **self.report_tools(role),
            **self.task_list_tools,
            **self._fetch_tools(agent_id),
            **self._build_peer_tools(agent_id),
        }

    def _build_peer_tools(self, agent_id: str | None) -> dict[str, Tool]:
        """``send_to_peer`` and ``check_peer`` as agent ``agent_id`` calls them, while its
        task is a side of a working pair; none otherwise."""
        pairing = self.find_pairing(agent_id or "")
        if pairing is None:
            return {}
        return {
            SEND_TO_PEER: partial(self._send_to_peer, pairing),
            CHECK_PEER: partial(self._check_peer, pairing),
            REQUEST_CONTRACT_CHANGE: partial(self._request_contract_change, pairing),
        }

    async def _send_to_peer(self, pairing: Pairing, arguments: dict[str, Any]) -> Reply:
        """The reply to a ``send_to_peer`` call with ``arguments`` from ``pairing``'s task."""
        text = read_peer_text(arguments)
        if isinstance(text, ArgumentsRefused):
            return refuse_arguments(text)
        sent = await self.peer_mail.send(pairing, text)
        return refuse_arguments(sent) if isinstance(sent, ArgumentsRefused) else Reply(sent)

    async def _check_peer(self, pairing: Pairing, arguments: dict[str, Any]) -> Reply:
        """The reply to a ``check_peer`` call from ``pairing``'s task: its mail, read."""
        return Reply(await self.peer_mail.read(pairing))

    async def _request_contract_change(self, pairing: Pairing, arguments: dict[str, Any]) -> Reply:
        """The reply to a ``request_contract_change`` call with ``arguments`` from
        ``pairing``'s task."""
        request = read_change_request(arguments)
        if isinstance(request, ArgumentsRefused):
            return refuse_arguments(request)
        sent = await self.peer_mail.request_change(pairing, request)
        return refuse_arguments(sent) if isinstance(sent, ArgumentsRefused) else Reply(sent)

    async def give_up_pair(self, pair_id: str, task_ids: Collection[str], reason: str) -> bool:
        """Give up the task of each running agent whose task is a side of the pair
        ``pair_id``, or fixes one, or is one of ``task_ids``, for ``reason``, stopping it, as
        its run's :meth:`GivesUp.end_given_up` does; returns whether any was given up."""
        runs: list[object] = [
            run
            for agent_id, run in self._runs.items()
            if self._is_pair_work(agent_id, pair_id, task_ids)
        ]
        stoppable = [run for run in runs if isinstance(run, GivesUp)]
        ended = [await each.end_given_up(reason) for each in stoppable]
        return any(ended)

    def _is_pair_work(self, agent_id: str, pair_id: str, task_ids: Collection[str]) -> bool:
        """Whether running agent ``agent_id`` works on the pair ``pair_id``, as its pairing
        says, or on one of ``task_ids``, as it may before it's launched."""
        pairing = self._pairings.get(agent_id)
        agent = self.find(agent_id)
        return (pairing is not None and pairing.pair.id == pair_id) or (
            agent is not None and agent.task_id in task_ids
        )

    def _fetch_tools(self, agent_id: str | None) -> dict[str, Tool]:
        """``fetch_page`` as agent ``agent_id`` calls it, recorded with its task, if it's
        running, while there are pages to fetch; none without them."""
        pages = self.agents.pages
        if pages is None:
            return {}
        agent = None if agent_id is None else self.find(agent_id)
        return {FETCH_PAGE: build_fetch_page(pages, None if agent is None else agent.task_id)}

    def use_role(self, name: str, role: Role) -> None:
        """Have ``role`` as the role ``name`` from now on."""
        self.agents = replace(self.agents, roles={**self.agents.roles, name: role})

    def use_checks(self, checks: ConfiguredChecks) -> None:
        """Have ``checks`` as the checks the project's config sets, whole, from now on."""
        self.agents = replace(self.agents, checks=checks)

    def open(
        self,
        run: CallTarget,
        role: str,
        task_id: str,
        skills: Sequence[str] = (),
        tab: str | None = None,
    ) -> Agent:
        """A new agent in the role ``role``, working on task ``task_id``, whose calls ``run``
        answers, given the ``skills`` its task names beyond its role's, none for a conversational
        agent, and showing under ``tab``, that of the trigger that queued its task, if any."""
        agent = self.registry.register(role, task_id, tab)
        self._tracing.telemetry.hide(agent.token, TOKEN_KIND)
        self._runs[agent.id] = run
        self._delivery.open(agent.id, skills)
        return agent

    def find(self, agent_id: str) -> Agent | None:
        """Running agent ``agent_id``, if there is one."""
        return next((agent for agent in self.registry.live if agent.id == agent_id), None)

    def describe(self, agent_id: str) -> AgentFacts | None:
        """What's known of running agent ``agent_id``: its role, its task and its role's
        runtime; none once it's no longer running."""
        agent = self.find(agent_id)
        if agent is None:
            return None
        return AgentFacts(agent.role, agent.task_id, self.agents.runtime(agent.role))

    @property
    def running(self) -> tuple[RunningAgent, ...]:
        """The agents running whose start was published and exit wasn't, oldest first, each
        with its calls not yet answered, what its finished turns cost, its tab and the container
        its turn runs in, if one does."""
        return tuple(
            RunningAgent(
                agent_id=agent.id,
                role=agent.role,
                task_id=agent.task_id,
                open_requests=self._open_requests(agent.id),
                spent=self._spent.get(agent.id, Usage()),
                tab=agent.tab,
                container=self._containers.get(agent.id),
            )
            for agent in self.registry.live
            if agent.id in self._announced
        )

    def _open_requests(self, agent_id: str) -> tuple[OpenRequest, ...]:
        """Agent ``agent_id``'s calls not yet answered, oldest first."""
        return tuple(request for of, request in self._requests.values() if of == agent_id)

    def close(self, agent: Agent) -> None:
        self.registry.revoke(agent.id)
        self._tracing.telemetry.forget(agent.token)
        if self._proxy is not None:
            self._proxy.release(agent.id)
        self._runs.pop(agent.id, None)
        self._launches.pop(agent.id, None)
        self._delivery.close(agent.id)
        self._announced.discard(agent.id)
        self._spent.pop(agent.id, None)
        self._pairings.pop(agent.id, None)

    @contextmanager
    def traced(self, agent: Agent, parent: Span) -> Iterator[AgentProcess]:
        """``agent``'s process, delivered the skills it's given, its role's and its task's,
        traced over the block in a span that's a child of ``parent``, as
        :meth:`AgentTracing.process` traces it, with the agent's calls traced under it
        meanwhile."""
        role = self.agents.roles[agent.role]
        skills = self._delivery.delivered(role, agent.id)
        with self._tracing.process(agent, role.runtime, skills, parent) as process:
            self._processes[agent.id] = process
            try:
                yield process
            finally:
                del self._processes[agent.id]

    def give_launch(self, launch: AgentLaunch, process: AgentProcess) -> AgentLaunch:
        """``launch`` as its agent is handed it, carrying the trace context of ``process``'s
        span, so the spans the agent's runtime records join its trace as that span's children;
        as it is without telemetry. It's logged under that span as an ``orbit.agent.launch``
        record, with the skills delivered."""
        agent = launch.agent
        role = self.agents.roles[agent.role]
        skills = self._delivery.delivered(role, agent.id)
        telemetry = self._tracing.telemetry
        record_launch(telemetry, launch, role.runtime, skills, process.span)
        with use_span(process.span):
            return telemetry.carry(launch)

    async def list_tools(self, token: str) -> ToolListing:
        """The tools the agent with ``token`` is offered: the orbit tools its role allows and
        the proxied tools of the MCP servers it allows; for a token no agent running has,
        orbit's tools as they are, and no proxied ones."""
        agent = self.registry.by_token(token)
        if agent is None:
            return ToolListing(ORBIT_TOOLS)
        role = self.agents.roles[agent.role]
        return ToolListing(self.grant_tools(role, agent.id), await self._proxied_tools(agent))

    async def _proxied_tools(self, agent: Agent) -> tuple[ProxiedTool, ...]:
        """The proxied tools ``agent``'s role allows; none without a proxy, or if listing them
        fails unexpectedly, which is reported."""
        if self._proxy is None:
            return ()
        try:
            return await self._proxy.list_tools(self._caller(agent))
        except Exception as exc:
            message = unexpected(failed_to("list the proxied tools", exc), exc)
            await self.publish(ErrorOccurred(agent_id=agent.id, code=INTERNAL, message=message))
            return ()

    def _caller(self, agent: Agent) -> Caller:
        """``agent`` as it calls proxied tools: in its role as it stands, working where it was
        launched, else in the workspace's directory, and traced in its process's span, else the
        current one."""
        launch = self._launches.get(agent.id)
        process = self._processes.get(agent.id)
        return Caller(
            agent.id,
            agent.role,
            self.agents.roles[agent.role],
            self.agents.root if launch is None else launch.cwd,
            current_span() if process is None else process.span,
        )

    async def handle(self, token: str, tool: str, arguments: dict[str, Any]) -> Reply:
        agent = self.registry.by_token(token)
        if agent is None:
            return UNKNOWN_AGENT
        process = self._processes.get(agent.id)
        span = current_span() if process is None else process.span
        with self._tracing.request(span, tool) as request:
            return await self._handle(agent, tool, arguments, request)

    async def _handle(
        self, agent: Agent, tool: str, arguments: dict[str, Any], request: Span
    ) -> Reply:
        """The answer to ``agent``'s call to ``tool``, publishing the call and the reply and
        recording on ``request``, the call's span, whether the reply is an error. An Orbit
        tool's reply to an agent whose task is a side of a working pair ends saying how many
        peer messages wait for it, if any do, but ``check_peer``'s, and then, the first time
        after its pair's contract changed, the new version's number and diff; the call is
        answered knowing that version, so ``get_task`` briefs on it."""
        request_id = uuid.uuid4().hex
        await self.publish(
            AgentRequest(agent_id=agent.id, request_id=request_id, tool=tool, arguments=arguments)
        )
        # Open only once its request is published, so a snapshot can't show it twice.
        self._requests[request_id] = (agent.id, OpenRequest(request_id=request_id, tool=tool))
        reply = STOPPED_HANDLING  # Unless it's answered: a cancelled call is still replied to.
        try:
            change = await self._renew_pairing(agent, tool)
            reply = await self._request(agent, tool, arguments)
            reply = await self._add_mail_waiting(agent, tool, reply)
            reply = replace(reply, text=add_contract_change(reply.text, change))
        finally:
            del self._requests[request_id]
            request.set_attributes({AttributeKey.REQUEST_ERROR: reply.is_error})
            # Publishing never suspends, so a cancelled call's reply doesn't swallow the cancel.
            await self.publish(
                AgentReply(
                    agent_id=agent.id,
                    request_id=request_id,
                    text=reply.text,
                    is_error=reply.is_error,
                )
            )
        return reply

    async def _renew_pairing(self, agent: Agent, tool: str) -> str | None:
        """Note ``agent``'s task's place in its pair afresh as it calls the Orbit tool ``tool``,
        if it's in a working pair; returns the line telling it the contract changed since it
        last knew it, if it did. Nothing changes if the pair no longer works or can't be read,
        or the agent closed meanwhile."""
        known = self.find_pairing(agent.id)
        if known is None or tool not in ORBIT_TOOLS:
            return None
        try:
            fresh = await self.peer_mail.find_pairing(agent.task_id)
        except ReadFailed:
            return None
        if fresh is None or agent.id not in self._pairings:
            return None
        self._pairings[agent.id] = fresh
        return word_contract_change(known.contract, fresh.contract)

    async def _add_mail_waiting(self, agent: Agent, tool: str, reply: Reply) -> Reply:
        """``reply`` to ``agent``'s call to ``tool``, ending with the line saying how many peer
        messages wait for its task, as :meth:`_handle` says; as it is if none wait, or they
        can't be counted."""
        pairing = self.find_pairing(agent.id)
        if pairing is None or tool not in ORBIT_TOOLS or tool == CHECK_PEER:
            return reply
        try:
            waiting = await self.peer_mail.count(pairing)
        except ReadFailed:
            return reply
        return replace(reply, text=add_mail_waiting(reply.text, waiting))

    async def _request(self, agent: Agent, tool: str, arguments: dict[str, Any]) -> Reply:
        """The answer to ``agent``'s call, once published."""
        run = self._runs.get(agent.id)  # Its run may have closed it during the publish.
        return UNKNOWN_AGENT if run is None else await self._answer(agent, run, tool, arguments)

    async def _answer(
        self, agent: Agent, run: CallTarget, tool: str, arguments: dict[str, Any]
    ) -> Reply:
        """``run``'s answer to ``agent``'s call; if handling it fails, the failure is reported
        and is the answer."""
        try:
            return await self._route(agent, run, tool, arguments)
        except Exception as exc:
            message = unexpected(failed_to(f"handle {tool}", exc), exc)
            await self.publish(ErrorOccurred(agent_id=agent.id, code=INTERNAL, message=message))
            return Reply(message, is_error=True)

    async def _route(
        self, agent: Agent, run: CallTarget, tool: str, arguments: dict[str, Any]
    ) -> Reply:
        """The answer to ``agent``'s call: the proxy's to a proxied tool, refused without one,
        else ``run``'s."""
        if not is_proxied(tool):
            return await run.handle(tool, arguments)
        if self._proxy is None:
            return Reply(word_refusal(agent.role, tool), is_error=True)
        return await self._proxy.call(self._caller(agent), tool, arguments)
