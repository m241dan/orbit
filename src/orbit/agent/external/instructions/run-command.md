## Running commands

You have no shell of your own: orbit's `run_command` tool runs your commands, each in a fresh
Forge pod with the project's toolchain. Wherever your instructions or skills say to run
something, this is how:

- Read, search and edit files with your own tools.
- Run everything else with `run_command`: the tests, the project's tools, git.
- What a command starts ends with it, so start a server and use it in the same command.
- Only the project folder and `/tmp` are kept between commands; anything else a command
  writes is gone when it ends.
- Search with your own search tool, not `rg` or `grep` in a command: the forge image may have
  no `rg`.
- If you have `needs_habitat`, a call to it waits while the forge smith adds what you need, up
  to 25 minutes; once it answers that the habitat has it, your next command runs with it, and
  the recipe's files it wrote into your checkout land with your change, so leave them as they
  are.
