# Log

## 2026-11-25

- Turned `docs/` into an OKF bundle checked by `okflint validate`, with `okf-base.yaml` at the
  repository root and a `Docs (okflint)` verification step.
- Moved the numbered requirements records into [plans](plans/index.md) as `type: plan`, with
  their old `docs/000NN-` paths rewritten.
- Gave the reference docs `type: concept` front matter and listed them in the
  [root index](index.md).
- Added `tests/test_docs_links.py`, which checks the relative links in the README and every doc,
  indexes and this log included.
- Pointed the planner, coder and reviewers at the bundle: plans go in [plans](plans/index.md)
  with `type: plan` front matter and a `status`, coders keep the concepts true and add to this
  log, reviewers read the concepts whose `covers` include the change, and a project without
  `docs/index.md` gets its bundle bootstrapped by its next plan.
- Migrated the workspace, session and TUI docs into the [workspaces](workspaces/index.md),
  [sessions](sessions/index.md) and [TUI](tui/index.md) areas: README's Workspaces, Sessions and
  Usage limits sections, and `docs/sessions.md`, `docs/task-list.md` and
  `docs/conversation-window.md`, split into concepts with the still-true decisions of those areas'
  plans folded in; the requirements docs' deferred lists were dropped, as concepts describe only
  what's built. The README links each area under a new Documentation section.
- Migrated the task and verification docs into the [tasks](tasks/index.md) and
  [verification](verification/index.md) areas: README's Tasks, Verification steps, Setting up
  verification and Where tasks run sections, split into concepts with the still-true decisions of
  those areas' plans folded in. The Tasks section's conversation-window text the [TUI](tui/index.md)
  concepts already held was dropped, and its tabs went to [the conversation's tabs](tasks/tabs.md);
  orbit's own steps now list `Docs (okflint)`, and reviews pausing their runtime at an outage
  follows the code. The planner's instructions point at
  [verification steps](verification/steps.md) for the checks' format.
