import pytest
from rich.text import Text

from orbit.protocol import (
    AgentEntry,
    Settings,
    WorkspaceLevel,
)
from orbit.tui.view.settings import (
    DEPTH_TITLE,
    EFFORT_TITLE,
    MODEL_TITLE,
    ROLE_TITLE,
    TOOL_ACCESS_TITLE,
    ReportedDepth,
    effort_choices,
    effort_label,
    effort_labels,
    find_depth_choice,
    label_depths,
    level_choices,
    level_labels,
    model_choice_label,
    model_choices,
    model_options,
    pick_depth_option,
    picked_effort,
    picked_level,
    picked_model,
    role_label,
    settings_fields,
    settings_summary,
    tools_label,
)


def test_settings_summary_names_the_model_and_new_tasks_tool_access() -> None:
    assert settings_summary(Settings()) == "planner's model: default · new tasks' tools: read + web"
    full = Settings(model="opus", tool_access="full")
    assert settings_summary(full) == "planner's model: opus · new tasks' tools: shell + web"


def test_settings_summary_shows_the_depth_after_the_effort() -> None:
    planner = Settings(effort="high")
    assert settings_summary(planner, depth="product") == (
        "planner's model: default · effort: high · depth: product · new tasks' tools: read + web"
    )
    assert settings_summary(Settings(), depth="behaviour") == (
        "planner's model: default · depth: behaviour · new tasks' tools: read + web"
    )


def test_the_depth_picker_is_titled_depth() -> None:
    assert DEPTH_TITLE == "Depth"


def test_depth_labels_name_the_defaults_depth_beside_default_when_none_is_picked() -> None:
    labels = label_depths(ReportedDepth(picked=None, in_effect="product", default="product"))
    assert labels == ["default (product)", "technical", "behaviour", "product", "auto"]


def test_depth_labels_name_the_defaults_depth_beside_default_while_a_depth_is_picked() -> None:
    labels = label_depths(
        ReportedDepth(picked="technical", in_effect="technical", default="product")
    )
    assert labels == ["default (product)", "technical", "behaviour", "product", "auto"]


def test_depth_choice_marks_the_pick_and_default_when_none_is_picked() -> None:
    assert (
        find_depth_choice(ReportedDepth(picked=None, in_effect="product", default="product")) == 0
    )
    picked = ReportedDepth(picked="behaviour", in_effect="behaviour", default="product")
    assert find_depth_choice(picked) == 2


def test_depth_labels_leave_out_the_autonomous_depth_even_while_it_is_in_effect() -> None:
    labels = label_depths(
        ReportedDepth(picked="autonomous", in_effect="autonomous", default="behaviour")
    )
    assert labels == ["default (behaviour)", "technical", "behaviour", "product", "auto"]


def test_depth_labels_name_autonomous_beside_default_when_it_is_the_defaults_depth() -> None:
    labels = label_depths(ReportedDepth(picked=None, in_effect="autonomous", default="autonomous"))
    assert labels == ["default (autonomous)", "technical", "behaviour", "product", "auto"]


def test_depth_choice_marks_nothing_while_the_autonomous_depth_is_picked() -> None:
    picked = ReportedDepth(picked="autonomous", in_effect="autonomous", default="behaviour")
    assert find_depth_choice(picked) is None


def test_depth_choice_marks_the_auto_depth_while_it_is_picked() -> None:
    picked = ReportedDepth(picked="auto", in_effect="auto", default="behaviour")
    assert find_depth_choice(picked) == 4


def test_picked_depth_is_none_for_default_and_the_depth_otherwise() -> None:
    assert [pick_depth_option(index) for index in range(5)] == [
        None,
        "technical",
        "behaviour",
        "product",
        "auto",
    ]


def test_the_settings_are_titled_model_and_tool_access() -> None:
    assert (MODEL_TITLE, TOOL_ACCESS_TITLE) == ("Model", "Tool access")


def test_the_role_and_effort_are_titled_role_and_effort() -> None:
    assert (ROLE_TITLE, EFFORT_TITLE) == ("Role", "Effort")


def test_model_options_offer_only_the_default_without_choices() -> None:
    assert model_options(()) == ((None,), ["default"])


def test_model_options_put_the_default_before_the_choices() -> None:
    assert model_options(("opus", "sonnet")) == (
        (None, "opus", "sonnet"),
        ["default", "opus", "sonnet"],
    )


def test_model_options_show_each_alias_with_the_id_it_resolves_to_muted() -> None:
    ids = {"opus": "opus", "fast": "claude-haiku-5-5"}
    assert model_options(("opus", "fast"), ids) == (
        (None, "opus", "fast"),
        ["default", "opus", Text.assemble("fast", ("  claude-haiku-5-5", "dim"))],
    )


def test_an_alias_shows_alone_when_it_is_its_own_id_or_its_id_isnt_known() -> None:
    assert model_choice_label("opus", "opus") == "opus"
    assert model_choice_label("opus", None) == "opus"


def test_level_labels_describe_each_workspace_level_in_order() -> None:
    assert level_labels() == [
        "none: orbit's tools only",
        "read: read and search the workspace",
        "write: also edit files, but run no commands",
        "shell: also run commands",
    ]


def test_model_choices_offer_the_default_then_each_model_and_mark_the_current_one() -> None:
    settings = Settings(model="sonnet", tool_access="full")
    assert model_choices(("opus", "sonnet"), settings) == (
        [
            Settings(model=None, tool_access="full"),
            Settings(model="opus", tool_access="full"),
            Settings(model="sonnet", tool_access="full"),
        ],
        2,
    )


def test_model_choices_mark_the_default_when_no_model_is_set() -> None:
    _, current = model_choices(("opus",), Settings())
    assert current == 0


def test_model_choices_mark_nothing_when_the_model_is_not_offered() -> None:
    options, current = model_choices(("opus",), Settings(model="haiku"))
    assert options == [Settings(), Settings(model="opus")]
    assert current is None


def test_level_choices_offer_each_level_in_order_keeping_web_and_mark_the_current_one() -> None:
    settings = Settings(model="opus", workspace_level="write", web=False)
    assert level_choices(settings) == (
        [
            Settings(model="opus", workspace_level="none", web=False),
            Settings(model="opus", workspace_level="read", web=False),
            Settings(model="opus", workspace_level="write", web=False),
            Settings(model="opus", workspace_level="shell", web=False),
        ],
        2,
    )


def test_picked_model_changes_only_the_model() -> None:
    settings = Settings(model="opus", tool_access="off")
    assert picked_model(("opus", "sonnet"), settings, 2) == Settings(
        model="sonnet", tool_access="off"
    )
    assert picked_model(("opus",), settings, 0) == Settings(tool_access="off")


def test_picked_level_changes_only_the_workspace_level() -> None:
    settings = Settings(model="opus", workspace_level="none", web=False)
    picked = picked_level(settings, 2)
    assert picked == Settings(model="opus", workspace_level="write", web=False)
    assert picked.tool_access == "full"


@pytest.mark.parametrize(
    ("level", "web", "tools"),
    [
        ("none", False, "none"),
        ("none", True, "none + web"),
        ("read", True, "read + web"),
        ("write", False, "write"),
        ("shell", True, "shell + web"),
    ],
)
def test_settings_fields_show_the_model_and_the_level_with_web_if_on(
    level: WorkspaceLevel, web: bool, tools: str
) -> None:
    settings = Settings(model="opus", workspace_level=level, web=web)
    assert settings_fields(settings) == ("opus", tools)
    assert tools_label(settings) == tools


def test_settings_fields_call_no_model_the_default() -> None:
    assert settings_fields(Settings())[0] == "default"


def test_effort_labels_offer_unset_then_each_level_in_order() -> None:
    assert effort_labels() == ["unset", "low", "medium", "high", "xhigh", "max"]


def test_effort_label_calls_no_effort_unset() -> None:
    assert (effort_label(None), effort_label("xhigh")) == ("unset", "xhigh")


def test_effort_choices_offer_unset_then_each_level_and_mark_the_current_one() -> None:
    settings = Settings(model="opus", effort="high")
    options, current = effort_choices(settings)
    assert options == [
        Settings(model="opus"),
        Settings(model="opus", effort="low"),
        Settings(model="opus", effort="medium"),
        Settings(model="opus", effort="high"),
        Settings(model="opus", effort="xhigh"),
        Settings(model="opus", effort="max"),
    ]
    assert current == 3
    assert effort_choices(Settings())[1] == 0


def test_picked_effort_changes_only_the_effort() -> None:
    settings = Settings(model="opus", tool_access="off", effort="low")
    assert picked_effort(settings, 5) == Settings(model="opus", tool_access="off", effort="max")
    assert picked_effort(settings, 0) == Settings(model="opus", tool_access="off")


def test_a_role_shows_its_label_and_lane() -> None:
    security = AgentEntry(name="security", label="Security", conversational=False, lane="audit")
    assert role_label(security) == "Security · audit"


def test_a_personal_role_shows_its_label_and_lane_marked_personal() -> None:
    helper = AgentEntry(
        name="helper", label="helper", conversational=False, lane="helper", personal=True
    )
    assert role_label(helper) == "helper · helper · personal"
