"""Stands in for busybox in the forwarder of a Kiro turn: ``fake_busybox.py MODE APPLET ...``.

``tcpsvd`` waits to be stopped, but in the ``exits`` mode, where it says why on stderr and exits
1; ``nc -z`` exits 0 in the ``listens`` mode, and 1 in the others."""

import sys
import time

LISTENS = "listens"
REFUSES = "refuses"
EXITS = "exits"


def main(mode: str, applet: str) -> int:
    if applet == "nc":
        return 0 if mode == LISTENS else 1
    if mode == EXITS:
        print("tcpsvd: bind: Address in use", file=sys.stderr)
        return 1
    while True:
        time.sleep(60)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
