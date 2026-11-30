"""How many coders run at once across the workspaces a control plane serves: each task of a role
that counts takes a slot as its agent starts and gives it back once it ends, and while every
slot is taken it waits in line, behind those that asked before it. The line is
:class:`~orbit.execution.slots.Slots`, keyed by workspace and session."""

from orbit.execution.slots import Seat, Slots

CoderSlots = Slots
"""The coders' slots, :class:`Slots` keyed by workspace and session."""

CoderSeat = Seat
"""A work lane's seat at the coders' slots, for its workspace's open session."""
