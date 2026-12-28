from collections.abc import Iterable
from typing import Any

import pytest

from orbit.agent.domain.role_lanes import (
    consult_clashes,
    conversational_roles,
    count_lane_slots,
    find_lane_reviewers,
    find_listed_lane,
    lane_clashes,
    merging_lane,
    review_lane,
    review_lane_clashes,
    role_clashes,
    task_lanes,
    with_enabled_consults,
    worktree_lane_clashes,
)
from orbit.agent.domain.roles import Role, built_in_roles
from orbit.agent.external.built_in_roles import read_built_in_roles
from orbit.protocol import (
    BUILT_IN_ROLE_NAMES,
    KNOWLEDGE_REVIEWERS,
    LENS_REVIEWERS,
    LESSONS_WRITER,
    PROVER,
    SCENARIO_WRITER,
    SUPER_LENS_REVIEWERS,
    WORK_LANE,
)
from orbit.wording import join_in_words

INSTRUCTIONS = {name: f"You are orbit's {name}." for name in BUILT_IN_ROLE_NAMES}
BUILT_IN_ROLES = built_in_roles(read_built_in_roles(), INSTRUCTIONS)
LENSES = list(LENS_REVIEWERS)
SUPERS = [*SUPER_LENS_REVIEWERS, *KNOWLEDGE_REVIEWERS]
BUT_DRIFT = [
    "reviewer",
    *LENSES,
    "style-reviewer",
    "scaling-reviewer",
    *KNOWLEDGE_REVIEWERS,
]
REVIEW_LANE = ["reviewer", *LENSES, *SUPERS, PROVER, LESSONS_WRITER]


HELPER = Role(instructions="Help.", verify=False, lane=WORK_LANE, workspace="worktree")


def with_helper(**fields: Any) -> dict[str, Role]:
    return {**BUILT_IN_ROLES, "helper": HELPER.model_copy(update=fields)}


def with_roles(updates: dict[str, dict[str, Any]]) -> dict[str, Role]:
    changed = {
        name: BUILT_IN_ROLES[name].model_copy(update=fields) for name, fields in updates.items()
    }
    return {**BUILT_IN_ROLES, **changed}


def test_the_built_in_roles_break_no_rule_across_roles() -> None:
    assert role_clashes(BUILT_IN_ROLES) == []


def test_a_conversational_role_sharing_a_task_roles_lane_is_a_clash_naming_them() -> None:
    assert lane_clashes(with_roles({"planner": {"lane": "review"}})) == [
        "the conversational role 'planner' can't share its lane 'review' with the task roles"
        f" {REVIEW_LANE}"
    ]


def test_a_prover_left_in_the_lane_the_reviewers_moved_from_is_no_clash_there() -> None:
    moved = {name: {"lane": "lenses"} for name in ["reviewer", *LENSES, *SUPERS]}
    roles = with_roles({**moved, LESSONS_WRITER: {"lane": "lenses"}, "planner": {"lane": "review"}})
    assert role_clashes(roles) == []


def test_a_prover_whose_own_lane_is_a_conversational_roles_is_no_clash() -> None:
    assert role_clashes(with_roles({PROVER: {"lane": "planner"}})) == []


def test_a_conversational_role_in_the_review_lane_clashes_with_the_prover_running_there() -> None:
    roles = with_roles({PROVER: {"lane": "elsewhere"}, "planner": {"lane": "review"}})
    assert lane_clashes(roles) == [
        "the conversational role 'planner' can't share its lane 'review' with the task roles"
        f" {REVIEW_LANE}"
    ]


def test_a_prover_with_no_lane_reviewers_clashes_in_its_own_lane() -> None:
    disabled = {name: {"enabled": False} for name in ["reviewer", *LENSES, *SUPERS]}
    roles = with_roles({**disabled, PROVER: {"lane": "planner"}})
    assert lane_clashes(roles) == [
        "the conversational role 'planner' can't share its lane 'planner' with the task roles"
        f" {[PROVER]}"
    ]


def test_a_disabled_task_role_in_a_conversational_roles_lane_is_no_clash() -> None:
    assert lane_clashes(with_roles({"coder": {"enabled": False, "lane": "planner"}})) == []


def with_a_conversational_reviewer(prover: dict[str, Any]) -> dict[str, Role]:
    others = {name: {"enabled": False} for name in [*LENSES, *SUPERS, LESSONS_WRITER]}
    return with_roles(
        {**others, "reviewer": {"conversation": True}, PROVER: {"lane": "elsewhere", **prover}}
    )


def test_a_disabled_prover_with_a_conversational_role_in_the_review_lane_is_no_clash() -> None:
    assert lane_clashes(with_a_conversational_reviewer({"enabled": False})) == []


def test_an_enabled_prover_with_a_conversational_role_in_the_review_lane_clashes() -> None:
    assert lane_clashes(with_a_conversational_reviewer({})) == [
        "the conversational role 'reviewer' can't share its lane 'review' with the task roles"
        f" {[PROVER]}"
    ]


def test_a_disabled_conversational_role_sharing_a_task_roles_lane_is_no_clash() -> None:
    assert lane_clashes(with_roles({"planner": {"enabled": False, "lane": "review"}})) == []


def test_conversational_roles_sharing_a_lane_are_no_clash() -> None:
    assert lane_clashes(with_roles({"experimenter": {"lane": "planner"}})) == []


def test_enabled_worktree_roles_in_two_lanes_are_a_clash_naming_them_by_lane() -> None:
    assert worktree_lane_clashes(with_helper(lane="setup")) == [
        'the enabled roles with workspace = "worktree" must share one lane, but'
        " lane 'work' has coder and overview-writer and lane 'setup' has helper"
    ]


def test_worktree_roles_in_three_lanes_are_named_lane_by_lane_in_words() -> None:
    roles = {
        "x": HELPER.model_copy(update={"lane": "a"}),
        "y": HELPER.model_copy(update={"lane": "b"}),
        "z": HELPER.model_copy(update={"lane": "c"}),
    }
    assert worktree_lane_clashes(roles) == [
        'the enabled roles with workspace = "worktree" must share one lane, but'
        " lane 'a' has x, lane 'b' has y and lane 'c' has z"
    ]


def test_a_disabled_worktree_role_in_a_lane_of_its_own_is_no_clash() -> None:
    assert worktree_lane_clashes(with_helper(lane="setup", enabled=False)) == []


def test_the_enabled_review_roles_apart_are_a_clash_naming_them_by_lane() -> None:
    assert review_lane_clashes(with_roles({"drift-reviewer": {"lane": "audit"}})) == [
        "the enabled review roles must share one lane, but"
        f" lane 'review' has {join_in_words(BUT_DRIFT)} and lane 'audit' has drift-reviewer"
    ]


def test_a_lens_reviewer_apart_from_the_other_review_roles_is_a_clash() -> None:
    others = ["reviewer", *(n for n in LENSES if n != "tests-reviewer"), *SUPERS]
    assert review_lane_clashes(with_roles({"tests-reviewer": {"lane": "audit"}})) == [
        "the enabled review roles must share one lane, but lane 'review' has"
        f" {join_in_words(others)}"
        " and lane 'audit' has tests-reviewer"
    ]


def test_a_disabled_review_role_apart_from_the_others_is_no_clash() -> None:
    roles = with_roles({"reviewer": {"enabled": False, "lane": "audit"}})
    assert review_lane_clashes(roles) == []
    lens = with_roles({"bugs-reviewer": {"enabled": False, "lane": "audit"}})
    assert review_lane_clashes(lens) == []


def test_the_clashes_across_roles_come_lane_worktree_review_then_consult() -> None:
    changed = with_roles(
        {"planner": {"lane": "review", "consults": ("coder",)}, "drift-reviewer": {"lane": "audit"}}
    )
    roles = {**changed, "helper": HELPER.model_copy(update={"lane": "setup"})}
    assert role_clashes(roles) == [
        "the conversational role 'planner' can't share its lane 'review' with the task roles"
        f" {[*BUT_DRIFT, PROVER, LESSONS_WRITER]}",
        'the enabled roles with workspace = "worktree" must share one lane, but'
        " lane 'work' has coder and overview-writer and lane 'setup' has helper",
        "the enabled review roles must share one lane, but"
        f" lane 'review' has {join_in_words(BUT_DRIFT)} and lane 'audit' has drift-reviewer",
        "the role 'planner' can't consult 'coder', which isn't another conversational role",
    ]


def test_the_built_in_task_roles_run_in_the_work_review_and_habitat_lanes() -> None:
    assert task_lanes(BUILT_IN_ROLES) == {
        "work": frozenset({"coder", "overview-writer"}),
        "review": frozenset(REVIEW_LANE),
        "habitat": frozenset({"habitat-builder"}),
        "scenario": frozenset({"scenario-writer", "arbiter"}),
    }


def test_a_task_role_in_a_lane_of_its_own_adds_that_lane() -> None:
    security = Role(instructions="Audit.", verify=False, lane="security", workspace="snapshot")
    lanes = task_lanes({**BUILT_IN_ROLES, "security": security})
    assert lanes["security"] == frozenset({"security"})


def test_a_disabled_role_adds_no_lane() -> None:
    security = Role(
        instructions="Audit.", verify=False, lane="security", workspace="snapshot", enabled=False
    )
    assert "security" not in task_lanes({**BUILT_IN_ROLES, "security": security})


def test_the_built_in_conversational_roles_are_the_planner_and_experimenter() -> None:
    assert conversational_roles(BUILT_IN_ROLES) == ("planner", "experimenter")


def test_the_conversational_roles_are_the_enabled_ones_in_conversation_in_order() -> None:
    architect = BUILT_IN_ROLES["planner"].model_copy(update={"lane": "design"})
    muted = architect.model_copy(update={"lane": "muted", "enabled": False})
    roles = {"architect": architect, **BUILT_IN_ROLES, "muted": muted}
    assert conversational_roles(roles) == ("architect", "planner", "experimenter")


def test_the_merging_lane_is_the_lane_of_the_roles_that_merge() -> None:
    coder = BUILT_IN_ROLES["coder"].model_copy(update={"lane": "build"})
    roles = {**with_helper(lane="build"), "coder": coder}
    assert merging_lane(BUILT_IN_ROLES) == WORK_LANE
    assert merging_lane(roles) == "build"


def test_without_an_enabled_merging_role_the_merging_lane_is_the_work_lane() -> None:
    coder = BUILT_IN_ROLES["coder"].model_copy(update={"lane": "build", "enabled": False})
    assert merging_lane({**BUILT_IN_ROLES, "coder": coder}) == WORK_LANE


def with_review_roles(
    reviewer: dict[str, Any], lenses: dict[str, Any], supers: dict[str, Any]
) -> dict[str, Role]:
    return with_roles(
        {
            "reviewer": reviewer,
            **dict.fromkeys(LENSES, lenses),
            **dict.fromkeys(SUPERS, supers),
        }
    )


@pytest.mark.parametrize(
    ("reviewer", "lenses", "supers", "lane"),
    [
        ({}, {}, {}, "review"),
        ({}, {"lane": "audit"}, {"lane": "audit"}, "review"),
        ({"enabled": False}, {"lane": "lenses"}, {}, "lenses"),
        ({"enabled": False}, {"enabled": False}, {"lane": "scan"}, "scan"),
        ({"enabled": False}, {"enabled": False}, {"lane": "scan", "enabled": False}, "review"),
    ],
)
def test_the_review_lane_is_the_reviewers_else_the_lenses_else_the_super_lenses(
    reviewer: dict[str, Any], lenses: dict[str, Any], supers: dict[str, Any], lane: str
) -> None:
    assert review_lane(with_review_roles(reviewer, lenses, supers)) == lane


LEADERS = frozenset({"reviewer", *LENSES, *SUPERS})


def update_all(names: Iterable[str], fields: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {name: fields for name in names}


@pytest.mark.parametrize(
    ("updates", "reviewers"),
    [
        ({}, LEADERS),
        ({PROVER: {"enabled": False}}, LEADERS),
        ({PROVER: {"lane": "proofs"}}, LEADERS),
        ({"reviewer": {"enabled": False}}, LEADERS - {"reviewer"}),
        (update_all(LEADERS, {"enabled": False}), frozenset()),
        ({**update_all(LEADERS, {"enabled": False}), PROVER: {"enabled": False}}, frozenset()),
    ],
)
def test_the_lane_reviewers_are_the_enabled_review_roles_but_the_prover(
    updates: dict[str, dict[str, Any]], reviewers: frozenset[str]
) -> None:
    assert find_lane_reviewers(with_roles(updates)) == reviewers


def with_leaders_in(lane: str, prover: dict[str, Any]) -> dict[str, Role]:
    return with_roles({**update_all(LEADERS, {"lane": lane}), PROVER: prover})


def test_the_review_roles_moved_to_another_lane_without_the_prover_are_no_clash() -> None:
    roles = with_leaders_in("lenses", {})
    assert (role_clashes(roles), review_lane(roles)) == ([], "lenses")


def test_a_prover_on_a_lane_of_its_own_runs_in_the_review_lane() -> None:
    roles = with_leaders_in("lenses", {"lane": "proofs"})
    lanes = task_lanes(roles)
    assert (PROVER in lanes["lenses"], "proofs" in lanes) == (True, False)


def test_a_prover_with_no_lane_reviewers_keeps_its_own_lane() -> None:
    roles = with_roles({**update_all(LEADERS, {"enabled": False}), PROVER: {"lane": "proofs"}})
    assert task_lanes(roles)["proofs"] == frozenset({PROVER})


def test_the_reviewer_and_lenses_split_across_two_lanes_are_still_a_clash() -> None:
    roles = with_roles({"reviewer": {"lane": "audit"}, **update_all(LENSES, {"lane": "scan"})})
    assert review_lane_clashes(roles) == [
        "the enabled review roles must share one lane, but lane 'audit' has reviewer,"
        f" lane 'scan' has {join_in_words(LENSES)} and lane 'review' has {join_in_words(SUPERS)}"
    ]


def consulting_roles(target: str, **coder: object) -> dict[str, Role]:
    planner = BUILT_IN_ROLES["planner"].model_copy(update={"consults": (target,)})
    updated = BUILT_IN_ROLES["coder"].model_copy(update=coder)
    return {**BUILT_IN_ROLES, "planner": planner, "coder": updated}


def test_consulting_a_disabled_task_role_is_no_clash() -> None:
    assert consult_clashes(consulting_roles("coder", enabled=False)) == []


@pytest.mark.parametrize("target", ["coder", "nobody"])
def test_consulting_an_enabled_task_role_or_no_role_is_a_clash(target: str) -> None:
    assert consult_clashes(consulting_roles(target)) == [
        f"the role 'planner' can't consult {target!r}, which isn't another conversational role"
    ]


def test_a_consults_cycle_is_a_clash_naming_it_role_by_role() -> None:
    roles = with_roles({"experimenter": {"consults": ("planner",)}})
    assert consult_clashes(roles) == ["a consults cycle: 'planner' -> 'experimenter' -> 'planner'"]


def test_a_role_consulting_itself_is_refused_on_its_own_not_as_a_cycle() -> None:
    assert consult_clashes(with_roles({"planner": {"consults": ("planner",)}})) == [
        "the role 'planner' can't consult 'planner', which isn't another conversational role"
    ]


def test_a_cycle_through_a_disabled_role_is_no_clash() -> None:
    roles = with_roles({"experimenter": {"consults": ("planner",), "enabled": False}})
    assert consult_clashes(roles) == []


def test_a_disabled_role_is_dropped_from_the_consults_and_the_others_kept() -> None:
    roles = with_roles(
        {"planner": {"consults": ("experimenter", "nobody")}, "experimenter": {"enabled": False}}
    )
    assert with_enabled_consults(roles)["planner"].consults == ("nobody",)


def test_roles_consulting_only_enabled_roles_keep_their_consults() -> None:
    assert with_enabled_consults(BUILT_IN_ROLES) == BUILT_IN_ROLES


def test_a_prover_is_listed_in_the_lane_the_reviewers_moved_to() -> None:
    moved = {name: {"lane": "lenses"} for name in ["reviewer", *LENSES, *SUPERS]}
    assert find_listed_lane(with_roles(moved), PROVER) == "lenses"


def test_a_prover_in_a_lane_of_its_own_is_listed_in_the_review_lane() -> None:
    assert find_listed_lane(with_roles({PROVER: {"lane": "proofs"}}), PROVER) == "review"


def test_a_prover_with_no_lane_reviewers_is_listed_in_its_own_lane() -> None:
    disabled = {name: {"enabled": False} for name in ["reviewer", *LENSES, *SUPERS]}
    roles = with_roles({**disabled, PROVER: {"lane": "proofs"}})
    assert find_listed_lane(roles, PROVER) == "proofs"


def test_a_conversational_role_is_listed_in_its_own_lane() -> None:
    roles = with_roles({PROVER: {"lane": "proofs", "conversation": True}})
    assert find_listed_lane(roles, PROVER) == "proofs"


def test_a_role_other_than_the_prover_is_listed_in_its_configured_lane() -> None:
    moved = {name: {"lane": "lenses"} for name in ["reviewer", *LENSES, *SUPERS]}
    roles = with_roles({**moved, LESSONS_WRITER: {"lane": "notes"}})
    assert find_listed_lane(roles, LESSONS_WRITER) == "notes"


def test_the_scenario_lane_has_the_scenario_slots_and_every_other_lane_one() -> None:
    slots = {lane: count_lane_slots(BUILT_IN_ROLES, lane, 3) for lane in task_lanes(BUILT_IN_ROLES)}
    assert slots == {"work": 1, "review": 1, "habitat": 1, "scenario": 3}


def test_the_scenario_slots_follow_the_writer_into_the_lane_it_moved_to() -> None:
    roles = with_roles({SCENARIO_WRITER: {"lane": "habitat"}})
    assert (count_lane_slots(roles, "habitat", 2), count_lane_slots(roles, "scenario", 2)) == (2, 1)


@pytest.mark.parametrize("fields", [{"enabled": False}, {"conversation": True}])
def test_a_writer_taking_no_tasks_gives_no_lane_the_scenario_slots(fields: dict[str, Any]) -> None:
    assert count_lane_slots(with_roles({SCENARIO_WRITER: fields}), "scenario", 2) == 1


def test_without_the_writers_role_no_lane_has_the_scenario_slots() -> None:
    roles = {name: role for name, role in BUILT_IN_ROLES.items() if name != SCENARIO_WRITER}
    assert count_lane_slots(roles, "scenario", 2) == 1
