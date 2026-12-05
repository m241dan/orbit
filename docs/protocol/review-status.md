---
type: concept
title: Review status
description: ReviewStatus, whether the session's review is paused and how many review batches are open, sent when either changes and carried in the Snapshot.
covers:
  - src/orbit/protocol/events.py
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/application/host_views.py
---

# Review status

`ReviewStatus(paused, open_batches)` says whether the session's review is paused, as it is once
the batches reach `review_rounds` (see [Batches and rounds](../reviews/batches.md)), and how many
review batches are still open. The review lane publishes it after it queues a review's tasks,
and only when either value differs from the last it published, so a frontend keeps the latest.
A `Snapshot` carries the status as it stands in its `review` (see [The handshake](handshake.md)),
none when the session has no review lane, as when reviews are off; a frontend uses it until the
next `ReviewStatus`. A pause is also told in the conversation, as a `Notice`.
