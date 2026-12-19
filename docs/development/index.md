# Development

- [Developing orbit](setup.md): setting up a clone, the checks every change passes, and where the
  conventions live.
- [Code types](code-types.md): the five code types, where each lives, and the import contracts.
- [Architecture](architecture.md): the packages, how the frontend and backend meet, and the
  composition root.
- [The backend's code](backend.md): `orbit.agent`'s external, application and domain layers.
- [The frontend's code](frontend.md): `orbit.tui`, its view and its widgets.
- [The web app's code](web-frontend.md): `web/`'s toolchain, code types, Three.js loaded
  lazily for Flow's 3D, generated protocol types, scripts and checks, and how 3D is tested.
- [Execution](execution.md): `orbit.execution`'s helpers for how work runs.
- [Profiling](profiling.md): `--profile` and the logs of a blocked event loop.
- [Kiro fixtures](kiro-fixtures.md): capturing what `kiro-cli` says over ACP for the tests.
- [Tests on the habitat path](habitat-path-tests.md): `LocalRuntime`, the shared factories
  building with habitats on, and the opt-out for tests of host-path code.
