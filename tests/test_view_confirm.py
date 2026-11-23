from orbit.tui.view.confirm import (
    RESET_YES,
    TAKE_OVER_NO,
    TAKE_OVER_TITLE,
    TAKE_OVER_YES,
    confirm_hint,
    reset_message,
    reset_title,
)


def test_confirm_hint_names_what_y_does() -> None:
    assert confirm_hint("reset") == "y reset · n/esc cancel"


def test_confirm_hint_names_what_n_does_when_it_isnt_cancelling() -> None:
    assert confirm_hint("take over", "stay read-only") == "y take over · n/esc stay read-only"


def test_the_take_over_offer_asks_to_take_over_or_stay_read_only() -> None:
    assert TAKE_OVER_TITLE == "The repository is free"
    assert (TAKE_OVER_YES, TAKE_OVER_NO) == ("take over", "stay read-only")


def test_reset_confirmation_asks_to_reset_the_planner() -> None:
    assert reset_title("planner") == "Reset the planner?"
    assert reset_message("planner") == (
        "The planner's conversation ends, and the next prompt starts a fresh one with its role"
        " read again from .orbit/config.toml. Draft tasks stay."
    )
    assert RESET_YES == "reset"


def test_reset_confirmation_for_another_role_names_it_and_keeps_its_role() -> None:
    assert reset_title("architect") == "Reset the architect?"
    assert reset_message("architect") == (
        "The architect's conversation ends, and the next prompt starts a fresh one."
        " Draft tasks stay."
    )
