import asyncio
from collections.abc import (
    AsyncGenerator,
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
from datetime import datetime
from functools import partial
from typing import Any, Protocol, runtime_checkable

from orbit.agent.application.agent_trace import AgentProcess, AgentTracing
from orbit.agent.application.background_runs import NoBackgroundTests
from orbit.agent.application.carried_proofs import (
    CarriedProofs,
    LandProofs,
    NewestProofs,
    PathProofs,
    SessionCommands,
    collect_carried_proofs,
)
from orbit.agent.application.cleanups import clean_up
from orbit.agent.application.container_cpu import measure_turn_cpu, take_cpu_reading
from orbit.agent.application.container_memory import UNLIMITED, ContainerMemory
from orbit.agent.application.content_trace import AgentFacts, record_launch
from orbit.agent.application.failures import unexpected
from orbit.agent.application.gateway_link import GatewayLink, GatewayRoute
from orbit.agent.application.keeper import Clock
from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.application.page_fetching import PageFetching, build_fetch_page
from orbit.agent.application.pod_commands import (
    CommandSite,
    CommandsRun,
    PodCommands,
    enter_pod_commands,
    hold_command_memory,
)
from orbit.agent.application.ports import (
    AgentHost,
    AgentLaunch,
    AgentLauncher,
    AttachProof,
    CoderTree,
    ContainerScanner,
    FileNames,
    HeldScenarios,
    HoldNeed,
    HostFailed,
    JudgeScenario,
    LaunchPlan,
    LoadChecks,
    PdfReader,
    PlannerRoleReader,
    Publish,
    ReadChecks,
    ReadFailed,
    Reply,
    RuntimeFailed,
    TakeProposal,
    Tool,
    ToolListing,
    Uploads,
)
from orbit.agent.application.run_mounts import RunMounts, RunPlace
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.scenario_tools import ScenarioTools
from orbit.agent.application.skill_delivery import SkillDelivery
from orbit.agent.application.tasks import IdMaker, make_id
from orbit.agent.application.tool_call_approvals import ToolCallApprovals
from orbit.agent.application.tool_proxy import Caller, McpProxying, ToolProxy
from orbit.agent.application.turn_containers import (
    ContainedTurn,
    MemoryLineWatch,
    TurnContainers,
    TurnSite,
    enter_turn_container,
)
from orbit.agent.application.turn_deadlines import DeadlineClock
from orbit.agent.application.turn_memory import TurnMemoryLog
from orbit.agent.application.workspace_pairs import NO_WORKSPACE_PAIRS, WorkspacePairs
from orbit.agent.domain.agent_task import Limits, read_progress_note
from orbit.agent.domain.agents import Agent, AgentRegistry
from orbit.agent.domain.appeals import Appeal
from orbit.agent.domain.autopilot import FINISHED_GOAL, FinishAnswer
from orbit.agent.domain.background_tests import AskAnswer, AskedLength
from orbit.agent.domain.checks import ConfiguredChecks
from orbit.agent.domain.command_places import (
    CommandPlace,
    choose_command_place,
    choose_launch_level,
    choose_launch_tools,
)
from orbit.agent.domain.contract_changes import (
    add_contract_change,
    read_change_request,
    word_contract_change,
)
from orbit.agent.domain.finding_verdicts import Verdict
from orbit.agent.domain.habitat_waits import CoderAsking, choose_turn_start
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.machine import Machine
from orbit.agent.domain.mcp_proxy import ProxiedTool, is_proxied
from orbit.agent.domain.memory import (
    MemoryHolding,
    choose_turn_lending,
    choose_turn_rank,
    word_memory_kill,
    word_resume_failure,
)
from orbit.agent.domain.merge_holds import HeldPiece
from orbit.agent.domain.merge_pass import Dismissal, ReviewSuggestion
from orbit.agent.domain.mounts import AGENT_IDENTITY, RunKey, find_conversation_keeping
from orbit.agent.domain.peer_mail import Pairing, add_mail_waiting, read_peer_text
from orbit.agent.domain.proofs import StoredProof
from orbit.agent.domain.proving import CannotProve
from orbit.agent.domain.refusals import ArgumentsRefused, failed_to
from orbit.agent.domain.repairs import Referral, RepairRequest
from orbit.agent.domain.reviews import FindingReport, ReviewLimits
from orbit.agent.domain.roles import Role
from orbit.agent.domain.run_proxy import word_host_failure
from orbit.agent.domain.runtimes import ModelAliases, resolve_model
from orbit.agent.domain.scenarios import StoredScenario
from orbit.agent.domain.skills import SkillLibrary, SkillMapping
from orbit.agent.domain.step_images import StepImage
from orbit.agent.domain.tools import (
    APPEAL_SPEC,
    CHECK_PEER,
    FETCH_PAGE,
    ORBIT_TOOLS,
    PEER_TOOLS,
    READ_SKILL,
    REQUEST_CONTRACT_CHANGE,
    RUN_COMMAND,
    SEND_TO_PEER,
    ProverJob,
    withhold_prover_tools,
)
from orbit.agent.domain.triggers import Trigger
from orbit.execution import ignore_awaited
from orbit.execution.cancelling import cancel_and_wait
from orbit.execution.sleeping import Sleep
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

UNKNOWN_AGENT = Reply("Unknown or expired agent token.", is_error=True)

STOPPED_HANDLING = Reply("Orbit stopped handling this call.", is_error=True)

NO_GATEWAY = "Habitats are off, so contained runs have no gateway to reach orbit through."

TOKEN_KIND = "orbit-token"

_NO_TELEMETRY = NoTelemetry()


def _refuse_nothing(task_id: str) -> None: ...


def _find_no_record() -> HabitatRecord | None:
    return None


def _find_no_asking() -> CoderAsking:
    return "not_asking"


def _agree_nothing(task_id: str) -> Mapping[str, str | None]:
    return {}


def _hold_no_scenarios() -> Sequence[StoredScenario]:
    return ()


def _finish_unheld() -> FinishAnswer:
    return FINISHED_GOAL


async def _offer_no_appeal(task_id: str) -> bool:
    return False


AskBackgroundTests = Callable[[Sequence[str], AskedLength], AskAnswer]
"""Run the workspace's background sets of these names for this long, as the planner's
``run_background_tests`` call asks; or say why it's refused."""


OpenAppeal = Callable[[str, Mapping[str, Any]], Awaitable[Appeal | ArgumentsRefused]]
"""Open the appeal a coder's ``appeal_spec`` call's arguments ask for, given its task's id; or
say why it's refused."""

AnswerAppeal = Callable[[Mapping[str, Any]], Awaitable[Reply]]
"""Answer an appeal as the planner's ``answer_appeal`` call's arguments say."""

RepairProof = Callable[[str, RepairRequest, str], Awaitable[Reply]]
"""Confirm a prover's repair of an appealed test, given its task's id, the request and the root of
its copy, and answer the appeal with it once confirmed; or say why it's refused."""

ReferAppeal = Callable[[str, Referral], Awaitable[Reply]]
"""Pass the appeal a prover repairs to the planner, given its task's id and the referral."""


def _prove_findings(task_id: str) -> ProverJob:
    return "finding"


async def dispatch(
    role_name: str,
    granted: Collection[str],
    tools: Mapping[str, Tool],
    tool: str,
    arguments: dict[str, Any],
) -> Reply:
    if tool not in ORBIT_TOOLS:
        return Reply(f"Orbit has no tool {tool!r}.", is_error=True)
    answer = tools.get(tool)
    if answer is None or tool not in granted:
        return Reply(f"Your role ({role_name}) can't use {tool}.", is_error=True)
    return await answer(arguments)


def refuse_arguments(refused: ArgumentsRefused) -> Reply:
    return Reply(refused.text, is_error=True)


async def report_progress(
    publish: Publish, agent_id: str, task_id: str, arguments: dict[str, Any]
) -> Reply:
    note = read_progress_note(arguments)
    await publish(ProgressNoted(agent_id=agent_id, task_id=task_id, note=note))
    return Reply("Noted.")


@dataclass(frozen=True)
class Agents:
    host: AgentHost
    launchers: Mapping[str, AgentLauncher]
    new_token: Callable[[], str]
    roles: Mapping[str, Role]
    limits: Limits = field(default_factory=Limits)
    exit_grace: float = 10.0
    tree: CoderTree | None = None
    review: bool = False
    review_limits: ReviewLimits = field(default_factory=ReviewLimits)
    scenario_slots: int = field(kw_only=True)
    root: str = field(kw_only=True)
    uploads: Uploads = field(kw_only=True)
    pdfs: PdfReader = field(kw_only=True)
    planner_role: PlannerRoleReader = field(kw_only=True)
    file_names: FileNames = field(kw_only=True)
    mcp: McpProxying = field(kw_only=True)
    read_checks: ReadChecks = field(kw_only=True)
    load_checks: LoadChecks = field(kw_only=True)
    container_scanner: ContainerScanner = field(kw_only=True)
    pages: PageFetching = field(kw_only=True)
    spec_folder: str | None = field(kw_only=True)
    pause: LimitPause = field(default_factory=LimitPause)
    personal: frozenset[str] = field(default=frozenset(), kw_only=True)
    models: Mapping[str, ModelAliases] = field(default_factory=dict, kw_only=True)
    skill_library: SkillLibrary = field(default_factory=SkillLibrary, kw_only=True)
    skill_mappings: tuple[SkillMapping, ...] = field(default=(), kw_only=True)
    checks: ConfiguredChecks = field(default_factory=ConfiguredChecks, kw_only=True)
    machine: Machine = field(default_factory=Machine, kw_only=True)
    planner_depths: Mapping[PlannerDepth, str] = field(default_factory=dict, kw_only=True)
    run_command_advice: str = field(kw_only=True)
    runtime_names: Mapping[str, str] = field(default_factory=dict, kw_only=True)
    new_process_tag: IdMaker = field(default=make_id, kw_only=True)
    new_id: IdMaker = field(default=make_id, kw_only=True)
    mounts: RunMounts | None = field(default=None, kw_only=True)
    gateway: GatewayLink | None = field(default=None, kw_only=True)
    containers: TurnContainers | None = field(default=None, kw_only=True)
    deadline_clock: DeadlineClock = field(default_factory=DeadlineClock, kw_only=True)

    @property
    def triggers(self) -> Mapping[str, Trigger]:
        return self.checks.triggers

    def runtime(self, role: str) -> str | None:
        found = self.roles.get(role)
        return None if found is None else found.runtime

    def word_runtime(self, runtime: str) -> str:
        return self.runtime_names.get(runtime, runtime)

    def launcher(self, role: str) -> AgentLauncher:
        """The launcher of the runtime role ``role`` runs on; ``role`` must be one of the roles, on
        a runtime there's a launcher for."""
        return self.launchers[self.roles[role].runtime]

    def model_aliases(self, role: str) -> ModelAliases | None:
        runtime = self.runtime(role)
        return None if runtime is None else self.models.get(runtime)

    def launch_model(self, role: str, model: str | None) -> str | None:
        """The id role ``role``'s agents are given for ``model``. Raises
        :class:`~orbit.agent.domain.runtimes.UnknownModel` if those models don't resolve it."""
        models = self.model_aliases(role)
        if model is None or models is None:
            return model
        return resolve_model(models, model)

    @property
    def usage_unknown(self) -> frozenset[str]:
        return frozenset(
            name
            for name, role in self.roles.items()
            if role.runtime in self.launchers
            and not self.launchers[role.runtime].capabilities.usage
        )


@dataclass(frozen=True)
class DeskWorkspace:
    """The workspace a desk serves: its ``id``, which its agents' launches carry, the workspaces
    whose shell-level roles run commands in Forge pods, ``pod_commands``, how to read the
    ``carried_proofs`` of its tasks, how to record those proofs landed, ``land_proofs``, and how to
    read its session's proofs holding a path, ``path_proofs``, only the commands they offer,
    ``session_commands``, or the newest of given findings', ``newest_proofs``, where its turns
    record the memory they used, ``turn_memory``, and the ``clock`` its agents' starts are timed
    on."""

    id: str
    pod_commands: Collection[str]
    carried_proofs: CarriedProofs
    land_proofs: LandProofs
    path_proofs: PathProofs
    session_commands: SessionCommands
    newest_proofs: NewestProofs
    turn_memory: TurnMemoryLog
    clock: Clock


@dataclass(frozen=True)
class RunCommands:
    """A run's ``commands`` in Forge pods, the ``sleep`` a wait for one of them waits through, and
    the ``telemetry`` each one's span is recorded on."""

    commands: PodCommands
    sleep: Sleep
    telemetry: Telemetry


class CallTarget(Protocol):
    async def handle(self, tool: str, arguments: dict[str, Any]) -> Reply: ...


@runtime_checkable
class GivesUp(Protocol):
    async def end_given_up(self, reason: str) -> bool: ...


class AgentDesk:
    """Answers agents' calls by passing them to their runs, publishing each call and reply; the
    calls to proxied tools that need the user's approval are held in ``tool_calls``, and declined
    without them."""

    def __init__(
        self,
        agents: Agents,
        publish: Publish,
        telemetry: Telemetry = _NO_TELEMETRY,
        tool_calls: ToolCallApprovals | None = None,
        *,
        workspace: DeskWorkspace,
    ) -> None:
        self.agents = agents
        self.carried_proofs = workspace.carried_proofs
        self.land_proofs = workspace.land_proofs
        self.path_proofs = workspace.path_proofs
        self.session_commands = workspace.session_commands
        self.newest_proofs = workspace.newest_proofs
        self._workspace_id = workspace.id
        self._pod_commands = workspace.pod_commands
        self._turn_memory = workspace.turn_memory
        self._clock = workspace.clock
        self.session: Callable[[], str] = lambda: ""
        self.planner_depth_in_effect: Callable[[], PlannerDepth] = lambda: DEFAULT_PLANNER_DEPTH
        self.registry = AgentRegistry(agents.new_token)
        self._publish = publish
        self._tracing = AgentTracing(telemetry)
        self._processes: dict[str, AgentProcess] = {}
        self.suggest: Callable[[str, ReviewSuggestion], Awaitable[Reply]] | None = None
        self.report_finding: Callable[[str, FindingReport], Awaitable[Reply]] | None = None
        self.dismiss_finding: Callable[[str, Dismissal], Awaitable[Reply]] | None = None
        self.verify_finding: Callable[[str, Verdict], Awaitable[Reply]] | None = None
        self.cannot_prove: Callable[[str, CannotProve], Awaitable[Reply]] | None = None
        self.attach_proof: AttachProof | None = None
        self.agreed_changes: Callable[[str], Mapping[str, str | None]] = _agree_nothing
        self.appealable: Callable[[str], Awaitable[bool]] = _offer_no_appeal
        self.appeal_spec: OpenAppeal | None = None
        self.answer_appeal: AnswerAppeal | None = None
        self.repair_proof: RepairProof | None = None
        self.refer_appeal: ReferAppeal | None = None
        self.scenario_tools: ScenarioTools | None = None
        self.judge_scenario: JudgeScenario | None = None
        self.held_scenarios: HeldScenarios = _hold_no_scenarios
        self.answer_finish_goal: Callable[[], FinishAnswer] = _finish_unheld
        self.ask_background_tests: AskBackgroundTests = partial(NoBackgroundTests().ask, None)
        self.prover_job: Callable[[str], ProverJob] = _prove_findings
        self._appealing: set[str] = set()
        self.completion_refusal: Callable[[str], str | None] = _refuse_nothing
        self.take_proposal: TakeProposal | None = None
        self.hold_need: HoldNeed | None = None
        self.find_coder_asking: Callable[[], CoderAsking] = _find_no_asking
        self.prepare_copy: Callable[[str, str], Awaitable[None]] = ignore_awaited
        self.habitat_record: Callable[[], HabitatRecord | None] = _find_no_record
        self.held_pieces: Callable[[], tuple[HeldPiece, ...]] = lambda: ()
        self.waiting_tasks: Callable[[], tuple[str, ...]] = lambda: ()
        self.run_site: RunSite | None = None
        self.command_site: CommandSite | None = None
        self._command_places: dict[str, CommandPlace] = {}
        self.container_memory: Callable[[], ContainerMemory] = lambda: UNLIMITED
        self.pairs: WorkspacePairs = NO_WORKSPACE_PAIRS
        self._pairings: dict[str, Pairing] = {}
        self.report_tools: Callable[[str], Mapping[str, Tool]] = lambda role: {}
        self.task_list_tools: Mapping[str, Tool] = {}
        self._runs: dict[str, CallTarget] = {}
        self._announced: dict[str, datetime] = {}
        self._notes: dict[str, str] = {}
        self._unanswered_calls: dict[str, tuple[str, OpenRequest]] = {}
        self._turn_costs: dict[str, Usage] = {}
        self._host_start: asyncio.Task[str] | None = None
        self._launches: dict[str, LaunchPlan] = {}
        self._containers: dict[str, AgentContainer] = {}
        self._delivery = SkillDelivery(
            agents.skill_library, agents.skill_mappings, self._processes.get
        )
        self._proxy = self._proxying(agents.mcp, telemetry, tool_calls)

    def _proxying(
        self, mcp: McpProxying, telemetry: Telemetry, tool_calls: ToolCallApprovals | None
    ) -> ToolProxy:
        return ToolProxy(mcp, lambda: self.agents.roles, self.publish, telemetry, tool_calls)

    async def collect_carried_proofs(self, task_id: str) -> tuple[StoredProof, ...]:
        """The proofs task ``task_id`` carries; none when they can't be read, recorded on the span
        current."""
        return await collect_carried_proofs(self.carried_proofs, task_id)

    async def publish(self, event: Event) -> None:
        self._hear(event)
        if not isinstance(event, AgentStarted):
            await self._publish(event)
            return
        started_at = self._clock()
        await self._publish(event)
        self._announced.setdefault(event.agent_id, started_at)

    def _hear(self, event: Event) -> None:
        if isinstance(event, AgentExited):
            self._forget_start(event.agent_id)
        if isinstance(event, ProgressNoted) and event.agent_id in self._announced:
            self._notes[event.agent_id] = event.note
        if isinstance(event, TurnFinished):
            self._add_turn_cost(event)

    def _add_turn_cost(self, event: TurnFinished) -> None:
        if event.agent_id and event.usage is not None:
            self._turn_costs[event.agent_id] = (
                self._turn_costs.get(event.agent_id, Usage()) + event.usage
            )

    def _forget_start(self, agent_id: str) -> None:
        self._announced.pop(agent_id, None)
        self._notes.pop(agent_id, None)

    async def url(self) -> str:
        """Where agents reach orbit, starting the host the first time or after a failed start; a
        caller cancelled leaves the start running for the others."""
        if self._host_start is None:
            with no_span():
                self._host_start = asyncio.ensure_future(
                    self.agents.host.start(self.handle, self.list_tools, self.registry.is_issued)
                )
            self._host_start.add_done_callback(self._started)
        return await asyncio.shield(self._host_start)

    async def find_gateway_route(self) -> GatewayRoute:
        """How contained runs reach orbit through the runner's gateway, asked of the runtime every
        call. Raises :class:`RuntimeFailed` when the runtime refuses or fails it, the host doesn't
        start, or there's no gateway, as habitats are off."""
        gateway = self.agents.gateway
        if gateway is None:
            raise RuntimeFailed(NO_GATEWAY)
        runtimes = {role.runtime for role in self.agents.roles.values()}
        return await gateway.find_route(
            await self._find_host_url(), self.habitat_record(), runtimes
        )

    async def _find_host_url(self) -> str:
        try:
            return await self.url()
        except HostFailed as error:
            raise RuntimeFailed(word_host_failure(str(error))) from error

    async def find_run_env(self) -> Mapping[str, str]:
        """The variables a contained step or build gets; none without a gateway. Raises
        :class:`RuntimeFailed` when the runtime refuses or fails it."""
        if self.agents.gateway is None:
            return {}
        return (await self.find_gateway_route()).env

    def _started(self, starting: asyncio.Task[str]) -> None:
        failed = starting.cancelled() or starting.exception() is not None
        if failed and self._host_start is starting:
            self._host_start = None

    async def stop(self) -> None:
        """Stop proxying MCP servers, answering the calls to them in flight, then the host,
        cancelling a start under way; a host whose start failed is left alone."""
        await self._proxy.close()
        starting, self._host_start = self._host_start, None
        if starting is None:
            return
        await cancel_and_wait(starting)
        if starting.cancelled() or starting.exception() is None:
            await self.agents.host.stop()

    async def launch(self, agent: Agent, prompt: str, settings: Settings, cwd: str) -> LaunchPlan:
        """How ``agent`` is to start in its role, before a container houses it. Raises
        :class:`~orbit.agent.domain.runtimes.UnknownModel` if its model doesn't resolve, as one
        saved before its alias was taken out of the user config doesn't."""
        role = self.agents.roles[agent.role]
        model = self.agents.launch_model(agent.role, settings.model)
        url = await self.url()
        await self._find_pairing(agent, role)
        await self._find_appealing(agent, role)
        place = self._command_places[agent.id] = self._choose_command_place(settings)
        level = choose_launch_level(settings.workspace_level, place)
        own = role.launch_settings(settings).model_copy(
            update={"model": model, "workspace_level": level}
        )
        launch = LaunchPlan(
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
        peers = PEER_TOOLS & set(role.granted_tools)
        pairing = await self.pairs.find_pairing(agent.task_id) if peers else None
        if pairing is None:
            self._pairings.pop(agent.id, None)
        else:
            self._pairings[agent.id] = pairing

    def find_pairing(self, agent_id: str) -> Pairing | None:
        return self._pairings.get(agent_id)

    def _choose_command_place(self, settings: Settings) -> CommandPlace:
        return choose_command_place(
            settings.workspace_level, self._workspace_id, self._pod_commands
        )

    def _settle_command_place(self, agent_id: str, settings: Settings) -> CommandPlace:
        return self._command_places.setdefault(agent_id, self._choose_command_place(settings))

    @asynccontextmanager
    async def enter_commands(
        self, agent: Agent, settings: Settings, place: RunPlace, chosen: StepImage | None
    ) -> AsyncIterator[RunCommands | None]:
        """The commands of ``agent``'s run at ``place``, from the run's ``chosen`` image or else
        the check image chosen now, for a run whose commands run in Forge pods, closed however the
        block ends; none for any other run. The place its launch stored decides, else the one
        ``settings`` give, kept for its launch."""
        site = self.command_site
        if site is None or self._settle_command_place(agent.id, settings) != "pod":
            yield None
            return
        image = site.images.choose_check_image(place.binds) if chosen is None else chosen
        hold = hold_command_memory(
            self.container_memory(), self._workspace_id, self.session(), agent.task_id
        )
        with site.images.hold_image(image):
            async with enter_pod_commands(site, CommandsRun(agent.id, place, image, hold)) as run:
                yield RunCommands(run, site.sleep, self._tracing.telemetry)

    async def _find_appealing(self, agent: Agent, role: Role) -> None:
        offered = APPEAL_SPEC in role.granted_tools and await self.appealable(agent.task_id)
        if offered:
            self._appealing.add(agent.id)
        else:
            self._appealing.discard(agent.id)

    def can_appeal(self, agent_id: str) -> bool:
        return agent_id in self._appealing

    def _instructions(self, agent: Agent, role: Role) -> str:
        told = self._add_command_advice(self._delivery.instructions(role, agent.id), agent.id)
        if agent.role != PLANNER:
            return told
        depth = self.agents.planner_depths.get(self.planner_depth_in_effect())
        return told if depth is None else f"{told}\n\n{depth}"

    def _add_command_advice(self, told: str, agent_id: str) -> str:
        granted = RUN_COMMAND in self.grant_launch_tools(agent_id)
        return f"{told}\n\n{self.agents.run_command_advice}" if granted else told

    @asynccontextmanager
    async def enter_container(
        self, launch: LaunchPlan, place: RunPlace, turn_id: str, line: MemoryLineWatch
    ) -> AsyncIterator[tuple[AgentLaunch, AgentContainer]]:
        """``launch`` for turn ``turn_id`` as it runs in a fresh container of its own, removed on
        the way out however the turn ends, its memory held as an agent's while it lives and lent to
        its own checks, on the ``pod_room`` line only at the ``shell`` level, ``line`` told of its
        wait there. Raises as :func:`enter_turn_container` does."""
        containers, run_site = self.agents.containers, self.run_site
        assert containers is not None and run_site is not None
        agent = launch.agent
        role = self.agents.roles[agent.role]
        memory = self.container_memory()
        holding = MemoryHolding(
            choose_turn_rank(agent.role),
            "agent",
            choose_turn_lending(launch.settings.workspace_level),
            start=choose_turn_start(agent.role, self.find_coder_asking()),
        )
        hold = partial(
            memory.hold, launch.workspace_id, launch.session_id, agent.task_id, holding=holding
        )
        launcher = self.agents.launcher(agent.role)
        site = TurnSite(
            containers,
            run_site,
            launcher,
            self.find_gateway_route,
            hold,
            self._turn_memory,
        )
        keeping = find_conversation_keeping(role)
        record = self.habitat_record()
        turn = ContainedTurn(launch, place, turn_id, role.runtime, record, keeping, line)
        async with enter_turn_container(turn, site) as (contained, container):
            self._launches[agent.id] = contained
            self._containers[agent.id] = container
            try:
                yield contained, container
            finally:
                self._containers.pop(agent.id, None)

    async def remove_run_conversation(self, agent: Agent) -> None:
        """Remove the folder ``agent``'s run kept its conversation in, however often this is
        cancelled, recording a failure on the current span rather than raising it."""
        containers, run_site = self.agents.containers, self.run_site
        assert containers is not None and run_site is not None
        run = RunKey(run_site.orbit_id, self._workspace_id, agent.id)
        await clean_up(containers.identities.remove_run_conversation(AGENT_IDENTITY, run))

    def launched(self, agent_id: str | None) -> LaunchPlan | None:
        return None if agent_id is None else self._launches.get(agent_id)

    def word_memory_kill(self, agent_id: str | None) -> str:
        """Why agent ``agent_id``'s turn, killed for memory, stopped; it must have entered its
        container."""
        launch, run_site = self.launched(agent_id), self.run_site
        assert launch is not None and run_site is not None
        return word_memory_kill(launch.settings.workspace_level, run_site.memory)

    def word_resume_failure(self, agent_id: str, reason: str) -> str:
        """Why agent ``agent_id``'s run, killed for memory, couldn't be resumed for ``reason``;
        it must have entered its container."""
        launch, run_site = self.launched(agent_id), self.run_site
        assert launch is not None and run_site is not None
        return word_resume_failure(launch.settings.workspace_level, run_site.memory, reason)

    def grant_tools(self, role: Role, agent_id: str | None = None) -> tuple[str, ...]:
        withheld = self._list_withheld(agent_id or "")
        granted = tuple(tool for tool in role.granted_tools if tool not in withheld)
        return (*granted, *self.grant_launch_tools(agent_id or ""))

    def grant_launch_tools(self, agent_id: str) -> tuple[str, ...]:
        """The tools agent ``agent_id``'s launch adds to its role's: ``run_command`` when its
        commands run in Forge pods."""
        return choose_launch_tools(self._command_places.get(agent_id))

    def _list_withheld(self, agent_id: str) -> frozenset[str]:
        peers = frozenset() if self.find_pairing(agent_id) else PEER_TOOLS
        provers = withhold_prover_tools(self.find_prover_job(agent_id))
        return peers | provers if self.can_appeal(agent_id) else peers | provers | {APPEAL_SPEC}

    def find_prover_job(self, agent_id: str) -> ProverJob:
        """What agent ``agent_id`` does if it's a prover: repair an appeal's test, or prove a
        finding."""
        agent = self.find(agent_id)
        return "finding" if agent is None else self.prover_job(agent.task_id)

    def tools(self, role: str, agent_id: str | None) -> dict[str, Tool]:
        read_skill = self._delivery.tool(lambda: self.agents.roles[role], agent_id)
        return {
            READ_SKILL: read_skill,
            **self.report_tools(role),
            **self.task_list_tools,
            **self._fetch_tools(agent_id),
            **self._build_peer_tools(agent_id),
        }

    def _build_peer_tools(self, agent_id: str | None) -> dict[str, Tool]:
        pairing = self.find_pairing(agent_id or "")
        if pairing is None:
            return {}
        return {
            SEND_TO_PEER: partial(self._send_to_peer, pairing),
            CHECK_PEER: partial(self._check_peer, pairing),
            REQUEST_CONTRACT_CHANGE: partial(self._request_contract_change, pairing),
        }

    async def _send_to_peer(self, pairing: Pairing, arguments: dict[str, Any]) -> Reply:
        text = read_peer_text(arguments)
        if isinstance(text, ArgumentsRefused):
            return refuse_arguments(text)
        sent = await self.pairs.send(pairing, text)
        return refuse_arguments(sent) if isinstance(sent, ArgumentsRefused) else Reply(sent)

    async def _check_peer(self, pairing: Pairing, arguments: dict[str, Any]) -> Reply:
        return Reply(await self.pairs.read(pairing))

    async def _request_contract_change(self, pairing: Pairing, arguments: dict[str, Any]) -> Reply:
        request = read_change_request(arguments)
        if isinstance(request, ArgumentsRefused):
            return refuse_arguments(request)
        sent = await self.pairs.request_change(pairing, request)
        return refuse_arguments(sent) if isinstance(sent, ArgumentsRefused) else Reply(sent)

    async def give_up_pair(self, pair_id: str, task_ids: Collection[str], reason: str) -> bool:
        runs: list[object] = [
            run
            for agent_id, run in self._runs.items()
            if self._is_pair_work(agent_id, pair_id, task_ids)
        ]
        stoppable = [run for run in runs if isinstance(run, GivesUp)]
        ended = [await each.end_given_up(reason) for each in stoppable]
        return any(ended)

    def _is_pair_work(self, agent_id: str, pair_id: str, task_ids: Collection[str]) -> bool:
        pairing = self._pairings.get(agent_id)
        agent = self.find(agent_id)
        return (pairing is not None and pairing.pair.id == pair_id) or (
            agent is not None and agent.task_id in task_ids
        )

    def _fetch_tools(self, agent_id: str | None) -> dict[str, Tool]:
        pages = self.agents.pages
        agent = None if agent_id is None else self.find(agent_id)
        return {FETCH_PAGE: build_fetch_page(pages, None if agent is None else agent.task_id)}

    def use_role(self, name: str, role: Role) -> None:
        self.agents = replace(self.agents, roles={**self.agents.roles, name: role})

    def use_checks(self, checks: ConfiguredChecks) -> None:
        self.agents = replace(self.agents, checks=checks)

    def open(
        self,
        run: CallTarget,
        role: str,
        task_id: str,
        skills: Sequence[str] = (),
        tab: str | None = None,
    ) -> Agent:
        agent = self.registry.register(role, task_id, tab)
        self._tracing.telemetry.hide(agent.token, TOKEN_KIND)
        self._runs[agent.id] = run
        self._delivery.open(agent.id, skills)
        return agent

    def find(self, agent_id: str) -> Agent | None:
        return next((agent for agent in self.registry.live if agent.id == agent_id), None)

    def describe(self, agent_id: str) -> AgentFacts | None:
        agent = self.find(agent_id)
        if agent is None:
            return None
        return AgentFacts(agent.role, agent.task_id, self.agents.runtime(agent.role))

    @property
    def running(self) -> tuple[RunningAgent, ...]:
        """The agents running whose start was published and exit wasn't, oldest first."""
        return tuple(
            RunningAgent(
                agent_id=agent.id,
                role=agent.role,
                task_id=agent.task_id,
                open_requests=self._open_requests(agent.id),
                spent=self._turn_costs.get(agent.id, Usage()),
                tab=agent.tab,
                container=self._containers.get(agent.id),
                note=self._notes.get(agent.id),
                started_at=self._announced[agent.id],
            )
            for agent in self.registry.live
            if agent.id in self._announced
        )

    def _open_requests(self, agent_id: str) -> tuple[OpenRequest, ...]:
        return tuple(request for of, request in self._unanswered_calls.values() if of == agent_id)

    def close(self, agent: Agent) -> None:
        self.registry.revoke(agent.id)
        self._tracing.telemetry.forget(agent.token)
        self._proxy.release(agent.id)
        self._runs.pop(agent.id, None)
        self._launches.pop(agent.id, None)
        self._delivery.close(agent.id)
        self._forget_start(agent.id)
        self._turn_costs.pop(agent.id, None)
        self._pairings.pop(agent.id, None)
        self._appealing.discard(agent.id)
        self._command_places.pop(agent.id, None)
        for launcher in self.agents.launchers.values():
            launcher.set_conversation(agent.id, None)

    @contextmanager
    def traced(self, agent: Agent, parent: Span) -> Iterator[AgentProcess]:
        role = self.agents.roles[agent.role]
        skills = self._delivery.delivered(role, agent.id)
        with self._tracing.process(agent, role.runtime, skills, parent) as process:
            self._processes[agent.id] = process
            try:
                yield process
            finally:
                del self._processes[agent.id]

    def measure_turn_cpu(
        self, events: AsyncIterator[Event], container: AgentContainer, process: AgentProcess
    ) -> AsyncGenerator[Event]:
        """``events`` of an agent's process running in ``container``, each turn's span given the
        CPU time the container used over it, as :func:`measure_turn_cpu` reads it; the process
        must have entered its container."""
        run_site = self.run_site
        assert run_site is not None
        read = partial(take_cpu_reading, run_site.runtime, container.container_id)
        return measure_turn_cpu(events, read, process.note_turn_cpu)

    def give_launch(self, launch: AgentLaunch, process: AgentProcess) -> AgentLaunch:
        agent = launch.agent
        role = self.agents.roles[agent.role]
        skills = self._delivery.delivered(role, agent.id)
        telemetry = self._tracing.telemetry
        record_launch(telemetry, launch, role.runtime, skills, process.span)
        noting = replace(launch, note_incomplete_usage=process.note_incomplete_usage)
        with use_span(process.span):
            return telemetry.carry(noting)

    async def list_tools(self, token: str) -> ToolListing:
        agent = self.registry.by_token(token)
        if agent is None:
            return ToolListing(ORBIT_TOOLS)
        role = self.agents.roles[agent.role]
        return ToolListing(self.grant_tools(role, agent.id), await self._proxied_tools(agent))

    async def _proxied_tools(self, agent: Agent) -> tuple[ProxiedTool, ...]:
        try:
            return await self._proxy.list_tools(self._caller(agent))
        except Exception as exc:
            message = unexpected(failed_to("list the proxied tools", exc), exc)
            await self.publish(ErrorOccurred(agent_id=agent.id, code=INTERNAL, message=message))
            return ()

    def _caller(self, agent: Agent) -> Caller:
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
        """The answer to ``agent``'s call to ``tool``; a call whose handling is cancelled is still
        replied to, with :data:`STOPPED_HANDLING`, before the cancel goes on."""
        request_id = self.agents.new_id()
        await self.publish(
            AgentRequest(agent_id=agent.id, request_id=request_id, tool=tool, arguments=arguments)
        )
        self._unanswered_calls[request_id] = (
            agent.id,
            OpenRequest(request_id=request_id, tool=tool),
        )
        reply = STOPPED_HANDLING
        try:
            change = await self._renew_pairing(agent, tool)
            reply = await self._request(agent, tool, arguments)
            reply = await self._add_mail_waiting(agent, tool, reply)
            reply = replace(reply, text=add_contract_change(reply.text, change))
        finally:
            del self._unanswered_calls[request_id]
            request.set_attributes({AttributeKey.REQUEST_ERROR: reply.is_error})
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
        known = self.find_pairing(agent.id)
        if known is None or tool not in ORBIT_TOOLS:
            return None
        try:
            fresh = await self.pairs.find_pairing(agent.task_id)
        except ReadFailed:
            return None
        if fresh is None or agent.id not in self._pairings:
            return None
        self._pairings[agent.id] = fresh
        return word_contract_change(known.contract, fresh.contract)

    async def _add_mail_waiting(self, agent: Agent, tool: str, reply: Reply) -> Reply:
        pairing = self.find_pairing(agent.id)
        if pairing is None or tool not in ORBIT_TOOLS or tool == CHECK_PEER:
            return reply
        try:
            waiting = await self.pairs.count(pairing)
        except ReadFailed:
            return reply
        return replace(reply, text=add_mail_waiting(reply.text, waiting))

    async def _request(self, agent: Agent, tool: str, arguments: dict[str, Any]) -> Reply:
        run = self._runs.get(agent.id)
        return UNKNOWN_AGENT if run is None else await self._answer(agent, run, tool, arguments)

    async def _answer(
        self, agent: Agent, run: CallTarget, tool: str, arguments: dict[str, Any]
    ) -> Reply:
        try:
            return await self._route(agent, run, tool, arguments)
        except Exception as exc:
            message = unexpected(failed_to(f"handle {tool}", exc), exc)
            await self.publish(ErrorOccurred(agent_id=agent.id, code=INTERNAL, message=message))
            return Reply(message, is_error=True)

    async def _route(
        self, agent: Agent, run: CallTarget, tool: str, arguments: dict[str, Any]
    ) -> Reply:
        if not is_proxied(tool):
            return await run.handle(tool, arguments)
        return await self._proxy.call(self._caller(agent), tool, arguments)
