import shutil
from pathlib import Path

import orbit
from tests.real_podman import ImageOwner, label_dockerfile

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


def write_gateway_context(context: Path, owner: ImageOwner) -> None:
    """Lay out the gateway image's build context in ``context``, its Containerfile labelled with
    ``owner``, so no test removing its gateway image removes a layer another test's build uses."""
    site = context / "site"
    site.mkdir(parents=True)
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
    (context / "Containerfile").write_text(label_dockerfile(CONTAINERFILE, owner))
