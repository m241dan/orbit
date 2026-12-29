from collections.abc import Mapping

from orbit.agent.domain.roles import Role, find_enabled_role
from orbit.protocol import (
    KNOWLEDGE_REVIEWERS,
    LENS_REVIEWERS,
    PROVER,
    REVIEW_ROLES,
    REVIEWER,
    SCENARIO_WRITER,
    SUPER_LENS_REVIEWERS,
    WORK_LANE,
)
from orbit.wording import join_in_words

_REVIEW_LANE_ORDER = (REVIEWER, *LENS_REVIEWERS, *SUPER_LENS_REVIEWERS, *KNOWLEDGE_REVIEWERS)
_REVIEW_LANE_FOLLOWERS = frozenset({PROVER})


def lane_clashes(roles: Mapping[str, Role]) -> list[str]:
    clashes = []
    for name, role in roles.items():
        shared = _task_roles_in(roles, role.lane) if role.enabled and role.conversation else []
        if shared:
            clashes.append(
                f"the conversational role {name!r} can't share its lane {role.lane!r} with the"
                f" task roles {shared}"
            )
    return clashes


def _task_roles_in(roles: Mapping[str, Role], lane: str) -> list[str]:
    return [
        name
        for name, role in roles.items()
        if role.enabled and not role.conversation and find_task_lane(roles, name) == lane
    ]


def worktree_lane_clashes(roles: Mapping[str, Role]) -> list[str]:
    worktree = {
        name: role for name, role in roles.items() if role.enabled and role.workspace == "worktree"
    }
    return _lanes_apart('the enabled roles with workspace = "worktree"', worktree)


def find_lane_reviewers(roles: Mapping[str, Role]) -> frozenset[str]:
    return frozenset(
        name
        for name, role in roles.items()
        if role.enabled and name in REVIEW_ROLES - _REVIEW_LANE_FOLLOWERS
    )


def review_lane_clashes(roles: Mapping[str, Role]) -> list[str]:
    reviewers = find_lane_reviewers(roles)
    return _lanes_apart(
        "the enabled review roles",
        {name: role for name, role in roles.items() if name in reviewers},
    )


def _lanes_apart(who: str, roles: Mapping[str, Role]) -> list[str]:
    lanes: dict[str, list[str]] = {}
    for name, role in roles.items():
        lanes.setdefault(role.lane, []).append(name)
    if len(lanes) < 2:
        return []
    named = join_in_words(
        [f"lane {lane!r} has {join_in_words(names)}" for lane, names in lanes.items()]
    )
    return [f"{who} must share one lane, but {named}"]


def role_clashes(roles: Mapping[str, Role]) -> list[str]:
    return (
        lane_clashes(roles)
        + worktree_lane_clashes(roles)
        + review_lane_clashes(roles)
        + consult_clashes(roles)
    )


def consult_clashes(roles: Mapping[str, Role]) -> list[str]:
    clashes = [
        f"the role {name!r} can't consult {other!r}, which isn't another conversational role"
        for name, role in roles.items()
        if role.enabled
        for other in role.consults
        if not _consultable(roles, name, other)
    ]
    return clashes + _consult_cycles(with_enabled_consults(roles))


def _consultable(roles: Mapping[str, Role], name: str, other: str) -> bool:
    if other == name or other not in roles:
        return False
    return roles[other].conversation or not roles[other].enabled


def with_enabled_consults(roles: Mapping[str, Role]) -> dict[str, Role]:
    return {name: _consulting_enabled(roles, role) for name, role in roles.items()}


def _consulting_enabled(roles: Mapping[str, Role], role: Role) -> Role:
    consults = tuple(other for other in role.consults if other not in roles or roles[other].enabled)
    if consults == role.consults:
        return role
    return role.model_copy(update={"consults": consults})


def _consult_cycles(roles: Mapping[str, Role]) -> list[str]:
    for start in roles:
        cycle = _cycle_from(roles, [start])
        if cycle:
            return ["a consults cycle: " + " -> ".join(repr(name) for name in cycle)]
    return []


def _onward(roles: Mapping[str, Role], path: list[str], other: str) -> list[str]:
    return [] if other in path else _cycle_from(roles, [*path, other])


def _cycle_from(roles: Mapping[str, Role], path: list[str]) -> list[str]:
    role = roles.get(path[-1])
    for other in role.consults if role else ():
        if other == path[-1]:
            continue
        cycle = [*path, other] if other == path[0] else _onward(roles, path, other)
        if cycle:
            return cycle
    return []


def task_lanes(roles: Mapping[str, Role]) -> dict[str, frozenset[str]]:
    lanes: dict[str, set[str]] = {}
    for name, role in roles.items():
        if role.enabled and not role.conversation:
            lanes.setdefault(find_task_lane(roles, name), set()).add(name)
    return {lane: frozenset(names) for lane, names in lanes.items()}


def count_lane_slots(roles: Mapping[str, Role], lane: str, scenario_slots: int) -> int:
    return scenario_slots if lane == find_writers_lane(roles) else 1


def find_writers_lane(roles: Mapping[str, Role]) -> str | None:
    writer = find_enabled_role(roles, SCENARIO_WRITER)
    if writer is None or writer.conversation:
        return None
    return find_task_lane(roles, SCENARIO_WRITER)


def find_task_lane(roles: Mapping[str, Role], name: str) -> str:
    if name in _REVIEW_LANE_FOLLOWERS and find_lane_reviewers(roles):
        return review_lane(roles)
    return roles[name].lane


def find_listed_lane(roles: Mapping[str, Role], name: str) -> str:
    role = roles[name]
    return role.lane if role.conversation else find_task_lane(roles, name)


def conversational_roles(roles: Mapping[str, Role]) -> tuple[str, ...]:
    return tuple(name for name, role in roles.items() if role.enabled and role.conversation)


def merging_lane(roles: Mapping[str, Role]) -> str:
    return next((role.lane for role in roles.values() if role.enabled and role.merge), WORK_LANE)


def review_lane(roles: Mapping[str, Role]) -> str:
    reviewers = find_lane_reviewers(roles)
    enabled = (roles[name].lane for name in _REVIEW_LANE_ORDER if name in reviewers)
    return next(enabled, roles[REVIEWER].lane)
