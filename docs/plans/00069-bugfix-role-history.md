---
type: plan
title: Role history requirements
status: in-progress
date: 2026-12-12
---

# Role history requirements

The requirements agreed for recovering what the planner, or any conversational role, said earlier when the web app reopens a session whose latest events are all other agents' work.

## Goal

A Snapshot's transcript holds a session's last 500 shown events. When coders, reviewers and verification have logged more than that since the planner last spoke, reopening the web app shows an empty Planner tab, and paging back only works from a first entry the tab doesn't have. The web app will fetch each conversational role's own earlier events, page back through a role's tab by that role alone, and say when none remain.

## Definition of done

- Reopening the web app on a session where more than 500 events have passed since the planner last spoke shows the planner's earlier messages in the Planner tab without the user doing anything; the same holds for every other conversational role's tab, such as the experimenter's.
- In a conversational role's tab, `k` on the first entry or scrolling to the top fetches only that role's earlier events.
- Once a role has no earlier events, its tab says so at the top: `No earlier planner messages`.

## Behaviour

1. `History` gains an optional `role`; with it, the page holds only that role's events, `limit` counting only those, and `more` says whether earlier events of that role remain. `HistoryPage` echoes the `role` asked for. Over paging back unfiltered until a role's events turn up: that can take many pages and can never say there are none.
2. A role's events are: each `AgentStarted` whose `role` is it; every event whose `agent_id` is one of those agents; `MessageSent` and `ConversationReset` whose `agent` is the role; `ConsultationAsked`, `ConsultationAnswered` and `ApprovalRequested` whose `asker` is the role. Hidden events stay out, as on every page. Over filtering by the web app's tab rule: triggers' tabs are the frontend's concern, and conversational roles' agents have none.
3. Only conversational roles' tabs page by role. All, the coder's and reviewer's tabs, the triggers' and the temporary tabs keep paging unfiltered, as now. Over filtering every tab: the triggers' tab rule depends on the Catalog, which the backend's log doesn't know.
4. Entries a role's page brings show only under that role's tab, never under All, and sit above every entry the transcript and unfiltered pages brought. Over showing them under All too: All would show the role's messages with the other agents' events between them missing.
5. An unfiltered page reaching back over entries a role's page brought replaces them: those with a `seq` at or after the unfiltered page's oldest go, and the page's own entries, which show them under All and their tab, take their place. No event shows twice in a tab.
6. After each Snapshot, each conversational role's tab that shows no entries asks for one page of its role's events (200), before the oldest event the transcript holds; a tab that already shows entries asks for nothing. Over filling every tab, or asking several pages: one page of a role's own events is enough to show where it left off, and paging asks for more.
7. In a conversational role's tab, `k` on its first entry, or scrolling it to the top with the mouse, asks for the page of that role's events before the oldest entry the tab shows, under the same rules as All's paging: one page at a time per tab, a refusal shown at the top with `k` asking again, scrolling asking once per page.
8. In any tab that shows no entries, `k` asks for that tab's earlier page, as it does on a first entry.
9. Each tab shows its own paging's note at the top: `Loading earlier messages…` while its page loads, the refusal's reason, `Older events were removed (session_log_mb)` once its paging reaches events trimmed from the log, and, for a conversational role's tab whose paging has ended with nothing trimmed, `No earlier <role> messages`, such as `No earlier planner messages`. All and the other tabs show nothing once their paging ends, as now.

## Edge cases

10. A role that has never spoken in the session: its first page is empty with `more` false, and its tab says `No earlier <role> messages`.
11. A role's `AgentStarted` trimmed from the log: that agent's remaining events can't be attributed to the role and aren't on its pages; the trim note shows once the paging reaches the trimmed part.
12. A session with an empty transcript asks for no role pages after its Snapshot.
13. A Snapshot arriving while a role's page loads starts every tab's paging afresh; the late page is ignored.
14. Entries a role's page brought count against the conversation's 3,000-entry cap like any other; when they drop, the tab's paging asks again from its oldest entry still shown, as All's does.
15. An older backend ignoring `role` answers with an unfiltered page; the web app shows only those of its entries that its tab rule puts under the role's tab, and nothing special is done for it.

## Data and wire

16. The filter runs in the SQLite query with `json_extract` over the stored envelopes; no new column, index or migration. Over an indexed `agent_id` column: a migration, for pages a user asks for one at a time over a log capped by `session_log_mb`.
17. The fields are additive, within the current `PROTOCOL_VERSION`; the schema and the web app's generated protocol types are regenerated.

## Scope

18. The TUI is unchanged: it neither sends `role` nor fills its tabs. Deferred.

## How it will be built

1. Record this plan.
2. Let `History` page by role: `History.role` and `HistoryPage.role`; `EventLog.before(session_id, before_seq, limit, role=None)` and a new `EventLog.read_role_agents(session_id, role) -> frozenset[str]`; the Domain rules `find_role_agent_ids(envelopes, role)` and `select_role_events(envelopes, role, agent_ids)` in `orbit.agent.domain.replay`, which the log writer applies to its pending events and the SQLite query mirrors; `Outbox.history` and `SessionHistory.page` pass the role on.
3. Page a conversational role's tab by its role in the web app: `AppState.rolePaging` (each conversational role's `Paging`, by role), `requestEarlier(paging, by, role)` sending `History.role`, entries confined to one tab, an unfiltered page replacing them, `k` in an empty tab, and each tab's note, `wordNoEarlier(role)` among them.
4. Fill each empty conversational role's tab after a Snapshot, and mark this plan done.

## Deferred

- The TUI's tabs fetching by role.
