"""Backend: the agentic loop. Must not depend on any frontend.

Layered, outermost first; each layer may import only the ones below it:

- ``external``: adapters that reach outside the backend (the Claude CLI, processes, git).
- ``application``: the control plane and the workspace hosts, which handle commands and drive
  the ports.
- ``domain``: the rules the application decides by. Pure.

``orbit.agent.api`` gathers what the layers offer the code that wires the backend; this
package itself imports nothing, so a module of one layer loads only what it imports.
"""
