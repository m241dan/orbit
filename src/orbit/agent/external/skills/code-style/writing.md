# Writing

## In code

- Express the reason in the code itself: a constraint becomes a named constant or a type, a
  trade-off a small function named for it, a surprise a test named for the behaviour. Write code
  without comments; directives a tool reads stay.
- Leave a function, class, constant or module without a docstring by default. Write one when it
  is program output (a CLI command's help, a protocol type's description in the schema, a tool's
  description), or when it states a contract the name, types and body leave unclear: what happens
  on cancellation, who cleans up, which errors a caller must handle, what a port's implementations
  must do. Keep it to a sentence or two; the language skill gives the format. The same holds for
  `/** */` blocks in a web app.
- Build the correct solution now. When part of it is outside the task, say so in your report, so
  it can become a task of its own, in place of a shortcut with a TODO, FIXME or "for now" comment.
- Names follow `naming.md`, in the words the project already uses for each idea.
- Order a module top-down: the public function first, then the helpers it calls.

## For users

- A change users can see, such as a key, a flag, a config setting or a role, updates the
  project's docs bundle (its concepts) in the same change.

## For agents

Skills, role instructions and prompts are read by agents:

- Say what to do, as an instruction: "Pass the clock in as a parameter."
- Give the reason in a few words when it isn't obvious.
- Prefer concrete examples to abstract rules.
