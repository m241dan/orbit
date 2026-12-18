"""Paired coders across two workspaces one control plane serves: each coder's brief carries the
contract, the containers of its turns and its steps mount the contract's files, and the two send
each other mail through orbit, told on every Orbit tool reply while mail waits; an unpaired coder
has none of it."""

import asyncio
from dataclasses import dataclass, replace

from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ReadFailed, Reply
from orbit.agent.application.run_mounts import RunMounts
from orbit.agent.application.task_pairs import PAIR_GONE, PairSide
from orbit.agent.application.turn_containers import TurnContainers
from orbit.agent.domain.containers import BindMount, ContainerSpec
from orbit.agent.domain.mounts import CONTRACT_TARGET
from orbit.agent.domain.pairs import Contract, TaskPair
from orbit.agent.domain.peer_mail import NO_MAIL, NO_TEXT
from orbit.agent.domain.tools import CHECK_PEER, PEER_TOOLS, SEND_TO_PEER
from orbit.agent.domain.turn_specs import ROLE_LABEL, TASK_LABEL
from orbit.protocol import (
    CODER,
    AddTask,
    PeerMessageSent,
    RunTasks,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import Call, FakeStore, PortedHost, Script, checking
from tests.habitat_fakes import (
    SLICE_ID,
    FakeBuildRuntime,
    FakeCheckouts,
    FakeIdentityStates,
    PlacedSteps,
)
from tests.habitat_hosts import LINT, ON, tree_tracking
from tests.pair_fakes import (
    CONTRACT,
    WAIT,
    FakePairStore,
    Played,
    Side,
    accept,
    outcome_of,
    pairing,
    recording,
    side,
    wait_for,
)
from tests.waiting import eventually

QUESTION = "Does /v1/items page?"
ANSWER = "Yes, by cursor."


@dataclass
class Talk:
    """What tells the scripts of a pair's two coders when the other has done its part."""

    asked: asyncio.Event
    answered: asyncio.Event


def make_talk() -> Talk:
    """A talk neither side has done its part of yet."""
    return Talk(asyncio.Event(), asyncio.Event())


def asks(played: Played, talk: Talk, text: str = QUESTION) -> Script:
    """The provider's coder: it sends ``text``, waits for the answer, reads it and finishes."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        await calling(SEND_TO_PEER, text=text)
        talk.asked.set()
        await wait_for(talk.answered)
        await calling(CHECK_PEER)
        await calling("complete_task", summary="Served the items.")
        return "completed"

    return script


def answers(played: Played, talk: Talk) -> Script:
    """The consumer's coder: once asked, it's told mail waits, reads it, and answers."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        await wait_for(talk.asked)
        await calling("report_progress", note="Reading the API.")
        await calling(CHECK_PEER)
        await calling("report_progress", note="Answering.")
        await calling(SEND_TO_PEER, text=ANSWER)
        talk.answered.set()
        await calling("complete_task", summary="Listed the items.")
        return "completed"

    return script


def gives_up_once_asked(played: Played, talk: Talk) -> Script:
    """The consumer's first coder: once asked, it gives up without reading its mail."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        await wait_for(talk.asked)
        await calling("give_up", reason="Not yet.")
        return "completed"

    return script


def reads_mail(played: Played) -> Script:
    """A coder that reads its mail and gives up."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        await calling(CHECK_PEER)
        await calling("give_up", reason="Read it.")
        return "completed"

    return script


def kept_pair(store: FakePairStore) -> TaskPair:
    """The one pair ``store`` keeps."""
    [pair] = store.pairs.values()
    return pair


def mail_sent(store: FakeStore) -> list[PeerMessageSent]:
    """The ``PeerMessageSent`` events logged in ``store``."""
    return [e.payload for e in store.logged if isinstance(e.payload, PeerMessageSent)]


def waiting_line(count: int) -> str:
    """The line ending a reply while ``count`` peer messages wait."""
    return f"\n\n{count} peer message{'' if count == 1 else 's'} waiting: call check_peer."


async def test_paired_coders_mail_each_other_told_on_each_reply_while_mail_waits() -> None:
    talk, api_played, client_played = make_talk(), Played([]), Played([])
    api_store, client_store = FakeStore(), FakeStore()
    api, client = side("api", store=api_store), side("client", store=client_store)
    api.launcher.scripts = [asks(api_played, talk)]
    client.launcher.scripts = [answers(client_played, talk)]
    paired = await pairing(api=api, client=client)

    await accept(paired)
    await eventually(lambda: len(api_played.of("complete_task")) == 1, timeout=WAIT)
    await eventually(lambda: len(client_played.of("complete_task")) == 1, timeout=WAIT)

    [brief] = api_played.of("get_task")
    assert CONTRACT["text"] in brief.text
    assert f"{CONTRACT_TARGET}/" in brief.text
    assert "provider side" in brief.text
    assert "consumer side" in client_played.of("get_task")[0].text
    told, read, quiet = (
        client_played.of("report_progress")[0],
        *client_played.of(CHECK_PEER),
        (client_played.of("report_progress")[1]),
    )
    assert told.text == f"Noted.{waiting_line(1)}"
    assert read.text.startswith("From the provider side, at ")
    assert read.text.endswith(f":\n{QUESTION}")
    assert quiet.text == "Noted."
    [answer] = api_played.of(CHECK_PEER)
    assert answer.text.startswith("From the consumer side, at ")
    assert answer.text.endswith(f":\n{ANSWER}")
    assert kept_pair(paired.store).messages_used == 2
    await eventually(lambda: len(mail_sent(api_store)) == 2 and len(mail_sent(client_store)) == 2)
    assert [m.text for m in mail_sent(api_store)] == [QUESTION, ANSWER]
    assert [m.text for m in mail_sent(client_store)] == [QUESTION, ANSWER]
    await paired.close()


def sends_blank(played: Played) -> Script:
    """A coder that sends blank mail and gives up."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        await calling(SEND_TO_PEER, text="  ")
        await calling("give_up", reason="Nothing to say.")
        return "completed"

    return script


async def test_blank_mail_is_refused_and_not_kept() -> None:
    played = Played([])
    api, client = side("api"), side("client")
    api.launcher.scripts = [sends_blank(played)]
    client.launcher.scripts = [reads_mail(Played([]))]
    paired = await pairing(api=api, client=client)

    await accept(paired)
    await eventually(lambda: len(played.of("give_up")) == 1, timeout=WAIT)

    assert played.of(SEND_TO_PEER) == [Reply(NO_TEXT, is_error=True)]
    assert paired.store.messages == []
    await paired.close()


async def test_check_peer_with_no_mail_says_so_and_adds_no_line() -> None:
    played = Played([])
    api, client = side("api"), side("client")
    api.launcher.scripts = [reads_mail(played)]
    client.launcher.scripts = [reads_mail(Played([]))]
    paired = await pairing(api=api, client=client)

    await accept(paired)
    await eventually(lambda: len(played.of("give_up")) == 1, timeout=WAIT)

    assert [reply.text for reply in played.of(CHECK_PEER)] == [NO_MAIL]
    await paired.close()


async def test_a_message_over_8_kb_is_cut_and_counted() -> None:
    talk, api_played, client_played = make_talk(), Played([]), Played([])
    api, client = side("api"), side("client")
    api.launcher.scripts = [asks(api_played, talk, "é" * 5000)]
    client.launcher.scripts = [answers(client_played, talk)]
    paired = await pairing(api=api, client=client)

    await accept(paired)
    await eventually(lambda: len(client_played.of("complete_task")) == 1, timeout=WAIT)

    [sent] = api_played.of(SEND_TO_PEER)
    assert "only its start was kept" in sent.text
    [read] = client_played.of(CHECK_PEER)
    assert read.text.endswith("[… cut]")
    [(message, _), *_] = paired.store.messages
    assert len(message.text.encode()) == 8 * 1024
    await eventually(lambda: len(api_played.of("complete_task")) == 1, timeout=WAIT)
    assert kept_pair(paired.store).messages_used == 2
    await paired.close()


async def test_a_fix_of_the_paired_task_reads_the_mail_left_for_it() -> None:
    talk, api_played, first, fix = make_talk(), Played([]), Played([]), Played([])
    api, client = side("api"), side("client")
    api.launcher.scripts = [asks(api_played, talk)]
    client.launcher.scripts = [gives_up_once_asked(first, talk), reads_mail(fix)]
    paired = await pairing(api=api, client=client)
    await accept(paired)
    await eventually(lambda: len(first.of("give_up")) == 1, timeout=WAIT)
    found = client.host.make_pair_side()
    assert isinstance(found, PairSide)
    fixed = paired.pair.consumer.task_id

    await found.tasks.change(lambda board: board.add(TaskSpec(prompt="Fix it."), fixes=fixed))
    await outcome_of(paired.client_connection, RunTasks())
    await eventually(lambda: len(fix.of("give_up")) == 1, timeout=WAIT)

    [brief] = fix.of("get_task")
    assert CONTRACT["text"] in brief.text
    assert brief.text.endswith(waiting_line(1))
    [read] = fix.of(CHECK_PEER)
    assert read.text.endswith(f":\n{QUESTION}")
    talk.answered.set()
    await paired.close()


def gives_pair_up_then_sends(played: Played, store: FakePairStore) -> Script:
    """A coder whose pair is given up once it has its task, then sends mail."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        pair = kept_pair(store)
        store.pairs[pair.id] = replace(pair, state="given_up")
        await calling(SEND_TO_PEER, text=QUESTION)
        await calling("give_up", reason="Given up.")
        return "completed"

    return script


async def test_mail_sent_once_the_pair_no_longer_works_is_refused_and_not_kept() -> None:
    played, store = Played([]), FakePairStore()
    api, client = side("api"), side("client")
    api.launcher.scripts = [gives_pair_up_then_sends(played, store)]
    client.launcher.scripts = [reads_mail(Played([]))]
    paired = await pairing(api=api, client=client, store=store)

    await accept(paired)
    await eventually(lambda: len(played.of("give_up")) == 1, timeout=WAIT)

    [refused] = played.of(SEND_TO_PEER)
    assert refused == Reply(PAIR_GONE, is_error=True)
    assert store.messages == []
    assert kept_pair(store).messages_used == 0
    await paired.close()


def reports_while_mail_is_unreadable(played: Played, store: FakePairStore) -> Script:
    """A coder that reports progress while its mail can't be read, then gives up."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        store.mail_failure = ReadFailed("disk I/O error")
        await calling("report_progress", note="Working.")
        store.mail_failure = None
        await calling("give_up", reason="Done.")
        return "completed"

    return script


async def test_a_reply_while_mail_cant_be_counted_goes_without_the_line() -> None:
    played, store = Played([]), FakePairStore()
    api, client = side("api"), side("client")
    api.launcher.scripts = [reports_while_mail_is_unreadable(played, store)]
    client.launcher.scripts = [reads_mail(Played([]))]
    paired = await pairing(api=api, client=client, store=store)

    await accept(paired)
    await eventually(lambda: len(played.of("give_up")) == 1, timeout=WAIT)

    assert played.of("report_progress") == [Reply("Noted.")]
    await paired.close()


async def test_an_unpaired_coder_has_no_peer_tools_and_no_waiting_line() -> None:
    played, listed = Played([]), []
    api = side("api")
    reads = reads_mail(played)

    async def lists_then_reads(call: Call) -> TurnEndReason:
        [launch] = [each for each in api.launcher.launches if each.agent.role == CODER]
        listed.append(await api.launcher.host.list_tools(launch.agent.token))
        return await reads(call)

    api.launcher.scripts = [lists_then_reads]
    paired = await pairing(api=api)

    await outcome_of(paired.api_connection, AddTask(task=TaskSpec(prompt="Something else.")))
    await outcome_of(paired.api_connection, RunTasks())
    await eventually(lambda: len(played.of("give_up")) == 1, timeout=WAIT)

    [launch] = [each for each in api.launcher.launches if each.agent.role == CODER]
    assert not PEER_TOOLS & set(launch.tools)
    [tools] = listed
    assert not PEER_TOOLS & set(tools.orbit)
    [read] = played.of(CHECK_PEER)
    assert read == Reply(f"Your role ({CODER}) can't use {CHECK_PEER}.", is_error=True)
    assert "peer message" not in played.of("get_task")[0].text
    assert played.of("give_up")[0].text.endswith("End your turn now.")
    await paired.close()


def contained(workspace_id: str, runtime: FakeBuildRuntime) -> Side:
    """The workspace ``workspace_id`` running its turns, and its Lint check's steps, in
    containers of ``runtime``, its coder's checkout and mirror its own, its contracts' files
    written under ``/state/contracts``."""
    tree = tree_tracking("Dockerfile", "src/main.py")
    tree.path = f"/work/{workspace_id}-coder"
    mirror = f"/state/mirrors/{workspace_id}.git"
    written: list[Contract] = []

    async def write_contract(contract: Contract) -> str:
        written.append(contract)
        return f"/state/contracts/{contract.id}/{contract.version}"

    async def no_uploads() -> str | None:
        return None

    slices = BootstrapSlices(runtime, ON.tools_image, {})
    return side(
        workspace_id,
        tree=tree,
        host=PortedHost(),
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), mirror),
        verification=checking((LINT,), PlacedSteps()),
        mounts=RunMounts(workspace_id, FakeCheckouts(), mirror, no_uploads, write_contract),
        gateway=GatewayLink(runtime, "orbit", workspace_id),
        containers=TurnContainers(FakeIdentityStates(), slices, ON.bootstrap_image),
        habitat_runtime=runtime,
    )


def coder_spec(runtime: FakeBuildRuntime) -> ContainerSpec:
    """The spec of the one coder's turn container ``runtime`` started."""
    [spec] = [spec for _, spec in runtime.started if spec.labels.get(ROLE_LABEL) == CODER]
    return spec


def sources_of(spec: ContainerSpec) -> list[str]:
    """Where each of ``spec``'s binds comes from on the host."""
    return [bind.source for bind in spec.binds]


async def test_each_sides_turn_container_mounts_the_contract_read_only_and_not_the_others() -> None:
    talk = make_talk()
    api_runtime, client_runtime = FakeBuildRuntime(), FakeBuildRuntime()
    api, client = contained("api", api_runtime), contained("client", client_runtime)
    api_played, client_played = Played([]), Played([])
    api.launcher.scripts = [asks(api_played, talk)]
    client.launcher.scripts = [answers(client_played, talk)]
    paired = await pairing(api=api, client=client)

    await accept(paired)
    await eventually(lambda: len(client_played.of("complete_task")) == 1, timeout=WAIT)
    await eventually(lambda: len(api_played.of("complete_task")) == 1, timeout=WAIT)

    [contract] = paired.store.contracts.values()
    bind = BindMount(f"/state/contracts/{contract.id}/1", CONTRACT_TARGET, "read-only")
    api_spec, client_spec = coder_spec(api_runtime), coder_spec(client_runtime)
    assert bind in api_spec.binds
    assert bind in client_spec.binds
    assert not [source for source in sources_of(client_spec) if "api" in source]
    assert not [source for source in sources_of(api_spec) if "client" in source]
    await paired.close()


def checks_lint(played: Played) -> Script:
    """A coder that runs Lint on its own and gives up."""

    async def script(call: Call) -> TurnEndReason:
        calling = recording(played, call)
        await calling("get_task")
        await calling("run_check", step=LINT.name)
        await calling("give_up", reason="Checked.")
        return "completed"

    return script


def step_specs(runtime: FakeBuildRuntime) -> list[ContainerSpec]:
    """The specs of the step containers ``runtime`` started: those from the habitat's slice that
    no task's turn runs in."""
    return [
        spec
        for _, spec in runtime.started
        if spec.image == SLICE_ID and TASK_LABEL not in spec.labels
    ]


async def test_a_paired_sides_step_containers_mount_the_contract_read_only() -> None:
    played, runtime = Played([]), FakeBuildRuntime()
    api = contained("api", runtime)
    api.launcher.scripts = [checks_lint(played)]
    client = side("client")
    client.launcher.scripts = [reads_mail(Played([]))]
    paired = await pairing(api=api, client=client)

    await accept(paired)
    await eventually(lambda: len(played.of("give_up")) == 1, timeout=WAIT)

    [contract] = paired.store.contracts.values()
    bind = BindMount(f"/state/contracts/{contract.id}/1", CONTRACT_TARGET, "read-only")
    [step] = step_specs(runtime)
    assert bind in step.binds
    await paired.close()


async def test_an_unpaired_coders_step_containers_mount_no_contract() -> None:
    played, runtime = Played([]), FakeBuildRuntime()
    api = contained("api", runtime)
    api.launcher.scripts = [checks_lint(played)]
    paired = await pairing(api=api)

    await outcome_of(paired.api_connection, AddTask(task=TaskSpec(prompt="Something else.")))
    await outcome_of(paired.api_connection, RunTasks())
    await eventually(lambda: len(played.of("give_up")) == 1, timeout=WAIT)

    [step] = step_specs(runtime)
    assert step.binds
    assert not [bind for bind in step.binds if bind.target == CONTRACT_TARGET]
    await paired.close()
