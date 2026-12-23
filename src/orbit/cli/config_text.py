import json
from itertools import groupby
from pathlib import Path
from typing import Any

from orbit.agent.api import (
    LIMIT_KEYS,
    MAPPED_CELL,
    NEVER_CELL,
    REVIEWED_TASK_CELL,
    ROLE_CELL,
    TASK_CELL,
    ConfigReport,
    Instructions,
    Layer,
    Setting,
    SkillFileText,
    SkillMap,
    key_parts,
)
from orbit.wording import counted

type Text = Instructions | SkillFileText

GROUPED = frozenset({"roles", "triggers", "mcp", "skill_files"})

COLUMN_GAP = "   "

SKILL_MAP_LEGEND = (
    f"{ROLE_CELL}: in the role's skills.",
    f"{TASK_CELL}: when the task's list names it.",
    f"{REVIEWED_TASK_CELL}: when the reviewed task's list names it.",
    f"{MAPPED_CELL}: in [[skills]]; always given, after the task's list.",
    f"{NEVER_CELL}: never given.",
)


def config_text(report: ConfigReport, *, full: bool, root: Path, home: Path) -> str:
    groups = groupby(report.items(), key=lambda item: _group(item[0]))
    return "\n\n".join(
        "\n".join(_line(key, setting, full, root, home) for key, setting in settings)
        for _, settings in groups
    )


def config_json(report: ConfigReport, *, full: bool) -> str:
    tree: dict[str, Any] = {}
    for key, setting in report.items():
        *parents, name = key_parts(key)
        node = tree
        for part in parents:
            node = node.setdefault(part, {})
        node[name] = _json(setting, full)
    return json.dumps(tree, indent=2, ensure_ascii=False)


def skill_map_text(skills: SkillMap) -> str:
    rows = [
        ("skill", *skills.roles),
        *((name, *(cells[role] for role in skills.roles)) for name, cells in skills.cells.items()),
    ]
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    lines = (
        COLUMN_GAP.join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in rows
    )
    return "\n".join(lines) + "\n\n" + "\n".join(SKILL_MAP_LEGEND)


def skill_map_json(skills: SkillMap) -> str:
    cells = {name: dict(row) for name, row in skills.cells.items()}
    return json.dumps({"skills": cells}, indent=2, ensure_ascii=False)


def _group(key: str) -> str:
    if key in LIMIT_KEYS:
        return ""
    section, *rest = key.split(".")
    return f"{section}.{rest[0]}" if section in GROUPED and rest else section


def _line(key: str, setting: Setting, full: bool, root: Path, home: Path) -> str:
    return f"{key} = {_value(setting.value, full)}   {_layer(setting.layer, root, home)}"


def _value(value: Any, full: bool) -> str:
    if not isinstance(value, Instructions | SkillFileText):
        return json.dumps(value, ensure_ascii=False)
    if not full:
        return _summary(value)
    text = value.text if isinstance(value, Instructions) else value.text.removesuffix("\n")
    return f'"""\n{text}\n"""'


def _json(setting: Setting, full: bool) -> dict[str, Any]:
    value = setting.value
    if isinstance(value, Instructions | SkillFileText):
        value = value.text if full else _summary(value)
    return {"value": value, "layer": setting.layer.name, "file": setting.layer.path}


def _summary(text: Text) -> str:
    lines = counted(text.lines, "line")
    if isinstance(text, SkillFileText):
        return f"({lines})"
    return f"({text.file or 'inline'}, {lines})"


def _layer(layer: Layer, root: Path, home: Path) -> str:
    if layer.path is None:
        return layer.name
    return f"{layer.name} {_shown(Path(layer.path), root, home)}"


def _shown(path: Path, root: Path, home: Path) -> str:
    if path.is_relative_to(root):
        return str(path.relative_to(root))
    if path.is_relative_to(home):
        return f"~/{path.relative_to(home)}"
    return str(path)
