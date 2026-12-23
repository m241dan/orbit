"""The gateway image the real-Podman tests build for the runner's gateway: a Python image running
orbit's relay and proxy modules as ``orbit egress``, with the packages they import, its libraries
copied from this environment, which runs the same Python."""

import shutil
import uuid
from pathlib import Path

import orbit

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
    "pydantic",
    "pydantic_core",
    "annotated_types",
    "typing_inspection",
    "cronsim",
    "yaml",
    "tomlkit",
)
"""The packages the relay, the proxy and the domain modules they read import, copied from this
environment, which runs the same Python."""

COPIED = (
    "agent/domain",
    "agent/external/egress_proxy.py",
    "agent/external/gateway_wire.py",
    "execution",
    "protocol",
    "wording.py",
)
"""The parts of the ``orbit`` package the relay and proxy import, beside empty ``__init__``
modules of the packages holding them, so none imports the rest of orbit."""

SHIM = """\
#!/usr/local/bin/python
import asyncio, sys
from pathlib import Path
from orbit.agent.domain.egress import parse_listen, parse_upstream
from orbit.agent.external.egress_proxy import open_listener, serve_gateway
_, _, _, listen, _, upstream, _, proxy, _, allow_file = sys.argv
relay, proxied = (open_listener(parse_listen(each)) for each in (listen, proxy))
asyncio.run(serve_gateway(relay, parse_upstream(upstream), proxied, Path(allow_file)))
"""
"""The ``orbit`` the gateway runs: ``orbit egress --listen HOST:PORT --upstream URL
--proxy-listen HOST:PORT --allow-file PATH``, served by the relay and proxy modules alone."""

CONTAINERFILE = f"""\
FROM {PYTHON}
COPY site /opt/egress
COPY orbit /usr/local/bin/orbit
ENV PYTHONPATH=/opt/egress
"""


def write_gateway_context(context: Path) -> None:
    """Lay out the gateway image's build context in ``context``, built from its
    ``Containerfile``: the relay's libraries, the relay's and proxy's modules in an ``orbit``
    package of their own, and the shim; with a mark of its own, so its layers are no other
    build's, and no test removing its gateway image removes a layer another test's build uses."""
    site = context / "site"
    site.mkdir(parents=True)
    (site / "orbit-test-build").write_text(uuid.uuid4().hex)
    for library in LIBRARIES:
        found = __import__(library).__file__
        assert found is not None
        if Path(found).name == "__init__.py":
            shutil.copytree(Path(found).parent, site / library)
        else:
            shutil.copy(found, site)
    for package in ("orbit", "orbit/agent", "orbit/agent/external"):
        (site / package).mkdir(parents=True, exist_ok=True)
        (site / package / "__init__.py").write_text("")
    source = Path(orbit.__file__).parent
    for part in COPIED:
        if (source / part).is_dir():
            shutil.copytree(source / part, site / "orbit" / part)
        else:
            shutil.copy(source / part, site / "orbit" / part)
    (context / "orbit").write_text(SHIM)
    (context / "orbit").chmod(0o755)
    (context / "Containerfile").write_text(CONTAINERFILE)
