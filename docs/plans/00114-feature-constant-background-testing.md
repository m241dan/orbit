---
type: plan
title: Constant background testing requirements
status: done
date: 2026-12-29
---

# Constant background testing requirements

The decisions for testing a project in the background while it's being worked on, or when asked, and turning what the tests find into fix tasks. Planned from the owner's approved design `.orbit/uploads/2026-12-29-constant-background-testing.md`; everything it settles is restated here, and this record stands without it.

## Goal

Orbit tests a project in the background while you're working on it, or when you ask it to, and turns what it finds into fix tasks. There can be many kinds of test, each a check set: mutation testing finds behaviour no test checks, fuzzing finds inputs that break the code, and sanitizers find memory and threading bugs in C++. Each project switches on the kinds that fit it, all start off, and you set how many run at once across your projects.

## Definition of done

- Each project has its own on/off choice for each kind. With none switched on, the default, no background test runs unless you ask for one.
- A kind that's on runs round after round while its project is in use, and stops about an hour after the work does. There's no trigger or schedule to set up.
- You can tell the planner to run any kind in a project, for as long as you say, even if you're away or it's switched off there.
- One setting in Orbit's own config turns all of it off, for every project, including runs you ask for.
- Each project uses its own language's mutation and fuzzing libraries. Only C++ projects are offered sanitizers.
- Different tests run side by side, up to the number you set. Orbit never changes a project's choice of kinds or your number.
- A round that's cut short loses at most the test it was in the middle of, and the next round carries on from there.
- Each problem found is reported once, by the review route check sets use today, and becomes a fix task or is dismissed.
- Adding a kind or a language takes a check set in the project's config and a tool that follows the contract below, with no change to Orbit's backend.
- Orbit's own repository has a mutation set and a fuzz set, ready to switch on; its own `.orbit/config.toml` is left without them, for the owner to add.

## Switches and settings

1. A kind is the name of a background check set, such as `mutation`, `fuzz` or `sanitizers`; Orbit treats every kind the same and knows nothing of languages; over a fixed list of kinds: a new kind would need a backend change.
2. Each kind is switched in the project's `.orbit/config.toml` with `background = true` on its `[verification.sets.<name>]` table, carried on `CheckSet`; `false` keeps a background set that's off, and left out it's an ordinary set, as today; over one switch for everything: fuzzing couldn't run without mutation testing. Everyone who runs the project shares the choice, because they share the file.
3. All kinds start off; the planner never switches one on unless the person asks.
4. `max_background_tests` under `[server]` in Orbit's own `config.toml`, beside `max_checks`: how many background tests run at once across the workspaces served; 0 by default, meaning any number, as for `max_coders`; over a number per project: three projects could add up to too many. One kind on one project is one test.
5. `background_tests` under `[server]`, true by default: false starts no round in any workspace, whatever a project says, and refuses every asked-for run; over reusing `max_background_tests`: there 0 means any number.
6. Refused at load, naming the setting: a set that says `background` (true or false) and also has `hidden = true`, because coders and reviewers must see what a background test finds; a set with `background = true` and `holds_merges = true`; and a trigger whose `checks` names a set that says `background` (true or false); over allowing a trigger to run it too: two runners would share the set's kept folder.
7. A set that says `background` no longer gets the "has no trigger, so it never runs" notice.
8. A landed change to `background` counts from the next round, through the reload `[verification]` already has; a set switched off finishes its round and gets no more.
9. Only `orbit serve` runs background tests, and the in-process backend `orbit overview` uses runs none; over reading `[server]` there too: it's a one-off job that reads no server settings.

## When they run

10. A workspace is in use while a task with the origin `manual` or `planner` is running, and for one hour (`IN_USE_WINDOW`) after the last one ended or the person's last message to it, whichever is later. Tasks filed by reviews, triggers, the hidden scenarios' writer, arbiter and fixes, and the background tests themselves don't count; over counting fix tasks: testing would find problems, the fixes would keep it going, and it would never stop.
11. When the hour is up, a round that's going finishes and no more start; the next message or counted task starts testing again. After a restart a workspace isn't in use until one of those happens: tasks that ended before Orbit opened the workspace don't count.
12. While a workspace is in use its tests don't wait for a quiet moment or stop for other work; nothing lowers the number or skips a kind because Orbit is busy.

## Rounds

13. A round lasts 30 minutes (`ROUND_LENGTH`), and the next starts from the branch's latest commit; over one long run: it would keep testing old code.
14. Up to `max_background_tests` tests run at once, never two rounds of the same test together. When a round ends, the test that has waited longest starts; with nothing else waiting, that's the same one again. At least a minute (`RESTART_GAP`) passes between two starts of the same test, so a tool that ends at once can't spin.
15. Skipped: a workspace that's read-only, halted for storage or has no proven habitat; a test that finished, or was found broken or cancelled, at the branch's current commit. This state is kept in memory; after a restart a test runs again, its kept folder making that cheap.
16. A round runs wherever this Orbit runs check sets, in containers from the proven habitat image, setup first, behind a port of its own (`RunRound`), so another place, such as Forge pods, can be added without touching the rest; nothing outside the place asks about containers or the machine.
17. A round holds no check slot. It holds its container memory from `ContainerMemory.hold` directly, at a third rank, `last`, after `ahead` and `behind`: it passes only while nothing ranked `ahead` or `behind` waits. A round already running isn't stopped for them. The branch's commit is read and the round's time starts only once it holds its memory; a round still waiting is dropped when its set is switched off or its workspace is no longer in use, unless someone asked for the run.
18. A storage halt ends the rounds going, as it cancels set runs, without counting as a cancel; they start again once the halt lifts.

## The tool contract

19. A background command gets a checkout of the commit and its set's kept folder at `/work/.orbit-kept` (the same `kept-<name>` folder an ordinary set run uses), and must assume nothing else about where it runs.
20. Time: the variable `ORBIT_BACKGROUND_SECONDS` says how long its round is, in whole seconds; it should end by itself in that time. Orbit stops it a minute (`ROUND_OVERTIME`) later if it hasn't, and that round counts as having more to do.
21. Progress: it saves its progress in `/work/.orbit-kept` as it goes, because it can be killed without warning.
22. Problems: it writes each to `/work/.orbit-kept/findings/<key>.md`, under a temporary name first and then renamed. The first line is the title. The key is lowercase letters, digits and dashes, at most 64, and stays the same for the same problem. It deletes the file of a problem that's gone.
23. Exit code: 0 means it's finished for this commit, so it doesn't run again until the branch moves; 75 means there's more to do, so another round follows; anything else, a step the system killed included, means the tool is broken: Orbit says so once and leaves the set alone until the branch moves. A set's steps run in order, stopping at the first that doesn't exit 0; a failed setup is broken. A killed step isn't retried through `retry_kills`, which would hold up other checks.

## Asking for a run

24. The planner's tool `run_background_tests` takes the names of background sets and a number of hours, 8 unless given, at most 168, where 0 stops them; over no default: fuzzing never finishes. It runs them by the same rounds and within the same number, whether or not the workspace is in use, and also when a set says `background = false`. The ask doesn't change the project's switches.
25. An asked-for run ends for a set that finishes at the branch's current commit, when its time is up, when it's stopped with 0 hours, or when the workspace closes or Orbit restarts. Orbit says in the conversation when it starts and why it ended.
26. A set that never says `background` is refused, naming those that do. When `background_tests` is false every ask is refused with `Background tests are turned off for this Orbit: background_tests = false in its config.toml.`

## Stopping

27. A round ends when its time is up, the workspace closes, Orbit shuts down, a storage halt starts, or you cancel it in the agents pane. A round you cancel stays off until the branch moves, and the next test takes its place.
28. Each running round shows in the agents pane as a `checker` agent named `background-<set>`, as a set's run shows as `set-<set>`, and is cancelled from there; it never takes over the verification panel. This comes in phase 1 rather than with phase 3's display, because cancelling needs the agent shown.

## Reporting problems (phase 2)

29. After every round, however it ended, Orbit reads the findings folder as untrusted: only plain files directly in it, no symlinks, at most 200 files of at most 8 KB each, and only names that fit the contract; anything else is skipped with one notice.
30. A `background_findings` table remembers each reported key (workspace, set, key, when reported); a key is forgotten once its file is gone, so a problem that comes back is reported again; a dismissed one stays quiet. Purging the workspace deletes its rows and its kept folders.
31. New problems go out through `set_finished` raised as failed, with them as its output: whole problems only, up to `lens_findings` and within `MAX_OUTPUT_CHARACTERS`. They're marked reported only when a trigger queued a task; one a guard held back is tried again when that set's next round ends or the review tasks settle, whichever is first. Mutation goes to `tests-reviewer`, fuzzing and sanitizers to `bugs-reviewer`, through the project's own `set_finished` triggers with the `suggestions-pending` guard; no new role.
32. Findings from a background set's report are always normal severity and never hold merges, and skip the prover as other failed sets do.

## Visibility and adoption (phases 3 and 4)

33. `orbit status` lists each open project's background sets as on or off, the number allowed at once, and for each set whether it's running, waiting for a place, or stopped because the project isn't in use, with the time left for an asked-for run; when everything is turned off it says only that. The existing agent messages carry it, so `PROTOCOL_VERSION` stays the same.
34. The check-set span records that a run was a background one, how long it waited and ran, why it ended and how many new problems it found.
35. The planner's instructions and `code-style`'s `testing.md` suggest the kinds the project's language skill lists, added with `background = false`, set true only when the person asks for it to stay on, and the new tool for a run now or overnight. `docs/verification/background-sets.md` describes the contract, the switch and how to add a kind or a language.
36. The Python skill's `checks.md` offers `mutation` (mutmut) and `fuzz` (Hypothesis); the C++ skill's offers `mutation` (Mull), `fuzz` (libFuzzer) and `sanitizers`, repeating the tests in the `tsan` build, one finding per distinct report, deleted only after a full round on a newer commit without it; the `tsan` set that holds merges stays.
37. Orbit's own `tools/mutation_round.py` (mutmut 3.10 or later, its folder in the kept folder, one worker, no string changes, one Domain file at a time most recently changed first, tests picked with `tools/affected_tests.py`'s import graph, a change reported only after surviving three runs and at most one per line, keyed by the function's full name and the change) and `tools/fuzz_round.py` (`hypothesis fuzz` from Hypothesis 6.171 or later with its `fuzz` extra, saved inputs in the kept folder, a normal run before and after fuzzing, always exit 75, the finding holding an `@example` line), with property-based tests for protocol messages, `.orbit/config.toml` and the findings folder, and both scripts tested on a tiny sample project. Orbit's own `.orbit/config.toml` is left alone.

## Declared interface

- Project config: `[verification.sets.<name>] background = true | false`.
- Orbit's own config: `[server] max_background_tests` (integer, 0 any number) and `[server] background_tests` (bool).
- The planner's MCP tool `run_background_tests(sets: list[str], hours: float = 8)`.
- The agents pane: `AgentStarted` and `AgentExited` with role `checker` and agent id `background-<set>`, and `CancelAgent` with that id.
- The tool contract above: `ORBIT_BACKGROUND_SECONDS`, `/work/.orbit-kept`, `/work/.orbit-kept/findings/<key>.md`, exit codes 0 and 75.
- `set_finished` raised for a background set's new problems (phase 2).
- A served workspace, which every scenario of a round needs: a started ControlPlane over the workspace's host, for a git repository with a proven habitat and room in the container memory gate for one more container, background tests not turned off, and the workspace in use or the run asked for through run_background_tests; rounds and their agents are seen through the control plane's events, and the planner's tool is called through Orbit's MCP server as the planner.

## Scenarios

- A background set can't be hidden: Given a project config whose set says background = true and hidden = true, When the config loads, Then it's refused naming the set's background setting.
- Everything turned off refuses asks: Given background_tests = false in Orbit's config, When the planner calls run_background_tests for a background set, Then the call is refused with "Background tests are turned off for this Orbit: background_tests = false in its config.toml."
- An ordinary set can't be asked for: Given a project whose set mutation says background and whose set bench doesn't, When the planner calls run_background_tests for bench, Then the call is refused naming mutation.
- A switched-on set runs while in use: Given a project with a set that says background = true and a running manual task, When Orbit serves it, Then a checker agent named background-<set> starts.
- A switched-off set runs only when asked: Given a project with a set that says background = false, When the planner calls run_background_tests for it, Then a checker agent named background-<set> starts.
- Cancelling a round: Given a background round running, When CancelAgent names its agent, Then the agent exits and no round of that set starts again until the branch moves.

## How it will be built

Phase 1, the switches, the rounds and when they run:

1. Write this record.
2. Add the switches: `VerificationSet.background` and `CheckSet.background` (`BackgroundSwitch = Literal["on", "off", "none"]`), `ServerSettings.max_background_tests` and `ServerSettings.background_tests`, the load refusals and notice change, and `docs/verification/background-sets.md`.
3. Put background rounds last in the memory line: `MemoryRank` gains `"last"`, `find_passing` lets one through only while no `ahead` or `behind` one waits.
4. Know when a workspace is in use: `orbit.agent.domain.background_tests` with `IN_USE_WINDOW`, `UseState` (`Working`, `RecentlyUsed`, `NotInUse`) and `find_use_state`; `WorkspaceHost.find_use_state()` from its tasks, its last message and when it opened.
5. Add the round rules to `orbit.agent.domain.background_tests`: `BackgroundTest`, `ROUND_LENGTH`, `ROUND_OVERTIME`, `RESTART_GAP`, `BACKGROUND_SECONDS_VARIABLE`, `FINISHED_EXIT`, `MORE_EXIT`, `RoundEnding` and `classify_round`, `TestStanding` and `choose_starts`.
6. Add the place: the `RunRound` port with `RoundRequest`, `RoundStart` and `RoundEnd` in `application/ports.py`, and the machine's place, `MachinePlace` in `application/background_place.py`, which `WorkspaceHost.run_background_round` uses.
7. Run the rounds server-wide: `BackgroundRuns` in `application/background_runs.py`, owned by `ControlPlane`, capped by `ControlPlane.cap_background_tests` and turned off by `ControlPlane.turn_off_background_tests`, which `orbit serve` calls from its settings.
8. Show each round as a `background-<set>` agent and cancel it from the agents pane, with a real Podman test that a stopped round leaves no container and keeps its kept folder.
9. Add the planner's `run_background_tests` tool, through `BackgroundRuns.ask`, with the Domain rule `decide_background_ask`.

Phase 2 reads findings and reports each once; phase 3 shows the state in `orbit status`, records it on spans and teaches the planner and the Python and C++ skills; phase 4 adds Orbit's own mutation and fuzz rounds. Each is planned once the phase before it has landed; the last task of phase 4 sets this record's status to done.

## Out of scope

- The web app and `orbit-tui` (StrykerJS could add a second mutation set later).
- Skills for languages other than Python and C++.
- Running on Forge pods; the place port leaves room for it.
- Orbit choosing for you: no switching kinds on or off, or changing the number, by how busy the machine is.
- A separate number for each kind or project.
- Fuzzing Orbit's running server over the network.
- A dashboard of scores.
- Changing how `bench` and `stack`, Orbit's existing sets, run.
- Adding the sets to Orbit's own `.orbit/config.toml`, and switching anything on: the owner does that.
