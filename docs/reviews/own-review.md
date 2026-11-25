---
type: concept
title: Reviewing your own way
description: How a project replaces the lens reviews with a single reviewer of its own that files tasks itself.
covers:
  - src/orbit/agent/domain/triggers.py
  - src/orbit/agent/external/triggers/triggers.toml
---

# Reviewing your own way

A project can review its own way instead of through the [lens reviews](lens-reviews.md). To go
back to a single reviewer that files tasks itself, disable the six lens triggers and add a role
holding `suggest_task`, with a `task_landed` trigger guarded by `review-rounds`; its task is booked
into each review as the lenses' are (see [Reviews orbit queued](booked-reviews.md)), and its
suggestions join the review's batch under the same cap (see [Batches and rounds](batches.md)):

```toml
[triggers.fit-review]
enabled = false
# … and bugs-review, tests-review, logic-review, security-review and performance-review alike.

[roles.single-reviewer]
instructions = "roles/single-reviewer.md"
skills = ["code-style", "review-fit", "review-bugs", "review-tests"]
verify = false
lane = "review"
workspace = "snapshot"
merge = false

[roles.single-reviewer.tools]
orbit = ["get_task", "complete_task", "report_progress", "give_up", "suggest_task"]

[triggers.single-review]
on = "task_landed"
role = "single-reviewer"
prompt = "Review {commit}.\n\n{missing}\n\nYou may make at most {cap} suggestions.\n\n{diff}"
guards = ["review-rounds"]
```

Not being a merge pass, it suggests with a title and prompt alone (see
[The merge pass](merge-pass.md)).
