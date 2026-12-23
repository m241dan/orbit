from dataclasses import dataclass, field

from orbit.protocol import Usage


@dataclass(frozen=True)
class RoleSpend:
    by_role: dict[str, Usage] = field(default_factory=dict)
    caused: dict[str, dict[str, Usage]] = field(default_factory=dict)

    def charged(self, role: str, usage: Usage, asker: str | None = None) -> RoleSpend:
        by_role = _added(self.by_role, role, usage)
        if asker is None:
            return RoleSpend(by_role, self.caused)
        caused = {**self.caused, asker: _added(self.caused.get(asker, {}), role, usage)}
        return RoleSpend(by_role, caused)


def _added(spent: dict[str, Usage], role: str, usage: Usage) -> dict[str, Usage]:
    return {**spent, role: spent.get(role, Usage()) + usage}
