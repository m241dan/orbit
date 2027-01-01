"""Stands in for busybox in the forwarder of a Kiro turn: ``fake_busybox.py MODE APPLET ...``.

``sh`` runs the system's ``/bin/sh`` with its arguments, but in the ``unreported`` mode, where it
runs the command it's handed without a word, and the ``garbled`` mode, where it prints three
lines that aren't a process's record first. ``tcpsvd`` waits to be stopped, but in the ``exits``
mode, where it says why on stderr and exits 1; ``nc -z`` exits 0 in every mode but ``refuses``
and ``exits``, where it exits 1."""

import os
import sys
import time

LISTENS = "listens"
REFUSES = "refuses"
EXITS = "exits"
UNREPORTED = "unreported"
GARBLED = "garbled"

SH_COMMAND_START = 3


def run_sh(mode: str, arguments: list[str]) -> None:
    command = arguments[SH_COMMAND_START:]
    if mode == GARBLED:
        print("not\na\nreport", flush=True)
    if mode in (UNREPORTED, GARBLED):
        with open(os.devnull, "w") as devnull:
            os.dup2(devnull.fileno(), sys.stdout.fileno())
        os.execv(command[0], command)
    os.execv("/bin/sh", ["sh", *arguments])


def main(mode: str, applet: str, arguments: list[str]) -> int:
    if applet == "sh":
        run_sh(mode, arguments)
    if applet == "nc":
        return 1 if mode in (REFUSES, EXITS) else 0
    if mode == EXITS:
        print("tcpsvd: bind: Address in use", file=sys.stderr)
        return 1
    while True:
        time.sleep(60)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3:]))
