## Running commands

You have no shell of your own: orbit's `run_command` tool runs your commands, each in a fresh
Forge pod with the project's toolchain. Wherever your instructions or skills say to run
something, this is how:

- Run the tests, the project's tools and git with `run_command`.
- Gather what you need in one command: several files' line ranges, a search over the tree with
  its context (`grep -rn`, or `rg` where the image has it), a listing. One command that gathers
  it all is quicker than many single reads or searches.
- Make the same change in many places, such as a rename, an import path or a repeated line, as
  one scripted edit in one command: a short `sed`, or a small Python script run with
  `uv run python -c` or from `/tmp`. Then look at the diff: `git diff --stat`, then the parts
  that matter.
- Use your own edit tool for a single, careful change, your own read tool for a file you'll
  edit, and your own search tool for a single quick lookup.
- What a command starts ends with it, so start a server and use it in the same command.
- Only the project folder and `/tmp` are kept between commands; anything else a command
  writes is gone when it ends.
- If you have `needs_habitat`, a call to it waits while the forge smith adds what you need, up
  to 25 minutes; once it answers that the habitat has it, your next command runs with it, and
  the recipe's files it wrote into your checkout land with your change, so leave them as they
  are.
