"""What importing the backend's domain loads: its own modules and the protocol's, and none of the
layers above it, which a package importing them for its callers would load with every rule."""

import subprocess
import sys

LISTING = """
import importlib, pkgutil, sys
import orbit.agent.domain
for found in pkgutil.walk_packages(orbit.agent.domain.__path__, "orbit.agent.domain."):
    importlib.import_module(found.name)
print("\\n".join(sorted(name for name in sys.modules if name.startswith("orbit."))))
"""
"""Imports every module of the domain, then prints each of orbit's modules loaded."""

ABOVE = ("orbit.agent.application", "orbit.agent.external", "orbit.cli", "orbit.headless")


def test_importing_every_domain_module_loads_no_layer_above_it() -> None:
    listed = subprocess.run(
        [sys.executable, "-c", LISTING], capture_output=True, text=True, check=True, timeout=60
    )
    loaded = listed.stdout.split()
    assert "orbit.agent.domain.board" in loaded
    assert [name for name in loaded if name.startswith(ABOVE)] == []
