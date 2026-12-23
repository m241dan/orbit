# Docstrings

- Leave a function, class, constant, type alias or module without a docstring by default. Write
  one when it is program output (a typer command's help, a pydantic model's description in the
  schema, an MCP tool's description), or when it states a contract the name, types and body
  leave unclear: what happens on cancellation, who cleans up, which exceptions a caller must
  handle, what a port's implementations must do. Keep it to a sentence or two.
- Express the reason in the code itself: a precise name, a type, a named constant, a small
  function, or a test named for the behaviour. Write code without `#` comments; directives a tool
  reads (`# noqa: E731`, `# type: ignore[override]`, `# pragma: no cover`) stay.

The docstrings that are written take this form:

- A docstring says in short plain English what the function returns or does. It opens "The …"
  for a value, "Whether …" for a bool, and with an imperative for an action. Parameters appear in
  ``double backticks``.
- A class docstring documents the constructor: it names every `__init__` parameter in ``double
  backticks``, and `__init__` has no docstring of its own. A dataclass's docstring names its
  fields the same way.
- A function names what it raises as "Raises :class:`X` when …".
- Docstrings are prose wrapped at 100 columns. A one-paragraph docstring closes its quotes on the
  text line; a longer one closes them on a line of their own.
- Single backticks appear only inside Sphinx roles such as :class:`X`.
