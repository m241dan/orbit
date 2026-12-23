from collections.abc import Collection, Iterable, Mapping


def agents_by_role(
    roles: Mapping[str, Collection[str]], running: Iterable[tuple[str, str]]
) -> dict[tuple[str, str], int]:
    counts = {(workspace, role): 0 for workspace, names in roles.items() for role in names}
    for workspace, role in running:
        if workspace in roles:
            counts[workspace, role] = counts.get((workspace, role), 0) + 1
    return counts
