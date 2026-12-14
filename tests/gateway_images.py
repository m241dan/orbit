"""The gateway image the real-Podman tests build for the runner's gateway: a Python image running
orbit's relay module alone as ``orbit egress``, its libraries copied from this environment, which
runs the same Python."""

import shutil
from pathlib import Path

import orbit.agent.domain.egress
import orbit.agent.external.egress_proxy
import orbit.execution

PYTHON = "docker.io/library/python:3.14-slim"
"""The image the gateway starts from, the same Python as this environment's."""

LIBRARIES = (
    "starlette",
    "httpx",
    "httpcore",
    "h11",
    "anyio",
    "idna",
    "certifi",
    "uvicorn",
    "click",
    "typing_extensions",
)
"""The packages the relay imports, copied from this environment, which runs the same Python."""

# The ``orbit`` the gateway runs: ``orbit egress --listen HOST:PORT --upstream URL``, served by
# the relay module alone.
SHIM = """\
#!/usr/local/bin/python
import asyncio, sys
from orbit.agent.domain.egress import parse_listen, parse_upstream
from orbit.agent.external.egress_proxy import open_listener, serve_egress
_, _, _, listen, _, upstream = sys.argv
asyncio.run(serve_egress(open_listener(parse_listen(listen)), parse_upstream(upstream)))
"""

CONTAINERFILE = f"""\
FROM {PYTHON}
COPY site /opt/egress
COPY orbit /usr/local/bin/orbit
ENV PYTHONPATH=/opt/egress
"""


def write_gateway_context(context: Path) -> None:
    """Lay out the gateway image's build context in ``context``, built from its
    ``Containerfile``: the relay's libraries, the relay's modules in an ``orbit`` package of
    their own, and the shim."""
    site = context / "site"
    for library in LIBRARIES:
        found = __import__(library).__file__
        assert found is not None
        if Path(found).name == "__init__.py":
            shutil.copytree(Path(found).parent, site / library)
        else:
            shutil.copy(found, site)
    for package in ("orbit", "orbit/agent", "orbit/agent/domain", "orbit/agent/external"):
        (site / package).mkdir(parents=True, exist_ok=True)
        (site / package / "__init__.py").write_text("")
    shutil.copy(orbit.agent.domain.egress.__file__, site / "orbit/agent/domain/egress.py")
    shutil.copy(
        orbit.agent.external.egress_proxy.__file__, site / "orbit/agent/external/egress_proxy.py"
    )
    shutil.copytree(Path(orbit.execution.__file__).parent, site / "orbit/execution")
    (context / "orbit").write_text(SHIM)
    (context / "orbit").chmod(0o755)
    (context / "Containerfile").write_text(CONTAINERFILE)
