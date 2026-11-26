"""The keys that fire triggers, and the labels the footer shows for them."""

from collections.abc import Iterable, Mapping
from types import MappingProxyType

from orbit.protocol import (
    KNOWLEDGE_REVIEW,
    KNOWLEDGE_SWEEP,
    OVERVIEW,
    SUPER_REVIEW,
    TriggerEntry,
)

TRIGGER_KEYS: Mapping[str, str] = MappingProxyType(
    {
        "ctrl+g": SUPER_REVIEW,
        "ctrl+d": KNOWLEDGE_REVIEW,
        "ctrl+u": KNOWLEDGE_SWEEP,
        "ctrl+a": OVERVIEW,
    }
)
"""The trigger each key fires, by name."""


def trigger_key_labels(
    triggers: Iterable[TriggerEntry], keys: Mapping[str, str] = TRIGGER_KEYS
) -> dict[str, str | None]:
    """Each of ``keys``' footer label: its trigger's among ``triggers``, or none for a key whose
    trigger isn't there."""
    labels = {trigger.name: trigger.label for trigger in triggers}
    return {key: labels.get(trigger) for key, trigger in keys.items()}
