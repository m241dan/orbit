from dataclasses import dataclass, replace
from functools import partial

from orbit.headless.exchange_progress import Failed, Item, pick_item, pick_refusal, word_link_loss
from orbit.headless.status_report import StatusReport, build_status_report
from orbit.protocol import (
    AgentsChanged,
    Catalog,
    ErrorOccurred,
    Event,
    Reconnecting,
    Stopped,
    UsageTotals,
    Welcome,
)

HELLO_ID = "status"
WATCH_ID = "watch"


@dataclass(frozen=True)
class StatusAnswers:
    welcome: Welcome | None = None
    catalog: Catalog | None = None
    agents: AgentsChanged | None = None
    totals: UsageTotals | None = None


type StatusStep = StatusAnswers | StatusReport | Failed


def take_item(answers: StatusAnswers, item: Item, url: str) -> StatusStep:
    if isinstance(item, Reconnecting | Stopped):
        return Failed(word_link_loss(item))
    taken = pick_item(item, partial(_take_event, answers))
    if taken is None:
        return answers
    return taken if isinstance(taken, Failed) else _finish_answers(taken, url)


def _take_event(answers: StatusAnswers, event: Event) -> StatusAnswers | Failed | None:
    refusal = pick_refusal(event, HELLO_ID) or pick_refusal(event, WATCH_ID)
    return _record_answer(answers, event) if refusal is None else refusal


def _record_answer(answers: StatusAnswers, event: Event) -> StatusAnswers | Failed | None:
    match event:
        case Welcome():
            return replace(answers, welcome=event)
        case Catalog():
            return replace(answers, catalog=event)
        case AgentsChanged():
            return replace(answers, agents=event)
        case UsageTotals():
            return replace(answers, totals=event)
        case ErrorOccurred():
            return _fail_totals(answers, event)
    return None


def _fail_totals(answers: StatusAnswers, error: ErrorOccurred) -> Failed | None:
    if answers.agents is None or answers.totals is not None:
        return None
    return Failed(f"The control plane couldn't read its usage totals: {error.message}")


def _finish_answers(answers: StatusAnswers, url: str) -> StatusAnswers | StatusReport:
    welcome, catalog, agents, totals = (
        answers.welcome,
        answers.catalog,
        answers.agents,
        answers.totals,
    )
    if welcome is None or catalog is None or agents is None or totals is None:
        return answers
    return build_status_report(welcome, catalog, agents, totals, url)
