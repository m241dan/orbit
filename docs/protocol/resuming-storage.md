---
type: concept
title: Resuming storage
description: ResumeStorage, which retries the writes that halted a session, and the LogGap that names events lost meanwhile.
covers:
  - src/orbit/agent/application/storage_resume.py
  - src/orbit/agent/application/storage_halt.py
  - src/orbit/agent/application/carried_proofs.py
---

# Resuming storage

While the session is halted because a write to the store failed (see `storage_failed` under
[Codes](codes.md), and [Storage failures](../storage/storage-failures.md)), `ResumeStorage()`
retries the writes that failed: the session record as it is now, the review count, the turns'
usage not yet recorded, the record moves not yet kept, the merge holds, the schedules' last-fired
times, giving proven findings' proofs to the fix tasks they were filed in (`ProofRetry`, its
failed write `FailedWrite.PROOFS`) and appending to the event log; a finding proof that failed to save isn't among them, as
its prover may attach it again. When they
work, the events parked in the fallback file and those still queued are appended in `seq` order,
skipping any the log holds already, the fallback file is deleted, the halt is lifted (commands
are accepted again, and later Snapshots' `storage_halt` is null) and the command is answered with
`CommandAccepted`. For each run of events that reached neither the log nor a fallback file, the
backend publishes and logs a `LogGap(first_seq, last_seq)` before that outcome, naming the first
and last `seq` lost; the Snapshot's transcript and `HistoryPage`s hold it in its place, like any
logged event. While a write still fails, `ResumeStorage` is refused with `storage_failed`, its
message the explanation made afresh for the failure now, and the session stays halted. While the
session isn't halted, `ResumeStorage` is accepted and does nothing.
