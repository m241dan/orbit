# Verification

- [Verification steps](steps.md): the task checks, their format, the verification panel, and when
  verification is skipped.
- [Fixing failed checks](fixes.md): the same agent's fixes, falling back to a fix task, and fix
  chains.
- [The startup check](startup-check.md): gone, replaced by the habitat's proof, and what a config
  or a session that still names it is told or keeps.
- [Check sets](check-sets.md): named sets of steps that triggers run, and what their runs report.
- [Background sets](background-sets.md): the switch that makes a set a background set, the
  server's background settings, what's refused, when a workspace is in use, the tool contract
  (round length and exit codes), where a round runs, how rounds take turns, and how they're
  scheduled across the workspaces served.
- [Merge holds](merge-holds.md): how a failing set holds merges until a fix lands, and releasing a
  hold.
- [Checks reloaded on landing](reloading-checks.md): how a landed change to `.orbit/config.toml`
  changes the checks.
- [Setting up verification](setting-up.md): how the planner sets up the checks, and what replaced
  the configurator.
- [Hidden scenarios](scenarios.md): what's stored of each hidden scenario, its approval and
  status, and the transitions between them.
