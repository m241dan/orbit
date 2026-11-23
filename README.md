# orbit

Orbit command-line tool.

## Install

Requires [uv](https://docs.astral.sh/uv/) and the [Claude Code CLI](https://docs.claude.com/en/docs/claude-code) (`claude`) on your `PATH`. Orbit runs on Python 3.14, which uv fetches if it isn't installed. Roles you put on Kiro need the Kiro CLI (`kiro-cli`) instead (see [Running agents on Kiro](#running-agents-on-kiro)).

Install orbit once, from a clone or straight from git, and use it on any project:

```sh
uv tool install /path/to/orbit        # or: uv tool install git+<repository-url>
cd ~/code/project && orbit chat       # work on the project you're in
orbit chat -C ~/code/other            # or point it at another one
```

`-C`/`--workspace` names the project (the current directory by default). Inside a git repository,
orbit works from its top level, so a subdirectory picks the whole repository; the conversation
notes the workspace at startup. Each project brings its own verification steps, worktree setup,
roles and limits in its `.orbit/config.toml` (see [Verification steps](#verification-steps) and
[Roles and `.orbit/config.toml`](#roles-and-orbitconfigtoml)); without one, nothing is verified and
no setup runs. `orbit init` starts one with every setting commented out at its default (see
[Starting from the reference config](#starting-from-the-reference-config)), and
`orbit config show` prints every setting in effect and where it came from (see
[Seeing the configuration in effect](#seeing-the-configuration-in-effect)).

To develop orbit itself, work in a clone and run it with `uv run`:

```sh
uv sync
uv run pre-commit install
```

## Usage

```sh
uv run orbit chat                              # interactive agent session
uv run orbit chat -C ~/code/other              # work on another project
uv run orbit chat --new                        # start a new session rather than picking one
uv run orbit chat --name "auth rework"         # start a new session with that name
uv run orbit chat --model opus --tools shell   # planner's model, new tasks' level (over saved)
uv run orbit chat --tools write --no-web       # new tasks edit files, without the web
uv run orbit chat --runtime kiro               # run roles not naming their own runtime on kiro
uv run orbit chat --no-verify                  # don't verify tasks (ctrl+e is refused)
uv run orbit chat --no-review                  # don't review landed work
uv run orbit chat --no-worktree                # tasks edit the current checkout; nothing is committed
uv run orbit chat --no-usage                   # don't show usage limits
uv run orbit chat --profile /tmp/orbit-prof    # record what slows orbit down
uv run orbit chat --state-dir /tmp/orbit-state # keep saved sessions somewhere else
uv run orbit db backup ~/orbit-backup.db       # back up the saved sessions (--force replaces)
uv run orbit db forget ~/code/old              # delete everything orbit keeps of a workspace
uv run orbit serve --add . --add ~/code/other  # run the control plane on its own, serving both
uv run orbit serve                             # serve the projects added before again
uv run orbit serve --port 0                    # on a port the system chooses
uv run orbit serve --tls tls --cert server.pem --key server-key.pem --host 0.0.0.0  # over TLS
uv run orbit chat --connect ws://127.0.0.1:7433/  # join the orbit serve running there
uv run orbit chat --connect wss://orbit.example.lan:7433/ --ca ca.pem  # over TLS
uv run orbit chat --remote work                # connect to the control plane [remotes.work] names
uv run orbit chat --local                      # run in-process even with orbit serve running
uv run orbit status                            # what the orbit serve running here is doing
uv run orbit status --remote work --json       # the same of another, as one JSON object
uv run orbit init                              # start .orbit/config.toml from the reference config
uv run orbit init --update                     # add the settings it doesn't mention, commented out
uv run orbit init --force                      # replace it, keeping the old one as a backup
uv run orbit init --roles                      # copy the built-in roles' instructions to edit
uv run orbit init --skill python               # copy orbit's python skill to .orbit/skills/ to edit
uv run orbit init --user                       # start your own config.toml from the user reference
uv run orbit init --user --update              # add the user settings it doesn't mention
uv run orbit config show                       # every setting in effect here, and where it's from
uv run orbit config show roles.reviewer --full # one role's, with its instructions whole
uv run orbit config show --skills              # which agents get each skill, and from where
uv run orbit token rotate                      # replace the token frontends show orbit serve
uv run orbit certs init orbit.example.lan      # make a CA and a server certificate for TLS
uv run orbit certs server orbit.example.lan    # renew the server certificate
uv run orbit certs client laptop               # issue a client certificate for mutual TLS
uv run orbit certs client desktop --bundle desktop.tar  # the same, bundled to copy to the desktop
uv run orbit certs list                        # each certificate's expiry and fingerprint
uv run orbit version                           # show the installed version
```

With orbit installed as a tool, drop the `uv run`.

`--profile <dir>` records where time goes, for when orbit bogs down. It writes `ui.prof`, a
profile that `python -m pstats` or `snakeviz` opens, and `ui-blocked.log` and
`backend-blocked.log`, with an entry for every time the UI's or the backend's event loop was
blocked for over 50 ms showing what its thread was running while it was stuck, and how long it
lasted. Python allows only one profile at a time, and it sees every thread, so `ui.prof` covers
the backend too and there's no `backend.prof`.

In the app:

| Key | Action |
|---|---|
| `h` `j` `k` `l` | Move between windows (the selected one is highlighted); while the conversation's detail pane is open, `j` from the conversation selects the pane, and from the pane `k` goes back, `j` to the prompt and `l` to the task list |
| `i` | Jump to the prompt, which talks to the conversational role whose tab is shown, or the planner on any other tab, and start typing (vim-style insert mode): long text wraps and the box grows up to 8 lines, then scrolls; `enter` sends, pasted text keeps its newlines, `esc` stops typing |
| `enter` | On the conversation: activate it (`j`/`k` move between entries, `k` on the first loading earlier ones, `enter` collapses or expands the one marked `▌` in the left gutter, or opens the detail pane on a tool call or request, `J`/`K` scroll the open detail pane, `y` copies its call's whole output, `tab` activates it, `esc` closes the detail pane if it's open, else leaves and holds the marked entry); again, resume at the held entry |
| `enter` | On the conversation's detail pane: activate it (`j`/`k` scroll it, `y` copies its call's whole output, `esc` leaves with the pane still open) |
| `enter` | On the task list: activate and hold it (`j`/`k` move, `enter` edits a task or adds one on `+ new task`, `a` accepts a draft, `x` removes a task, `f` shows why a task failed or stopped, `L` narrows it to each lane its tasks run in, in turn, then shows them all again, `esc` leaves, the list still held) |
| `enter` | On the agents pane: activate it (`j`/`k` move, `c` cancels the highlighted agent's work, `esc` leaves) |
| `enter` | On the prompt, while viewing a session read-only: ask whether to make it the active session (see [Sessions](#sessions)) |
| `t` | Hide agents' dim messages, still thinking out loud, in every tab; again, show them (works with the conversation activated too) |
| `ctrl+b` | Hide the sidebar so the conversation takes the full width (`h`/`j`/`k`/`l` skip its windows meanwhile); again, show it as it was (not while typing) |
| `ctrl+t` | Jump to the **planner** tab; again, to each other conversational role's tab in turn, and from the last, back to the tab you were on (with the built-in roles alone, the planner tab, the experimenter's, and back) |
| `ctrl+r` | Run the tasks that haven't completed yet (refused until verification is set up, if it's on with no steps; see [Verification steps](#verification-steps)) |
| `ctrl+g` | Ask for a super review of the whole codebase now (works while tasks run; hidden while the `style-reviewer`, `drift-reviewer` and `scaling-reviewer` are all disabled) |
| `ctrl+e` | Set up (or redo) the verification steps: after you confirm (`y` to go ahead, `n`/`esc` to cancel), queue a configurator task first and run it (see [Setting up verification](#setting-up-verification); hidden while the `configurator` is disabled) |
| `ctrl+f` | Release the merge hold by hand, though the sets holding it haven't passed: after you confirm (`y` to release, `n`/`esc` to cancel), the work waiting lands (see [Verification steps](#verification-steps); shown only while merges are held) |
| `ctrl+o` | Pick the model of the conversational role whose tab is shown, or the planner's on any other tab (default, then its runtime's aliases: fable, opus, sonnet, haiku and those your `config.toml` adds, each with the id it resolves to muted beside it when that's another; see [Models and their aliases](#models-and-their-aliases); new tasks opened there default to it too) |
| `ctrl+l` | Pick the workspace level new tasks start with in the task editor (none, read, write, shell; see [How agents reach orbit](#how-agents-reach-orbit)), keeping their web access, kept with the conversational role whose tab is shown, or the planner's on any other tab |
| `ctrl+y` | Pick the effort of the conversational role whose tab is shown, or the planner's on any other tab (unset, low, medium, high, xhigh, max; it's that role's own, so new tasks still start with effort unset); not while typing, where it's the prompt's redo |
| `ctrl+p` | Session picker: view or switch to a saved session, or start a new one (see [Sessions](#sessions)) |
| `ctrl+w` | Workspace picker, connected to an `orbit serve`: move to another workspace it serves, add one or remove one (see [Workspaces](#workspaces)); not while typing |
| `ctrl+k` | Reports: the workspace's saved reports, newest first; `enter` shows one, `y` copies it there, `x` deletes the highlighted one after you confirm (see [Reports](#reports)) |
| `u` | On a conversational role's tab: the usage breakdown by role, each role's own spend and what it caused each consultant to spend (`esc` closes; see [Tasks](#tasks)) |
| `esc` | Stop typing, close the conversation's detail pane, leave a list or close a picker; with the conversation selected and nothing active, let go of its held entry, closing the detail pane, and follow the latest output again; with the detail pane selected, close it; with the Task list selected and nothing active, let go of the held list and follow the active task again |
| `ctrl+s` | Stop the task run (on any tab) |
| `ctrl+x` | Stop the turn of the conversational role whose tab is shown, or the planner's on any other tab, leaving the task run going |
| `ctrl+n` | Reset the conversational role whose tab is shown, or the planner on any other tab: after you confirm (`y` to go ahead, `n`/`esc` to cancel), end its conversation so the next prompt starts a fresh one, the planner's with its role read again from `.orbit/config.toml` and your `config.toml` (see [Planning with the planner](#planning-with-the-planner)) |
| `enter` / `esc` | On a storage halt: try again, or close it; `j`/`k` (or the arrow keys) scroll a long explanation (see [Storage failures](#storage-failures)) |
| `a` / `r` / `x` | On a proposal of checks: accept it, ask for changes (type them, `enter` sends, `esc` goes back), or end the task (see [Setting up verification](#setting-up-verification)) |
| `ctrl+c` | Quit |

In a picker, `j`/`k` (or the arrow keys) move and `enter` chooses. In the list of sessions, `r`
renames the highlighted session and `x` deletes it (see [Sessions](#sessions)); in the list of
workspaces, `x` removes the highlighted workspace (see [Workspaces](#workspaces)); in the list of
reports, `x` deletes the highlighted report (see [Reports](#reports)).

### Workspaces

Connected to an `orbit serve` (see [Serving the control plane](#serving-the-control-plane)), a
chat starts with the workspace picker, as one server serves many workspaces; `ctrl+w` opens it
again later. A chat running its own control plane works on its repository alone, so it has no
workspace picker and opens on that repository. The picker lists:

- `Add <path>` first, when the repository the chat runs in isn't among the workspaces served:
  `enter` adds it, then goes on as for a workspace served. Only a server on this machine is
  offered it: one the chat found running here, or one it joins by a URL whose host is loopback
  (`127.0.0.1`, `::1`, `localhost`). A path here means nothing to a server on another host, so
  joined by any other URL, with `--connect` or `--remote`, the picker neither offers it nor
  highlights the workspace at it.
- The workspaces served, each with its label, its path, its active session's name and whether
  that one is `running` or `idle`, the agents running in it by role (`2 coders · 1 reviewer`,
  nothing while none runs), where its active session waits in line for a coder (`waiting: 2nd`,
  `waiting: next`; see Taking turns in [Serving the control plane](#serving-the-control-plane)),
  and `read-only` while another orbit owns its repository. The picker watches the server's
  control-plane stream while it's open, so the agents stay current, and stops when it closes.
  The workspace of the repository the chat runs in, on a server on this machine, is
  highlighted, else the first.
- A row for each clone under way, `Cloning <name>… 42%` (or git's phase while it gives no
  percentage), until the clone is served and listed in its place. It goes if the clone fails,
  or the server refuses or fails to serve it, and every clone's row goes once a lost link to
  the server is back, as clones under way stop with the server.
- `Add a path or URL…`: `enter` opens the explorer (below).

`enter` on a workspace opens its session picker, `Resume <name>` first (see
[Sessions](#sessions)), and picking a session there moves the chat to that workspace. `x` asks
whether to stop serving the highlighted workspace: `Keep its sessions` (preselected) keeps them
for when it's added again, `Delete its sessions too` purges its records (see Purging in
[Serving the control plane](#serving-the-control-plane)) and, for a clone the server made, names its directory,
which goes too, and `Cancel` or `esc` removes nothing. It's refused, saying why under the list,
while the workspace runs work or another frontend views one of its sessions, or, when purging,
while another orbit owns its repository, naming it, or its clone holds work its remote doesn't,
listing what would be lost. `esc` on
the list quits orbit at startup, and later closes the picker. When the workspace this chat is on
is removed, the workspace picker opens, or stays open if it's removed from there, and from then
on it works as at startup: `esc` quits orbit, as there's no workspace left to go back to.

The explorer browses the directories on the server's host, as the server lists them, so a
frontend on another machine can find a repository there. It fills the screen: the path or URL
field at the top (below), the directory listed as its title, and its
directories below, repositories first, marked `⎇`, a workspace served marked `(served)` and a
symlink `→ <target>`. It starts in the directory holding the workspace added last, else the
server's `browse_root`, else its account's home. `j`/`k` move; `l` or `enter` lists the
highlighted directory, and `h` the one above; `enter` on a workspace served opens its session
picker, as picking it in the list does; `a` adds the highlighted directory, or a symlink's
target, then opens the added workspace's session picker; `.` shows or hides hidden directories (hidden at first);
`/` types in the field; `esc` goes back to the list. A listing that's refused, such as
`Permission denied: <path>`, or an add that's refused, shows why under the listing, which stays
as it was. A directory holding more than 2,000 directories lists 2,000, with a last line saying
how many more there are, to be typed in the field instead.

In the field, `enter` adds what's typed: a repository's whole URL, without spaces, as the server
takes one (`https://…`, `ssh://…`, `file://…` or `user@host:path`), is cloned, back in the list, where its `Cloning` row shows how it goes,
and if it fails, why shows in the field's hint, with the URL back in the field;
anything else is added as a path on the server's host, then opens the added workspace's session
picker, as `a` does. A refusal shows in the field's hint. `tab` completes the path's last
directory name, from the listing shown when the path is in its directory, else from a listing
of the path's directory asked for alone, which the explorer doesn't move to; hidden
directories complete only while they're shown. One match completes with a trailing `/`;
several complete as far as they agree, listed under the field. `esc` returns to the listing.

### Sessions

A session is what orbit is working on: its task list, its review batches and rounds (see
[Reviews](#reviews)), the planner's conversation, the planner's model and new tasks' workspace level and web access,
and its name and when it was created and last active. The count of commits towards the next super
review isn't a session's: it belongs to the repository, kept in the store beside its sessions, and
carries on across sessions and restarts.

Orbit saves the open session after every change to its store, a SQLite database in the state
directory (see [Where orbit keeps things](#where-orbit-keeps-things)), where each repository has
its own sessions. Each save is one transaction, so a crash or `ctrl+c` leaves the last save whole.
What an agent's turn cost is saved with its task's next change, such as its end, rather than at
once, so a crash can lose what a running task's latest turns cost.
A new session is saved once you add a task or prompt the planner; quitting before that leaves
nothing behind. Sessions are kept until you delete them: orbit never prunes them, and never
overwrites a saved session it can't read. The design, and what is deliberately left for later, is in
[docs/sessions.md](docs/sessions.md).

Every event of a session's conversation is kept in the store too, as its event log. The
conversation shows where the session left off: at startup, its last 500 events, your prompts,
the planner's turns, the agents' runs and your decisions on proposed checks under their tabs as
they were shown live, and the conversation carries on from there. Moving up past its first entry, with the conversation activated, pages
back through earlier events to the session's start, or, once its log was trimmed (see
`session_log_mb` under [Where orbit keeps things](#where-orbit-keeps-things)), to the line
"Older events were removed (session_log_mb)".
When the event log can't be read, such as while the database stays locked, the conversation
opens empty, followed by an error saying its events couldn't be read and why, so an empty
conversation isn't taken for the session's.

Every chat, in process or connected to an `orbit serve` (see [Serving the control plane](#serving-the-control-plane)),
starts with the session picker, connected once you've picked the workspace (see
[Workspaces](#workspaces)). Connected, `Resume <name>` comes first and is highlighted: the
session the control plane has active, which runs its work, and `enter` on it views it. A chat
running its own control plane has no session to resume, so it has no `Resume`. The other saved
sessions follow, the most recently active first, then `New session`; with none saved, the picker
offers only `New session`. Each row shows the session's name, when it was last active (local time),
`active` on the workspace's active session, `running` while it runs work (a task run, a task in a
lane of its own, a review or a planner turn), or `waiting for a coder: 2nd in line` while its task run waits for a coder (see
[Taking turns](#serving-the-control-plane); `next in line` when it's next), `run paused: usage
limit on claude; starts again at 18:01` while its run waits to start again (see **Usage limits** under
[Tasks](#tasks)), `viewed by N` when N other frontends view it, how many of its
tasks stand at each status, by the task list's icons (`3 ✅ 2 ⏳ 1 📝`), and what they cost
(`1.2M tok · $0.84`, with credits as in the task list); `●` marks the session this chat views. The marks follow the sessions live while
the picker is open, as do sessions another frontend starts, renames or deletes. `j`/`k` (or the arrow keys) move and `enter` picks the highlighted session. On
`New session`, `enter` asks for a name: `enter` starts the session, named for the date and time if
you leave the name empty, and `esc` goes back to the list. `esc` on the list quits orbit. Any draft
orbit added before you picked, such as a fix for a step that failed the startup check, carries over
into the session you pick. The startup check doesn't keep you from switching: it runs on the base
commit rather than in a session, and if it fails after you picked, its fix draft goes to the session
active then. `--new` skips the picker and starts a new session, and `--name NAME`
starts one named `NAME`.

`ctrl+p` opens the same picker later, the session this chat views first; there `esc` closes it and
keeps that session, as does picking it. Picking another session switches what runs only when the
active session is idle and no other frontend views it: the session you pick becomes the active one,
and its conversation shows in place of the one you left. Otherwise, while the active session runs
work or another frontend views it, picking a session shows it read-only, and what runs stays as it
was. Switching is refused while tasks run, a task runs in a lane of its own, a review runs or the
planner answers: the picker opens
again, saying what to stop under the list, and nothing goes to the conversation; so does any other
pick that's refused or can't be sent. Any other frontend that was viewing the session you
left keeps it, read-only.

A read-only view shows the session as it was last saved, with its conversation's last events. You
can browse it, rename or delete it from the picker and page back through its history, but anything
that would change it or run work, such as a prompt, `ctrl+r` or editing a task, is refused with an
error naming the active session and how to switch. A refused prompt leaves the conversation, and
its text stays in the prompt box, which clears only once a prompt is accepted (and only if you
haven't edited it since); the same goes for a prompt sent while disconnected. While you view one, the line above the prompt
says what the active session is doing: `viewing <name>; <active> is running <what> (enter to switch
when it's idle)` while it runs work, where `<what>` names it (`a task`, `the review of a task`,
`the planner`, joined when several; tasks go unnumbered, since the task list shows the session
viewed, not the active one's), `viewing <name>; <active> is waiting for a coder: 2nd in line
(enter to switch when it's idle)` while its task run waits for a coder, after what else runs
(`is running the planner and waiting for a coder: next in line`), and `viewing <name>; <active>
is idle (enter to switch)` otherwise. The startup check doesn't count as running: it never keeps you from switching. This is not the prompt title's
`read-only` mark, which means another orbit owns the repository (see [Owning the
repository](#owning-the-repository)): each has its own fix, and both can show at once. Picking a
session that opens read-only asks, in a modal, whether to "Make this the active session" or "Just
look"; `enter` on the prompt, while it's selected, asks the same. Making it the active one switches
as picking does, and is refused, with an error, if work started meanwhile; "Just look" or `esc`
keeps the view. While the active session runs work, the modal says `<name> is running <what>;
you can switch once it's idle.` (or `<name> is waiting for a coder: …` as the line above the
prompt says it) and offers only "Just look". If you picked the session and were held
back so, the modal comes back once when the active session turns idle, saying `<name> is idle now.`,
with "Make this the active session" highlighted and "Just look"; a frontend that only views the
session without having picked it just sees the line above the prompt change. If the session you view becomes the active one
meanwhile, say from another frontend, the modal closes.

Opening a session never starts work by
itself: its pending tasks wait for `ctrl+r`. A task that was running or being verified when the
session was last saved (orbit crashed, say) comes back cancelled, and orbit says how many were
interrupted. An interrupted review ends as a cancelled one does: if its batch is then due a
review, one is queued for the next run. A session saved by an orbit from before the lens reviewers
(see [Reviews](#reviews)) comes back with the reviews it had waiting cancelled, as their prompts
are for the reviewer as it was: each ends as if it suggested nothing, closing its batch, and orbit
names the commits they leave unreviewed (`Reviews queued before lens reviewers were cancelled;
unreviewed: 1a2b3c4, 5d6e7f8.`); a review that was running comes back interrupted, as any task
does, and one that had ended stays as it was. A task waiting for the `super-reviewer`, which the
super review's three lens reviewers replaced, is cancelled the same way, with the same notice
naming the commit its super review left unreviewed, whichever orbit saved the session. The planner carries on its saved conversation, and the session's saved model, workspace level
and web access come back, unless `--model`, `--tools` or `--web`/`--no-web` was given, which hold
for this run. A session saved before workspace levels has its tool access mapped: `off` comes back
as `none` without web, `restricted` as `read` with web and `full` as `shell` with web.

Each session is locked while an orbit has it open: in another orbit's list it shows `open in
another orbit`, dimmed, and can't be opened. The lock is an OS lock on a `.lock` file in the state
directory's `locks/` folder, held while the orbit runs; when its process ends (orbit crashed, say) the lock goes with
it, and the next orbit to open the session takes it. Two orbits share these locks when they use the
same state directory. A saved session that can't be read shows `unreadable:` and the reason, and
can't be opened either.

In the list, `r` renames the highlighted session, the open one included: it asks for the new name,
starting from the old one; `enter` saves it (an empty name keeps the old one) and `esc` goes back.
Names needn't be unique. `x` deletes the highlighted session after a `y`/`n` confirm (`esc` is no):
it leaves the store, with any stale lock, while Claude's own conversation files stay. The open session
can't be deleted, and a session open in another orbit can be neither renamed nor deleted; an
unreadable one can be deleted but not renamed. A refusal says why under the list, or in the name
box's hint while it's shown, until the next rename or delete; nothing goes to the conversation.
The list refreshes after either. On `New session`, `r` and `x` do nothing.

The Conversation window's title ends with the open session's name, cut to 30 characters
(`Conversation — auth rework`). It follows a rename of the open session and a switch to another.

### Tasks

The task list queues prompts to run later. Each task has its own prompt, role, skills, model, tool
access and effort, set in the task editor's seven fields: **Title**, the prompt's first line, which
is what the task list shows; **Prompt**, the rest of it, in a box that scrolls; **Role**, the role
whose agent takes the task, picked among the roles enabled in the session's workspace that take tasks
(those that aren't conversational), each shown with its lane (`Coder · work`) and a personal role marked so
(`helper · helper · personal`; see [Your personal roles](#your-personal-roles)), and `coder` for a
new task; **Skills**, the skills the task's agent gets beyond its role's (see [Skills](#skills)),
typed on one line as comma-separated names (`python, application`), where the spaces around a name
are ignored, a name typed twice counts once and an empty field names none, as a new task starts;
**Model**, picked as `ctrl+o` picks one (see
[Models and their aliases](#models-and-their-aliases));
**Tool access**, the workspace level, as `ctrl+l` picks it, keeping the task's web access; and **Effort**: unset, `low`, `medium`, `high`, `xhigh` or `max`, where unset
leaves it to the role's (see `effort` under
[Roles and `.orbit/config.toml`](#roles-and-orbitconfigtoml)). A new task starts with the model,
workspace level and web access of the conversational role whose tab is shown (or the planner's),
but effort unset, whatever that role's effort. Picking a role sets the model, workspace level, web
access and effort to that role's defaults, as the session's workspace configures it, except those
you've already picked in this edit. `j`/`k`
pick a field, `J`/`K` scroll the prompt box one line at a time (whichever field is selected), `i`
types in the title, prompt or skills (`esc` stops; `enter` stops in the title or skills and adds a
line in the prompt), `enter` on role, model, tools or effort opens a picker, `ctrl+s` saves (from
anywhere, even while typing) and `esc` discards. A task needs a title; the prompt may be empty.
Its model must be one its role's runtime takes, or saving it is refused, naming the runtime's
aliases, and each of its skills must be a skill, or saving it is refused, naming the first that
isn't and listing the skills (`Task skills names pyton, which isn't a skill; the skills are
application, code-style, …`). A refused save changes nothing: the conversation says why, and the
editor opens again on what you saved, to fix and save again, with the model, workspace level and effort
you'd picked still counting as picked in this edit, unless the task has since left the list or can
no longer be edited. `enter` on a running or verifying task, or on a review orbit
queued, only shows why it can't be edited.

The task list belongs to the open session, which orbit saves as you go (see [Sessions](#sessions)).
It keeps the topmost running or verifying task in view, scrolling just enough to show it with the
row above it, and only when it would otherwise be out of view; activating the list with `enter`
starts the highlight on that task. Activating the list, or scrolling it with the mouse wheel,
holds it: it stops scrolling by itself and its title reads `Task list · held`. The first `esc`
leaves the list still held, with its highlight where it was; `esc` again, with the Task list
selected, lets go: the list scrolls to the running task at once and follows it again. Switching
sessions lets go too, leaving list mode if the list was active.
[docs/task-list.md](docs/task-list.md) records the requirements.

Under a task's title, its row's dim details line shows its model and workspace level, followed by
` + web` with web access, then what else applies, and ends with every skill the task's agent gets,
as it's given them at launch: its role's before a `+`, then the task's own and those the project's
`[[skills]]` entries map, each once (`read · skills: code-style, review-bugs + python, application,
layers, orbit`). With no role skills there's no `+` (`opus · shell + web · skills: python,
application`), and with no skills at all the row says nothing of them. Drafts and pending tasks show
them too. The skills follow the current configuration: a running or finished task shows what an
agent started now would get, and a task whose role is gone shows just its own and the mapped ones.

Each task shows its role as a dim tag after its title, then the lane the role runs in when that
isn't `work` (`2. ⏳ Review the change  bugs-reviewer · review`); a coder task shows `coder`, and a
task whose role is no longer in the workspace shows just the role's name (see `lane` under
[Roles and `.orbit/config.toml`](#roles-and-orbitconfigtoml)). With the list active, `L` narrows
it to one lane: all tasks, then each lane its tasks run in, in the order the roles are listed,
then all again. While narrowed, only that lane's tasks show, still numbered as on the whole list,
and the title names the lane: `Task list · review`, or `Task list · held · review` while held.
Opening a session shows the whole list again.

With the list active, `f` on a task that failed, gave up or stopped opens a modal saying why in
full, titled `Why task 3 failed` (or `stopped`, for a cancelled task): the reason on the row's
`↳` line, then the details, such as the failing step's command and output, the agent's whole
give-up reason or the error. `j`/`k` (or the arrow keys) scroll it, `y` copies it all and `esc`
closes it. It shows the task as it was when opened, even as the list changes underneath.

`ctrl+r` runs the tasks one after another, each through a fresh **agent**: a new `claude -p`
session connected to orbit's MCP server, so tasks don't share context with each other or with the
planner. While verification is on with no steps, it's refused until a configurator sets them up
(see [Verification steps](#verification-steps)). The agent is told only who it is (`agent-1`, `agent-2`, …) and to fetch its task:

1. It calls orbit's `get_task` tool and gets the task's prompt.
2. When it thinks it's done, it calls `complete_task` with a one-line summary. Orbit runs the
   verification steps while that call waits, and replies with the result.
3. If a step failed, the reply quotes the start and end of its output and asks the same agent to
   fix the cause without weakening the check, then call `complete_task` again. The row shows
   `fix 1/5`, `fix 2/5`, …
4. Once verification passes, the agent is told to stop. It gets a few seconds to exit on its own
   before orbit stops it.

`get_task`'s reply names the steps that will verify the agent's work. An agent may also run a
single step itself with `run_check` (up to 20 times per task), which replies with the step's
output if it failed and just its last line if it passed; note what it's doing with
`report_progress`; or call `give_up` with a reason when the task can't be done.

The **agents pane** (bottom right) lists the agents running now: each one's role, its task, and
whether it's working or waiting on orbit (say, `waiting on complete_task` while its work is
verified). Its subtitle says whether review is active or paused. Activate it with `enter` and press
`c` on an agent to cancel its work: for a reviewer, or any agent in a lane that starts by itself
(see `lane` under [Roles](#roles-and-orbitconfigtoml)), just its task (the lane's next one
starts); for the planner, just its turn; for the coder, the same as `ctrl+s`. Once an agent's first
turn ends, its row ends with what it has cost so far (`agent-3 coder · task 1 · working · $0.40`).

The **Usage panel** sits in the right column, between the verification panel and the agents pane.
It stays hidden until a usage report arrives (orbit fetches it with the token in
`~/.claude/.credentials.json`; see [Usage limits](#usage-limits)). For each limit, such as Session
and Week, it shows a header with the percent used and the local reset time (`3:40pm` for today,
`Mon 9:00am` for another day), and a bar that is green below 75%, yellow from 75% and red from 90%.
When usage is rate limited or unavailable, it dims the last good numbers and adds a status line
(`usage: rate limited, retrying …` or `usage unavailable: …`); when there are no limits, it says
`no usage limits reported`. It's display only: it can't be focused, and `h`/`j`/`k`/`l` skip it.

The conversation shows everything in one timeline: each agent's own messages, headed by the
agent's id in a muted row whenever the speaker changes, its tool calls, prefixed with its id, and
its requests to orbit and orbit's replies (`agent-1 → orbit complete_task … ✓ …`) in their own
colour. The tabs above it narrow it: **All** shows everything,
then come a pinned tab for each built-in role, labelled by its name: **planner**,
**experimenter**, **coder**, **reviewer** and **configurator**, but that of a role whose agents
start only from triggers with a `tab` (see [Triggers](#triggers)), which with the shipped
triggers leaves out **reviewer**, as only `merge-pass` and `super-merge-pass` queue its tasks; then
one for each tab the triggers name, labelled by it, with the shipped ones **review**, which the
lens reviews, their merge passes and the fix reviews share, and **super-review**, which the super
review's lenses and its merge pass share; then one for each other
conversational role the workspace you're on configures (see `conversation` under
[Roles and `.orbit/config.toml`](#roles-and-orbitconfigtoml)), such as **architect**, pinned
again as you move to another workspace; the task list tags each task with the lane its role runs
in there. The pinned
tabs are there from the start and keep the whole session's history; every agent in a role shares its tab (two coders running at
once both show under **coder**), each message headed and every other entry prefixed with its
agent's id, so you can tell them apart. Every agent of a trigger with a `tab`, in one of the
roles that trigger queues, writes into that tab instead, its messages headed by its role rather
than its id, under All too (`bugs-reviewer`, `tests-reviewer`, …, two lenses running at once both
show under **review**). A task in another role that carries the trigger's name as its origin,
such as a fix a merge pass files for the coder, stays with its role, under **coder**.
Agents of one role at work in the same trigger's tab at once, such as the bugs lenses of two
landed commits reviewed side by side, are numbered in the order they started: `bugs-reviewer`,
then `bugs-reviewer 2`, which heads its messages and prefixes its other entries; once the first
exits, the next takes the bare role.
Whether the speaker changed is judged within the tab: under
All, where agents interleave, messages are headed more often. The planner's messages are never
headed. Agents in any other role, such as the startup check (`checker`), a lens reviewer from a
trigger with no `tab`, or a custom role from
`.orbit/config.toml`, get a temporary tab of their own after the pinned ones, labelled by role
(`checker`, `checker 2`, …), which closes when the agent exits; their entries stay under All. A
role's tab also shows its tasks' headers (`Task 2: …`), verification results and merge notes, so a
coder task's whole run reads under **coder**; those of a task in a role without a pinned tab, and
the startup check's, show only under All, as do notices. Click a tab to switch, cycle with
`tab`/`shift+tab`, or jump to the planner tab with `ctrl+t` (again goes to each other
conversational role's tab in turn, then back). A role's or a trigger's tab starts with `●` while one of its agents
is running (a conversational role's while it's answering), and a tab with output you haven't seen,
a task note included, ends in `*`. The prompt talks to the conversational role whose tab is shown,
and to the planner on any other tab: its placeholder names the role (`Press i to talk to
Planner, esc to stop typing`), its title reads `Prompt · <role>`, and the settings under it are
that role's.

Each entry is coloured by what it is: your prompts, agents' messages, tool calls and their output,
verification and notices, and errors. Agents' and the planner's messages render as markdown:
headings, emphasis, lists, tables, highlighted code and links shown as `text (url)`. They show dim
while the agent works, as it thinks out loud between tool calls; when its turn ends, however it
ends, even by the agent being stopped or crashing, its final answer (the messages after its last
tool call) brightens, under All and its tab. Your own prompts stand out: each starts with `❯`, its
following rows indented beneath it, on a faint band across the conversation's width, and renders as
markdown too; a prompt of more than 15 lines
starts collapsed (`❯ ▸ first line (+N lines)`), and an expanded one of several lines is marked
`❯ ▾`. Task headers (`Task 3: …`) stay bold in the accent colour. A tool call and its result are
one line, naming the tool and its main argument, such as the file or command, and updated in place:
a spinner turns in front while it runs (`◜ Read src/x.py`), and once it finishes it says what it
did, ticked `✓` or, in the error colour, crossed `✗`. A read counts its lines (`→ Read src/x.py ✓
12 lines`); an edit counts the lines it adds and removes, leaving out unchanged ones (`✓ +3 −1`,
summed over a MultiEdit's edits), and a write the lines it wrote (`✓ +40`); a command is ticked
alone (`✓`) and, if it fails, shows its exit code (`✗ exit 1`, or `✗` without one); a Grep or
Glob counts its matches (`✓ 4 matches`, `✓ 1 match`, `✓ 0 matches` when it finds nothing). Any
other tool, any other failure, and a call whose arguments don't fit count the output's lines
(`✓ 5 lines`, `✗ 1 line`). A call still running when its turn ends shows `→ Read src/x.py ⊘ no
result`. A tool call's line can't be expanded; `enter` on it shows its details instead (see
below). An agent's request to orbit and orbit's reply are one line too, naming the agent, orbit's
tool and its main argument, and updated in place: a spinner turns in front while the agent waits
(`◜ agent-3 → orbit complete_task Add a flag`), then the reply's first line follows, clipped to
about 60 characters, ticked (`agent-3 → orbit complete_task Add a flag ✓ All checks passed.`) or,
in the error colour, crossed (`✗ No task assigned.`). A request still waiting when its agent exits
shows `⊘ no reply`, muted. A reply to no request shown gets an entry of its own (`orbit →
agent-3: …`). Like a tool call's, a request's line can't be expanded; `enter` on it shows its
details. An entry of more than one line can be collapsed to its first line and a
count of the rest, marked `▸` (`▾` when expanded). Press `enter` on the conversation to move between entries with `j`/`k`, `enter` again to collapse or
expand the one marked `▌` in the left gutter, and `esc` to leave. Leaving holds the marked entry:
the mark stays, the conversation stops following new output, and `enter` picks up there again.
`esc` again with the Conversation window selected lets go, closing the detail pane if it's open, and
the conversation follows the latest output again. Each tab holds its own spot, kept while you switch tabs.
`k` on the first entry pages back through the session's history: "Loading earlier messages…" shows
at the top while orbit reads the events before it from the event log, up to 200 at a time, and they
appear above, the mark staying on its entry; keep going to page back to the session's start. When
the event log can't be read, such as while the database stays locked, orbit refuses the page with
the reason, and `k` asks again.

Every turn, the planner's and each agent's, ends with a muted rule across the conversation's width,
under All and the agent's tab: `── done · 1m12s · ↑1.2M ↓8k ──`. It says how the turn ended
(`done`, `stopped`, `out of steps`, or `error` in red, even when the error itself was already
shown), how long it took (`42s`, `1m12s`, `1h03m`), and, when the turn reports its usage, the
tokens it read (`↑`, input including cache writes and reads) and wrote (`↓`), rounded down
(`812`, `8.4k`, `14k`, `1.2M`). An agent's rule starts with its id (`── agent-3 done · 4m10s ──`);
the planner's doesn't.

An agent's run ends in exactly one rule, with no separate exit line. When the agent exits after
its last turn's rule, that rule stays, except that a `done` rule turns `stopped` if the agent was
killed, or `crashed` in red if it crashed. When it exits with no rule since its last turn started,
say crashing mid-turn, the exit draws its own: `── agent-3 crashed · 42s ──` in red, or `stopped`
or `done` muted, timed from its last turn's start (or the agent's, if no turn started), without
tokens. It lands under All and the agent's tab, a temporary tab included.

Press `t` (with nothing being typed) to hide agents' dim messages, so only final answers, tool
calls and everything else show, in every tab at once, tabs opened later included; the window's title
reads `Conversation · thinking hidden` while they're hidden, and `t` again shows them. The title
ends with the open session's name, cut to 30 characters
(`Conversation · coder · thinking hidden — auth rework`), and follows renames and switches. A
message that brightens at the end of its turn appears. If the marked entry is hidden, the mark moves
to the nearest entry still shown, the one before it first. Agents' label rows follow the entries shown,
and the setting isn't kept across restarts.

A muted working row, pinned below the conversation, shows what runs right now: a line for each
agent whose turn has started and not yet ended, oldest turn first, such as
`◜ agent-3 · Bash uv run pytest 0:12 · 3:40`. That's the spinner, the agent (`planner` for the
planner), its latest tool call still running, clipped to fit (`Read src/x.py (+2 running)` when
others run alongside it), how long that call has run, and how long the turn has; an agent between
tool calls shows just its turn's time (`◜ agent-3 · 3:40`). Times read `0:12`, `3:40`, or
`1:02:05` from an hour. All shows every running agent, a role's tab only that role's agents, and
the planner tab only the planner. It shows at most three lines, then `+2 more`, can't be selected,
and takes no room while nothing in the shown tab runs.

`enter` on a tool call or a request to orbit, with the conversation activated, opens a detail pane
below the conversation and its working row, taking 40% of the conversation's height and titled
with the entry's line and a hint (`Detail · Read src/x.py · y copy`). It shows a header in the
form that suits the call's tool, a rule, then the output or orbit's reply:

- Read: the file's path (with `offset` and `limit` if given), then its lines highlighted for the
  file's type, with their line numbers; a file type it doesn't know stays plain.
- Bash: `$ ` and the whole command, then the output in its own colours.
- Grep and Glob: the pattern (and `in` the path, if given), then the matches as plain lines.
- Edit, MultiEdit and Write: the file's path, a rule, then the change as a diff: removed lines
  `-` in red, added lines `+` in green and unchanged ones dim, after a space. A MultiEdit shows
  each edit's diff, a dim `⋯` between them, and a Write shows all its content as added. A change
  with no lines, such as a Write of an empty file or a MultiEdit without edits, shows a dim `no
  lines changed` instead. Line
  numbers are best effort, right-aligned in a dim column before the lines: a Write's count from 1,
  and an edit's unchanged and added lines are numbered where its new text fits, in just one
  place, in the snippet of the file its result shows (its first line may end a line of the file
  and its last start one, or a single line sit inside one); removed lines, edits it can't place
  and failed calls have none. Then the output, dim, or red if the call failed.
- Every other tool: the arguments as highlighted JSON, then the output, indented and highlighted
  too if it's a JSON object or array.
- A request to orbit: the arguments as highlighted JSON, then `orbit: ` and the reply, red if it's
  an error.

A call whose arguments don't fit its tool's view shows them as JSON instead. A call still running
shows a dim `waiting for output…` until its result arrives, and the pane updates in place. Output,
or an edit's diff, of more than 200 lines shows its first 100, a dim `… N lines omitted · y copies
all …`, and its last 100, cut before it's highlighted. While the pane
is open it follows the cursor as `j`/`k` move, showing a dim `No details for this entry` on other
entries. The first `esc` closes it, staying in the list; the next leaves the list as usual.
Switching tabs closes it, and it stays closed when you come back; leaving the list any other way
than `tab` to the pane, such as activating the prompt, closes it too.

`J`/`K` scroll the open pane a line at a time from the conversation's list. To scroll it on its
own, `tab` from the list activates the pane, where `j`/`k` scroll it; `esc` leaves it selected and
still open, still following the conversation's held entry. While it's open, the pane is a window
of its own, between the conversation and the prompt: `j` from the conversation selects it, `enter`
activates it again, `k` goes back to the conversation, `j` on to the prompt and `l` to the task
list; the prompt's `k` still goes to the conversation. `esc` with the pane selected closes it.
Whenever the pane closes, the conversation is selected again. The pane starts at the top for each
entry it shows, and keeps its place as the same entry updates, such as when a running call
finishes. When the conversation is less than 20 rows high, the open pane covers all of it, the
entries and working row hidden, until it closes or the terminal grows; `j`/`k` still move
between entries underneath.

`y`, from the conversation's list or the activated pane while the pane is open, copies the whole
of its call to the clipboard: all of the output or orbit's reply, lines omitted from the pane
included, or the arguments as JSON while the call still runs or when it has no output; for an Edit, MultiEdit or Write,
the whole diff instead, unless it has no lines; a toast says `Copied N lines`. On
an entry without details it does nothing. Copying uses the terminal's clipboard escape (OSC 52),
which most terminals support; inside tmux it needs `set -g set-clipboard on`.

The planned improvements to the conversation window, and what is deferred, are in
[docs/conversation-window.md](docs/conversation-window.md).

Each row of the task list shows its status: 📝 a draft the planner proposed, ⏳ pending, ◜ running
(spinning), 🔍 verifying, ✅ done, ❗ failed verification, 🏳 the agent gave up, 🛑 cancelled, ❌
failed. A task that failed, gave up or stopped shows why on a line under it (`↳ Unit tests
failed`), cut to the list's width. Once a task has spent anything, its row ends with the tokens and dollars it
spent (`1.2M tok · $0.84`), or `usage unknown` when its role runs on a runtime that doesn't
report what its agents spend (see `runtime` in
[Roles and `.orbit/config.toml`](#roles-and-orbitconfigtoml)), and the task list's subtitle shows the open session's total
(`session: 1.2M tok · $0.84`). A runtime that charges in credits, such as Kiro, has them shown
apart from dollars rather than converted: `0.62 credits` alone, with no token count, for credits alone (such a runtime doesn't report tokens), and
`1.2M tok · $0.84 · 0.62 credits` for a total holding both. The total is everything the
session's agents have spent, the planner's turns and tasks since removed included. It's saved with the session, so a session opened again (or listed
with `ctrl+p`) shows the same total; a new session starts with none, and shows no total. Token
counts are rounded as in a turn's rule (see above).

Every window shows its usage, in the same wording (dollars, credits, or both). The conversation's
corner shows the shown tab's: on All, the session's total (`session $2.12`); on a task role's
pinned tab (coder, reviewer, …), what that role spent in total; on a task agent's own tab, its
task's; on a conversational role's tab, what the role spent itself, then what its
consultations caused each consultant to spend, and the sum: `planner $0.42 · via experimenter
$1.10 · $1.52`, naming up to two consultants (`via 3 consultants $1.70` beyond), or just its own
figure when it caused nothing. A consultation's cost counts for the consultant, so the session's
total counts it once. **u** on a conversational role's tab opens the breakdown by role. While the session's run waits for a coder
(see [Taking turns](#serving-the-control-plane)), the task about to run says so after its settings,
with how many coders hold the slots: `⏳ waiting: 3 coders busy`, or `⏳ waiting for a coder` if
that isn't known; it goes once the task gets a coder. A failed task doesn't stop the rest, but for
two: a fix task that ends in error stops the run, so the work it fixes stays in the coder's tree
until the fix runs again, and so does a task whose agent hit its runtime's usage limit or found
its runtime's API not answering (see below);
the next run starts with the task it stopped at, ahead of any that failed before it, and any
run, even after switching sessions or reopening orbit, starts with a fix that ended in error or
was cancelled;
`ctrl+s` cancels the running task (stopping
its agent) and skips the remaining ones. Running again skips tasks that completed, failed
verification or were given up on, and editing a task makes it pending again. Tasks added while a
run is going join it; the running task can't be edited.

**Usage limits.** When an agent's error says it hit its runtime's usage limit, as that runtime
tells it (for Claude, its session or weekly limit: `You've hit your session limit · resets 6pm
(UTC)`), the run stops there rather than failing every task after it, and starts again by itself:
when the error says the limit resets, if it says and that's still ahead; else, for a runtime that
reports usage, a minute after the reset time the usage monitor last fetched for that runtime's
limits used up (Claude's usage, for Claude's limit, never another runtime's); or, without one (as
with `--no-usage`, before the usage caught up, or on a runtime that reports none), after the
retry its runtime declares, 15 minutes on Claude and an hour on Kiro, whose limits reset monthly,
when a limit still reached stops it again at once. The conversation says when
(`Claude's usage limit is reached, so the run stopped. It starts again by itself at Wed 21 Oct
18:01 UTC; ctrl+r starts it now and ctrl+s cancels that.`) and again as it starts. The task that
hit the limit runs again first, afresh, as any rerun does. While the run waits, `ctrl+r` starts it
at once, as does a confirmed `ctrl+e`, configurator first; `ctrl+s` cancels the wait (`The run
won't start again by itself.`), and switching sessions or quitting drops it. [docs/00016-bugfix-fix-chains-and-usage-limits.md](docs/00016-bugfix-fix-chains-and-usage-limits.md)
records the requirements.

**API outages.** When an agent's error says Claude's API isn't answering (`API Error: 500`,
`502`, `503`, `504` or `529`, `overloaded_error`, `API Error (Connection error.)` or `Request timed
out`; not a client error such as `400` or `401`), the run stops there in the same way, and starts
again by itself after a backoff: 2 minutes, then 5, 10, 20, and every 30 minutes from then on, with
no limit, unless the error says when the API answers again. Each runtime has one backoff, which
every lane shares: an outage in the work lane after one in a review on the same runtime waits
longer, and the other way round, while an outage on another runtime counts on that runtime's own
backoff, from 2 minutes. The backoff starts over as soon as an agent on that runtime, in any lane,
finishes its run without such an error, however its task ends, or hits its usage limit; an agent
on another runtime finishing doesn't. The conversation says when (`Claude's API isn't answering
(API Error: 529 Overloaded), so the run stopped. It starts again by itself at Fri 23 Oct 14:20 UTC;
ctrl+r starts it now and ctrl+s cancels that.`) and again as it starts (`Starting the run again now
Claude's API may be answering.`). The task it stopped at runs first, and a fix carries on from the
coder's tree, as at the usage limit; `ctrl+r`, `ctrl+s`, switching sessions and quitting work on the
wait as they do there. Reviews and planner turns don't pause: a planner turn, or any conversational
role's, ends in error saying so, with its role and its role's runtime, in place of the API's own
text (`Claude's API isn't answering, so the planner couldn't reply; send your message again
later.`), and nothing is sent again by itself.
[docs/00023-bugfix-pause-runs-when-claude-is-down.md](docs/00023-bugfix-pause-runs-when-claude-is-down.md)
records the requirements.

**Pauses per runtime.** A pause belongs to the runtime whose agent hit the limit or the outage,
the runtime of the task's role (see `runtime` under
[Roles and `.orbit/config.toml`](#roles-and-orbitconfigtoml)), and one runtime's pause never
stops another's work but where order matters. The work lane keeps its order, so it waits out the
pause, starting with the task it stopped at, even if a later task's role runs on another runtime.
Every other lane, such as `review`, skips the tasks whose role runs on the paused runtime and runs
its next task on a runtime that isn't paused, then the tasks it skipped once the pause ends or
`ctrl+s` cancels it. A task in any lane can start a pause: when a review, or any task in a lane
other than `work`, has its agent hit its runtime's usage limit or find its API down, that runtime
pauses just as it would for the work lane, timed by the same rules, on the same backoff, and shown
by the same line, and the task is left pending to run again once the pause ends, `ctrl+s` cancels
it or you run the tasks. One pause shows at a time: while a runtime is paused, another runtime hitting its limit
leaves the first pause in force, and its tasks are skipped too until that pause ends, when they
run again (and pause their runtime then, if its limit still holds); the work lane hitting a limit
of its own replaces a pause another lane started, as it must wait anyway. During a pause another lane
started, the work lane runs its queued tasks in order up to the first one whose role runs on the
paused runtime, then waits for that pause to end and goes on from there. With every role on
Claude, the work lane and every lane's tasks wait out Claude's pause. What Kiro's limits and outages look like is under
[Running agents on Kiro](#running-agents-on-kiro).
[docs/00031-feature-runtime-port.md](docs/00031-feature-runtime-port.md) records the requirements.

While a run waits to start again, after a usage limit or an outage, a line by the prompt says so,
with the runtime it's paused on and the time it starts again in local time: `run paused: claude's
API isn't answering; trying again at 14:20` for an outage, or `run paused: usage limit on claude;
starts again at 18:01` for the usage limit (`run paused; starts again at 14:20` for a reason this
orbit doesn't know, from a newer server; a pause from a server that doesn't name its runtime is
Claude's). The session's row in the picker says the same. The line goes once the run starts again,
`ctrl+s` cancels the wait, switching sessions drops it, or a run you start replaces it.

Edge cases:

- An agent that ends its turn without calling `complete_task` is taken to have finished, and its
  work is verified. If it stops after being asked for a fix without changing anything, it isn't
  verified again; the task falls back straight away (see below).
- A task's agent that exits without ever calling `get_task`, or can't reach orbit's MCP server,
  fails the task with an error. (The planner runs no task, so it has no `get_task`.)
- Calls out of order (claiming done before fetching the task, or twice while verification runs) get
  an error reply and change nothing.

### Verification steps

When an agent claims its task is done, orbit runs the task checks (the verification steps in no
set, below) in the working directory, in order, stopping at the first failure. While that happens the task shows 🔍, the conversation notes
each step as it starts and ends, and the panel under the task list shows each step's progress on the
current task (⏳ pending, ◜ running (spinning) with its elapsed time, ✅ passed, ❌ failed,
🛑 cancelled, ⏩ skipped). Each step is a command that must exit successfully.

The steps come from the project's `.orbit/config.toml`, one `[[verification.steps]]` table each, run
in the order listed. Each needs a non-empty `name` and `command` (the program and its arguments,
run without a shell):

```toml
[[verification.steps]]
name = "Ruff lint"
command = ["uv", "run", "ruff", "check"]
```

A step that sets `set = "<name>"` joins a named set instead. The steps in no set are the **task
checks**: they verify every task, an agent's `run_check` and its task's list of checks take only
them, and they run as the startup check. A set runs only when a trigger names it with
`checks = "<name>"` (see [Triggers](#triggers)). A set's own settings go in a
`[verification.sets.<name>]` table:

```toml
[[verification.steps]]
name = "Mutation tests"
command = ["uv", "run", "mutmut", "run"]
set = "mutation"

[verification.sets.mutation]
holds_merges = true
```

`holds_merges` says whether the set's failure holds merges until a fix lands; left out, it only
reports. A set's name is a plain name (letters, digits, `-` and `_`) other than `task-checks`,
which names the task checks. A `[verification.sets.<name>]` table for a set no step is in, and a
trigger whose `checks` names neither `task-checks` nor a set a step is in, are refused at load,
naming the setting; a set no enabled trigger runs is allowed, with a notice as the workspace opens
(`The set mutation has no trigger, so it never runs.`). A project with no `set` anywhere has only
task checks, as before.

A trigger running a set runs its steps in order, in the background, in a read-only snapshot of
your branch's latest commit, set up with the project's
[setup command](#where-tasks-run-and-how-their-work-lands) first as the startup check's is, never
in the coder's worktree, so it doesn't hold up the work or race with an agent there. The
verification panel shows the run under the set's name, with the same step states as the startup
check, until a task's verification takes the panel over; that run then shows no more there,
and the set's next run takes the panel again as it starts. The agents pane and All show it as
`checker`, its agent `set-<name>`, which you can cancel as the startup check's; a storage halt
cancels it too, and a set fired while the session is halted runs once storage resumes. If the
trigger fires again while its set runs, one more run is queued, on the latest commit as it
starts; further firings meanwhile fold into that one. A failing run of any set shows the last 10
lines of the failing step's output, trimmed as a fix task's prompt quotes it, under the set's
steps in the panel, until the set's next run starts or another set's run or a task's
verification takes the panel; a passing run, or one that's cancelled or couldn't run, shows none
(frontends get it as `VerificationChanged`'s `output` and the `Snapshot`'s `steps_output`; see
[docs/protocol.md](docs/protocol.md)). A run that lost the panel to a task's verification shows
its output nowhere there, and doesn't take the panel back. Every run of a named set that ends,
passed or failed, whether it reports or holds merges, raises `set_finished` (see
[Triggers](#triggers)), so a trigger of yours can hand its output to a lens; a run that's
cancelled, or that git couldn't start, raises nothing, nor does the startup check. A passing run
of a set that only reports adds nothing to the conversation; a failing one that no trigger queues
a task for, as none ships, adds a notice quoting the same last 10 lines of the output, so you can
read them however the panel has moved on since: `mutation reported: Mutation tests failed. Its
output ended:` followed by them, or `mutation reported: Mutation tests failed, with no output`
when there was none. The notice is left out when a trigger queued a task for that failure: the
task carries the output. A trigger that a guard holds back, or that only runs another set,
queues none, so the notice is given. Sets run only in a git repository with the
coder's worktree, where there's a commit to snapshot, and never with `--no-verify`.

**Merge holds.** A set with `holds_merges = true` failing holds merges into your branch, with a
notice: `Merges held: mutation failed on 1a2b3c4. A fix is queued first.` A coder's task titled
`Fix the failing set: mutation` goes to the front of the queue, its origin the trigger that ran
the set, its prompt listing the subjects of the commits since the set last passed (when orbit has
seen it pass since it started) and the step's output. While any hold is on, coders keep working:
each task is verified as usual, but its work is committed in the coder's worktree and waits there
instead of merging, in order, and isn't reviewed yet, as a commit is reviewed once it lands; a
task's commit lands only once it does. Frontends see the holds and the waiting tasks in the
session's state (`merge_holds` and `waiting_to_merge`; see [docs/protocol.md](docs/protocol.md)):
the task list's title reads `Task list · merges held: mutation failed` (several sets joined with
`, `, and `· held` after it while the list is held), and a waiting task's row ends its details
line with ` · waiting to merge`.
The fix lands despite the hold, together with the work stacked beneath it, the tasks that finished
before it started; work that finishes after it keeps waiting. Once the fix lands, the set runs
again on the new commit: passing lifts its hold (`Merges resumed: mutation passed.`), and once no
hold is left the waiting work lands, in order, a conflict handled as any merge's. Failing again
queues another fix, up to `fallback_fixes` fixes in all, and so does a fix that ends without
landing (it gives up, its merge conflicts, or it fails verification and the fixes carrying on from
it run out), the set's last failure handed on; past that the hold stays, with
`mutation still fails after 3 fixes; merges stay held. Release with ctrl+f or fix it yourself.` A
fix that ends in error, or that you stop or a crash cuts short, is left to run again, so it queues
no other fix, and none is queued for its set while it waits. A commit of yours that makes the set pass lifts its hold too, the next time its trigger runs it. Two
sets holding at once each get their own fix, and merges wait until both lift. Holds are kept per
repository, beside the super review count, so a hold outlives restarting orbit; a set removed from
the configuration, or that no longer holds merges, drops its hold as orbit opens. The work waiting
is saved with its session, so it outlives a restart too: it still shows as waiting, and lands, and
is reviewed, once no hold is left, as orbit opens if none is left by then. Switching sessions
keeps the work waiting with the session you leave: it lands once that session is open again and
no hold is on, though a task of another session landing first merges those commits with its own,
and they're then told of as landing nothing. Task checks
never hold merges, nor does a set that only reports, and with `--no-verify` nothing does.

To release a hold by hand, say a set that's flaky, press `ctrl+f`, shown in the footer only while
merges are held: it asks `Release the merge hold? mutation hasn't passed.` (or `the finding from
bugs-reviewer isn't fixed.` for a blocking finding's hold), `y` releases and `n`/`esc` cancels. Releasing lifts every hold, with the notice `Merges resumed by hand; mutation
hasn't passed.`, and the waiting work lands, in order, as when a hold lifts by itself; the title
goes back to `Task list`. The set isn't fixed by it: the next time it runs and fails, a new hold
starts, with its notice and a fix of its own. Frontends send `ReleaseHold`, which is refused with
`Merges aren't held.` while no hold is on. A read-only orbit queues it, as the owner may start or
lift holds meanwhile, and on taking the repository over reads the holds the owner left before
running it, so the release lifts the holds on then, or is refused if none is.

Orbit's own [`.orbit/config.toml`](.orbit/config.toml) lists six, quick ones first so a failure
shows up in seconds:

1. Ruff lint: `uv run ruff check`
2. Ruff format: `uv run ruff format --check`
3. Type check (mypy): `uv run mypy`
4. Import contracts: `uv run lint-imports`
5. Code quality (Lizard): `uv run lizard src tests -w -C 6 -L 100`. Every function, tests
   included, must have a cyclomatic complexity of at most 6 and at most 100 lines. The limit of
   5 parameters is held by a test rather than Lizard: `tests/test_parameter_limit.py`, which the
   unit tests run, parses every function in `src` and `tests`, leaving out a method's `self` or
   `cls` and a bare `*`; a CLI command, in `orbit.cli` or `orbit.__main__`, may pass it with
   `# #lizard forgives(parameter_count): <why>` on its signature.
6. Unit tests with 100% coverage: `uv run pytest --cov --cov-fail-under=100`

**Startup check.** When orbit opens a workspace with verification on and at least one task check
configured, the `startup-check` trigger (see [Triggers](#triggers)) runs the task checks once in
the background against the base commit, so a broken setup shows up while you type your first prompt
rather than on the first task; switching sessions doesn't run them again. It runs in a
read-only snapshot of the base (the same kind reviews use, under `.git/orbit`), set up with the
project's setup command first, so it never races with an agent in the worktree; outside a git
repository it runs in the workspace's directory. Nothing waits for it: the prompt, the planner
and `ctrl+r` all work meanwhile. It runs again, in the background, whenever a landing changes the
task checks (see below), over the new steps against the new base; one still running then is
cancelled and started again over them, and while the session is halted it starts once the halt
lifts.
The verification panel shows its progress under a "Startup check" heading, with the same icons and
timing as a task's verification, until a task starts and its own verification takes the panel
over. It's listed in the agents pane as `startup-check`, where `c` cancels it. When it finishes,
the conversation notes `✅ Startup check passed`, or on a failure the step that failed (`setup`
if the setup command did) and its output, with a 📝 draft task "Fix failing check:
<step>" whose prompt holds that output, from the `startup-fix` trigger (its origin
`startup-fix`; none while the `coder` is disabled), and a reminder that `ctrl+e` reconfigures the
steps if they're what's wrong. `--no-verify` skips it, as does having no task checks, and
`[triggers.startup-check] enabled = false` turns it off, as
`[triggers.startup-fix] enabled = false` does the draft.

With no task checks configured, orbit sets them up with you before any task runs. The conversation says
so at startup (`No verification steps configured. Press ctrl+e to set them up.`), and the
`set-up-verification` trigger (see [Triggers](#triggers)) queues a configurator task first and
runs it, as a confirmed `ctrl+e` does, so its agent works out the checks with you (see
[Setting up verification](#setting-up-verification)). If the session orbit opens still has a
configurator task queued or running, as when orbit quit before one ended, the trigger's
`not-queued` guard adds no other, and that one runs instead. Until checks are accepted, running
tasks is refused: `ctrl+r` says `Set up verification first: the configurator is working on it.`
while a configurator task is queued or running, and `Set up verification first: press ctrl+e.`
once it ended without accepted checks; the lanes that start by themselves start no task but a
configurator's, and a task a trigger queues meanwhile, such as a super review, waits on the task
list, the conversation saying so (`super-review's task waits: set up verification first.`). Adding,
editing and accepting tasks, and every conversation, the planner's included, stay open. Once the
checks are accepted, tasks run at once: the run going carries on with the next task, and the tasks
waiting in the lanes that start by themselves start. `[triggers.set-up-verification] enabled =
false` leaves starting the configurator to `ctrl+e`, and running is refused all the same until
steps exist. `--no-verify` turns verification off whatever the file says, and nothing is refused.

When a task's work lands and changes `.orbit/config.toml`, orbit reads the file's
`[[verification.steps]]`, `[verification.sets]`, `[setup]` and `[triggers]` again and uses them
from the next task on; roles and every other setting stay as the workspace opened with them. A
verification or a set's run already going finishes with the checks it started with, and the hold
of a set that's gone is released. When the task checks changed, the conversation says so
(``Verification steps updated: `Lint`, `Tests`.``, or `Verification steps removed: tasks land
unverified.` once none are left) and they run at once as the startup check, against the new base;
a file that changed elsewhere changes nothing and says nothing. A file that can't be read leaves
the checks as they were, with an error saying why (`.orbit/config.toml changed but couldn't be
read: <error>. Still using the checks from before.`); the next landing that reads cleanly applies.
Edits you make to `.orbit/config.toml` yourself, rather than a task landing them, and any change
outside a git repository, where nothing lands, count once orbit opens the workspace again.

Failures go back to the same agent, which keeps the context of what it just did. After
`fix_attempts` in-session fixes (default 5, set in `.orbit/config.toml`), or if the agent has exited, the task
**falls back**: it is marked ❗ and a fix task is inserted right after it, indented and numbered under
it (`1.1`, `1.2`, …), with the same model, workspace level and web access, for a fresh agent. A task's chain of
fallbacks gets up to `fallback_fixes` per step (default 3, also set in `.orbit/config.toml`); once a
step has used them, orbit reports the failure and moves on to the next task. Once a fix passes, the task it fixed turns ✅, along with any earlier fixes in the
chain. A fix carries on in the tree the task it fixes left; if that work is gone from the tree (no
changes, and no commits the base branch lacks, as when it was put aside), the fix gives up before
an agent starts (`Gave up: The work it fixes isn't in the coder's tree any more; look for it in git
stash list.`) and the task it fixes stays ❗.

Verification is skipped for tasks run at the workspace level `none`, for tasks that changed no files (but for a
fix task, whose passing completes the task it fixes, so it's always verified), and for an
agent that stopped without changing anything since its last failed check (that one falls back
instead). Orbit compares the files git sees (tracked, plus untracked ones that aren't ignored, by
size and modification time). Outside a git work tree it can't tell, so it verifies. A skipped task
still counts as done; the panel shows ⏩ for each step and the conversation says why.

Fixes need to edit files, so give tasks the workspace level `write` or `shell` when you want them
fixed automatically; checks that run commands need `shell` to be run again by the agent. At `read`,
an agent can explain the failure but can't fix it.

### Setting up verification

A task in the `configurator` role works out a project's verification steps for you. Its agent
inspects the repository (CI workflows, `.pre-commit-config.yaml`, `package.json` scripts,
`pyproject.toml`, the Makefile and so on) and proposes the checks the project already uses,
alongside those its language skills suggest (the `configurator`'s skills are `python` and `cpp`,
each with a Suggested checks table of what a check catches, its tool and command, and where it
fits), quick ones first, plus a setup command and the files whose changes should rerun it. Quick
checks it proposes as task checks; slower ones, such as mutation testing or benchmarks, in named
sets, each with the triggers that would run it (such as every 10 commits, or by hand) and whether
it holds merges when it fails (see [Verification steps](#verification-steps)). With a mutation
testing or benchmark set it also proposes a report, routing the set's failures to the lens the
Suggested checks name, `tests-reviewer` or `scaling-reviewer`, with a prompt of its own, unless
you drop it. It's told this machine's size, how many CPUs and how much memory, read when orbit
opens the workspace, and sets each build and test step's parallelism to fit it (such as `cmake
--build build/asan -j 2`), with headroom for sanitizer builds. It doesn't edit files.

Orbit starts one by itself when it opens a workspace with verification on and no steps, or runs
the one the session it opens has queued already instead of adding another (see
[Verification steps](#verification-steps)), and `ctrl+e` starts one whenever you like. It asks for
confirmation first, so a stray keypress does nothing:
`y` goes ahead, `n` or `esc` cancels (`enter` doesn't answer). Once confirmed, it fires the
`configure-checks` trigger (see [Triggers](#triggers)): the task, its origin `configure-checks`,
goes to the front of the task list and runs straight away (if tasks are already running, it runs
next). It works whether or not steps are configured: its prompt
lists the steps and setup configured now, if any, so the agent builds on them, which makes `ctrl+e`
the way to reconfigure too. While a configurator task is queued or running, a confirmed `ctrl+e`
doesn't add another; the conversation says `A configurator task is already queued or running.`,
and the one queued runs if no run is going. With `[triggers.configure-checks] enabled = false`,
the trigger leaves the Catalog, hiding `ctrl+e`, and firing it is refused as an unknown trigger.
With `--no-verify` there's nothing to set up checks for, so a confirmed `ctrl+e` adds no task and
the conversation says `Setting up checks needs verification on; orbit was started with --no-verify.`

A window shows each proposal before any of it runs: the setup command and the files it watches,
then the steps in order, each with its name and command, and the line `Nothing has run yet:
accepting tries the setup and each step here, then saves them if all pass.` A proposal with sets shows the task checks
first, under `Task checks: every task`, then each set under a line saying when its triggers run
it and whether it holds merges, such as `Set mutation: every 10 commits, reports` (or `by hand`,
`no trigger`, `holds merges`), each step keeping its number, and after its steps the lens each of
its reports queues, such as `mutation → tests-reviewer when it fails` (or `when it finishes`).
Then:

| Key | Action |
|---|---|
| `a` | Accept the proposal and try it: the setup, then each step in order, those in sets included, in the agent's working directory; if all pass, the checks are saved and the task completes |
| `r` | Ask for changes: type what should change, `enter` sends it to the agent, `esc` goes back to the proposal |
| `x` | End the task; it's marked 🛑 cancelled |

Your decision is noted in the conversation (`orbit → agent-3: proposal accepted`, `… changes
asked for: add mypy`, `… task ended`), and orbit's reply to the agent completes its request's
line above. A decision that's refused, or can't be sent, leaves the conversation and its proposal's
window comes back, next if another is showing, so you can decide again. If a step fails when
tried, the agent gets the step's name and its output and is asked to revise; its revision opens a
new window, again before anything runs. `ctrl+s` during the trial stops it, killing the running
step, and nothing is saved. The agent revises up to `fix_attempts` times. If it's cancelled or exits while its proposal is showing, the window
closes and the task is cancelled. When several agents propose checks, their windows come one at a
time, in the order they proposed.

Accepted checks take effect at once. Orbit itself (not the agent) writes them into
`.orbit/config.toml`, replacing its task checks' `[[verification.steps]]` tables, and those of
each set the proposal has steps in, with the proposal's (each with its `set`, if it's in one), and
its `[setup]`, and leaving every other line as it was, the comments after them included. A step
in a set the proposal has no steps in stays as written, with its comments, after the new steps
(or where it was, if another table comes between), so no proposed step may take its name: orbit
refuses such a proposal, naming the step and its set, for the agent to rename it, and should the
file have gained such a step since, the write fails, changing nothing, and the task ends in error.
Each set the proposal has steps in gets the
table the window showed for it: a set that holds merges gets its `[verification.sets.<name>]`
table with `holds_merges = true`, in place of the file's table for it, and a set that reports,
whether the proposal says so or leaves it out of its sets, loses the table it had. A set's table
that no step is in once the checks are written goes too, so the file still loads. Each trigger
proposed gets its `[triggers.<name>]` table, in place of the file's for it, appended if the file
has none. Sets and triggers the proposal doesn't affect stay as they are.

A report, proposed in `reports` by name, routes a set's runs to a lens role: its `set`, the
`role` it queues, the `status` it takes (`failed`, the default, or `any`) and an inline `prompt`
using `{set}`, `{status}`, `{commit}` and `{output}`. Accepted, it's written as a trigger table
beside the others, such as:

```toml
[triggers.mutation-report]
on = "set_finished"
role = "tests-reviewer"
when = {set = "mutation", status = "failed"}
prompt = """Mutation testing failed at {commit}: report the surviving mutants that matter as findings.

{output}"""
```

with no `status` in `when` for one on `any`. Orbit refuses a proposal, naming the report and why,
when a report's role isn't an enabled role granted `report_finding` (`reports.mutation-report.role:
coder isn't an enabled role granted report_finding; those are …`), its set is neither proposed nor
configured, its prompt uses another variable (`{diff} isn't a variable of set_finished`), or its
name is a built-in or proposed trigger's. Without a file,
it starts one from the reference config (see [Starting from the reference config](#starting-from-the-reference-config)),
with the steps, setup and the tables of the sets that hold merges in place of its commented-out
examples of them, under the lines saying what they are, and the triggers and reports at the end; without a
setup, or a set that holds merges, the example of one stays. In the worktree the change is committed as
"Configure verification steps", with the steps listed in the body, and lands on the base like any
task's work; with `--no-worktree` the file is written in the workspace's directory and not
committed.
The next task is verified with the new task checks, and its worktree set up with the new setup,
without a restart, and the sets and triggers are used as the file now reads them: a new set runs
when its trigger fires, a set that now holds merges holds them on its next failure, the hold of one that no longer does is dropped, and the next ctrl+e
tells the configurator about them all. Agents can't change their checks any other way: orbit
reads the file only at startup.

### Where tasks run, and how their work lands

Inside a git repository, agents don't touch your checkout. The coder, and any role whose
`workspace` is `worktree`, works in orbit's own worktree, `.git/orbit/coder` on the branch
`orbit/coder` (inside `.git`, so your checkout never sees it), and the verification steps run there
too. Other roles' agents work where their `workspace` says: in a snapshot of the base, in an empty
temporary directory or in your checkout, read in place (see `workspace` under
[Roles and `.orbit/config.toml`](#roles-and-orbitconfigtoml)). That worktree and the snapshot
worktrees reviews, the startup check, the sets' runs and roles working on a `snapshot` run in are all orbit keeps
under `.git/orbit`; saved sessions live in the store. Before each task the worktree catches up with the branch you
had checked out when orbit started (the **base**), and the project's setup command runs in it: once
when the worktree is first prepared, and again whenever a file it watches changes. Set it in
`.orbit/config.toml` (without a `[setup]` table, nothing runs):

```toml
[setup]
command = ["uv", "sync", "--frozen"]
watch = ["uv.lock"]   # rerun when any of these files change
```

When a task passes verification, orbit commits its work there (the agent's summary as the subject,
the task as the body) and fast-forwards the base to it, so the commit appears on your branch and in
your checkout (`⇢ Merged into the base branch.`). If you committed to the base in the meantime, the
work is rebased onto your commits and, if its role is verified, verified again before merging; if
that fails, a fresh agent fixes it. When it can't be merged, it stays committed on `orbit/coder` and the conversation says why
(`⚠ Not merged …`); orbit tries again after the next task:

- `conflict`: it conflicts with your commits. Merge `orbit/coder` yourself.
- `blocked`: uncommitted changes in your checkout are in the way. Commit or stash them.
- `detached`: you started orbit on a detached HEAD, so there's no branch to merge into.

A commit is reviewed, and counts toward a super review, only once it has merged into the base: work
that stays on `orbit/coder`, whether it couldn't be merged or its base kept moving, is reported to
review as ended without landing a commit. While a set holds merges (see
[Verification steps](#verification-steps)), verified work waits on `orbit/coder` and is reviewed
once it lands.

Work is never thrown away. When a new task starts, changes a failed task left in the worktree are
stashed (`git stash list` shows them as `orbit: unverified work …`); a fallback fix carries on from
the work it fixes instead. At startup orbit mentions unmerged commits on `orbit/coder` and stashes
it left behind, and snapshot worktrees in `.git/orbit` that an earlier run didn't remove (killed
mid-review, say). It leaves those for you to remove with `git worktree remove`, since another orbit
session on the repository may still be reading them. Outside a git repository, or with `--no-worktree`, agents work in the current
directory and nothing is committed.

At the workspace level `shell` an agent can still run commands outside its worktree; the worktree keeps
your checkout out of its way, it doesn't sandbox it.

### Where orbit keeps things

| Home | Where | What |
|---|---|---|
| The repository | your checkout | your code, which agents change only through commits orbit lands |
| `.git/orbit` | the repository's git directory | the coder's worktree, the snapshots reviews and roles working on a `snapshot` run in, what earlier runs left there and `workspace.lock`, which says which orbit owns the repository (`.orbit/workspace.lock` outside git; see [Owning the repository](#owning-the-repository)) |
| Temporary directories | the system's temporary directory | `orbit-agent-…`, the empty directory each run of a role whose `workspace` is `none` works in, removed after it (see [Roles and `.orbit/config.toml`](#roles-and-orbitconfigtoml)) |
| The store | the state directory | `orbit.db`, the saved sessions, their event logs, the super review count, the record moves and the schedules' last-fired times of every repository, `locks/`, and `fallback/` for events a failed write left unsaved (see [Storage failures](#storage-failures)) |
| Config files | `.orbit/config.toml` in the repository | the verification steps, setup, roles and limits, committed with your code |
| User config | `config.toml` in the config directory | your own settings for every repository, such as `[storage]`, `[server]`, `[remotes]`, `[telemetry]`, and in `[roles]` your machine's model, effort and runtime for roles and your personal roles, with the instructions files they name, and in `[runtimes]` the aliases of each runtime's models |
| The token | `token` in the config directory | what frontends show `orbit serve` to connect (see [Serving the control plane](#serving-the-control-plane)) |
| MCP credentials | `credentials.toml` in the config directory | the values MCP servers' `$NAME` references are filled from when orbit's environment doesn't set them, readable and writable by you alone (see [MCP servers](#mcp-servers)) |
| Certificates | `certs/` in the config directory | the CA, server and client certificates and keys `orbit certs` makes for TLS and mutual TLS (see [Serving the control plane](#serving-the-control-plane)) |
| The run file | `run/server.json` in the state directory | where the `orbit serve` running on that state directory listens, beside `run/serve.lock`, which that serve holds |
| Runtime-owned | `~/.claude` | Claude Code's own: your login, read for usage limits, and the agents' conversations |
| Kiro agent configs | `~/.kiro/agents` | `orbit-<agent id>-<random hex>.json`, the temporary config each Kiro agent runs with, readable by you alone as it holds the agent's token; written just before the agent starts and removed when it ends, while ones left behind for over a day are removed when orbit next starts its Kiro runtime |

The state directory is `--state-dir`, else `$ORBIT_STATE_DIR`, else `$XDG_STATE_HOME/orbit`, else
`~/.local/state/orbit`. Orbit creates it readable by you alone, and `orbit.db` likewise. One
database serves every repository you run orbit in, each with its own sessions, found by the
repository's path. Session locks are lock files in `locks/` there, so two orbits on one repository
keep out of each other's sessions only when they share the state directory.

A repository that's moved keeps its sessions. Orbit records each repository's root commits and
its `origin` URL; when it starts on a path it doesn't know (a local `orbit chat`, `orbit serve`,
or a frontend adding a workspace), it looks for a workspace with the same root commits, and the
same `origin` or none on one side, whose path has gone. The `origin` matches however it's
written: `git@github.com:o/r.git`, `ssh://git@github.com/o/r` and `https://github.com/o/r` are
the same. If exactly one is found, the new path takes it over, with its sessions and events, and
the first frontend to attach is told `Re-attached the sessions of <old path>, which moved to <new
path>.` A clone orbit made, taken over by a path it didn't clone into, is no longer managed, so
purging it later leaves that directory alone. A second clone while the first is still where it was gets a workspace of its own, as
does a repository with no commits yet; if several gone workspaces match, none is taken and the
note says `<new path> looks like <old a>, <old b>; started it as a new workspace.`

Older orbits saved sessions as JSON files in `.git/orbit/sessions` (`.orbit/sessions` outside a
git repository), with the super review count in `reviews.json`. The first time orbit starts on such
a repository it imports them into the store, in one go, keeping sessions it can't read as they are
and never overwriting one the store already has; then it renames the folder `sessions.imported`
(and the count `reviews.json.imported`) and says so in the conversation. If an older orbit saves
sessions there again after that, a later import picks the next free name, `sessions.imported-2`,
`sessions.imported-3` and so on (and likewise for the count), and the note names the folder it
used. Nothing is deleted or replaced. If two orbits start at once, one imports the files and the
other finds nothing left to import. If
another orbit still has one of the old sessions open, or the files can't be read or renamed,
orbit stops before the app starts, with status 2 and a message naming the path and the cause,
having imported nothing; fix that and start orbit again. Likewise a database that can't be opened,
or whose schema is newer than this orbit, stops it with a message naming the file and the versions.

The config directory is `--config-dir`, else `$ORBIT_CONFIG_DIR`, else `$XDG_CONFIG_HOME/orbit`,
else `~/.config/orbit`. Its `config.toml` is optional, every setting having a default; `orbit
init --user` starts one from
[`reference/user-config.toml`](src/orbit/agent/external/reference/user-config.toml), shipped with
orbit, every setting commented out at its default (see
[Starting from the reference config](#starting-from-the-reference-config)), and `orbit serve`
writes that one when there's none (see [Serving the control plane](#serving-the-control-plane));
`orbit chat` never does. Its `[storage]` table
sets how much of each session the store keeps:

```toml
[storage]
tool_output_kb = 64   # the longest text field a stored event keeps whole
session_log_mb = 200  # the most of a session's event log to keep
```

Both values are the defaults, and 0 means unlimited. A stored event's text fields (tool outputs and
arguments, the planner's and agents' messages) longer than `tool_output_kb` keep their first and
last half of it, around a marker such as `… 182 KB cut by orbit's tool_output_kb …`; what the
conversation shows live is never cut, only what's kept for later. After each batch of events it
writes, orbit checks the size of each session it wrote to: a session whose stored events come to
more than `session_log_mb` has its oldest events deleted until they come to under 90% of it, so
the newest are kept and it isn't trimmed again with every event. The newest event is always kept,
even one bigger than that on its own. Other sessions are untouched.
Paging back through a trimmed session ends at the line "Older events were removed
(session_log_mb)", and a frontend reconnecting from before the removed events gets the session
afresh. An unknown key in `[storage]`,
or a value that isn't a whole number of 0 or more, stops `orbit chat` with status 2 and a message
naming the file and the key; other tables are ignored, for later orbits' settings.

`orbit.db` can be read with `sqlite3`, but its schema isn't an API, and writing to it while orbit
may use it isn't supported.

If a write to the store fails (a full disk, say), the session stops rather than carry on
unrecorded; see [Storage failures](#storage-failures).

`orbit db backup PATH` backs the database up to `PATH`, readable by you alone, with SQLite's
online backup, so it's safe while orbit runs. It takes `--state-dir` as `chat` does, refuses (status
2) when `PATH` exists unless given `--force`, and when the state directory has no `orbit.db` says
there's nothing to back up. It refuses, even with `--force`, to write over `orbit.db` itself or its
`-wal` and `-shm` files, by any path. The copy goes to a temporary file beside `PATH` that replaces
it only once whole, so a backup that fails leaves `PATH` as it was. Copying `orbit.db` yourself while orbit runs isn't safe: the copy can
miss writes still in its `-wal` file, or catch one half done. To restore, stop every orbit using the
state directory, replace `orbit.db` with the backup, and start orbit again.

`orbit db forget PATH` deletes everything orbit keeps of the workspace at `PATH`, or the repository
`PATH` is in, as `orbit chat` finds it (or with the id `PATH`): its saved sessions and their events, its review count, its record moves, its reports, its turns' usage, its session
locks in `locks/`, its fallback files, in the state directory and the repository, and its entry, so orbit starts afresh
there next time; for a clone `orbit serve` made, it deletes the clone's directory too, and never a
directory orbit didn't clone into. Files go before the records, so a file it can't delete leaves
the workspace registered, and running it again finishes the job. A clone's directory is first
moved aside, to `.<name>.purging` beside it, and deleted there, so one only partly deleted is
finished off too. It says what it deleted, such as `Forgot /home/me/code/old:
deleted 3 sessions and 0 fallback files.`, and takes `--state-dir` as `chat` does. It refuses,
with status 2 and deleting nothing, a path no workspace is registered at, a workspace the `orbit
serve` running on the state directory serves (remove it there with `purge`, or stop the server),
one whose lock another orbit holds (`Can't forget /home/me/code/old: an orbit chat, pid 4242 holds
its lock.`), and a clone holding work that exists nowhere else, listing it, as a frontend's purge
does.

### Storage failures

When a write to the store fails, whether the event log, the session record (taking its lock on
the first save included), the super review count, the record moves or the schedules' last-fired times, orbit halts the session instead of carrying on with work it can't record: the running
agents, the planner's turn, the reviews, the startup check and the sets' runs are cancelled, and every command
but quitting and "Try again" is refused with `storage_failed` and the same explanation. Nothing more is written
to `orbit.db` until storage is resumed.

The explanation, shown in the conversation as an error, says which write failed, the file it
failed on (the database, or the session's lock file when taking the lock failed) and the error
SQLite or the operating system reported, what orbit makes of it and what to do: a full disk needs free
space; a read-only database or a permission error means checking the owner and mode of the state
directory; a database locked beyond the busy timeout means another process holds it; a missing
file means the state directory was moved or removed. An error orbit doesn't recognise is said to
be one. It also gives the `seq`s of the events that weren't saved and where they went, says that
what was saved is intact up to the last saved event, and that "Try again" or restarting orbit
resumes.

The app shows the halt in a modal titled "Session stopped: storage failed" with the whole
explanation: `enter` is "Try again", which stays open until the halt lifts, then closes, or shows
the explanation again if a write still fails; `j`/`k` (or the arrow keys) scroll it and `esc` closes it. While the session is halted, a line
in red above the prompt says "Session stopped: event log failed; see the transcript" (or "session
record failed" or "review count failed", whichever write failed), until the halt lifts. Closed,
the modal opens again, with the refusal's explanation, whenever a command is refused with
`storage_failed`, such as `ctrl+r`; a session opened while halted opens it too. Quitting while the
session is halted prints the explanation to the terminal (stderr) once the app has closed.

The events that weren't saved, and every event after them while the session is halted, go to a
fallback file, one JSON envelope per line, readable by you alone:
`fallback/<workspace id>-<session id>.jsonl` in the state directory, or, if that can't be
written, `.git/orbit/fallback/<workspace id>-<session id>.jsonl` in the repository
(`.orbit/fallback/` outside git), which its worktrees share. The explanation names the file, or
says that neither place could be written.

Once the cause is fixed, "Try again" retries the writes that failed: the session record as it is
now, taking its lock first if that failed, a saved session's rename whose save failed (dropped,
with an error, if that session was deleted or another orbit has it open since), the super review
count, the record moves and the event log. When they work, the events in the fallback file and those still waiting
are appended to the log in `seq` order in one go, skipping any it already holds, the fallback file
is deleted and the halt is lifted: commands are accepted again, the reviews waiting on the board
start, a run the usage limit or an API outage had stopped starts again if its wait ended
meanwhile, a role whose consultations the halt cancelled hears so, in one turn, only now, and
work can carry on; a startup check the halt cancelled stays cancelled, like one
you cancelled, as does a set's run until its trigger fires again, while a set fired during the
halt runs now. Events that
reached neither the log nor a fallback file are recorded as a gap, which the conversation, and
paging back through it, shows in their place as a line such as "Events 1204–1210 weren't saved".
If a write still fails, or the store still can't list, lock or read the session a rename is
retried on, the session stays halted and the explanation is given again for the failure now.

Restarting orbit recovers the events too. The orbit that owns the repository, once the
database is open as it starts, imports each of the workspace's fallback files, from both places,
into the log the same way, skipping events already stored, deletes it, and says in the
conversation how many events it recovered from which file, as in "Recovered 37 events from
.git/orbit/fallback/<workspace id>-<session id>.jsonl into the session's log.", counting only the
events it newly stored; a file whose events were all stored already is deleted without a word. A
file an earlier orbit left in the repository as `.git/orbit/fallback/<session id>.jsonl` is
recovered only by the workspace that has that session, and left alone by the others. A fallback
file that can't be read or imported, or whose session can't be told because the saved sessions
can't be listed, stops orbit before the app starts, with status 2 and a message naming the file
and the error, leaving the file as it was. A read-only orbit leaves the
fallback files alone, as the owner may still be writing them, and recovers them the same way
once it takes the repository over, before running the work queued; a file it can't recover then
is reported as an error and left for the next start.

### Planning with the planner

On any tab but another conversational role's, the prompt talks to the planner (its title reads
`Prompt · planner`). It wraps what you type and grows with it up to 8 lines, then scrolls, and
shrinks again once sent; `enter` sends, and pasted text keeps its newlines. Orbit is for planning,
tasks and reviews, with no free-form chat besides. The **planner** tab, always second in the
strip, shows just the planner conversation: your prompts, and the planner's messages, tool calls
and exchanges with orbit (`ctrl+t` jumps there, and pressed again goes on to any other
conversational role's tab, then back to the tab you were on). Tell it what you want to build; it
asks about behaviour, edge cases and outcomes in rounds of a few questions, each offering options
with a recommendation, with clear-cut edge cases in a table you accept or override by row; decides
the implementation itself, listing what it decided for you beside the requirements and the outline
for one confirm; and breaks the goal into small tasks, proposing each with `propose_task` (a title
is required, and kept to one line). Its optional `skills`, a list of skill names, gives the task
the skills its coder needs beyond its role's: the language and kind of the code it changes, and
the project's skills that bear on it, which the planner chooses from the catalogue under `## Skills
you can give tasks` in its instructions (see [Skills](#skills)). The draft's `skills` is that list,
each name once, in the order given, and none without it; a name that isn't a skill refuses the
whole call, adding nothing (`Task skills names pyton, which isn't a skill; the skills are
application, code-style, …`). Its drafts' tools come with `propose_task`: `list_drafts()`
gives one `<id> · <title>` line for each of its drafts you haven't accepted, in list order (`You
have no drafts.` with none), and `read_draft(task_id)` gives one's id and title, a blank line and
the rest of its prompt. It's refused a task that isn't there (`No task with id '99'.`), one it
didn't propose (`Task 2 isn't one of your drafts.`), and one of its own you accepted or edited
(`Task 4 isn't a draft any more; the user accepted or edited it.`). `edit_draft(task_id, title,
prompt)` replaces one's title and prompt, keeping it a draft in its place (`Edited draft task 5.`;
a blank title is refused with `A task needs a title.`), and its row's details then end with
` · edited by <role>` until you accept or edit it; `remove_draft(task_id)` withdraws one
(`Removed draft task 5.`), and `move_draft(task_id, before)` puts one right before `before`, another of its drafts, or at the end of the list without `before` (`Moved draft task 5 before 3.`, `Moved draft task 5 to the end.`), leaving it as it was otherwise. All three are refused as `read_draft` is, for `before` too, and a move before itself is refused (`A draft can't move before itself.`). A role's `tools` naming a draft tool
is refused (`read_draft comes with propose_task; list that instead.`). Every plan's first task writes the plan's record: a numbered requirements
document in `docs/` (or wherever the project keeps such records), named like
`docs/00001-feature-dark-mode.md`, with the decisions you confirmed and the tasks that carry them
out. Every other task's prompt opens with `Plan: <path>` pointing at it, so coders and reviewers
read the same record. A task's record keeps its number unless another record has taken it by the
time the task runs, such as one planned in another session: orbit then gives the record the next
free number, in that task and in every task that names it and hasn't completed, and says so. The
planner hears the new path ahead of its next prompt, even after a switch or a restart, as the
session saves what it's still to hear. Orbit keeps each move in the store, so a task in any
session that still names the old path is pointed at the record where it's written, or else where
the move took it, or where the other tasks on the board name it. Its first prompt, and the first after the verification steps change, tells it
the steps each task must pass. Proposals appear in the task list as 📝 drafts, with the `coder`
role's default settings, and never run on their own: on the task list, `a` accepts the highlighted
draft (or edit it with `enter` and save, which accepts it too), and `x` removes it. Accepted tasks
run with the rest when you press `ctrl+r`.

The planner answers in a lane of its own, so you can plan while tasks run (and press `ctrl+r`
while it answers). While the planner answers, its tab shows `●` and the prompt's title reads
`Prompt · planner · busy`; you can still type in the prompt, but `enter` only says `Planner is
busy` and keeps your text, to send with `enter` once the planner is free. `ctrl+x` stops only the
planner's turn and leaves the task run going, as does `[roles.planner] timeout_minutes`, if set,
once a turn runs that long (the turn ends in error); `ctrl+s` stops the task run, whichever tab is shown. The
task list beside it fills with
drafts as the planner proposes them; when it says something while you're on another tab, the
planner tab gets a `*`.

The planner is one agent for the whole session: each prompt resumes its conversation, so it
remembers what you discussed. It reads your checkout and can search the web but can't edit your
checkout, and uses the model you picked with `ctrl+o`, which is saved with the session; with
`default` picked, it uses the planner role's model, if `.orbit/config.toml` or your `config.toml`
sets one (see [Your machine's model, effort and runtime](#your-machines-model-effort-and-runtime)).

The planner's conversation is kept with its session, so it carries on across restarts and session
switches. `ctrl+n` resets it, after you confirm (`y` to go ahead, `n`/`esc` to cancel): to pick up a
change to the planner's role, or to clear a conversation grown too long. Orbit ends the planner's
conversation, and its access to orbit, so the next prompt starts a fresh one, told the
verification steps again, and saves the session without it. It reads `[roles.planner]` from
`.orbit/config.toml` again, with the model, effort and runtime your `config.toml` sets for it (and the run's `--runtime`), so a change
to the planner's instructions, skills, tools, workspace level, web access, model or effort takes effect; other roles and
settings stay as they were. If either file is invalid as it is now, aliases included, the planner keeps its role and orbit shows
the problem, but still resets the conversation; so it does, too, if the role names a runtime no
role ran on when orbit started, or a model the aliases orbit started with don't resolve
(see [Models and their aliases](#models-and-their-aliases)), both of which take restarting
orbit. Draft tasks stay on the task
list, the planner tab keeps its history, and the conversation shows a dim `── planner reset ──`
rule under the planner tab and All. The reset is refused while the planner answers (stop it with
`ctrl+x` first), and before its first prompt there's nothing to reset.

The session keeps the planner's conversation with the runtime it ran on (see `runtime` under
[Roles and `.orbit/config.toml`](#roles-and-orbitconfigtoml)), as another runtime couldn't carry
it on. A session opened while the planner runs on another runtime than its saved conversation's
opens as usual, its conversation kept but not carried on, and a prompt to the planner is refused:
`The planner's saved conversation is from claude, and it now runs on kiro; reset it (ctrl+n on
its tab) to start one on kiro.`. `ctrl+n` drops that conversation, and the next prompt starts one
on the planner's runtime. Another conversational role's conversation works the same way, and each
role's is its own: one whose runtime changed leaves the others carrying on theirs.

### Reports

A report is a finding an agent keeps for later, in Markdown, saved per workspace in orbit's store
with its title, the role that wrote it, the session it was saved in and when. Three orbit tools
work with them, granted through a role's `tools` like any other (the planner and the experimenter have all three):
`save_report(title, body)` saves one and answers `Saved report <id>.`, numbering reports from 1 in
each workspace; a report without a title is refused, and so is a body over 200 KB (`That report
is over 200 KB; summarise it and keep only the essential output.`). `list_reports()` lists each
report's id, title, author and date, newest first, and `read_report(id)` gives one's title and
body, refusing an id there's none of. A workspace sees only its own reports.

**ctrl+k** opens the list of reports, newest first, each row its title, author and date; `j`/`k`
(or the arrow keys) move, `enter` shows the highlighted report in a scrollable view where `y`
copies it, and `esc` goes back. `x` deletes the highlighted report after you confirm (`y` to
delete, `n`/`esc` to keep it). The highlight stays on its report as reports are saved and
deleted, moving to the next one (or the one before the last) when its own is deleted. Only you
delete reports, never an agent; purging the workspace deletes them too.

### Reviews

Every commit from one of your tasks that merged into the base is reviewed in the background while
the next task runs (one that couldn't be merged isn't, and doesn't count toward a super review).
Each review looks at the change through six **lenses**, one agent each: the `fit-review`,
`bugs-review`, `tests-review`, `logic-review`, `security-review` and `performance-review`
triggers each queue a task for their lens reviewer, `fit-reviewer`, `bugs-reviewer`,
`tests-reviewer`, `logic-reviewer`, `security-reviewer` and `performance-reviewer` (they show in
the task list, each with its trigger as its origin), carrying the commit's diff, from the
`lens-review.md` template (see [Triggers](#triggers)), and orbit runs each in a read-only snapshot
of that commit, side by side in the review lane: up to `review_slots` (default 3, set in
`.orbit/config.toml`) of the review lane's tasks run at once, lens reviews, merge passes and super
reviews alike, each taking a slot as one frees up, in the order they wait on the board, and a lens
review of one commit may run beside one of the next. Cancelling one stops only it; a runtime's
usage limit or outage leaves the task it stopped to run again, lets the others running finish and
starts no other on that runtime until the pause ends; and `review_slots = 1` runs them one at a
time. A lens reviewer judges the change against its
task's prompt and, when the prompt opens with `Plan: <path>`, against that plan's record, looking
only through its lens skill (`review-fit`, `review-bugs`, `review-tests`, `review-logic`,
`review-security` or `review-performance`, each saying what it looks for and what blocks; see
[Skills](#skills)). It files no tasks: it reports each problem worth fixing with `report_finding`,
a title and a body saying where it is, the scenario that shows it and why it matters, and a lens
that finds nothing reports nothing. Only the `bugs-reviewer` and the `security-reviewer` may
report a finding as `blocking`, as their lens skills define it (`blocking_findings = true`); the
others report every finding as `normal`.

Only the fit lens reviews every commit. The bugs, tests, logic, security and performance lenses
review only commits that change code, as the `code-changed` guard on their triggers decides (see
[Triggers](#triggers)); code is a file under one of the `[[skills]]` entries' `paths`, a file with a
code extension, or a dependency or build manifest such as `pyproject.toml` or `uv.lock`. A commit
that changes only a record in `docs/`, the README or `.orbit/` is reviewed by Fit alone, and the
conversation says so (`Skipped the bugs, tests, logic, security and performance reviews of
"<title>": it changed no code.`); a commit changing any code is reviewed by all six, its whole diff
included. The super review's fix review, `super-fix-review`, carries no `code-changed` and reviews
its fixes whatever they change. To have a lens review every commit again, set its trigger's `guards`
without `code-changed`:

```toml
[triggers.bugs-review]
guards = ["review-rounds"]
```

Once all its lenses have ended, the `merge-pass` trigger queues the **merge pass**, a `reviewer`
task handed every finding of the review and the reviewed commits' messages, whose bodies are the
prompts their coders were given (`merge-pass.md`), but only if they reported at least one
(`when = { findings = "some", review = ["commit", "batch", "set"] }`): a review whose lenses all came back clean queues no merge pass
and files nothing. The reviewer checks each finding against the code, what the task asked, the
tasks queued and the commits landed since, groups related ones, such as a bug and the test that would have caught it,
into one task, ranks them by severity, and files the most severe within the cap with
`suggest_task` (a title, kept to one line, and a prompt in four parts: Where, with the reviewed
task's `Plan:` line, Change, Keep and Done), naming the findings each covers and its severity,
`blocking` only for a blocking finding that holds up. It dismisses every other finding with
`dismiss_finding` and a reason (`over the cap`, `covered by task 12`, `doesn't hold: <why>`), as it
must decide every finding before it completes (below). Each task it files is a suggestion of the
review, at the end of the queue (with the `coder` role's default settings), and once the review
ends orbit runs them, unless you pressed `ctrl+s` since your last `ctrl+r`.

A project can review its own way instead. To go back to a single reviewer that files tasks itself,
disable the six lens triggers and add a role holding `suggest_task`, with a `task_landed` trigger
guarded by `review-rounds`; its task is booked into each review as the lenses' are, and its
suggestions join the review's batch under the same cap:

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

Suggestions from one review form a **batch**. When every task in a batch has finished, the batch's
commits are reviewed together, which may suggest more. A batch of fixes gets a **narrow review**:
the `bugs-review` and `tests-review` triggers review every batch, while `fit-review`,
`logic-review`, `security-review` and `performance-review` are guarded by `raised-finding` (see
[Triggers](#triggers)), so each reviews a batch only if its lens raised a finding the merge pass
filed, or merged, into one of the batch's tasks. A fix that joined the batch because a task in it
failed verification carries the findings of the task it fixes. So a batch filed from a Fit and a
Bugs finding is reviewed by Fit, Bugs and Tests, then by the merge pass if they found anything,
and one filed only from a Tests finding by Bugs and Tests. A batch filed from a super review's
findings is reviewed the same way: `super-fix-review` queues the super review's lens reviewers that
raised one of its findings (below), reading the batch's diff, so a batch filed from a Drift finding
is reviewed by the `drift-reviewer`, Bugs and Tests, and not by the `style-reviewer` or
`scaling-reviewer`. To keep this from going on forever,
each batch is a round further from your own work, whichever lenses reviewed the batch before it,
and once the batches reach `review_rounds` (default 3) review pauses, with a note in the conversation (given again when you open a session whose review
is paused); it resumes with the next commit from one of your tasks. A review may suggest at most `review_suggestions` tasks (default 5), and a suggestion is
refused when any task on the board, whatever its status, or any earlier suggestion of the session
has the same title (compared on one line, ignoring case and spacing; a reworded repeat gets
through). Each reviewer is also told the titles of the tasks still queued or running, so it can
steer clear of them (other than the reviews and configurator tasks orbit queues for itself), and
the subjects of the commits that merged into the base after the last one it reviews, as they stand
when the review starts, or starts again after a pause (the first 40, oldest first, the rest
counted), so it can check its findings against work that may already have dealt with them, even
work that landed while the review waited its turn; a super review is told what landed
since the last super review instead (below), and a review whose list git can't give goes ahead
without it. With the defaults, one of your commits can lead to at
most 15 suggested tasks. Removing a suggested task drops it from its batch, which is then reviewed
without it (or closed, if nothing in it landed); removing a queued review closes the batch it would
have suggested into.

Every 10 commits by default (the `super-review` trigger's `every`, or `super_review_every`, its
alias for this version; see [Triggers](#triggers)), counting your own and the planner's commits,
not those of suggested tasks, the `super-review` trigger reviews the **whole codebase** at the
latest commit through three **super-review lenses**, one agent each: from one firing and one
rendering of its template, it queues a task for each of the roles it lists, the `style-reviewer`,
`drift-reviewer` and `scaling-reviewer` (Opus by default; their origin `super-review`), each in a
read-only snapshot of that commit. Starting from the project's shape, each reads the commits since
the last super review and a rotating sample of other code files (below) through its one lens skill,
`review-style`, `review-drift` or `review-scaling`, each asking what has built up across commits
(see [Skills](#skills)), and reports findings with `report_finding`, as a per-commit lens does,
rather than filing tasks. The three tasks form one review, of kind `super`: once they have all
ended, the `super-merge-pass` trigger queues the merge pass, from the same `merge-pass.md` and
under the **super-review** tab beside them, which checks and groups their findings and files up
to `super_review_suggestions` tasks (default 10) from them, its `{cap}`, dismissing the rest. Those form a batch at round 1 and
carry on like any other review's. A disabled lens reviewer is left out, so with the
`drift-reviewer` disabled a super review queues two tasks. `ctrl+g` fires the trigger by hand,
queuing them straight away, and restarts the count. A super review's task lists,
after the tasks still queued, the
subjects of the commits since the last super review (every one, oldest first, after the commit that
review reviewed up to its own) under `Commits since the last super review:`, then the files they
changed under `Files they changed:` (sorted, the first 100 named and the rest counted); the first
super review in a repository, or one with nothing landed since the last, lists neither, and one
whose lists git can't give goes ahead without them. It then lists, under
`Sampled files (read these too):`, a sample of up to `super_review_sample` other code files (default
10; 0 for none), sorted: files git tracks at the reviewed commit with a source extension (`.py`,
`.pyi`, `.c`, `.cc`, `.cpp`, `.cxx`, `.h`, `.hh`, `.hpp`, `.rs`, `.go`, `.java`, `.kt`, `.js`,
`.jsx`, `.ts`, `.tsx`, `.cs`, `.swift` or `.rb`), within the `[[skills]]` paths when any are mapped
(see [Skills](#skills)), and not among the files the commits since changed, so the rest of the code
comes up for review too; with none eligible, or when git can't list the files, there's no sample.
The sample rotates, so every code file is read before any is read again: files never sampled come
first, then those sampled by the earliest super review, picking at random among files sampled by the
same one; a file git no longer tracks is forgotten. The count, the commit the last super review
reviewed, and which super review last sampled each file belong to the repository rather than to a
session, so they carry on across sessions and restarts. A super review that falls due waits while
suggested tasks (or reviews) are pending or running, as its `suggestions-pending` guard says; it
comes with your next commit once none is. A session an older orbit saved, whose super reviews'
suggestions say they're from `super_review`, reads them as from `super-review`, a review of
commits it had queued starts with its task as it was queued, without what landed since, and each
task its review lane had booked reads as a review orbit queued.

The reviews orbit queued, each task it booked as a review, can't be edited: remove one instead.
A trigger's task is booked as a review when it reviews what orbit picked: the commits that
landed, for the trigger `review-rounds` guards, or the codebase, for any `commits` trigger, a
project's own included, whatever role its task is for, an `auditor`'s too. A `reviewer` task
from a trigger on another event, such as `task_finished`, reviews nothing orbit picked, so it
isn't booked: it can be edited, a draft included, and can't suggest tasks, as a review you add
can't. Reviews run in the review roles'
lane, `review`, which starts its tasks by itself: a `reviewer` task you add starts there at once
too, in its role's `workspace` (by default a fresh read-only snapshot of the base commit), as it
has no commit to review. A task of another role in that lane, such as an `auditor` with
`lane = "review"`, runs there as in any other lane rather than as a review: in its role's
`workspace`, shown as a task running in a lane of its own, and ending as `Stopped by you` if you
stop it. Booked as a review, though, as a `commits` trigger's task is, such a task ends its batch
as it ends, as a review does, in that lane or in the work lane: whether it completes, lands a
commit, fails or is stopped, the suggestions it made run, and the batch is reviewed once they've
all finished, or closed if it suggested nothing. One its runtime's usage limit or an outage
stopped is left to run again, its batch still open for it. Reviews need the worktree, and the
review roles in a lane of their own; `--no-review` turns them off, and a `reviewer` task you add
then runs in its lane as any other role's task does, in its role's `workspace`.

The tasks one review queues are booked into it together: those the triggers `review-rounds`
guards queue for one landing or one batch, which may be any number of triggers, of any roles, or
those one `commits` firing queues. They share the review's one batch and its one cap, any of them
holding `suggest_task` suggests into it, and it keeps filling until they have all ended. The
shipped lens reviewers review by **lens** this way, as a project's own roles can: a role granted
`report_finding` is a finding role, whose agents report findings rather than filing tasks. `report_finding(title, body, severity)`, with
`severity` `blocking` or `normal`, is taken only from a task orbit booked into a review (`Only
reviews orbit queued itself can report findings.`), and records the finding against that review
under an id numbered within it, `F1`, `F2` and so on, with the reporting task's role, its title
(kept to one line), body and severity; the reply names it (`Recorded as F3.`). Only a role with
`blocking_findings = true` may report a blocking finding (`Only a role with blocking_findings =
true may report a blocking finding; report it as normal.`), and one lens may report at most
`lens_findings` findings in one review (default 10; the next is refused with `This review has
already reported 10 findings, the most allowed.`). Once every finding role's task of a review has
ended, however it ended (finished, gave up, failed, stopped or removed), the review raises
`reviews_finished`, once (see [Triggers](#triggers)): `findings = "some"` if they reported any,
else `"none"`, and `review` saying what it reviewed. A **set report** is a review too: the finding
roles' tasks one `set_finished` firing queues are booked into one review of kind `set`, read in a
fresh snapshot of the commit the set ran on, which fans in as any review does, its merge pass
capped by `review_suggestions` and its batch at round 1; a task of another role queued on
`set_finished` is an ordinary task. A trigger on it, such as a merge pass, queues its task into the review, so its
`suggest_task` files into the review's batch under the same cap, and the batch keeps filling
until those tasks have ended too, or closes at once if none was queued, as a review that suggested
nothing does. A review with no finding role's task raises nothing, and a disabled lens role's
trigger queues nothing, so the review waits only for the tasks queued. The findings are saved
with the session, so a review a restart interrupted fans in once its remaining tasks end, or as
the session opens if they were all interrupted.

A task a trigger queues on `reviews_finished` is the review's **merge pass**, and it must decide
every finding its review's lenses reported. `suggest_task(title, prompt, findings, severity)`
files the findings it names by id, at least one, as one task: the first is recorded `filed` and
the rest `merged` into it, each with the new task's id, and the task's `severity`, `blocking` or
`normal` (the default), is kept with it. `dismiss_finding(finding, reason)` dismisses one, with a
reason, which is required (`Dismissed F2.`). A merge pass's suggestion naming no finding is
refused, as is one naming an id that isn't one of its review's undecided findings (`F9 isn't an
undecided finding of this review.`), and so is one filed as `blocking` when none of the findings
it names is blocking (`File as blocking only when a blocking finding is among findings.`); a
finding decided once isn't decided again (`F1 is already filed.`, or `dismissed`, and so on), and
a suggestion refused for any reason, a repeated title or the cap included, decides nothing. `complete_task` from a merge pass is refused while any finding
is undecided (`Decide every finding first: F2, F5 have no outcome. File them with suggest_task or
dismiss them with dismiss_finding.`), and the findings it leaves undecided as it ends otherwise,
by giving up, failing, being stopped or removed, are recorded `unanswered`. When a task filed with
findings lands, they're recorded `fixed`, or, if it or a fix of it gives up, `given_up`; one that
ends otherwise leaves them `filed`. Each review keeps its findings until the batches they were
filed into, its own and a blocking finding's batch of its own (below), have been reviewed, closed
or dropped, then forgets them, so the saved session doesn't grow. A
review task that isn't a merge pass, such as a project's own single reviewer, suggests with a
title and prompt as before: naming findings is refused (`Only a merge pass files findings; suggest
the task without them.`), as is `dismiss_finding` (`Only a merge pass can dismiss findings.`), and
so is a `blocking` severity. The outcomes are counted on spans (see
[docs/telemetry.md](docs/telemetry.md)).

**Blocking findings.** A task a merge pass files as `blocking` holds merges into your branch, as a
failing set that holds merges does (see *Merge holds* under
[Verification steps](#verification-steps)), with a notice: `Merges held: a blocking finding from bugs-reviewer in 1a2b3c4: <title>. Its fix is
queued first.`, naming the lens that raised the first blocking finding it files and the commit reviewed. The
task goes to the front of the queue, in a batch of its own at the review's next round, so the work
waiting to merge meanwhile can't keep that batch from closing, and it lands despite the hold, with
the work stacked beneath it, while work that finishes after it waits. Its tasks count toward the
review's cap all the same. Once it lands, its batch is reviewed as any batch is: by Bugs, Tests
and the lenses that raised its findings. When that review ends, the hold lifts (`Merges resumed:
the finding from bugs-reviewer is fixed.`) unless its merge pass files another blocking task from
that lens's findings: a review that found nothing, that lens finding nothing blocking, and a merge
pass dismissing the finding or filing it as `normal` all lift it, and the waiting work lands, in
order. Another blocking task from that lens keeps the hold and becomes the next fix, first in a
batch of its own, up to `fallback_fixes` fixes in all; past that it's filed as a normal suggestion,
at the end of the review's batch, and the hold stays: `The finding from bugs-reviewer still holds
after 3 fixes; merges stay held. Release with ctrl+f or fix it yourself.` If no review by that lens
can check the fix, as when its batch is at `review_rounds`, that lens's triggers are disabled or
don't fire on a batch, that lens's task in the review doesn't complete, that lens finds something
blocking and no merge pass completes to decide it (it fails, gives up or is cancelled), or the fix
ends without landing (it gives up, or its chain of fixes runs out), the hold stays too: `The finding from
bugs-reviewer can't be checked by a review; merges stay held. Release with ctrl+f or fix it
yourself.` A blocking finding the merge pass dismisses, or files as `normal`, holds nothing, and
normal findings never hold merges. Finding holds sit beside the sets': merges wait until every hold
lifts, two blocking findings hold separately, and `ctrl+f` releases them all, the notice naming
what isn't done (`Merges resumed by hand; stress hasn't passed and the finding from bugs-reviewer
isn't fixed.`). They're kept per repository with the sets' holds, so a restart restores them. The
task list's title reads `Task list · merges held: blocking finding`, or `merges held: stress
failed, blocking finding` with a set holding too; frontends see each as a `MergeHold` whose `set`
is the lens and whose `finding` is the task's title (see [docs/protocol.md](docs/protocol.md)).
Holds need verification on, so under `--no-verify` blocking findings hold nothing.

### Roles and `.orbit/config.toml`

Every task names a **role**, the kind of agent that takes it (`coder` unless it says otherwise).
A role sets what the agent is told about its job, the skills it gets (see [Skills](#skills)),
what it may use (which of orbit's tools it may call, what it may do in its workspace and whether
it has the web), whether its claims of being done are verified, and an optional time limit. Its
model, workspace level and web access are the defaults for tasks orbit queues in that role; a task
you queue keeps its own settings. Built in, every one with web access:

| Role | Tools | Verified | Default model / workspace | Skills |
|---|---|---|---|---|
| `coder` | `get_task`, `complete_task`, `run_check`, `report_progress`, `give_up` | yes | default / `shell` | `code-style`, `security` |
| `reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `suggest_task`, `dismiss_finding` | no | default / `read` | `code-style`, `security`, `review-fit`, `review-bugs`, `review-tests`, `review-logic`, `review-security`, `review-performance`, `review-style`, `review-drift`, `review-scaling` |
| `planner` | `propose_task`, `report_progress`, `save_report`, `list_reports`, `read_report` | no | default / `read` | `code-style` |
| `experimenter` | `report_progress`, `save_report`, `list_reports`, `read_report` | no | `sonnet` / `shell` | none |
| `configurator` | `get_task`, `propose_checks`, `report_progress`, `give_up` | no | default / `read` | `python`, `cpp` |
| `fit-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding` | no | default / `read` | `code-style`, `review-fit` |
| `bugs-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding` | no | default / `read` | `code-style`, `review-bugs` |
| `tests-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding` | no | default / `read` | `code-style`, `review-tests` |
| `logic-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding` | no | default / `read` | `code-style`, `review-logic` |
| `security-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding` | no | default / `read` | `code-style`, `security`, `review-security` |
| `performance-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding` | no | default / `read` | `code-style`, `review-performance` |
| `style-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding` | no | `opus` / `read` | `code-style`, `review-style` |
| `drift-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding` | no | `opus` / `read` | `code-style`, `review-drift` |
| `scaling-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding` | no | `opus` / `read` | `code-style`, `review-scaling` |

The `reviewer` is the merge pass of each review, and the six per-commit lens reviewers its lenses
(see [Reviews](#reviews)); they share one instructions file, `lens-reviewer.md`, each looking
through its own lens skill, and only the `bugs-reviewer` and the `security-reviewer` have
`blocking_findings = true`. The `style-reviewer`, `drift-reviewer` and `scaling-reviewer` are the
super review's lenses, sharing `super-lens-reviewer.md`: each reviews the whole codebase through
its one lens, and later the fixes of the findings it raised, reporting findings for the merge pass.
They replace the `super-reviewer` of earlier versions: a project file that sets anything under
`[roles.super-reviewer]` is refused at load (`super-reviewer is now style-reviewer, drift-reviewer
and scaling-reviewer.`).

Every role also has `read_skill`, which reads the files of its agents' skills (see
[Skills](#skills)); a role's `tools.orbit` naming it is refused (`read_skill comes with every role;
leave it out of tools.`).

What a role's agents may use is its `[roles.<name>.tools]` table:

- `orbit`: the orbit tools its agents may call, the Tools column above; left out of a role of
  your own, `get_task`, `complete_task`, `report_progress` and `give_up`.
- `workspace`: what its agents may do in their workspace: `none`, `read` (the default), `write`
  or `shell` (see the levels under [How agents reach orbit](#how-agents-reach-orbit)). The
  `coder` and the `experimenter` have `shell`, every other built-in role `read`.
- `web`: whether its agents may search and fetch the web, `true` by default, as it is for every
  built-in role.
- `mcp`: the external MCP servers its agents may use, none by default, each declared in an
  `[mcp.<name>]` table (see [MCP servers](#mcp-servers)): a server's name for all its tools, or
  `{ server = "github", tools = ["get_issue", "list_issues"] }` for the tools it lists.

Each is merged across the layers on its own, as a role's other fields are, so a project can set
one and keep the rest: this keeps the reviewer's orbit tools and web access, and takes away its
workspace:

```toml
[roles.reviewer.tools]
workspace = "none"
```

The `tool_access` and the list of orbit's tools in `tools` that roles had before are refused as
the configuration loads, in the project's `.orbit/config.toml` or your `config.toml`, a line for
each showing the new form: `roles.coder.tool_access is gone; write [roles.coder.tools] workspace
= "shell", web = true.` (`off` was `workspace = "none", web = false`, `restricted` was `workspace
= "read", web = true` and `full` was `workspace = "shell", web = true`), and `roles.coder.tools
is now a table; write [roles.coder.tools] orbit = ["get_task", "complete_task"].`

#### MCP servers

A project declares the external MCP servers its roles may use in `.orbit/config.toml`, an
`[mcp.<name>]` table each, and a role's `[roles.<name>.tools]` names those its agents may use.
Orbit connects to them itself and offers the allowed tools as its own, so every runtime is held
to the same list and every call is traced (see [Proxied tools](#proxied-tools)). A server is
started by its `command`, or reached at its `url` over streamable HTTP.

```toml
[mcp.github]
command = ["github-mcp-server", "stdio"]
env = { GITHUB_TOKEN = "$GITHUB_TOKEN" }
approve = ["create_issue"]

[mcp.semgrep]
url = "http://127.0.0.1:3010/mcp"
headers = { Authorization = "Bearer ${SEMGREP_TOKEN}" }

[roles.coder.tools]
mcp = ["semgrep", { server = "github", tools = ["get_issue", "list_issues", "create_issue"] }]
```

A server's fields:

- `command`, the program that starts it and its arguments, as a list, or `url`, the HTTP or
  HTTPS URL of one already running: exactly one of them. A `url` is `https`, or plain `http` only
  to this machine (`localhost` or a loopback address such as `127.0.0.1`), so credentials never
  cross the network in the clear.
- `env`: its environment variables, a table.
- `headers`: the HTTP headers sent with every request to it, a table; only with `url`.
- `shared`: whether the agents share one connection to it, rather than each having its own;
  `true` by default.
- `idle_minutes`: how long a connection it's idle on is kept, `10` by default.
- `timeout_seconds`: how long a call to one of its tools may take, `300` by default.
- `approve`: which of its tools' calls wait for your approval: none (`false`, the default), all
  (`true`), or those a list names (see [Approving calls](#approving-calls)).

A value in `env` or `headers` may reference a variable as `$NAME` or `${NAME}`, which orbit fills
in from its own environment when it starts or connects to the server, else from
`credentials.toml` in the config directory; text without a reference is passed as it is. So the
file names a secret rather than holding its value.

`credentials.toml` is a flat table of strings, one per variable:

```toml
GITHUB_TOKEN = "ghp_..."
SEMGREP_TOKEN = "..."
```

A variable set in orbit's environment wins over the file, which is read only for a variable the
environment doesn't set. Orbit reads the file afresh each time it starts or connects to a server
that needs it, so an edit applies to the next start without restarting orbit, keeps nothing of it
past that start, and puts its values in no log, span or agent's environment. The file must be
readable and writable by you alone (`chmod 600`), in a directory others can't write to; a missing
file is no error, whoever can write to its directory. A file your group or others can read or write is refused, and nothing is read
from it (`/home/you/.config/orbit/credentials.toml must be private: chmod 600 it.`), as is one
that isn't valid TOML, naming the file and the line, or that holds a value that isn't a string,
naming its key. A refused file fails the start of each server needing a variable the environment
doesn't set, saying both why (`MCP server github failed: GITHUB_TOKEN isn't set in orbit's
environment or credentials.toml. /home/you/.config/orbit/credentials.toml must be private: chmod
600 it.`), with a notice to the workspace once per failure streak, like other server failures.

A server's name is a plain name of at most 64 letters, digits, `-` and `_`, without `__`, which
parts a server's name from its tools' in the names agents see, not ending in `_`, which would blur
where that `__` is, and isn't the name of one of orbit's tools. Anything else is refused as the configuration loads, naming the server and the file: a
name that breaks those rules (`mcp.get_task: get_task is one of orbit's tools; give the server
another name`), both `command` and `url` or neither (`mcp.github: a server has either a command
or a url`), plain `http` to another machine (`mcp.semgrep: url must use https unless it's on
this machine.`), `headers` with a `command`, or a field a server doesn't have. So is a role naming a
server that isn't declared (`roles.coder.tools.mcp: nope isn't a declared MCP server; the declared
ones are github, semgrep.`), the same server twice, or an empty `tools` list. A tool `approve`
lists must be one some role allowing the server can call: when every role allowing it lists its
tools and none lists that one, it's refused (`mcp.github.approve: create_issue isn't a tool any
role allowing github lists; they list get_issue.`).

`tools.mcp` is merged across the layers as one field, as a role's others are. Your `config.toml`
may set a declared server's `command`, `url`, `env` and `headers` for your machine (see
[Your machine's model, effort and runtime](#your-machines-model-effort-and-runtime)). Orbit reads
the servers as it opens the workspace, so a change takes effect the next time it opens, as the
rest of the configuration does.

#### Proxied tools

An agent's tool list, from orbit's MCP server, holds orbit's tools for its role, none of the
others, and then each tool its role allows from the servers it names, by the name
`<server>__<tool>`, with the server's own description and input schema. A tool name may have
only letters, digits, `.`, `_` and `-`, at most 128 characters in all, so a server's tool named
otherwise is offered with each other character turned into `_` (`get issue!` becomes
`github__get_issue_`), and a name too long is cut and ends in a short hash of the whole. So does
a name that had characters replaced and is then the same as another of the server's tools'
(`get issue` beside `get_issue` is offered as `github__get_issue-` and eight hex digits, while
`get_issue` keeps `github__get_issue`), so each name stands for one tool. A call to it goes to
the server by its own name. A call to a proxied tool the agent's role doesn't
allow, or to one of orbit's tools it lacks, is refused (`roles.coder doesn't allow
github__create_issue.`), and the refusal is recorded on the agent's span. A role without `mcp`
sees orbit's tools for its role, and nothing is connected to for it.

Orbit connects to a server the first time an agent's tool list or call needs it, keeps the tools
it offers for as long as the connection lasts, and closes the connection once it has gone
`idle_minutes` without calls; the next call connects again. A `shared` server has one connection
for the workspace, started in a neutral directory of its own in the state directory
(`mcp/<workspace id>/<server>`), so no agent's server edits your checkout. With `shared = false`,
each agent gets its own, started in the agent's own workspace directory, and stopped when the
agent's run ends. A server started by a `command` is a process of orbit's, given only `PATH` and
`HOME` from orbit's environment and then its `env`, its `$NAME` and `${NAME}` references filled
in from orbit's environment, else `credentials.toml`, as it starts; a variable that isn't set fails the start
(`GITHUB_TOKEN isn't set in orbit's environment or credentials.toml.`). A server at a `url` is
reached over streamable HTTP and sent its `headers` with every request, their references filled
in the same way as orbit connects, a variable that isn't set failing the connection with the same
message. Agents never see these values, and orbit puts them in no log or span. Connecting, and a
call, waits at most the server's `timeout_seconds`.

On first connecting to a server, orbit gives a notice for each tool a role's list names that the
server doesn't offer (`github offers no tool create_isue, which roles.coder.tools.mcp names.`);
agents never see that tool. A server that fails to start, crashes, doesn't answer in time,
drops the connection or sends a reply orbit can't read fails the call with the reason, and its
connection is dropped, so the next call starts it afresh. So does a server at a `url` that refuses the connection, fails the TLS
handshake or answers with an HTTP error status; one answering 401 or 403 says so (`MCP server
semgrep refused orbit's credentials (HTTP 401).`). The first failure gives a notice (`MCP server github failed: it exited
with status 1. Agents' calls to it return errors until it starts.`), and the failures after it
none, until a call it answers ends the streak. When an agent's run ends, its calls in flight are
cancelled; when the workspace closes or orbit exits, every connection is closed, the servers
orbit started are stopped (terminated, then killed), and the calls in flight are answered with
an error. If listing the proxied tools fails unexpectedly, orbit reports the error and the agent
still gets its orbit tools, with none proxied.

#### Approving calls

A call to a tool whose server has `approve = true`, or whose name is in the server's `approve`
list, is held before it goes to the server, and every frontend viewing the session asks, in the
same modal as consultations past their limit (and queued with them): `The coder wants to call
github__create_issue with {"title": "Flaky test"}.`, its arguments as JSON, each long value cut
short, with **a** Allow and **d** Deny. Allowed, the call goes to the server and the agent gets
its answer as usual; denied, the agent is told `The user declined github__create_issue.` and the
server never sees the call. The first answer from any frontend applies and closes the others';
a read-only view of another session shows nothing to decide. A call held for an hour with no
frontend connected expires, declined, with the same answer to the agent. When the agent's run
ends, or you cancel the agent, while its call is held, the call is withdrawn and answered, and
the question closes; leaving the session, or orbit closing, declines every call held. Each held
call's `orbit.mcp.call` span records how it was settled and how long it waited (see
[docs/telemetry.md](docs/telemetry.md)). Calls to a server's other tools are never held.

The `experimenter` is a conversational role the planner consults (see `consults` below) and you
can talk to on its own tab: it runs what it's asked to learn, such as how a library behaves, in a
throwaway `copy` of the project that's never merged, with the network and packages it needs, and
answers with what it observed; it saves a report when a finding will matter later. Its turns run
in its own `experimenter` lane, for at most 30 minutes each. Rather than asking you to run code
and paste the output, the planner asks the experimenter and carries on meanwhile, asking you only
about your own machine or accounts.

The built-in roles are data shipped with the package in
[`src/orbit/agent/external/instructions/`](src/orbit/agent/external/instructions/) and read when
orbit starts: `roles.toml` has a `[roles.<name>]` table for each, with the fields above, and its
`instructions` name the Markdown file beside it that the role is told (for example `coder.md`). A
project can still replace a role's instructions with `instructions` in `.orbit/config.toml`: one
line ending in `.md` is the path of a Markdown file under `.orbit/` whose text the role is told
(`instructions = "roles/coder.md"` reads `.orbit/roles/coder.md`), and anything else is the text
itself. Only a file a role's `instructions` names is read, so a `.orbit/roles/reviewer.md` that
none names changes nothing; one that's missing or can't be read is refused, naming the file and
the role. `orbit init --roles` copies the built-in instructions there for you to start from (see
[Starting from the reference config](#starting-from-the-reference-config)).

A role also says which lane runs it, where it works, whether you talk to it, whether its work
merges, whether it's enabled, whether it may report blocking findings, how hard its agents think
and what they run on:

- `lane`: the lane that runs the role's agents, a plain name of letters, digits, `-` and `_`. Each
  lane of the enabled roles that aren't conversational runs the next task on the task list whose
  role is in it, beside the others: one at a time, but for the review lane, which runs up to
  `review_slots` at once (see [Reviews](#reviews)). The lane whose roles merge (`work` for the
  built-in roles; `work` too if none does) runs its tasks when you press `ctrl+r`, and `ctrl+s`
  holds it. Every other lane, such as `review`, starts a task as soon as one is queued for it
  (added, accepted or edited), and `ctrl+r` runs what waits there too; `c` on one of its agents
  in the agents pane stops just that agent's task, the protocol's `CancelTurn` for the lane stops
  every task running in it, and either way the lane goes on with the tasks still waiting. While the work lane waits out a runtime's usage limit or outage, no lane starts a
  task whose role runs on that runtime; each runs its tasks on other runtimes meanwhile, and the
  ones it skipped once the pause ends or `ctrl+s` cancels its wait (see **Pauses per runtime**
  under [Tasks](#tasks)). Each lane shows in the
  Snapshot's `busy`, by name. On the task list, each task is tagged with its role, then its lane
  when that isn't `work`, and `L` narrows the list to each lane in turn (see [Tasks](#tasks)). Orbit's reviews
  run in one lane, the one the enabled review roles (the lens reviewers, per-commit and the super
  review's, and the `reviewer`) share, so the config is refused, naming them and their lanes, if
  they're in different lanes, the merging lane included; a disabled one can be in any lane. With
  the `reviewer` disabled, reviews run in the first enabled lens reviewer's lane, the per-commit
  ones first.
- `workspace`: where its agent works, in whichever lane runs it: `worktree` (the coder's separate
  worktree, readied for each task as
  [Where tasks run, and how their work lands](#where-tasks-run-and-how-their-work-lands) says),
  `snapshot` (a fresh read-only snapshot of the base commit under `.git/orbit`, made for each run
  and dropped after it), `checkout` (your checkout, read in place), `none` (a new, empty
  temporary directory, `orbit-agent-…` in the system's temporary directory, made for each run and
  removed after it, however the run ends) or `copy` (a writable copy of the base commit under
  `.git/orbit/copies`, with the project's `setup` run in it; outside a git repository, or with
  `--no-worktree`, a copy of the workspace's directory, without `.orbit/` and `.git/`, under
  `copies/<workspace id>` in orbit's state directory, set up there; never your checkout, and it
  never merges). A task in a `copy` role gets a fresh copy for each run, removed after it. A
  conversational role's copy is made at its conversation's first turn, reused by the turns after
  it and recorded in the session, so it survives switching sessions and restarting orbit; it's
  removed when you reset the conversation (ctrl+n), or once its role's `copy_ttl_hours` have
  passed since the conversation's last turn, checked as orbit starts, for every saved session's
  copies, along with copy folders no session records, and every hour while it runs; the next turn
  makes a new one. Only work done in the worktree can land: a task in
  another workspace commits nothing, even in the work lane. A temporary directory that can't be
  made ends the task in error before an agent starts (`Couldn't make a temporary directory: …`).
  Orbit's own reviews of the commits that land still run in a snapshot of the last commit they
  review, whatever the reviewers' `workspace`; a `reviewer` task you add works in its role's. A
  conversational role's run, the planner's included, is its whole conversation: its snapshot or
  directory is made on its first turn and kept for the turns after, as Claude Code resumes a
  conversation only from the directory it ran in, until the conversation ends with the session or
  a reset; a turn whose temporary directory can't be made ends in error, and the next tries
  again. Outside a git repository, or with `--no-worktree`, `worktree` and `snapshot` work in
  place. Tasks in a role with `workspace = "worktree"` count toward `max_coders` (see Taking turns
  under [Serving the control plane](#serving-the-control-plane)).
- `conversation`: whether you talk to it, as you do the planner, rather than it taking tasks.
  Each enabled conversational role has a seat of its own: its own conversation, which the session
  saves and carries on when you open it again, unless the role now runs on another runtime (see
  [Planning with the planner](#planning-with-the-planner)), and which resetting it ends alone; its own model,
  workspace level, web access and effort, saved with the session; and its turns in its own lane, so it answers
  while the planner does. Conversational roles that share a lane take turns in it: a message to
  one while another there answers is refused, naming the one answering (`The planner is already
  answering.`), and the lane shows busy until no turn in it runs; on its tab, `enter` then says
  the one answering is busy (`Architect is busy`), or the role shown is, when the TUI doesn't
  know who answers, as when it opens a session mid-turn. It's listed as conversational
  in the Catalog, and its lane in the Catalog's lanes and the Snapshot's `busy`. Each other conversational role has a pinned tab after the built-in roles':
  `ctrl+t` goes to the planner's
  tab, then each other conversational role's in turn, then back to the tab you were on. On a
  conversational role's tab, the prompt talks to that role, `ctrl+x` stops
  its turn, `ctrl+n` resets it (its role isn't read again, unlike the planner's), and `ctrl+o`,
  `ctrl+l` and `ctrl+y` pick its settings. The protocol's `SendMessage`, `ResetConversation`,
  `CancelTurn` and `UpdateSettings` reach it too (see [docs/protocol.md](docs/protocol.md)).
- `merge`: whether its finished work is committed and merged.
- `enabled`: whether it runs at all. A disabled role is left out of the Catalog's agents, and its
  lane out of the Catalog's lanes and the Snapshot's `busy` unless an enabled role shares it. A
  disabled lens reviewer's trigger queues nothing, so the review waits only for the lenses
  queued; reviews of the work that lands are queued only while some enabled trigger guarded by
  `review-rounds` can fire, so with every lens reviewer disabled (and no trigger of your own)
  none is. A disabled `reviewer` queues no merge pass, and a disabled super-review lens is left
  out of each super review, which queues the others; with all three disabled there are no super
  reviews, however many commits land, and the `super-review` trigger leaves the Catalog, hiding
  `ctrl+g`, as a disabled `configurator` does `configure-checks` and `ctrl+e`, and firing either
  is then refused as an unknown trigger. A message to a disabled
  `planner`, or resetting its
  conversation, is refused (`planner is disabled in this project's configuration.`), as are adding
  a task in a disabled role, editing one into it or accepting a draft in it, naming the role, and
  `ctrl+r` while a task in one is still to run. Nothing runs such a task, which stays on the task list until you edit or
  remove it, and a failing startup check adds no draft while the `coder` is disabled. Nor can
  agents add coder tasks then: a reviewer's `suggest_task` and a conversational role's
  `propose_task` get an error reply naming the `coder` as disabled, adding nothing to the task
  list or the review's batch. A disabled `planner`'s settings can still be picked with `ctrl+o`,
  `ctrl+l` and `ctrl+y`, as new tasks start with its model, workspace level and web access.
- `blocking_findings`: whether its agents may report a finding as `blocking` with
  `report_finding` (see [Reviews](#reviews)); left out, they may report only `normal` ones.
- `effort`: how hard its agents think: `low`, `medium`, `high`, `xhigh` or `max`, the levels
  `claude --help` lists; any other value is refused, listing those. Left out, the effort your `config.toml`'s `[roles.<name>]` or `[roles]`
  sets, if it sets one (see [Your machine's model, effort and runtime](#your-machines-model-effort-and-runtime)), else the CLI's default.
  Like its model, workspace level and web access, it's the default for tasks orbit queues in the role, and what
  the task editor fills in when you pick the role, and is saved with them and the session. An agent runs with its task's effort, or for a conversational
  role its session's, and otherwise with its role's, passed to the CLI as `--effort`; with none,
  no flag is passed and the CLI's default applies. A model on Kiro may ignore it, which the
  conversation notes (see [Running agents on Kiro](#running-agents-on-kiro)). `CLAUDE_CODE_EFFORT_LEVEL` is removed from
  every agent's environment, so one set where orbit runs never overrides orbit's setting or the
  CLI's default.
- `runtime`: the runtime its agents run on. This version of orbit knows two: `claude` (Claude
  Code, the `claude` CLI), which every role runs on unless it says otherwise, and `kiro` (Kiro,
  the `kiro-cli` CLI; see [Running agents on Kiro](#running-agents-on-kiro)); any other value is
  refused, naming the role: `roles.coder.runtime = "nope": this version of orbit knows the
  runtimes claude, kiro.`. Your `config.toml` can set it for every role or for one (see
  [Your machine's model, effort and runtime](#your-machines-model-effort-and-runtime)), and
  `--runtime NAME` on `orbit chat` or `orbit serve` sets it for a run. Orbit starts agents only on
  the runtimes its enabled roles run on, once it finds each one's executable on your `PATH`; one
  that's missing stops `orbit chat` with status 2 before anything runs, naming the roles, the
  runtime and what to install (`Roles planner, coder, reviewer, configurator use
  the runtime claude, but claude isn't on PATH. Install Claude Code, or set those roles' runtime
  to one you have.`), and makes a workspace `orbit serve` can't open. The Catalog lists each
  role's `runtime`, and telemetry's `orbit.runtime` is it. Each runtime says what it can do:
  carry a conversation on (resume), report what its agents' turns cost (usage), give its agents
  web access, and which workspace levels and levels of `effort` it takes; Claude Code and Kiro can
  do all of it, at every level.
  Each runtime also takes its own models (see [Models and their aliases](#models-and-their-aliases)).
  An enabled role asking for more than its runtime can do is refused as the configuration
  loads, before anything runs, naming the role, the runtime, what it asks for and what the
  runtime takes. For a runtime `lite` that took only the workspace level `read`, no effort and
  couldn't resume, that's a workspace level its `tools.workspace` asks for that it doesn't take
  (`roles.coder asks for workspace_level "shell", but its runtime lite accepts only
  workspace_level "read".`), web access, for a runtime without it (`roles.reviewer asks for web =
  true, but its runtime lite doesn't support web access.`), an `effort`
  it doesn't take, the role's own or the one your `config.toml` sets for every role
  (`roles.reviewer asks for effort "max", but its runtime lite accepts no effort setting.`, or,
  for a runtime taking some, listing those), and `conversation = true` (`roles.planner asks for
  conversation = true, but its runtime lite doesn't support resume.`). A runtime that doesn't
  report usage is fine: its agents' turns report none, and the task list shows `usage unknown`
  on their tasks' rows rather than what they spent. A runtime's usage limit or API outage pauses
  only its own tasks, and the work lane, which keeps its order (see **Pauses per runtime** under
  [Tasks](#tasks)). A session saves each conversational role's
  conversation with the runtime it ran on, as only that runtime can carry it on: once the role
  runs on another runtime, the session still opens, but messages to the role are refused until
  you reset its conversation (see [Planning with the planner](#planning-with-the-planner)).
- `consults`: the other conversational roles a conversational role may consult, by name;
  none by default, but the built-in `planner` consults the `experimenter`. A disabled role is left out of others' consults
  (so disabling the `experimenter` alone just takes it out), and a disabled role's own consults
  aren't checked. It's refused on a role that isn't conversational, naming a role that isn't
  another conversational role, and in a cycle (`architect` consulting the `planner` while
  the `planner` consults `architect`), naming the roles. A role with `consults` gets the orbit
  tool `consult(role, message)`, which returns at once (`Asked the experimenter (consultation
  1); its reply will arrive as a message.`); the consultation waits in the consulted role's line,
  in order with your own messages to it, and runs as one of its turns. That turn's last message
  is the reply: it reaches the asking role as a message (`Experimenter's reply to '<first line>'
  (consultation 1):` and the reply), starting its turn at once if it's idle, or after its turn
  and any message of yours waiting for it, several replies waiting together in one turn. The
  asking role always hears back: a consultation that can't reply reaches it the same way as
  `The experimenter's consultation '<first line>' was interrupted: <why>.`, `<why>` being `it was
  cancelled` (ctrl+x on the consulted role's tab), `it failed: <error>`, `Claude's usage limit
  was reached` or `Claude's API wasn't answering` (naming the role's runtime), `the session was
  switched` or `orbit restarted`. Consultations pending are saved with the session, and those
  a switch or orbit stopping interrupted are answered so when the session opens again. A
  message you send to a role busy with a consultation or a reply, or with one waiting, waits its
  turn too, rather than being refused. The asking role's tab (and All) shows each consultation:
  `→ Asked Experimenter: <first line>` once asked, ending in ` (2nd in line)` while it waits
  behind others, updated in place as it moves up; then, once answered, `↩ Experimenter's reply
  to '<first line>' · N lines` with the reply's first three lines, where enter opens the whole
  reply in the detail pane, or, for one interrupted, the line `↩ Experimenter's consultation
  '<first line>' was interrupted: <why>`. The consulted role's own tab shows its turn like any
  other.
- `consult_limit_per_hour`: how many consultations it may start in a rolling hour, 6 by default;
  0 means no limit, and a negative number is refused. Past it, a consultation is held and every
  frontend viewing the session asks: `The planner wants to ask the experimenter: '<first line>'.
  It has asked 6 times this hour.`, with **a** Allow, **h** Allow for the rest of the hour (the
  role then consults freely for an hour from your approval, and its other consultations held
  start too, closing their questions) and **d** Deny. The first answer from
  any frontend applies and closes the others'. A denied consultation reaches the asker as
  interrupted (`you declined it`); one held for an hour with no frontend connected expires the
  same way (`it expired waiting for approval`).
- `copy_ttl_hours`: how long, in hours, a conversational role working in a `copy` keeps its copy
  after its conversation's last turn, 24 by default; it must be a number more than 0
  and at most 23,999,999,999 (the hours a timedelta holds).
- `skills`: the skills its agents get, by name, orbit's own or the project's in `.orbit/skills/`
  (see [Skills](#skills)); none by default, but the built-in roles get those in the table above.
  A project's list replaces a built-in role's whole, so `[roles.reviewer] skills = ["code-style"]`
  gives the reviewer just `code-style`, and `skills = []` none. Every skill a role names must be
  one, whether the role is built in, yours or the project's, enabled or not: a name that isn't
  stops the workspace from opening with a configuration error naming the file that set the list,
  the project's `.orbit/config.toml` or your user config, the role and the name, and listing the
  skills (`roles.coder.skills names pyton, which isn't a skill; the skills are application,
  code-style, …`).

In the TUI, the task editor's **Role** field picks a task's role among the roles enabled in the
session's workspace that aren't conversational, each shown with its lane (`Coder · work`) and a
personal role marked `personal` (`helper · helper · personal`), and fills in the role's model,
workspace level, web access and effort as that workspace configures them; its **Effort** field sets the task's own effort, or leaves it unset for the
role's (see [Tasks](#tasks)). `ctrl+y` picks the effort of the conversational role whose tab is
shown, or the planner's elsewhere, as `ctrl+o` and `ctrl+l` pick its model and workspace level.

The `coder` works in lane `work` in a `worktree` and merges; the `configurator` works in `work` in
a `worktree` and doesn't merge; the `reviewer` and the lens reviewers work in `review` on a
`snapshot`; the `planner` works in `planner` in your `checkout`, in conversation; all are enabled
and run on `claude`, and none sets an effort.
A role whose fields don't go together is refused, naming the role and the rule: `merge = true`
needs `workspace = "worktree"` and `verify = true`; `verify = true` needs `merge = true`, as checked
work that doesn't merge would vanish once put aside; `workspace = "checkout"` can't have
the workspace level `write` or `shell` in its `tools.workspace`, as the agent could
edit your tree (`workspace = "checkout" can't have the workspace level "shell"`); `conversation = true` needs
`get_task` left out of its `tools.orbit`, `merge = false`, `verify = false` and a
workspace other than `worktree`; and no role that isn't conversational may share a conversational
role's lane; a role that isn't conversational needs `get_task` in its `tools.orbit` to fetch its task.
There's one worktree, so every enabled role with `workspace = "worktree"` must share
one lane, or the config is refused, naming the roles and their lanes.

An agent calling a tool its role doesn't have gets an error reply (the CLI only allows its role's
tools, too, and orbit's others are disallowed so the agent doesn't see them); an agent still
working when its role's time runs out is stopped and the task fails. The planner's limit applies to
each of its turns: one that runs out of time is stopped and ends in error, and the next prompt
carries on the conversation.

A project can change these, orbit's limits, its verification steps (see
[Verification steps](#verification-steps)) and its worktree setup (see
[Where tasks run, and how their work lands](#where-tasks-run-and-how-their-work-lands)), in
`.orbit/config.toml`. A role it names that's built in keeps the fields it doesn't set; any other
name adds a role, which must set `instructions` and otherwise gets `get_task`, `complete_task`,
`report_progress` and `give_up` as its orbit tools, the workspace level `read` with web access, the default model, its
claims verified, no time limit, the coder's lane `work`, `worktree`, no conversation and
enabled, no effort, the runtime `claude` and no skills. A role that doesn't set `merge` merges if it can, being verified and in a
worktree, and a built-in role whose `verify` or `workspace` the file changes without setting
`merge` follows the same rule, so `[roles.coder] verify = false` alone stops the coder merging. One
in another workspace must set `verify = false`, and one with `verify = false` doesn't merge, and
can't be made to. Every other field is optional. A role's name is a plain name of letters, digits,
`-` and `_`, as a lane's is, since `orbit config show` keys a role's settings by it between dots
(`roles.qa-lead.model`): one that isn't, such as `[roles."qa.lead"]`, is refused, naming its key
and the file (`roles.qa.lead: a role's name is a plain name: letters, digits, - and _`).

Every setting a project can change, with its default and what it does, is in orbit's reference
config, [`reference/config.toml`](src/orbit/agent/external/reference/config.toml), shipped with
orbit and generated from its own settings, roles and triggers, so it keeps up with them. `orbit init` writes
it to `.orbit/config.toml`, every setting commented out at its default for you to uncomment what
you change; `--update` adds the settings an older file doesn't mention, never changing a line of
it; `--force` replaces the file, keeping the old one as a numbered backup (`config.toml.bak.1`,
`.bak.2`, …); and `--roles` copies the built-in roles' instructions to `.orbit/roles/` with the
line, commented out, that switches each role to its copy (see
[Starting from the reference config](#starting-from-the-reference-config)). Its last sections, for
a later version of orbit, are commented out and refused while uncommented (see below). Orbit's
own [`.orbit/config.toml`](.orbit/config.toml) is the worked example: the reference with orbit's
six verification steps and its setup filled in, under its own comments on why.

`orbit chat` reads `.orbit/config.toml` at startup, and `orbit serve` at startup and as a frontend
adds a workspace; each refuses an invalid one, naming each problem by its key, with list entries
counted from 1 as in `orbit config show` (for example
`roles.coder.tools.workspace: Input should be 'none', 'read', 'write' or 'shell'`, or
`verification.steps.1.command: Field required` for a first step without a command). The
settings of a later version of orbit, which the reference config shows commented out, are
refused while uncommented, naming the first: a `[models.<name>]` table, as in `[models.local]
isn't supported by this version of orbit yet; it's in the reference config for a later version.
Leave it commented out.`

#### Your machine's model, effort and runtime

Which models, how much effort and which runtimes a machine can run is yours to say, not each
project's: the `[roles]` table in your `config.toml` in the config directory (see
[Where orbit keeps things](#where-orbit-keeps-things)) sets `model`, `effort` and `runtime` for
every role, and a `[roles.<name>]` table sets them for one role, in every repository orbit runs
in:

```toml
[roles]
model = "haiku"     # every role's model
effort = "low"      # every role's effort
runtime = "claude"  # every role's runtime

[roles.planner]
model = "opus"      # the planner's
```

Each of a role's fields comes from the most specific place that sets it: the project's
`.orbit/config.toml` for that role, then your `[roles.<name>]`, then your `[roles]`, then the
roles shipped with orbit, then orbit's defaults. So above, every role runs on `haiku`, the
super-review lenses' `opus` from the package included, unless the project sets a role's model; the
planner runs on `opus` unless the project sets the planner's; and a project's
`[roles.planner] model = "sonnet"` wins over both. Without a `[roles]` table, roles are just the
project's over orbit's. A `[roles.<name>]` table that sets only `model`, `effort` and `runtime`
for a role neither orbit nor the project has changes nothing; one that sets any other field
defines a personal role (see [Your personal roles](#your-personal-roles)).

A run's `--runtime NAME`, on `orbit chat` or `orbit serve`, is the runtime of every role that
doesn't name its own, in the project's `.orbit/config.toml` or in a `[roles.<name>]` of yours:
it wins over orbit's `claude` and your `[roles]` `runtime`, but a role's own runtime wins over it,
so a project that puts one role on a runtime keeps it there. A name this version of orbit doesn't
know stops it with status 2, naming those it does (`--runtime nope: this version of orbit knows
the runtimes claude, kiro.`). `orbit chat` joining an `orbit serve` refuses it, as the server's runs
take their runtime from `orbit serve`'s.

Only `model`, `effort` and `runtime` of orbit's own roles belong to your machine: any other field
of one, such as `[roles.coder] verify = false`, is refused, naming the file, the key and that it
belongs in the project's `.orbit/config.toml`, so your machine can't turn off a project's
verification; so is any other field in `[roles]` itself. `effort` takes the levels a role's does,
and any other value is refused, listing them; `runtime` takes the runtimes this version of orbit
knows, and any other is refused, naming the key (`roles.runtime = "nope": this version of orbit
knows the runtimes claude, kiro.`). A `[roles.<name>]` table names its role as a project's does, with
a plain name of letters, digits, `-` and `_`, and one that doesn't is refused, naming the file and
the key. `[[skills]]` and `[triggers.<name>]` belong in the project's `.orbit/config.toml` too,
and are refused as a role's field is (see [Skills](#skills) and [Triggers](#triggers)).

An MCP server the project declares (see [MCP servers](#mcp-servers)) may be pointed at your
machine's copy: an `[mcp.<name>]` table in your `config.toml` sets its `command`, `url`, `env`
and `headers`, each replacing the project's value; setting `command` or `url` replaces how the
server is reached, so the project's other one is dropped, and setting `command` drops the
project's `headers` too, as only a `url` takes them:

```toml
[mcp.github]
command = ["/opt/bin/github-mcp", "stdio"]
```

It sets nothing else of a server: any other field is refused, naming it and that it belongs in
the project's `.orbit/config.toml`. Nor can it add a server: one the project doesn't declare is
refused (`mcp.other: the user config can't add servers; declare it in .orbit/config.toml.`), after
your `config.toml`'s path. A personal role naming a server the project doesn't declare is refused
the same way, naming the role. `orbit chat` reads
your `config.toml`'s roles as it opens its workspace, and `orbit serve`, with the config directory
of the account it runs as, as it opens each workspace it serves; both read them again, with the
project's, when the planner is reset. An invalid one is refused as an invalid
`.orbit/config.toml` is: it stops `orbit chat` with status 2, and a workspace `orbit serve` can't
open.

#### Models and their aliases

A model is an alias or a full id, and which names are which is up to the role's runtime. Each
runtime has a table of aliases, each resolving to the id its agents are given: orbit ships
them in `runtimes.toml`, beside the built-in roles' `roles.toml`: Claude's pass `fable`, `opus`,
`sonnet` and `haiku` through as they are, for Claude Code to resolve to the latest model of each
family, and Kiro's are `auto`, `sonnet` (`claude-sonnet-4.5`) and `haiku` (`claude-haiku-4.5`).
Your `config.toml` adds aliases, or changes what one resolves to, in a
`[runtimes.<name>.models]` table for a runtime this version of orbit knows:

```toml
[runtimes.claude.models]
fast = "claude-haiku-5-5"  # a new alias
opus = "claude-opus-5-5"   # opus pinned to one model
```

Any other name is a full id if its runtime says it looks like one: on Claude, one starting with
`claude-`, such as `claude-sonnet-5-5`, is given to Claude Code as it is; on Kiro, one of
lowercase letters, digits, dots and dashes with at least one dash, such as `glm-5`. A role's
`model`, the
project's or the one your `[roles]` or `[roles.<name>]` sets, must be an alias or a full id its
runtime takes, or the configuration is refused as it loads, naming the role, the model and the
aliases: `roles.reviewer.model = "sonet": the runtime claude takes the aliases fable, opus,
sonnet, haiku or a full id starting with "claude-".`, after the path of the file that sets it;
when your `config.toml` sets the role's runtime and the project doesn't set its model, your
`config.toml` is named, as it is when a role asks for what a runtime it sets can't do in a field
the project doesn't set (the project file is named for the fields it sets); a run's `--runtime` stands in for your `[roles] runtime`, so
refusals of roles running on it name your `config.toml` followed by ` with --runtime <name>`, and
your `config.toml`'s other errors name it alone;
your all-roles `[roles] model` is named once, as `roles.model`. A `[runtimes.<name>]` table for a runtime
this version of orbit doesn't know is refused, naming it (`runtimes.nope: this version of orbit
knows the runtimes claude, kiro.`), as is one setting anything but `models`. `[runtimes]` is yours
alone: a project's `.orbit/config.toml` setting it is refused (`runtimes: Extra inputs are not
permitted`).

The model pickers, `ctrl+o` and the task editor's **Model**, offer `default`, then the aliases of
the runtime's models, in order, each with the id it resolves to muted beside it when that's
another, as in `fast  claude-haiku-5-5`. A task you add or edit, or a conversational role's
settings, with a model its role's runtime doesn't take is refused, naming the aliases
(`coder's model "sonet" doesn't resolve: the runtime claude takes the aliases fable, opus, sonnet,
haiku or a full id starting with "claude-".`). An agent is launched with the id its model
resolves to, so with the table above a task on `fast` runs Claude Code with `--model
claude-haiku-5-5`. A model that no longer resolves, such as a task's saved with an alias you've
since taken out of your `config.toml`, or one `--model` gives, fails the agent's run as it starts,
saying why. `--model` takes an alias or a full id, and its help lists Claude's aliases.

orbit reads the alias tables once, as it opens the workspace, and keeps them until it restarts:
resetting the planner rereads your `config.toml`, aliases included, and refuses a model the tables
as they are now don't resolve, such as an alias you've taken out since; and the reread model must
also be one the tables orbit opened with resolve, so one they don't, such as an alias you've added
since, keeps the planner's role too, naming the model and the aliases.

#### Your personal roles

Roles of your own go with you to every repository: a `[roles.<name>]` table in your
`config.toml` naming a role orbit doesn't ship, and setting more than its `model`, `effort` and
`runtime`, defines a **personal role**, available in every workspace orbit opens with that config directory.
It may set every field a role in `.orbit/config.toml` may, and is held to the same rules: like a
role a project adds, it must set `instructions` and gets the same defaults for the rest (the
coder's lane `work`, `worktree` and so on), and your `[roles]` `model`, `effort` and `runtime`
apply beneath its own. Its `instructions` naming a Markdown file are read from the config directory:

```toml
[roles.helper]
instructions = "roles/helper.md"  # the text of roles/helper.md in the config directory
lane = "helper"
workspace = "snapshot"
merge = false
verify = false
```

A personal role is checked with the rest of the workspace's roles, too: one that breaks a rule
across roles that the others keep, such as `workspace = "worktree"` in a lane of its own beside
the coder's, or a task role in the planner's lane, is refused naming your `config.toml`, as an
invalid one of its own is (a missing instructions file names both files and the role). The
Catalog marks it `personal`, and the task editor's **Role** picker shows it as
`<label> · <lane> · personal`.

A project's `.orbit/config.toml` can always define a role of the same name: the project's
replaces yours entirely, none of your role's fields carrying over (your `[roles]` `model`,
`effort` and `runtime` still apply beneath it, as to any of the project's roles), and the workspace's startup
notices say so: `The project's role helper replaces your personal role of that name.`

### Triggers

A **trigger** turns an event into a task for a role, or into a run of checks: the task checks, or
a named set of verification steps.
Orbit ships triggers that describe what it does, and a project changes them, or adds its own,
with `[triggers.<name>]` tables in `.orbit/config.toml`. A task's work landing fires the
`task_landed` triggers and counts toward the `commits` ones, and a task finishing, however it
ended, fires the `task_finished` ones, so the lens reviews' triggers (`fit-review` and the rest),
`merge-pass`, `super-review` and `super-merge-pass` start the reviews, their merge passes and the
super reviews
[Reviews](#reviews) describes, and a project's own triggers on those
events queue their tasks. Orbit opening a workspace fires the `session_started` triggers, once,
not as you switch sessions, nor while another orbit owns the repository: `startup-check` runs the
[startup check](#verification-steps), and the step it fails fires the `startup_check_failed`
triggers, whose `startup-fix` adds the draft fixing it; with verification on and no steps,
`set-up-verification` queues the configurator's task first and runs it, as a confirmed `ctrl+e`
does, which fires `configure-checks` by hand, unless one is queued or running already, as the
session was saved with it, which runs instead (see [Verification steps](#verification-steps)).
Once those have fired, the `schedule` triggers fire on their `cron`, as long as the workspace is
open (below).
`task_landed` and `task_finished` are
the work lane's tasks' (a review's end isn't one), landings count toward the `commits` triggers
only while reviews are on, as the review lane counts them, and a trigger with
`checks = "task-checks"` fires only on `session_started`, as the startup check; one naming a set
fires on any event, and runs that set (see [Verification steps](#verification-steps)). This one
runs the set `mutation` after every second landing:

```toml
[triggers.mutation]
on = "commits"
every = 2
checks = "mutation"
```

No shipped trigger listens on `set_finished`; the configurator proposes such triggers as
reports (see [Setting up verification](#setting-up-verification)). This one hands a failing
`mutation` run to the
`tests-reviewer`, whose findings go through the merge pass as a set report (see
[Reviews](#reviews)), in place of the notice:

```toml
[triggers.mutation-report]
on = "set_finished"
role = "tests-reviewer"
when = { set = "mutation", status = "failed" }
prompt = """
Mutation testing failed at {commit}: report the surviving mutants that matter as findings.

{output}
"""
```

The shipped triggers are data in
[`src/orbit/agent/external/triggers/`](src/orbit/agent/external/triggers/): `triggers.toml` has a
`[triggers.<name>]` table for each, and a prompt names its template, a Markdown file beside it.

| Trigger | Event | When | Does | Also |
|---|---|---|---|---|
| `fit-review` | `task_landed` | every one | a `fit-reviewer` task, from `lens-review.md` | guards `review-rounds` and `raised-finding`, `tab = "review"` |
| `bugs-review` | `task_landed` | every one | a `bugs-reviewer` task, from `lens-review.md` | guards `review-rounds` and `code-changed`, `tab = "review"` |
| `tests-review` | `task_landed` | every one | a `tests-reviewer` task, from `lens-review.md` | guards `review-rounds` and `code-changed`, `tab = "review"` |
| `logic-review` | `task_landed` | every one | a `logic-reviewer` task, from `lens-review.md` | guards `review-rounds`, `raised-finding` and `code-changed`, `tab = "review"` |
| `security-review` | `task_landed` | every one | a `security-reviewer` task, from `lens-review.md` | guards `review-rounds`, `raised-finding` and `code-changed`, `tab = "review"` |
| `performance-review` | `task_landed` | every one | a `performance-reviewer` task, from `lens-review.md` | guards `review-rounds`, `raised-finding` and `code-changed`, `tab = "review"` |
| `merge-pass` | `reviews_finished` | `findings = "some"`, `review = ["commit", "batch", "set"]` | a `reviewer` task, from `merge-pass.md` | `tab = "review"` |
| `super-merge-pass` | `reviews_finished` | `findings = "some"`, `review = "super"` | a `reviewer` task, from `merge-pass.md` | `tab = "super-review"` |
| `super-review` | `commits` | `origin = ["manual", "planner"]` | a `style-reviewer`, `drift-reviewer` and `scaling-reviewer` task, from `super-review.md` | `every = 10`, guard `suggestions-pending`, manual as `Super review`, `tab = "super-review"` |
| `super-fix-review` | `task_landed` | `review = "batch"` | a `style-reviewer`, `drift-reviewer` and `scaling-reviewer` task, from `lens-review.md` | guards `review-rounds` and `raised-finding`, `tab = "review"` |
| `configure-checks` | `manual` | every one | a `configurator` task, from `configure-checks.md` | manual as `Set up checks` |
| `set-up-verification` | `session_started` | `verification = "missing"` | a `configurator` task, from `configure-checks.md` | guard `not-queued`, runs at once, as `ctrl+e`'s does |
| `startup-check` | `session_started` | `verification = "configured"` | runs the task checks, `checks = "task-checks"` | |
| `startup-fix` | `startup_check_failed` | every one | a `coder` task, from `startup-fix.md` | `draft = true` |

A trigger's fields:

- `on`: the event it fires on (below); a trigger of your own must set it.
- `role` and `prompt`: the role of the task it queues, and the task's prompt: one line ending in
  `.md` is the path of a Markdown file under `.orbit/` whose text is the prompt
  (`prompt = "triggers/tidy.md"` reads `.orbit/triggers/tidy.md`), and anything else is the text
  itself, as a role's `instructions` are. A project's `prompt` replaces a shipped template whole.
  `role` may be a list of roles, as `super-review`'s is
  (`role = ["style-reviewer", "drift-reviewer", "scaling-reviewer"]`): one firing then queues a
  task for each enabled role in it, in its order, all from one rendering of the prompt and judged
  by its guards once, as the board stood before any of them; `not-queued` holds it back while a
  task of any of its roles waits, and `raised-finding` lets through only the roles that raised one
  of the batch's findings. `orbit config show` and the reference config show a list as a list.
- `checks`: in place of a role, the checks it runs rather than queue a task: `"task-checks"`, or a
  named set (see [Verification steps](#verification-steps)). The task checks run as the startup
  check, once, and a set each time the trigger fires, or as you fire it by hand, each shown in the
  verification panel and as `checker`, not in the task list.
  `"gate"`, their old name, is read as `"task-checks"`. A trigger has a role or `checks`, not
  both; a role needs a prompt, and `checks` takes none.
- `when`: the events it takes, by their fields, each a value or a list of values, such as
  `when = { origin = ["manual", "planner"] }` for your own tasks' and the planner's; left out,
  every one.
- `guards`: the named rules that may hold it back (below).
- `every`: with `on = "commits"`, how many matching landings it fires after; left out, every
  one.
- `manual` and `label`: whether you can fire it yourself, and what it's called where you do; a
  manual trigger needs a label.
- `draft`: whether its task is added as a draft, for you to accept.
- `enabled`: whether it fires at all.
- `tab`: the conversation tab its agents share, a plain name (letters, digits, `-` and `_`; one
  such as `"a b"` is refused, naming the trigger), labelled with it, such as the shipped lens
  reviews', `merge-pass`'s and `super-fix-review`'s `review`, and `super-review`'s and
  `super-merge-pass`'s `super-review`; left out,
  each agent shows under its role's tab or a tab of its own (see the conversation's tabs under
  [Usage](#usage)).
- `paths`: with `on = "task_landed"`, the globs of the paths a commit must change for the trigger
  to fire; left out, every commit. Each is matched against the repository-relative paths the
  commit changed, or any of a batch's commits did (a moved file changed both its old path and its
  new one), with `fnmatch`, directory by directory, so `*` stays within one directory while a
  part that's just `**` stands for any number of them, none included (`src/**/external/*.py`,
  `**/conftest.py`), and a plain name matches that path alone (`pyproject.toml`). On another
  event, or as an empty list, it's refused, naming the trigger.
  So is a glob no git path can match, one with a leading or trailing `/`, a `//`, or a `.` or
  `..` part, such as `src/external/` or `./src/**`, naming the glob: a directory is written
  `dir/**`, as `src/external/**`.
  Git is asked what changed only while a trigger with `paths` listens, and if it can't say, the
  trigger fires all the same, the failure an `orbit.trigger.paths_failed` event on the span
  current (see [Telemetry](#telemetry)), so no review is skipped unseen. No shipped trigger sets
  `paths`: `security-review` reviews every commit that changes code, as its `code-changed` guard
  decides, until a project narrows it further. A trigger that sets its own `paths` is decided by
  `paths` alone and ignores `code-changed`, as this one is, to commits changing an adapter or the
  dependencies:

  ```toml
  [triggers.security-review]
  paths = ["src/**/external/**", "pyproject.toml"]
  ```
- `cron`: with `on = "schedule"`, when the trigger fires, as a five-field cron expression (minute,
  hour, day of month, month and day of week, such as `"0 3 * * *"` for 3 every night or
  `"*/30 9-17 * * mon-fri"` for every half hour of a working day), read in the machine's local
  time zone, daylight saving included: a time the clocks skip comes due as they go forward, and
  one they repeat comes due once. A `schedule` trigger needs it (`a schedule trigger needs
  cron.`), any other trigger is refused one (`cron needs on = "schedule".`), and an expression
  that isn't one is refused quoting why, as [cronsim](https://github.com/cuu508/cronsim) reads
  it (`cron = "nope" isn't a cron expression: Wrong number of fields.`), as is one that never
  comes due (`cron = "0 0 */30 2 1#5" never comes due.`), each naming the trigger. No shipped
  trigger is scheduled.

The events, the fields their `when` can match, and the variables their templates can use, each
its name in braces:

| Event | Fires when | `when` fields | Variables |
|---|---|---|---|
| `session_started` | orbit opens a workspace with its session | `verification`: `configured`, `missing` or `off` | `{checks}` |
| `task_landed` | a task's work lands, or a batch is done and due its review | `role`, `origin`; `review`: `commit` or `batch` | `{commit}`, `{task}`, `{title}`, `{diff}`, `{missing}`, `{cap}`, `{queued}`, `{landed_since}`, `{task_skills}` |
| `task_finished` | a task finishes | `role`, `origin`, `status` | none |
| `commits` | every `every` landings matching its `when` on `role` and `origin` | `role`, `origin` | `{commit}`, `{cap}`, `{queued}`, `{since_commits}`, `{changed_files}`, `{sample}` |
| `startup_check_failed` | a step of the startup check fails, once for each | `step` | `{step}`, `{output}` |
| `manual` | you fire it | none | `{checks}` |
| `reviews_finished` | every finding role's task of a review has ended (see [Reviews](#reviews)) | `findings`: `some` or `none`; `review`: `commit`, `batch`, `super` or `set` | `{title}`, `{commit}`, `{findings}`, `{cap}`, `{queued}`, `{landed_since}`, `{messages}` |
| `set_finished` | a run of a named set ends, passed or failed (not one cancelled, nor the task checks) | `set`: any set's name; `status`: `passed` or `failed` | `{set}`, `{status}`, `{commit}`, `{output}` |
| `schedule` | its `cron` comes due while the workspace is open, or came due while it was closed | none | none |

When an event fires, each enabled trigger on it fires in turn, in configuration order (the
shipped ones, then the project's), if its role, or one of its list's, is enabled, its `when` takes the event, its `paths`, if it has
them, match a path the landing changed, and none of its guards holds it back. Its prompt is rendered from its template, and its task added at the end
of the task list for its role (a `configurator`'s at the front, as the checks it sets up verify the
rest), with that role's settings, or as a draft for you to accept with `draft = true`; the task's origin is the trigger's name, so the task list and the task's span
(`orbit.trigger`; see [Telemetry](#telemetry)) say which trigger queued it, and a review's
suggestions take its task's origin, the name of the trigger that queued the review. A task whose
role's lane starts by itself, such as `review`, starts there once the lane is free; one in the work lane
runs with the run going, or the next. While verification is missing, a task a trigger queues
waits until checks are accepted, the conversation naming its trigger (`bugs-review's task waits: set up
verification first.`), but a configurator's. A trigger never fires on an event caused by a task it queued itself, one
whose origin is its name: a `task_finished` trigger queuing `coder` tasks doesn't fire again as
its own tasks finish, though another trigger may.

A `schedule` trigger fires at each time its `cron` comes due while its workspace is open, as any
event fires its triggers: its tasks wait in their lanes, as while the lane is busy or a runtime is
paused, and wait for verification to be set up while it's missing; a set it names runs, or runs
once more if it's running already, and under `--no-verify`, where no set runs, it does nothing.
Each workspace open runs its own schedules, from the triggers it opened with, so a changed `cron`
takes effect as the workspace next opens, and closing the workspace stops them. The time each last
fired is kept per repository, beside the super review count, so it carries on across sessions and
restarts. A read-only orbit fires none, and keeps no times, until it takes the repository over
(see [Owning the repository](#owning-the-repository)), when its schedules start as on opening.
As orbit opens a workspace, after the `session_started` triggers, a `schedule` trigger
that came due since it last fired, while orbit was closed or the machine slept, fires once, however
many times it was missed, then keeps its schedule; one orbit sees for the first time fires first
at its next time, never for times before orbit knew it. This one runs the set `mutation` every
night, and once as orbit opens the morning after a night the laptop was shut:

```toml
[triggers.nightly-mutation]
on = "schedule"
cron = "0 3 * * *"
checks = "mutation"
```

A `commits` trigger counts each landing its `when` takes, and once its count reaches its `every`
it's due: it fires unless one of its guards holds it back, judged as the landing is counted,
before that landing's own review is queued, and its count starts again; one held back stays due,
and fires on the first landing it counts once none holds it. The `super-review` trigger's count
is the repository's super review count, which carries on across sessions and restarts; a
project's own `commits` trigger counts from when orbit opens the workspace. Each `commits`
trigger that fires, or that you fire yourself (`ctrl+g` fires `super-review`), reviews the
codebase at the commit: it renders the super review's variables, each task it queues is booked
into one review, whose suggestions form a batch at round 1, and the super review's record moves on to that commit
and its sample. Its suggestions take its name as their origin, as its task does: those of a
project's `[triggers.audit]` say `audit`, and, as a trigger never fires on its own tasks, their
landings don't count toward it. Fired by hand, a trigger fires at once, whatever its `when` and
guards, if it and its role are enabled, and its count starts again. So `super-review` and
`configure-checks` are in the Catalog, with `ctrl+g` and `ctrl+e`, and can be fired, only while
their triggers, as configured, would fire: a disabled trigger is left out, and one whose `role` a
project sets is offered while that role is enabled, whatever the roles it replaced
(`[triggers.super-review] role = ["arch-reviewer"]` keeps `ctrl+g` while `arch-reviewer` is
enabled, with the three super-review lenses disabled, and hides it while `arch-reviewer` is
disabled, with them enabled).

The guards:

- `review-rounds`: today's review rounds and batches decide whether there's a review and what it
  reviews (see [Reviews](#reviews)): the commit that landed, if it's from your task or the
  planner's, or a batch's commits once its last task has finished, landed or not, which fires the
  triggers it guards with no task causing it; it holds the trigger back otherwise, as while review
  is paused. Its task gets the skills of the tasks it reviews, and is booked into that review, so
  it guards only triggers on `task_landed`; it may guard any number of them, of any roles, each
  task they queue for one review booked into it, sharing its batch. A batch's review fires them on
  `task_landed` with `review = "batch"`, where a landing's own gives `review = "commit"`, so
  `when = { review = "batch" }` takes batch reviews only.
- `raised-finding`: on a batch's review, holds the trigger back unless its role raised a finding
  that the merge pass filed, or merged, into one of the batch's tasks, a fix that joined the batch
  carrying the findings of the task it fixes; it holds nothing back on a landing's own review, or
  on any other event. A trigger listing roles queues, on a batch's review, only for those of them
  that raised one, as `super-fix-review` does for the super review's lenses. A trigger of your own
  without it hears every batch's review, as `bugs-review` and `tests-review` do.
- `not-queued`: holds the trigger back while a task of its role, or of any role of its list, is
  still to run or running.
- `dedupe`: holds the trigger back while a task still to run or running has the first line its
  task would have.
- `suggestions-pending`: holds the trigger back while a task the reviews queued is pending or
  running: a review orbit queued, a task booked as a review (see [Reviews](#reviews)), a
  project's own `commits` trigger's included, whatever its role, or a task in a review's batch,
  a suggestion or a fix of one; so the super review waits for the work its last suggestions, or
  another trigger's, are about to do. A `reviewer` task that isn't booked, such as one from a
  trigger on `task_finished`, doesn't hold it back.
- `code-changed`: on `task_landed`, holds the trigger back when nothing the commit changed, or
  any of a batch's commits did, is code: a file under one of the `[[skills]]` entries' `paths`
  (see [Skills](#skills); a project without entries uses the other two), a file with a code
  extension (those a super review samples, `.py`, `.rs`, `.ts` and the like), or a dependency or
  build manifest, by its name at any depth: `pyproject.toml`, `uv.lock`, `poetry.lock`,
  `Pipfile`, `Pipfile.lock`, `setup.cfg`, `requirements*.txt`, `package.json`,
  `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `Cargo.toml`, `Cargo.lock`, `go.mod`,
  `go.sum`, `CMakeLists.txt`, `CMakePresets.json`, `vcpkg.json`, `conanfile.txt`, `meson.build`,
  `Makefile`, `pom.xml`, `build.gradle`, `build.gradle.kts`, `Gemfile`, `Gemfile.lock`,
  `Dockerfile` and `Containerfile`. A deleted or renamed file counts as changed. A trigger that
  sets its own `paths` is decided by them alone. The conversation says what it held back, once
  per landing, naming each held trigger's roles, a lens without its `-reviewer` suffix, and the
  task by its title (`Skipped the bugs and tests reviews of "Fix the parser": it changed no
  code.`), or a batch's first task and how many more (`… of "Fix the parser" and 2 more: …`);
  reviews raised again quietly as a session loads say nothing. Git is asked what changed only
  while a trigger it guards listens, and if it can't say, the trigger fires, as with `paths`.

A `commits` trigger's guards are judged before its task's prompt is rendered, so `dedupe` holds
none back.

Every event also gives `{trigger}`, the trigger's name, and a trigger you fire yourself gives its
event's variables, as the super review gives those of `commits`. `{commit}` is the commit landed
or reviewed, its first 7 characters; `{task}` the task whose work landed (for a batch's review,
the tasks it reviews), and `{task_skills}` the skills its list names, apart by commas; `{title}`
the review task's first line (`Review commit 0123abc`, or
`Review the 2 commits made for review batch-1`); `{diff}` the commits' messages and diffs,
trimmed past 30000 characters. A review role's task booked into a review gets them as it
starts: git is asked for them then. Until then, the task list and the saved session show
`(The diff of the reviewed commits is quoted here as the review starts.)` in their place, and
they keep showing it after. Any other task quoting `{diff}`, such as a coder's a review trigger
queues, gets the diff as it's queued; git is asked for it then only if such a task quotes it.
If git can't show it, the task goes ahead, quoting
`(Git couldn't show the diff of the reviewed commits: <why>)` in its place; `{missing}` a line for each task of the reviewed batch that ended
without landing a commit; `{cap}` the suggestions the review may make; `{queued}` the tasks still
queued or running, `{landed_since}` the commits landed since the reviewed one, as they stand when
the review starts (its task is rendered again from its template then, the other variables as
they were when it was queued), and `{since_commits}`, `{changed_files}` and `{sample}` the super
review's lists, each under its heading as [Reviews](#reviews) describes. On `reviews_finished`,
`{title}` is the merge's first line (`Merge the findings of the review of commit 1a2b3c4`,
`Merge the findings of the review of the 3 commits made for review batch-2`, or `Merge the
findings of the super review at 1a2b3c4`, or, for a set report, `Merge the findings of the
mutation report at 1a2b3c4`), `{commit}` the review's last commit, `{findings}` a
paragraph for each finding in id order, `F1 · bugs-reviewer · blocking: <title>` then its body,
`{cap}` the suggestions its batch takes (`review_suggestions`, or `super_review_suggestions` for
a super review), `{queued}` and `{landed_since}` as a review's are, and `{messages}` the reviewed
commits' messages in order, each under `Reviewed commit 1a2b3c4:` and indented, trimmed past 30000
characters, empty for a super review or a set report, which review no task's commits; on
`startup_check_failed`,
`{step}` the failed step's name and `{output}` the command that failed with its output, trimmed;
on `set_finished`, `{set}` the set's name, `{status}` `passed` or `failed`, `{commit}` the commit
it ran on, and `{output}` the failing step's name and its output, trimmed as the verification
panel trims it (`Mutation tests failed. Its output:` then the output), empty when it passed, so
its paragraph drops; and `{checks}` the verification steps and setup
configured now, under `Configured now (build on these):`, or `Nothing is configured yet.`; with
steps in named sets, the task checks come first, then each set with its steps, whether it holds
merges and when its triggers run it (`Set slow: every 10 commits, holds merges`); it ends,
after a blank line, with this machine's size and the advice to fit parallelism to it (`This
machine: 4 CPUs, 7.6 GiB of memory. Set each build and test step's parallelism to fit it.`),
either fact left out when it can't be read and the line left out when neither can. A
list-like variable gives its list under its heading, or nothing when the list is empty, and a
paragraph left empty is dropped, so the shipped templates read as orbit's tasks do. Braces around
anything but a variable's name are left as they are.

The project file's `[triggers.<name>]` changes the fields it sets of a shipped trigger, the rest
staying the package's, or adds a trigger of its own after the shipped ones:

```toml
[triggers.super-review]
every = 5                       # a super review every 5 commits; the rest as shipped

[triggers.tidy-up]
on = "task_finished"
role = "coder"
prompt = "triggers/tidy.md"     # .orbit/triggers/tidy.md
```

Your `config.toml` can't set triggers, as they'd differ by machine: a `[triggers.<name>]` there is
refused, naming the file (`triggers: belongs in the project's .orbit/config.toml; …`). A trigger's
name is a plain name, as a role's is. A trigger is refused at load, naming the file, the trigger,
the field and the value, for an unknown event, role, guard or `when` field
(`triggers.tidy-up.role: tidier isn't a role; the roles are planner, experimenter, coder, …`), a
variable its event doesn't give (`triggers.tidy-up.prompt: {diff} isn't a variable of
task_finished; its variables are {trigger}.`), `every` without `on = "commits"`, `manual = true`
without a `label`, neither a role nor `checks` or both, a role without a prompt, or `checks` with
one. A list of roles names each one that isn't a role on a line of its own, once however often
it's listed, and refuses a role listed more than once (`triggers.tidy-up.role: style-reviewer is
listed twice.`); an empty one is refused (`triggers.tidy-up.role: a list of roles names at least
one.`). So is `review-rounds` on a trigger that isn't on `task_landed`
(`triggers.tidy-up.guards: review-rounds needs on = "task_landed".`), as is `code-changed`
(`triggers.tidy-up.guards: code-changed needs on = "task_landed".`), and `raised-finding` on a
trigger that isn't guarded by `review-rounds` and on `task_landed`, since only those hear a batch's
review (`triggers.tidy-up.guards: raised-finding needs review-rounds and on = "task_landed".`), or
on one running a set, which has no role to narrow (`triggers.tidy-up.guards: raised-finding needs
a role; a trigger running a set has none.`). So is a `when` value its
field never takes, alone or in a list: a `role` that isn't one (a disabled one is), a
`verification` other than `configured`, `missing` or `off` (`triggers.tidy-up.when: missng isn't
a value of verification; its values are configured, missing, off.`), a `findings` other than
`some` or `none`, or a `review` other than `commit`, `batch`, `super` or `set` on
`reviews_finished`, or other than `commit` or `batch` on `task_landed` (`triggers.tidy-up.when:
nothing isn't a value of review; its values are commit, batch.`), or a `status` other than
`passed` or `failed` on `set_finished` (`triggers.mutation-report.when: maybe isn't a value of
status; its values are passed, failed.`), while `origin`, `step`, `task_finished`'s `status` and
`set_finished`'s `set` take any value: a `set` naming no set, as after a rename, simply never
matches.
A trigger whose role is disabled loads, and never fires; one listing roles fires while any of them
is enabled. When git can't show the diff of what
landed, the triggers on the landing still fire and queue their tasks, which quote
`(Git couldn't show the diff of the reviewed commits: <why>)` in place of `{diff}`. The reference config shows each shipped
trigger's table commented out after the roles, every field under its description, and
`orbit config show triggers.bugs-review` lists one trigger's fields with their layers (see
[Seeing the configuration in effect](#seeing-the-configuration-in-effect)).

`super_review_every` stays for this version as an alias for `[triggers.super-review] every`: set
in `.orbit/config.toml`, it's the super review's `every` unless the trigger sets its own, which
wins, and either way the workspace's startup notices say
`super_review_every is moving to [triggers.super-review] every; set it there.`. The super review
falls due every `every` commits, as [Reviews](#reviews) says.

### Skills

A **skill** teaches agents how you build software: a folder holding a `SKILL.md` and any resource
files it reads, Markdown or otherwise, in subfolders too. `SKILL.md` opens with front matter
between `---` lines giving the skill's `name`, the folder's own, and its `description`, as Claude
Code's skills do:

```markdown
---
name: python
description: Python conventions and tools. Use when writing or reviewing Python code.
---

# Python
```

As in Claude Code's YAML, a value may be in quotes, as one holding `: ` needs to be, or a `>` or
`|` block scalar, the indented lines below its key, folded into one line or kept as they are; other
keys are ignored.

Orbit ships 18 skills, in
[`src/orbit/agent/external/skills/`](src/orbit/agent/external/skills/): `code-style`, the
languages `python` and `cpp`, the kinds of project `application`, `pure-library`, `io-library`,
`execution-library` and `library-api`, `security`, and the review lenses `review-fit`,
`review-bugs`, `review-tests`, `review-logic`, `review-security`, `review-performance`,
`review-style`, `review-drift` and `review-scaling`. They're read with the configuration as a
workspace opens; agents' instructions deliver those they're given, and they read the skills' other
files with `read_skill` (see below).

Each role names the skills its agents get in its `skills` (see
[Roles and `.orbit/config.toml`](#roles-and-orbitconfigtoml)): the `planner` gets `code-style`,
the `coder` `code-style` and `security`, the `reviewer` those and the review lenses `review-fit`,
`review-bugs`, `review-tests`, `review-logic`, `review-security`, `review-performance`,
`review-style`, `review-drift` and `review-scaling`, each lens reviewer `code-style` and its own
lens (the `security-reviewer` `security` too), the
`configurator` the languages `python` and `cpp`, for their suggested checks, and the
`experimenter` none. A project's `skills` for a role replaces orbit's list
whole, so it can drop a default as well as add a skill, orbit's or its own. The reference config
shows each built-in role's list, or, for one too long for its line, how many it holds and the
command that lists them (`# skills: 8 of orbit's own; orbit config show roles.reviewer.skills
lists them`).

A project overrides and adds to them in `.orbit/skills/`, a folder for each skill. A file at the
same path as a shipped one, under the folder of the skill's name, replaces it whole: the skill
gets your file in its place, the rest of its files staying orbit's, and your file stops getting
orbit's updates to it. A file at a new path is added to the skill, and a folder of a new name is
a skill of your own, which needs a `SKILL.md` of its own. A `SKILL.md` you put in a shipped skill's
folder is checked as the skill's, its `name` still the folder's; without one, the shipped one
stays.

```
.orbit/skills/
  python/
    tests.md        replaces orbit's python/tests.md
    extra.md        added to the python skill
  house-rules/
    SKILL.md        a skill of your own
```

`orbit init --skill python` copies a shipped skill's files into `.orbit/skills/python/` for you
to start from (see [Starting from the reference config](#starting-from-the-reference-config)).
`orbit config show skill_files` lists every skill's files with the layer each came from, orbit's
or yours, and `orbit config show --skills` which agents get each skill and from where (see
[Seeing the configuration in effect](#seeing-the-configuration-in-effect)).

Hidden files and folders, whose names start with a dot, are left out, in the package and in
`.orbit/skills/` alike, and so are files directly in `.orbit/skills/`, outside any folder, so you
can keep notes there. A file that can't be read or isn't UTF-8 text, a folder that can't be listed
or has no `SKILL.md`, or a `SKILL.md` whose front matter is missing or wrong stops the workspace
from opening with a configuration error naming the file or folder, such as
`…/.orbit/skills/python/SKILL.md: its name is pyton but its folder is python.` or
`…/.orbit/skills/python/tests.md: couldn't be read: No such file or directory.`

A project maps paths in it to the skills for the code there with `[[skills]]` entries in its
`.orbit/config.toml`, and only there: your user config refuses them, as mappings would differ by
machine. Each entry's `paths` are files or folders in the project, relative to its root, and its
`use` the skills that apply there, by name, orbit's or the project's own; each needs at least one.
Every agent is given every entry's skills along with its role's and its task's:

```toml
[[skills]]
paths = ["src", "noxfile.py"]
use = ["application", "python"]

[[skills]]
paths = ["native"]
use = ["cpp"]
```

Orbit's own [`.orbit/config.toml`](.orbit/config.toml) maps `src` and `tests` to `application`,
`python` and its own two skills in [`.orbit/skills/`](.orbit/skills/), `layers` and `orbit`.

The entries are checked as the workspace opens, entry by entry and path by path, and the first
problem stops it from opening with a configuration error naming `.orbit/config.toml` and the
entry, counted from 1: a path that's empty, holds a NUL byte, is absolute or leaves the project
through `..` or a link to somewhere outside it
(`skills.1.paths: paths are relative to the project root and stay inside it.`; `src/../src`, `.`
and a link to elsewhere in the project are fine), one that isn't a file or folder in the project
(`skills.2.paths names src/orbt, which isn't in the project.`), or a skill that isn't one
(`skills.1.use names pyton, which isn't a skill; the skills are application, code-style, …`).

An agent is given its role's `skills`, then its task's, then every `[[skills]]` entry's, each
once, where first named, as they were read when the workspace opened, and its instructions deliver
them, on every runtime: after its
role's instructions and a blank line comes a `## Skills` section, with a line saying how to read a
skill's files, then each skill's `SKILL.md` below its front matter, whole, under a `### <name>`
heading, and last, whenever the entries give it skills, a line for each `[[skills]]` entry saying
where its skills apply. A task can name skills of its own, its `skills` (see
[docs/protocol.md](docs/protocol.md#tasks-settings-and-stopping-work)): its agent is given its
role's skills, then the task's, then the entries', each once, where first named, so a task naming
`python` under the entries above still gets `application` and `cpp`, with the lines saying where
they apply; the task editor's **Skills** field sets them (see [Tasks](#tasks)). The tasks orbit
makes from others take their skills from them as they're made: a review of commits names the
skills of the tasks that landed them, in task order, each once, none coming from a task taken off
the board since, so its reviewer gets its role's lenses and those; a super review reviews no
particular task and names none, so its super reviewer gets every entry's; a reviewer's suggestion
names its review's skills; and a fix orbit adds for a failing check names the failing task's. The
startup check's fix task comes from no task and names none. Under the entries above, the planner,
whose role gives it `code-style`, is told:

```markdown
## Skills

A line such as "Read `code-style`'s `testing.md`." means: call read_skill with skill `code-style` and file `testing.md`.

### code-style

…

### application

…

### python

…

### cpp

…

`application`, `python` apply under `src`, `noxfile.py`.
`cpp` applies under `native`.

## Skills you can give tasks

application: Building an application, a program with users, workflows and outside systems — …
code-style: How code is built here — a functional style, five code types (Domain, Application, …
cpp: C++ conventions and tools — C++23, CMake presets with vcpkg, a directory and CMake target …
…
```

An agent whose role holds `propose_task`, as the planner's does, is told last, under `## Skills you
can give tasks`, the catalogue it chooses the skills of the tasks it proposes from (see
[Planning with the planner](#planning-with-the-planner)): a `name: description` line for each
skill, orbit's and the project's, in name order, each description on one line. An agent given no
skills, with no `[[skills]]` entries, is told its role's instructions alone, with no `## Skills`
section, and then the catalogue if its role holds `propose_task`. A conversational role's agent, such as the planner's, is told its
skills afresh each turn, so the turn after a reset that changes the planner's `skills`, or after the
workspace reopens with changed `[[skills]]` or skill files, carries the change.

An agent reads the rest of its skills' files, which their `SKILL.md`s point to, with orbit's
`read_skill(skill, file)` tool, which every role has
(see [Roles and `.orbit/config.toml`](#roles-and-orbitconfigtoml)): it gives the text of the file
at `file`, a path in the skill's folder such as `testing.md`, `SKILL.md` included, of a skill the
agent was given. It's refused, in this order, to an agent given no skills (`You weren't
given any skills.`), for a skill it wasn't given (`You weren't given the skill pyton; your skills
are code-style, security, python.`), and for a file the skill doesn't have, as a path with `..`
or an absolute one never is (`code-style has no file nope.md; its files are SKILL.md,
testing.md.`).

### Starting from the reference config

`orbit init` writes orbit's reference config to the workspace's `.orbit/config.toml` (the current
directory's, or the one `-C PATH` names, picked as `orbit chat` picks it), making `.orbit/` if it
has to: every setting a project can change, commented out at its default under a line saying what
it does, as in [`reference/config.toml`](src/orbit/agent/external/reference/config.toml), the copy
shipped with orbit. Uncomment the settings you change; the others keep their defaults.

A file that's already there is left as it is, and `orbit init` stops with status 2, naming it.
`--update` brings it up to date with the reference instead, adding what it doesn't mention
without changing, moving or removing any of its lines: a table counts as there if it's set or its
header is commented out (`# [roles.coder]`), and a key if it's set or commented out under its
table (`# merge = true`). A key missing from a table that's there is added, commented out under
the line saying what it does, after the table's last line (the limits, being top-level keys,
after the file's opening comments and top-level keys); a whole table missing is appended at the
end, as the reference has it, all under one line
`# Added by orbit init --update on <YYYY-MM-DD>: settings this file didn't mention.`. The settings
of a later version of orbit that it appends go last, under the reference's own
`# Coming in a later version of orbit; leave commented out until then.`. It prints what it added to which table, or `Nothing to add.`, and without a file it writes the
reference as `orbit init` does. A file that isn't valid TOML is left as it is, and
`orbit init --update` stops with status 2.

`--force` replaces the file with the reference after keeping it beside it as the next free
`config.toml.bak.N`, counting from `config.toml.bak.1`, so each `--force` keeps one more backup
and none is overwritten; it prints where the old file was kept and where the new one is. It
can't go with `--update`, `--roles` or `--skill`.

`--roles` copies each built-in role's instructions to `.orbit/roles/<name>.md` for you to edit,
leaving a file already there as it is and saying so (`Kept your .orbit/roles/coder.md.`), and
adds to the file, commented out, the line that switches each role to its copy:
`# instructions = "roles/<name>.md"`, after the last line of the role's table (set, or with its
header commented out) unless the table already sets `instructions` or has it commented out with
a value (the reference's `# instructions: orbit's own coder.md` is a note, so it doesn't count).
A role whose table the file lacks gets it appended at the end, as the reference has it with that
line after its last, under the same dated line `--update` uses. A role set only inline or by
dotted keys (`coder = { model = "opus" }` under `[roles]`) has no lines of its own to add one
after, so it gets none, and is named for you to set it in its inline table or dotted keys
(`[roles.coder] is set inline or by dotted keys, so it has no table for a line: if it's an inline
table, put instructions = "roles/coder.md" inside it; if it's set by dotted keys, add
coder.instructions = "roles/coder.md" beside them (roles.coder.instructions at the top level).`). Like
`--update`, it never changes, moves or removes a line, and it works on an existing file by
itself; without a file it writes the reference first. It prints the files it copied or kept, the
lines it added and what uncommenting them does. Each role keeps orbit's own instructions until
you uncomment its line, and, where the role's header is commented out (`# [roles.coder]`, as in
the reference and every table it appends), the header too: the line alone would belong to
whatever table is set above it. The roles that need their header uncommented are named apart
from those that don't. With `--update` too, the file is brought up to date first, so the role
tables it appends get their lines.

`--skill <name>` copies the files of one of orbit's skills (see [Skills](#skills)) to
`.orbit/skills/<name>/` for you to edit, every file at any depth but hidden ones, making the
folders it needs and leaving a file already there as it is. Repeat it for more skills
(`--skill python --skill cpp`); it prints, skill by skill in the order given, that it copied the
skill's files, if it copied any (`Copied python's files to .orbit/skills/python/.`), then each
file it kept (`Kept your .orbit/skills/python/tests.md.`). A copied file replaces orbit's, so it
no longer gets orbit's updates to it; delete the copies you don't change to keep getting them. A
name that isn't one of orbit's skills stops it with status 2 before it copies anything, naming
them all (`No skill named pyton; orbit's skills are application, code-style, …`). It doesn't
touch `.orbit/config.toml`, and writes no reference config by itself; with `--update` or
`--roles`, those run first.

`--user` works on your own `config.toml` in the config directory instead (see
[Where orbit keeps things](#where-orbit-keeps-things)): `--config-dir DIR`, else the one
`orbit serve` resolves. It writes orbit's user reference config there, making the directory
readable by you alone if it has to: every user setting, `[storage]`, `[server]`, `[telemetry]`
and `[roles]`, commented out at its default under a line saying what it does (a setting unset by
default as `# clone_dir: unset`), then commented-out examples of a built-in role's model, a
personal role, an alias of a runtime's models, a remote and an MCP server override, as in
[`reference/user-config.toml`](src/orbit/agent/external/reference/user-config.toml), the copy
shipped with orbit. It prints where it wrote it. A file that's already there is left as it is,
and it stops with status 2, naming it. `--user --update` brings it up to date with the user
reference instead, as `--update` does the project file: it adds the user settings the file
doesn't mention, commented out, each key after its table's last line and each missing table at
the end, under the same dated line, without changing, moving or removing any of its lines; it
prints what it added to which table, or `Nothing to add.`, and without a file it writes the user
reference as `--user` does. A file that isn't valid TOML is left as it is, and it stops with
status 2, naming it. `--user --force` replaces it after keeping it as the next free
`config.toml.bak.N`, as `--force` does the project file, and can't go with `--update`. `--user` can't go with `--roles`,
`--skill` or `-C`, which work on a project, nor `--config-dir` without `--user`; each stops with
status 2 before writing anything.

### Seeing the configuration in effect

`orbit config show` prints the configuration orbit resolves for a workspace (the current
directory's, or the one `-C PATH` names, picked as `orbit chat` picks it) from this machine's
files, each value with the layer it came from: the limits, each role field by field, each
trigger field by field, the verification steps and their sets' tables, the setup, the
`[[skills]]` entries, each MCP server field by field, every skill file, and your `config.toml`'s `[storage]`, `[server]` and `[telemetry]` (the config directory is
`--config-dir`, as for `orbit chat`). It needs no running `orbit serve`, and writes nothing. Each
value is a line, `<key> = <value>   <layer>`, the value as JSON, with the limits, each role, each
trigger, each skill's files and each other section in groups of their own:

```
$ orbit config show roles.reviewer
roles.reviewer.instructions = (reviewer.md, 64 lines)   package
roles.reviewer.model = "sonnet"   project .orbit/config.toml
...
roles.reviewer.effort = "low"   user ~/.config/orbit/config.toml
roles.reviewer.runtime = "claude"   package
...
roles.reviewer.tools.orbit = ["get_task", "complete_task", "report_progress", "give_up", "suggest_task", "dismiss_finding"]   package
roles.reviewer.tools.workspace = "none"   project .orbit/config.toml
roles.reviewer.tools.web = true   package
```

A role's `[roles.<name>.tools]` is listed field by field, `orbit`, `workspace`, `web` and `mcp`,
each with the layer it came from, its MCP servers as a file gives them. Each MCP server is listed
field by field as `mcp.<name>.<field>`, a group each, a field your `config.toml` overrides from
`user`, one the project's `.orbit/config.toml` sets from `project`, and the rest from `default`;
without servers, `mcp = {}   default`.

The layers, least specific first:

- `default`: orbit's own default, in no file.
- `package`: the roles, triggers and skills shipped with orbit (see [Roles and `.orbit/config.toml`](#roles-and-orbitconfigtoml), [Triggers](#triggers) and [Skills](#skills)).
- `user <path>`: your `config.toml` in the config directory.
- `project <path>`: the workspace's `.orbit/config.toml`, or a skill file of its `.orbit/skills/`.

A file inside the workspace shows relative to it, and one in your home directory from `~`. A
role's instructions and a trigger's prompt show as the file they're in and their length,
`(reviewer.md, 64 lines)` or `(lens-review.md, 9 lines)`, or `(inline, 3 lines)` for text the file
gives itself; `--full` prints their text instead, between lines of `"""`. Each trigger is listed
field by field as `triggers.<name>.<field>`, a field the shipped trigger sets from `package`, one
your `.orbit/config.toml` sets from `project`, and the rest from `default`.

The verification steps are numbered from 1, each with its `set`, `verification.steps.1.set`
(`null` for a task check), and each set's table field by field as
`verification.sets.<name>.holds_merges`, or `verification.sets = {}   default` without any.

The `[[skills]]` entries are numbered from 1, as the verification steps are, `skills.1.paths`
and `skills.1.use` from `.orbit/config.toml`, or `skills = []   default` without any. Then every
skill file is listed, skill by skill in name order and file by file in path order, as
`skill_files.<skill>.<path>`, each skill's files a group of their own. A file's value is its
number of lines, `(1 line)` for one, or with `--full` its text between lines of `"""`, and its
layer is `package` for orbit's own, or `project` with the path of yours in `.orbit/skills/`:

```
skill_files.python.SKILL.md = (84 lines)   package
skill_files.python.tests.md = (42 lines)   project .orbit/skills/python/tests.md
```

A `KEY`, dotted as in the TOML it comes from, shows only the settings at or under it: `roles`
every role's, `roles.reviewer` one role's, `triggers.bugs-review` one trigger's, `server.port` one
value, `verification.steps.1` the
first step's, `skills` the `[[skills]]` entries, `skill_files.python` the python skill's
files and `skill_files.python.tests.md` one file, which only its whole path names:
`skill_files.python.tests` names no setting. `--json` prints the same as one JSON object, nested by the parts of each key, each value
an object `{"value": …, "layer": …, "file": …}` of its value, its layer's name (`default`,
`package`, `user` or `project`) and that layer's file, its whole path, or `null` for `default`
and `package`. Skill files nest by skill only, each keyed by its whole path,
`{"skill_files": {"python": {"tests.md": {…}, "SKILL.md": {…}}}}`. A `KEY` that names no setting
stops it with status 2 naming the key, and an invalid configuration with status 2 and the
message `orbit chat` gives.

`--skills` prints the workspace's skill map instead of the settings: a column for each role, in
the configuration's order, and a row for each skill in name order, each cell saying where that
role's agents get the skill, then a line saying what each value means. A role's cell is `role`
when its `skills` names the skill, and otherwise `mapped` when the `[[skills]]` entries use it, as
every agent gets the entries' skills after its role's and its task's. Otherwise the
conversational roles, which have no task, never get it, `—`; the `reviewer` and the lens reviewers
get it from the reviewed task's list, `reviewed task`, and every other role, your own task roles
included, from its task's list, `task`. With `use = ["python", "application"]`:

```
$ orbit config show --skills
skill                planner   experimenter   coder    reviewer        configurator   …
application          mapped    mapped         mapped   mapped          mapped         …
code-style           role      —              role     role            task           …
cpp                  —         —              task     reviewed task   role           …
...
review-style         —         —              task     role            task           …

role: in the role's skills.
task: when the task's list names it.
reviewed task: when the reviewed task's list names it.
mapped: in [[skills]]; always given, after the task's list.
—: never given.
```

With `--json` it's one JSON object, `{"skills": {"cpp": {"planner": "—", "coder": "task", …}, …}}`.
It shows the whole map, so `--skills` with a `KEY` or `--full` stops with status 2 and
`--skills shows the whole map; it takes no key or --full.`

### How agents reach orbit

Orbit starts its MCP server the first time a task runs, on a random port on `127.0.0.1`. Each agent
gets its own unguessable token, sent as `Authorization: Bearer …` with every call; orbit ignores calls
whose token it didn't issue, and revokes a token when its agent's run ends. The token is passed to
the CLI in the `ORBIT_AGENT_TOKEN` environment variable, which the MCP config references, so it never
appears in the process list. Agents are started with `--strict-mcp-config` (only orbit's server),
`--allowedTools` naming the role's orbit tools (allowed at every access level) and
`--disallowedTools` naming orbit's others,
`ENABLE_TOOL_SEARCH=false` (orbit's tools are loaded up front),
`CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` (your Claude Code auto-memory, which worktrees share with the
repository, stays out of agents' context), and without `CLAUDE_CODE_EFFORT_LEVEL` (an agent's effort
is orbit's `--effort`, from its task, session or role as `.orbit/config.toml` and your
`config.toml` set it, or the CLI's default; see `effort` under
[Roles and `.orbit/config.toml`](#roles-and-orbitconfigtoml)).

A model picked with `ctrl+o` applies from the planner's next prompt and keeps its conversation
(with `default` picked, the planner uses `[roles.planner] model` if the config sets one), as does
an effort picked with `ctrl+y`; the workspace level picked with `ctrl+l` is what new tasks start
with in the task editor, keeping their web access. On another conversational role's tab, the three
pick that role's settings instead, leaving the planner's as they were. All are saved with the
session. `ctrl+l` does not change the planner's own level, which its role's tools give
(`[roles.planner.tools] workspace` in `.orbit/config.toml`, `read` by default).

What an agent may use is its **workspace level** and whether it has **web access**, set apart, so
an agent at any level may have the web or not. The levels, each allowing what the one before it
does:

- `none`: no built-in tools for the workspace; agents have only orbit's tools (`--tools ""`), or
  only `WebSearch` and `WebFetch` with web access (`--tools "WebSearch,WebFetch"`, both allowed).
- `read` (default): read and search the workspace. Agents start in Claude Code's `--restricted`
  mode, which removes Bash and the other tools that run code and ignores your user, project and
  local settings files; `Read`, `Glob` and `Grep` are allowed, with `WebSearch` with web access,
  and `Edit`, `Write` and `NotebookEdit` are disallowed. `WebFetch` isn't allowed, as
  `--restricted` disables it. The project's `CLAUDE.md` still loads: `--restricted` skips it, so
  orbit names the agent's directory with `--add-dir` and sets
  `CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD=1`.
- `write`: also edit files, but run no commands. As at `read`, under `--restricted`, with `Edit`,
  `Write` and `NotebookEdit` allowed too and approved as they come (`--permission-mode
  acceptEdits`), and `Bash`, `PowerShell` and `Monitor`, which run commands, disallowed.
- `shell`: also run commands. Every tool call is auto-approved (`--permission-mode
  bypassPermissions`), so Claude can edit files and run commands without asking.

Without web access, `WebSearch` and `WebFetch` are disallowed at every level. Older frontends
and saved sessions speak of **tool access** instead, which orbit maps both ways: `off` is `none`
without web, `restricted` is `read` with web and `full` is `shell` with web; `write` reads as
`full` to them. A role sets its level and web access in its `[roles.<name>.tools]` table (see
[Roles and `.orbit/config.toml`](#roles-and-orbitconfigtoml)); every shipped role has web, and
`read` or `shell`.

### Running agents on Kiro

A role can run on [Kiro](https://kiro.dev) rather than Claude Code. Install the Kiro CLI, which
puts `kiro-cli` on your `PATH`, and log in once with `kiro-cli login`; agents use that login. Then
put roles on Kiro, in `.orbit/config.toml` or your `config.toml` (see
[Your machine's model, effort and runtime](#your-machines-model-effort-and-runtime)), or every role
that doesn't name its own runtime for a run with `--runtime kiro`:

```toml
[roles.coder]
runtime = "kiro"
model = "sonnet"  # Kiro's claude-sonnet-4.5; left out, Kiro picks with auto
```

Orbit looks for `kiro-cli` only when an enabled role runs on Kiro, and `orbit chat` stops with
status 2 when it's missing (`Roles coder use the runtime kiro, but kiro-cli isn't on PATH. Install
the Kiro CLI and log in, or set those roles' runtime to one you have.`). Each Kiro agent runs
`kiro-cli chat --output-format stream-json --agent orbit-<agent id>-<random hex> --agent-engine v2
--require-mcp-startup` in its workspace, with `--model` and `--effort` when it has them,
`--resume-id <session id>` on a conversation's later turns, so conversational roles such as the
planner carry their conversations on, and the message telling it to fetch its task. Kiro's agent
engine is pinned to V2, the one orbit was built and tested against, so a new default engine can't
change how agents run unnoticed. `--require-mcp-startup` has Kiro exit before the run starts,
spending no credits, when it can't reach orbit's MCP server: the agent crashes with `Kiro couldn't
connect to orbit's MCP server at <url>`, which never pauses the run. A run `kiro-cli` exits from
without saying how it ended is a crash too, with what it printed on stderr. Kiro's agents don't
get orbit's OTLP headers, which may hold your collector's key.

**Agent configs.** Kiro takes an agent's prompt, MCP servers and tools from its agent config, so
orbit writes one for each agent's run, `~/.kiro/agents/orbit-<agent id>-<random hex>.json`, named
for that run alone, so runs in other workspaces or projects never share or shadow it, readable by
you alone as it holds the agent's token, just before the agent starts, and removes it when the agent ends,
cancelled or crashed included; one a crash of orbit itself left behind is removed a day later, the
next time orbit starts its Kiro runtime. The config's prompt is orbit's rules and then the role's
instructions with the agent's skills (see [Skills](#skills)), as Claude's agents get them; its only MCP server is orbit's, by URL with the
agent's token (`includeMcpJson` is off, so no `mcp.json` of yours or the workspace's adds
others); and its tools are the orbit tools the role is granted, each named `@orbit/<tool>` (such
as `@orbit/get_task`), so, as on Claude, the agent isn't offered orbit's others, and the built-ins
the agent's workspace level and web access allow, all trusted up front:

- `none`: the role's orbit tools alone.
- `read`: the role's orbit tools and Kiro's read-only built-ins, `read`, `glob` and `grep`,
  which read and search files but neither write them nor run commands.
- `write`: those and `write`, which creates and edits files.
- `shell`: the role's orbit tools and every built-in (`@builtin`), which edit files and run
  commands without asking; without web access, every built-in but the web's and the experimental
  ones, named one by one.

With web access, `web_search` and `web_fetch` are added at `none`, `read` and `write`.

**Credits.** Kiro charges in credits, not tokens or dollars: a Kiro turn's cost is the credits it
reports, counted apart from dollars and never converted, so a task row shows `0.62 credits` and a
total holding both `$0.84 · 0.62 credits` (see [Tasks](#tasks)).

**Models.** Orbit gives Kiro the aliases `auto` (Kiro picks a model as it goes), `sonnet`
(`claude-sonnet-4.5`) and `haiku` (`claude-haiku-4.5`); Kiro has no Opus or Fable, so `opus` and
`fable` aren't aliases on Kiro rather than quietly meaning another model. A role on Kiro with no
model passes none, and Kiro uses `auto`. Any of Kiro's models can be named by its full id, a name of
lowercase letters, digits, dots and dashes with at least one dash, such as `glm-5` or
`qwen3-coder-next` (`kiro-cli chat --list-models` lists those your login has). A bare word, such
as `opus`, is taken for a mistyped alias and refused as the configuration loads:
`roles.coder.model = "opus": the runtime kiro takes the aliases auto, sonnet, haiku or a full id
of lowercase letters, digits, dots and dashes, with at least one dash.`. That includes the built-in
super-review lenses' `opus`, so a `drift-reviewer` on Kiro needs a model of Kiro's
(`[roles.drift-reviewer] model = "sonnet"`). Your `config.toml`'s `[runtimes.kiro.models]` adds
aliases (see [Models and their aliases](#models-and-their-aliases)).

**Effort.** Kiro takes every effort level, but whether it's used is up to the model, and Kiro says
when its model takes none, as `auto` doesn't. An agent given an effort on such a model runs
without it, and the conversation says so once for each role in a session (`kiro's model auto
ignores effort; coder runs without it.`), and again after orbit restarts or you switch sessions.

**Usage limits and errors.** An agent's error is Kiro's API not answering when it names a
connection failure (`dispatch failure`, as Kiro says when it can't reach its service), an HTTP
server error (`HTTP 503`, `status code: 500`) or an overload, which pauses the run as an outage
does, and ends a conversational role's turn in error (`Kiro's API isn't answering, so the planner
couldn't reply; send your message again later.`); otherwise it's Kiro's usage limit when it
mentions a limit, a quota or credits (`Monthly credit limit reached`), which pauses the run too.
Kiro's limits reset monthly and its errors give no reset time, so a run its limit stopped tries
again every hour (see **Usage limits** under [Tasks](#tasks)). Any other error fails the task with
Kiro's own message. Kiro's wordings for its limits and outages are mostly guessed, so if one of
them fails a task rather than pausing the run, or an error that's neither pauses it, please report
its message.
[docs/00032-feature-kiro-runtime.md](docs/00032-feature-kiro-runtime.md) records the
requirements.

### Usage limits

The Usage panel in the right column shows **Session** (the 5-hour window) and **Week** (all
models): the percent used, a bar that turns yellow at 75% and red at 90%, and when each resets, in
local time.

Orbit fetches them from the same undocumented endpoint Claude Code's `/usage` uses, with your
Claude login's OAuth token from `~/.claude/.credentials.json` (Linux), sent only to
`api.anthropic.com`. It fetches at startup, every 5 minutes, and after an agent's turn ends (at most
once a minute). When it can't get them (no Claude login or an API-key login, an expired login, rate
limiting, network errors), the panel says why and greys out the last numbers. The panel itself
is display only, but the latest usage it fetched also decides when a run stopped at the usage
limit starts again (see **Usage limits** under [Tasks](#tasks)).

`--no-usage` turns it off, and orbit then never reads the token.

### Serving the control plane

`orbit serve` runs orbit's backend, the control plane, on its own: it serves the protocol (see
[docs/protocol.md](docs/protocol.md#transport)) over a WebSocket, and the work goes on with no
frontend connected (to host it in a container, see
[Hosting in a container](#hosting-in-a-container)). One server serves many projects, its
workspaces, each with its own sessions, open session, work and lock, and it isn't tied to the
directory it starts in: it serves every workspace added with `--add PATH` (repeatable), now or by
an earlier `orbit serve` on the same state directory, so a plain `orbit serve` serves them all
again, and with none added yet it starts empty and says so. `--add` takes a project's directory, or
any directory in a git repository for the repository's top level; a path that doesn't exist, or
isn't a directory, stops it with status 2, as does one added now that can't be served (an
invalid `.orbit/config.toml`, no git identity for commits, a lock that can't be made or sessions
that can't be opened or imported, or a repository with no git on `PATH`, whose message ends
`Install git or put it on PATH: orbit needs it to work in a repository.`; a directory outside git
needs no git), which is left as it was rather than added, as are those added with it. A workspace added
earlier whose directory has gone since, or that can't be served for any of those reasons, is
skipped, with a warning naming it and why, and the rest are served. Before it listens, each
workspace served opens its latest session and starts its startup check and its tries of the
lock, with no frontend needed; a store that fails as one opens stops it with status 2. Frontends add and remove workspaces as it runs, with the protocol's
`AddWorkspace` and `RemoveWorkspace` (see
[docs/protocol.md](docs/protocol.md#workspaces)): adding takes an absolute path on the server's
host, a repository's top level stands for any directory in it, and the workspace opens its
latest session, takes its lock and runs its startup check, as at start; adding one already
served changes nothing. Removing one lets its lock go and keeps its sessions for when it's added
again; it's refused while the workspace runs work or another frontend views one of its
sessions, and if the store fails to record that it's removed, it stays served. A plain `orbit
serve` later serves those added, not those removed. A local `orbit
chat` works on its own repository alone and refuses both.

**The default user config.** When there's no `config.toml` in the config directory it uses (see
[Where orbit keeps things](#where-orbit-keeps-things)), `orbit serve` writes the user reference
config there, as `orbit init --user` does, and says so before its banner: `Wrote a default user
config to <path>; every setting is commented out at its default, uncomment what you change.` A
file already there, even an empty or invalid one, is left as it is, and a serve refused because
another runs on its state directory writes nothing. If it can't write the file, it warns
`Couldn't write a default user config to <path>: <error>` on stderr and serves with the
defaults. `orbit chat`, local or joining a server, never writes one.

**Cloning.** A server can also be given a repository by URL, with no one touching its
filesystem: `orbit serve --add <url>` clones it before serving, and a frontend's `AddWorkspace`
with a `url` is accepted at once and cloned in the background, its progress (`Receiving objects
42%`) reported to every frontend, then served like any added workspace. It takes `https://`,
`ssh://` and `file://` URLs, scp-style `user@host:path`, and, from a frontend, an absolute path
on the server's host, which is cloned rather than served in place (`--add` serves a path in
place). Clones go to `clone_dir` in `[server]`, by default `workspaces` in the state directory,
each in a directory named after the URL's last part without `.git` (`proj` for
`git@github.com:o/proj.git`), or `proj-2`, `proj-3` and so on when that's taken; orbit marks
these workspaces as managed, clones it made. A clone that fails says git's message (`orbit serve
--add` stops with status 2), and one a frontend added that then can't be served says why,
both starting `Couldn't clone <url>: `; either leaves nothing behind, as does a clone `orbit serve --add` made
that it then can't serve, along with every other clone it made that run; one still under way
when the server stops is stopped and removed. The same URL can't be cloned twice at once.
`--add <url>` clones every time it's given, even a URL an earlier run cloned and still serves,
so after the first run start the server with a plain `orbit serve`, which serves its clones
again. In the TUI, the
workspace picker shows a clone's progress in a row of its own (see [Workspaces](#workspaces)).

**Watching what runs.** A frontend that shows more than one workspace at a time can watch
the control-plane stream, with the protocol's `Watch(["control_plane"])` (see
[docs/protocol.md](docs/protocol.md#the-control-plane-stream)): it's told every agent running in
any workspace served (its workspace, session, role and task), again whenever one starts or
exits, and what turns have cost in each workspace and in all, today (since midnight in the
server's local time) and over its lifetime, again after each turn finishes. `Watch([])` stops
it; a frontend that never watches is sent neither.

**Purging.** A frontend removing a workspace can have its records deleted too, with
`RemoveWorkspace`'s `purge`: under the same refusals as removing, its sessions, their events, its
review count, record moves, reports, session locks, fallback files and registry entry go, so adding it again
starts afresh, and so does a managed clone's directory. A directory orbit didn't clone into is never
deleted. A clone holding work that exists nowhere else, uncommitted changes, stashes or commits on
any branch, or on a detached HEAD, that its remote doesn't have, isn't purged: the refusal lists
what would be lost (`1 commit on main not on its remote`), and nothing is removed until it's pushed
or dropped. Nor is a workspace another orbit owns, such as a local `orbit chat` in its repository
holding its lock while the server serves it read-only: the purge is refused as `busy`, naming the
owner (`Can't purge <path>: an orbit chat, pid 4242 owns its repository.`), before anything is
removed, though removing it without purging still works, and once the server takes the repository
over it's purged like any other. The server holds the workspace's lock until the purge is done, so
no local orbit starts on it meanwhile. Its files go before its records, so if one can't be deleted
the workspace is removed but stays registered, and the refusal says how to finish (`Removed <path>,
but couldn't purge it: …; run orbit db forget <path> to finish.`): the server no longer serves it,
so purging it there again can't, but `orbit db forget` on the server's machine finishes the job,
even while the server runs, and even for a clone's directory left partly deleted, which is moved
aside to `.<name>.purging` before it's deleted. A workspace no server serves, such as one only a
local `orbit chat` used, is purged with `orbit db forget` too (see [Where orbit keeps
things](#where-orbit-keeps-things)). In the TUI, `x` in the workspace picker offers `Delete its
sessions too` beside keeping them (see [Workspaces](#workspaces)).

Git clones as the server's account, with its credential helpers and SSH agent, and never
prompts: `GIT_TERMINAL_PROMPT=0`, and SSH runs with `-o BatchMode=yes` added to any
`GIT_SSH_COMMAND` or `core.sshCommand` you set. Frontends never send credentials, so a private
repository needs the server's account to have access to it already: an SSH key (in its
`~/.ssh`, or its agent) or a git credential helper (`git config --global credential.helper
store`, say). A clone that fails for want of them says so: `The server's account needs access
to this repository: an SSH key or a git credential helper.` It takes the backend flags `chat` has (`--model`, `--tools`, `--runtime`,
`--verify`, `--worktree`, `--review`, `--usage`, `--profile`, which writes `serve.prof` and
`serve-blocked.log`), which apply to every workspace it serves, each reading its own
`.orbit/config.toml`, `--state-dir` and `--config-dir`, and:

- `--add`: a workspace to serve, by its path or a URL to clone (see **Cloning** above),
  repeatable.
- `--host`: the address to listen on, by default `127.0.0.1`. Without TLS only loopback is
  allowed (`127.0.0.1`, `::1`, `localhost`); another host stops it with status 2, pointing at
  `--tls`. With TLS any address is.
- `--port`: the port, by default 7433; 0 lets the system choose one. A port in use stops it with
  status 2, naming the port.
- `--tls`, `--cert`, `--key` and `--client-ca`: how it serves TLS (see **TLS** below).

In a git repository, unless `--no-worktree` is given, orbit commits the coder's work, so `orbit
serve` checks as it starts that git has an identity for commits in each workspace's repository: `user.name` and
`user.email` from the repository's, your global or the system git config, or the
`GIT_AUTHOR_*` and `GIT_COMMITTER_*` environment variables. Without one it stops with status 2
for a workspace added with `--add`, and skips one added earlier with a warning, saying to set them (`git config --global user.name "Your Name"` and `git config --global
user.email you@example.com`) or, in a container, to mount your `~/.gitconfig` into it.

Each workspace opens its most recently active saved session that no other orbit has open, or a
new one when there's none; frontends pick another in their session picker. Once listening it
prints one line with its URL, each workspace it serves and whether it owns its repository or is
read-only there (naming the owner), or that it serves none yet, and the token file (under mTLS,
the client CA), such as `Serving at ws://127.0.0.1:7433/: /home/me/code/orbit as its owner;
/home/me/code/other read-only, as an orbit chat, pid 4242 owns it. Frontends show the token in
/home/me/.config/orbit/token.`, then one line as each frontend connects (with the name its
`Hello` gives and its address, and under mTLS its certificate's subject and SHA-256 fingerprint)
and disconnects, and one as it stops; a connection closed without a `Hello`, like the probe `orbit
chat` makes to find a server, gets no line. Warnings and errors go to stderr.

One `orbit serve` runs per account and machine, or rather per state directory: while it runs,
`run/server.json` in the state directory, readable by you alone, holds its URL and process id,
and over TLS the CA a frontend on the same machine trusts and the hostname it connects by (see
**Finding the server** below); it's removed as it stops. From its start it also holds
`run/serve.lock` there, so that of two started together one alone serves. A second `orbit serve`
on the same state directory stops with status 2, saying `orbit serve is already running at <url>
(pid N); use --state-dir for a separate one.` (or `running on <state directory>` before the first
has written its run file); a run file left by a serve that didn't stop cleanly, whose process is
gone or is the new serve itself (as pid 1 in a container always is), is replaced.

The first `ctrl+c` (or SIGTERM) stops it: it stops accepting frontends (one that arrives then is
refused with HTTP 503), cancels the work in progress (stopping the agents and revoking their
tokens), writes the event log, closes every frontend's connection saying the server is shutting
down, and exits. A second `ctrl+c` exits at once.

**Health checks.** A service manager or container orchestrator can watch `orbit serve` on its
main port, without the token, with `GET /healthz` and `GET /readyz`; both answer in
`application/health+json`, and the status code is what counts:

| Path | Answer | When |
| --- | --- | --- |
| `/healthz` | 200 `{"status": "pass"}` | the server is running |
| `/readyz` | 200 `{"status": "pass"}` | it's serving, with the store open, the workspaces loaded and storage working |
| `/readyz` | 200 `{"status": "warn", "output": "read_only"}` | another orbit owns the repository of a workspace served, so it's read-only there |
| `/readyz` | 503 `{"status": "fail", "output": "starting"}` | it isn't accepting frontends yet |
| `/readyz` | 503 `{"status": "fail", "output": "shutting_down"}` | it's stopping |
| `/readyz` | 503 `{"status": "fail", "output": "storage_halted"}` | storage is halted until resumed |

They say nothing more: no version, paths or details. Under mTLS they answer without a client
certificate too, so a probe needs no secrets.

**The token.** A frontend connects by showing the token in `token` in the config directory, sent
as `Authorization: Bearer <token>`; without it the connection is refused with HTTP 401. `orbit
serve` makes it on first start, 32 random bytes, in a file readable by you alone, and reuses it
after, making its directory readable by you alone if it has to make it. The directory must not
be writable by others, who could replace the token with one they know: a token file in a directory
others can write, or a token file others can read, stops it with status 2 and the `chmod 700` or
`chmod 600` that fixes it (under mTLS, which asks for no token, it's never read or made). Two `orbit serve`s making the token at once agree on it: the first to
write it wins, and the other uses that one. The
token grants full control of the control plane: anyone who has it can run agents in your
repository with the access you give them. It's never printed or logged; don't share it. To connect
from another machine, copy it over a trusted channel, such as `scp ~/.config/orbit/token
other:.config/orbit/token`, and reach the server over TLS (see **TLS** below), or through an SSH tunnel to
a loopback server, such as `ssh -L 7433:127.0.0.1:7433 server`. The token stays required over
TLS; under mTLS the client certificate replaces it (see **Client certificates** below).

`orbit token rotate [--config-dir PATH]` replaces the token with a new one, written whole or not at
all and readable by you alone, and says so, naming the file but never the token. A running `orbit
serve` reads the token for each frontend that connects, so the new one takes effect at once:
frontends connecting with the old token are refused with HTTP 401, while those already connected
stay connected. If a token leaks, rotate it, then restart `orbit serve` to drop every connection
made with it. An `orbit chat` reads its token file again each time it reconnects, so one connected
on the server's machine picks up the new token when it reconnects, while a frontend on another
machine needs the new copy first. Copy the new token to your other machines as before, over a
trusted channel.

The `[server]` table in your `config.toml` sets where it listens, the largest message either
way, how it serves TLS, where it clones repositories added by URL, how many coders run at
once and what frontends may browse; the flags override it. The server enforces `max_message_mb` on what
it accepts and on what it sends, and chats take whatever size their server sends, so raising it
on the server is enough:

```toml
[server]
host = "127.0.0.1"   # beyond loopback only with TLS
port = 7433          # 0 lets the system choose
max_message_mb = 64  # a larger message closes the connection
tls = "off"          # "off", "tls" or "mtls" (--tls)
cert = "/home/me/.config/orbit/tls/server.pem"      # the server certificate (--cert)
key = "/home/me/.config/orbit/tls/server-key.pem"   # its private key, chmod 600 (--key)
client_ca = "/home/me/.config/orbit/tls/ca.pem"     # signs client certificates, for mtls (--client-ca)
ca = "/home/me/.config/orbit/tls/ca.pem"            # the CA that signed cert
revoked = []         # SHA-256 fingerprints of client certificates refused under mtls
local_client_cert = "/home/me/.config/orbit/tls/local.pem"      # shown by chats here, under mtls
local_client_key = "/home/me/.config/orbit/tls/local-key.pem"   # its private key, chmod 600
clone_dir = "/srv/orbit/workspaces"  # where repositories added by URL are cloned
max_coders = 4       # coders running at once across the workspaces; 0 for no cap
browse_root = "/srv/repos"  # the one tree frontends may browse and add from; unset: anywhere
```

**Taking turns.** `max_coders` (4 unless set; 0 for no cap) caps how many tasks whose roles have
`workspace = "worktree"`, the coder's and configurator's among the built-in roles, run at once
across every workspace the server serves: tasks, fixes and startup-check fixes alike. Each task takes a coder's slot as its agent starts and gives it back once it has
ended, its verification and merge included, however it ends; while every slot is taken, it
waits in line behind those that asked before it, and a workspace's next task joins the back, so
workspaces take turns. A run waiting stays running, and its session's state says where it is
in line (`waiting_for_coder`, see [docs/protocol.md](docs/protocol.md#session-state)), which the
session picker, the line above the prompt of a session viewed read-only, the task list and the
workspace picker show (`waiting for a coder: 2nd in line`, `⏳ waiting: 4 coders busy`,
`waiting: 2nd`);
`ctrl+s` takes it out of line and holds it, as it stops any run. A run waiting follows its
board: it leaves the line as soon as its next task no longer takes a slot (removed, or one taking
none put ahead), running that task or finishing, and keeps its place, and then its slot, for a coder
task put ahead of the one it waited for. Reviews, super reviews, the planner and tasks of roles
working elsewhere don't count and never wait, and a run stopped at the usage limit or an API outage holds
no slot until it starts again. A local `orbit chat` serves one workspace and has no cap.

**Browsing.** Frontends can list the directories on the server's host, as its account sees
them, to find a repository to add (the protocol's `ListDirectory`, see
[docs/protocol.md](docs/protocol.md#workspaces)): repositories first, each marked, and the
workspace served at each, if any; the listing comes from the server, so it's the server's
filesystem a frontend on another machine browses. With `browse_root` set, an absolute directory,
frontends may browse and add workspaces by path within it alone, symlinks followed, so a link
inside it can't lead out, nor a path in a repository whose top level is outside it, and clone a repository on the server's host (an absolute path or a
`file://` URL) from within it alone too; remote URLs aren't fenced, and clones still go to
`clone_dir`. Unset, the server's account may browse
whatever it can read. Browsing starts in the directory holding the workspace added last (by
`AddWorkspace`, `--add` or a clone), if it's still there and inside `browse_root`; else at
`browse_root`, if set, else the server account's home directory. A local `orbit chat` refuses browsing.

Paths in `[server]` may start with `~`, and a relative one is taken from the config directory,
so `cert = "tls/server.pem"` names `~/.config/orbit/tls/server.pem`; relative `--cert`, `--key`
and `--client-ca` are taken from the directory `orbit serve` starts in. `browse_root` is the
exception: it must be an absolute path to a directory.

An unknown key in `[server]`, or a value of the wrong type or out of range, stops `orbit serve`
with status 2 and a message naming the file and the key.

**TLS.** `orbit serve` serves in one of three modes, set by `tls` in `[server]` or `--tls`:

| Mode | URL | Use it when |
| --- | --- | --- |
| `off` (the default) | `ws://` | every frontend is on the same machine, or reaches it through an SSH tunnel or a reverse proxy that terminates TLS; plaintext listens on loopback alone |
| `tls` | `wss://` | frontends on other machines connect directly: traffic is encrypted, the server is verified by its certificate, and frontends show the token |
| `mtls` | `wss://` | each frontend machine should have an identity of its own that can be revoked alone: frontends show a client certificate the client CA signed rather than the token |

With `tls`, `orbit serve` needs `cert`, the server certificate, and `key`, its private key, both
PEM files; a mode missing one stops it with status 2, naming the key and its flag (`mtls` also
needs `client_ca`). Before listening it checks them, stopping with status 2 and the fix if the key
can be read by anyone but you (`chmod 600 <path>`), a file can't be read or isn't PEM, the key
isn't the certificate's, or the certificate has expired or isn't valid yet (naming its dates). A
certificate expiring within 14 days starts it with a warning. In a container, mount the
certificate and key with the config directory (see [Hosting in a container](#hosting-in-a-container)). The certificate is read once, at
start: to renew it, replace the files (`orbit certs server` does) and restart `orbit serve`;
frontends reconnect on their own.

**Certificates.** `orbit certs` makes them all: a private CA, the server's certificate, and one
for each client machine under mutual TLS, bundled to copy to it; it renews them, lists them for
revoking, and leaves the CA's key wherever you keep it. (Or make them with openssl, as in
**Certificates with openssl** below.) To set up, `orbit certs init` makes a private CA and a
server certificate it signs, for the hostnames and IP addresses frontends reach the server by
(here `orbit.example.lan` and its address):

```sh
orbit certs init orbit.example.lan 192.168.1.20
```

It writes them to `certs/` in the config directory (`--config-dir` applies): `ca.pem` and
`ca-key.pem`, the CA, and `server.pem` and `server-key.pem`, the server's certificate and key, the
keys and `certs/` readable by you alone. The server certificate holds the names given, IP addresses
as such, then `localhost` and `127.0.0.1`, so chats on the server's machine reach it too; with no
names, it's for the machine's hostname. Keys are Ed25519; `--key-type p256` makes ECDSA P-256 keys
instead, for a browser or load balancer in front that needs them. The CA is valid for 10 years and
the server certificate for one, or `--days` (up to 3650; the CA stays 10 years). It leaves your
`config.toml` alone, printing the `[server]` lines to put there for mutual TLS (`tls = "mtls"`, and
`cert`, `key` and `client_ca` naming the files); for TLS without client certificates, use `tls =
"tls"`, with `ca` in place of `client_ca`. `ca-key.pem` signs certificates the server trusts, so
keep it secret (see **Keeping the CA's key offline** below).

A second `init` stops with status 2, as a new CA would invalidate every client certificate the
old one signed; `--force` replaces it. Any of the four files already there are first moved to
`certs/old-<UTC timestamp>/`, so nothing is lost. A name that's neither a hostname (dot-separated
labels of up to 63 letters, digits, `-` and `_`, none starting or ending with `-`, the first maybe
`*`, as in `*.example.com`, and maybe a dot at the end, up to 253 characters in all without it) nor
an IP address stops it with status 2 before anything is moved, and files that can't be moved or
written stop it with status 2, naming the file and the fix. The CA is named `orbit CA (<hostname>)`
and the server certificate for its first name; a name past the 64 bytes a certificate's name holds
is cut short there with `…`, while the names the certificate holds, which clients check, stay
whole.

Under `tls`, `server.pem` and `server-key.pem` stay on the server; copy `ca.pem` and the token to
each client machine over a trusted channel, such as `scp`. Then connect by a name the certificate
gives, trusting the CA (see **Connecting** below):

```sh
orbit chat --connect wss://orbit.example.lan:7433/ --ca ~/.config/orbit/tls/work-ca.pem
```

To renew the server certificate, before it expires (`orbit certs list` shows when) or to change
its names, run `orbit certs server` with the names (none for the machine's hostname, as for
`init`):

```sh
orbit certs server orbit.example.lan 192.168.1.20
```

It moves `server.pem` and `server-key.pem` to `certs/old-<UTC timestamp>/` and writes new ones
the CA signs, holding the names, `localhost` and `127.0.0.1`; `--key-type` and `--days` work as
for `init`. `orbit serve` uses them once restarted. The CA stays, so clients need nothing new.
Without `ca.pem` it stops with status 2, pointing to `orbit certs init`, and without the CA's key
it stops with status 2, naming `--ca-key` (see **Keeping the CA's key offline** below).

**Client certificates.** With `tls = "mtls"` (`--tls mtls --client-ca <path>`), `orbit serve`
needs `client_ca` too, the CA that signs client certificates. The TLS handshake asks for a
certificate and refuses one that CA didn't sign before any WebSocket opens; a client that shows
none is let through the handshake, for the health checks, but turned away from the WebSocket,
and every other path, with HTTP 401. Either way `orbit serve` prints a line saying why. The
certificate is the client's identity: the token isn't asked for, and any sent is ignored, so
`orbit serve` neither reads nor makes the token file, and its directory's permissions don't matter. Each
connect line names the certificate's subject and SHA-256 fingerprint, such as `orbit-chat
connected from 192.168.1.30:51234 as CN=laptop (3F:A2:…:9C)`.

`orbit certs client` issues a certificate for each client machine, signed by the CA `orbit certs
init` made, which `init`'s lines name as `client_ca` too:

```sh
orbit certs client laptop
```

It writes `clients/laptop.pem` and `clients/laptop-key.pem` in `certs/`, the key readable by you
alone: a certificate named `CN=laptop`, for client authentication, valid for a year or `--days`,
with `--key-type` as for `init`. It prints their paths and the certificate's SHA-256
fingerprint, as connect lines show it and `revoked` takes it. As the name names the files, it's
up to 64 letters, digits, dots, dashes and underscores, starting with a letter or digit and not
ending in `-key` in any case, as `laptop-key.pem` is `laptop`'s key, so a client named
`laptop-key` would share it; another stops it with status 2, writing nothing. Bundle them for the
client machine with `--bundle`, as below, or copy the pair and `ca.pem` there over a trusted
channel, such as `scp`, for `orbit chat`'s `--cert`, `--key` and `--ca`. A missing `ca.pem` or CA
key stops it with status 2, as for `orbit certs server`.

A name that already has a certificate stops it with status 2, as a new one would leave the old
working. `--force` issues a new one anyway, moving the old pair to `certs/old-<UTC timestamp>/`
and printing the old certificate's fingerprint, to add to `revoked` (see below) to stop it
working:

```sh
orbit certs client laptop --force
```

`orbit chat` with `--cert` and `--key` shows the certificate rather than the token, so they
don't go with `--token-file`; one without the other, a key others can read (`chmod 600`), or
files that can't be read or don't match stop it with status 2.

**Bundles.** `--bundle <file>` writes, besides the pair, one tar holding all the client machine
needs, readable by you alone: `ca.pem`, `laptop.pem`, `laptop-key.pem` (readable by its owner
alone in the tar too) and `remote.toml`, the lines that name the server in the client's
`config.toml`, with the files where they're unpacked, in `~/.config/orbit/certs/laptop/`:

```sh
orbit certs client laptop --bundle laptop.tar
```

```toml
# Add these lines to ~/.config/orbit/config.toml, then connect with orbit chat --remote laptop.
[remotes.laptop]
url = "wss://orbit.example.lan:7433"
ca = "~/.config/orbit/certs/laptop/ca.pem"
cert = "~/.config/orbit/certs/laptop/laptop.pem"
key = "~/.config/orbit/certs/laptop/laptop-key.pem"
```

`url` is `wss://` with the server certificate's first name (the first name given to `init` or
`server`) and `port` in `[server]` (7433 unless set), or the `wss://` URL `--url` gives, such as
`--url wss://orbit.example.com:9000` for a proxy in front. These stop it with status 2 before
anything is issued: no `server.pem` without `--url` (naming `--url`), `--url` without
`--bundle`, a `--url` that isn't `wss://` (`ws://` too, as the client certificate works over TLS
alone), an invalid `config.toml`, and a file already at the bundle's path, which `--force`
replaces (issuing a new certificate for a client that has one, as above). A bundle that can't be
written stops it with status 2 once the pair is written, naming the file. Copy the bundle to the
client machine over a trusted channel, unpack it into the directory its `remote.toml` names,
keeping the files' permissions (`tar -p`), add its lines to the client's `config.toml`, and
connect by the remote's name:

```sh
scp laptop.tar laptop.lan:                      # on the server, to the laptop
# On the laptop.
mkdir -p -m 700 ~/.config/orbit/certs/laptop
tar -xpf laptop.tar -C ~/.config/orbit/certs/laptop && rm laptop.tar
cat ~/.config/orbit/certs/laptop/remote.toml >> ~/.config/orbit/config.toml
orbit chat --remote laptop
```

The bundle holds the client's key, so remove it from both machines once it's unpacked.

`orbit certs list` shows each certificate in `certs/`, one per line, leaving out those moved to
`old-<UTC timestamp>/`: its kind (`CA`, `server` or `client`), its name (its CN, or a client's
file name), the names a server certificate holds, the date it expires and the days left, and its
SHA-256 fingerprint. It marks one past its expiry date `expired`, one expiring within 14 days
`expires soon` (renew it before then), one whose validity hasn't started `not yet valid`, and a
client certificate whose fingerprint is in `revoked` (see below) `revoked`:

```text
CA      orbit CA (box)                   2036-10-22  3650 days left              E4:53:…:1C
server  box (box, localhost, 127.0.0.1)  2027-10-25  365 days left               CF:75:…:B1
client  laptop                           2027-10-25  365 days left, revoked      FE:01:…:DE
client  phone                            2026-11-04  10 days left, expires soon  F7:4D:…:89
```

Without `certs/` it says there are no certificates, pointing to `orbit certs init`. A file there
that isn't a certificate in PEM, or an invalid `config.toml`, stops it with status 2.

To revoke a lost machine's certificate, find its fingerprint on its line of `orbit certs list`
(or its connect line, or what `orbit certs client` printed) and add it (in either case, with or
without colons) to `revoked` in `[server]`; `orbit certs list` then marks it `revoked`. Each
entry must be a full SHA-256 fingerprint, all 64 hex digits, as the connect line or `openssl x509
-noout -fingerprint -sha256` shows it; one cut short, with a stray character or from SHA-1 could
never match, so it's refused as invalid, naming the entry:

```toml
[server]
revoked = ["3F:A2:…:9C"]
```

`orbit serve` reads `revoked` afresh for each new connection, so there's no restart: the next
connection with that certificate is refused at the upgrade with HTTP 403, naming its fingerprint,
while one already open stays open until it disconnects (restart `orbit serve` to drop it). While
the config file is invalid, it warns and keeps the fingerprints it read last.

**Keeping the CA's key offline.** `ca-key.pem` signs the certificates the server and its clients
trust, so whoever reads it can make their own. `orbit certs` leaves it in `certs/`, so the
server's account can renew the server certificate and issue client certificates unattended; to
keep it off the server, move it, once `init` is done, to a drive kept offline or another machine:

```sh
mv ~/.config/orbit/certs/ca-key.pem /media/offline/orbit-ca-key.pem
```

`orbit serve` never reads it (`client_ca` is `ca.pem`, which stays). Then `orbit certs server`
and `orbit certs client` take `--ca-key` with where it is, with the drive mounted; without it they
stop with status 2, saying the CA's key isn't in `certs/` and naming `--ca-key`:

```sh
orbit certs client laptop --ca-key /media/offline/orbit-ca-key.pem
```

A key that isn't the CA's in `ca.pem`, or isn't an Ed25519 or ECDSA key in PEM without a
passphrase, stops them with status 2 too.

**Certificates with openssl.** Or make the CA and the server's certificate with openssl, naming
the server's hostname (here `orbit.example.lan`, and its address) as a subject alternative name,
which clients check. The CA must say it signs certificates (`keyUsage`), or clients refuse the
server's certificate. With Ed25519 keys:

```sh
mkdir -p ~/.config/orbit/tls && cd ~/.config/orbit/tls
# The CA: keep ca-key.pem secret, ideally off the server; ca.pem goes to every client.
openssl req -x509 -newkey ed25519 -nodes -days 3650 -subj "/CN=orbit CA" \
  -addext "keyUsage=critical,keyCertSign,cRLSign" -keyout ca-key.pem -out ca.pem
# The server's key and certificate, signed by the CA.
openssl req -newkey ed25519 -nodes -subj "/CN=orbit.example.lan" \
  -keyout server-key.pem -out server.csr
openssl x509 -req -in server.csr -CA ca.pem -CAkey ca-key.pem -days 365 -out server.pem \
  -extfile <(printf "subjectAltName=DNS:orbit.example.lan,IP:192.168.1.20\nextendedKeyUsage=serverAuth")
chmod 600 ca-key.pem server-key.pem
cd -
orbit serve --tls tls --cert ~/.config/orbit/tls/server.pem \
  --key ~/.config/orbit/tls/server-key.pem --host 0.0.0.0
```

With ECDSA P-256 keys, for a browser or load balancer in front that needs them, each `openssl req`
takes `-newkey ec -pkeyopt ec_paramgen_curve:P-256` in place of `-newkey ed25519`:

```sh
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 3650 \
  -subj "/CN=orbit CA" -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -keyout ca-key.pem -out ca.pem
openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=orbit.example.lan" \
  -keyout server-key.pem -out server.csr
```

To make a client certificate with openssl, signed by the CA above (which may serve as
`client_ca` too), make its key on the client and sign its request on the machine holding
`ca-key.pem` (for P-256, `-newkey ec -pkeyopt ec_paramgen_curve:P-256` again):

```sh
# On the client: its key, which never leaves it, and a request to sign.
mkdir -p ~/.config/orbit/tls && cd ~/.config/orbit/tls
openssl req -newkey ed25519 -nodes -subj "/CN=laptop" -keyout laptop-key.pem -out laptop.csr
chmod 600 laptop-key.pem
# On the CA's machine, given laptop.csr: the certificate, sent back to the client.
openssl x509 -req -in laptop.csr -CA ca.pem -CAkey ca-key.pem -days 365 -out laptop.pem \
  -extfile <(printf "extendedKeyUsage=clientAuth")
# Its fingerprint, as orbit serve shows it.
openssl x509 -in laptop.pem -noout -fingerprint -sha256
```

The server keeps `server.pem`, `server-key.pem` and `ca.pem` (as `client_ca`); each client keeps
its own `laptop.pem` and `laptop-key.pem` and a copy of `ca.pem` to verify the server by. Only
certificates and requests travel, never a key; `ca-key.pem` is best kept off both. Serve and
connect with:

```sh
orbit serve --tls mtls --cert server.pem --key server-key.pem --client-ca ca.pem --host 0.0.0.0
orbit chat --connect wss://orbit.example.lan:7433/ --ca ca.pem --cert laptop.pem --key laptop-key.pem
```

**TLS and connection errors.** Each message `orbit serve` stops (or warns) with, and each one
`orbit chat` stops with or shows when it can't connect, starts with what's wrong, then names the
setting, file or URL:

| Message | Fix |
| --- | --- |
| The TLS mode is missing a file. | Set the key it names in `[server]`, or pass its flag (`--cert`, `--key`, `--client-ca`). |
| Plaintext is for loopback alone. | Serve with `--tls tls`, a certificate and key, or listen on `127.0.0.1` and reach it through an SSH tunnel. |
| A TLS file can't be read. | Check the path it names, in `[server]` or the flag, and that the file is PEM (an unencrypted key). |
| The private key can be read by others. | Run the `chmod 600 <path>` it gives. |
| The certificate and key don't match. | Give the key the certificate was made for, or make a new certificate for the key. |
| The server certificate has expired. | Renew it, with `orbit certs server` or by replacing the file, and restart `orbit serve`. |
| The server certificate isn't valid yet. | Check the machine's clock, or make a certificate valid from now. |
| The server certificate expires soon. | A warning: renew it and restart `orbit serve` before the date it names. |
| A client showed no certificate. | Printed by `orbit serve` under mTLS, and the body of the HTTP 401: make the client a certificate the client CA signs, and connect with `--cert` and `--key`. |
| A client's certificate isn't signed by the client CA. | Printed by `orbit serve` under mTLS: sign the client's certificate with the CA in `client_ca`, or set `client_ca` to the CA that signed it. |
| The client's certificate is revoked. | The body of the HTTP 403: give the client a new certificate, or remove its fingerprint from `revoked` to admit it again. |
| The server's certificate isn't signed by a trusted CA. | Pass `--ca` with the CA file that signed the server's certificate (the server's `ca.pem`), or set the remote's `ca`. |
| The hostname doesn't match the server's certificate. | Connect by a name the certificate gives as a subject alternative name, or reissue it with the name you connect by. |
| The server's certificate can't be used. | It fails verification for the reason given, such as having expired: renew it on the server, or check the client machine's clock. |
| The server isn't speaking TLS. | Connect with `ws://` to a server on loopback, or serve it with `--tls tls`. |
| The server is speaking TLS. | Connect with `wss://` rather than `ws://`. |
| Plaintext is refused beyond loopback. | Connect with `wss://` to a server serving TLS, or through an SSH tunnel to a loopback address. |
| The CA file can't be read. | Check the path given to `--ca`, or the remote's `ca`, and that the file is a PEM certificate. |
| The token file can't be read. | Check the path given to `--token-file`, or the remote's `token_file`, and that it holds the token `orbit serve` uses. |
| The token file is empty. | Copy into it the token `orbit serve` uses, or name another with `--token-file`. |
| The control plane refused the token. | Give it the token `orbit serve` uses: copy it to the file named, or name another with `--token-file`. |
| The orbit serve running here refused the token. | Give it the token `orbit serve` uses, or pass `--local` to run one here. |
| The server requires a client certificate. | The server serves mTLS: pass `--cert` and `--key` with a certificate its client CA signed. |
| The server rejected the client certificate. | Use a certificate signed by the CA the server has as `client_ca`. |
| The server has revoked the client certificate. | Ask the server's operator for a new certificate, or to remove its fingerprint from `revoked`. |
| The server wants a token, not a client certificate. | The server doesn't serve mTLS: pass `--token-file` (or nothing, for the default) rather than `--cert` and `--key`. |
| The client certificate can't be used. | Check the paths given to `--cert` and `--key`, and that the key is the certificate's. |
| A client certificate goes with its key. | Pass `--cert` and `--key` together. |
| Local discovery won't work without a CA. | A warning from `orbit serve` over TLS: set `ca` (or, under mTLS, `client_ca`) in `[server]`, or join with `orbit chat --connect` and `--ca`. |
| Local discovery won't work with this certificate. | A warning from `orbit serve` over TLS: add `localhost` (or the host it listens on) to the certificate as a subject alternative name, or join with `orbit chat --connect` by a name it gives. |
| Local discovery under mutual TLS needs a client certificate. | Set `local_client_cert` and `local_client_key` in `[server]` to a certificate the client CA signed and its key. |

**Connecting.** `orbit chat --connect <url>` joins a running `orbit serve`, starting with the
workspace picker (see [Workspaces](#workspaces)), then the session picker, which offers to resume
the session the workspace has active (see [Sessions](#sessions)), rather than running a control
plane of its own. It takes a `wss://` URL, to a server serving
TLS, or a `ws://` one to loopback (`127.0.0.1`, `::1`, `localhost`); a `ws://` URL to any other
host stops it with status 2 before connecting, as it would carry the token unencrypted. Over TLS
it always verifies the server: its certificate must be signed by the CA in the file `--ca <path>`
names, or by one the system trusts without `--ca`, and must name the host connected to. There's
no way to turn either check off. A CA file that can't be read stops it with status 2. It shows
the token in `token` in the config directory, or in the file `--token-file <path>` names; a token
file that can't be read stops it with status 2. To a server serving mTLS it shows the client
certificate `--cert <path>` and `--key <path>` give instead (see **Client certificates** above). The backend flags
(`--model`, `--tools`, `--runtime`, `--verify`, `--worktree`, `--review`, `--usage`, `--profile`)
configure the control plane, so with `--connect` they stop it with status 2: give them to
`orbit serve`.
So does `--state-dir`, which says where a control plane run here keeps its state, and so finds
one running here, neither of which a chat joining by URL does.
`--new` and `--name` skip the session picker and open a new session in the workspace picked, as
picking `New session` does. Any
number of chats can connect at once, each showing what the others do; quitting one disconnects it
and leaves the server running.

If the connection is lost, the chat reconnects on its own, waiting half a second at first and
doubling the wait up to ten seconds, and catches up on what it missed. Meanwhile "Reconnecting to
<url>…" shows by the prompt, and a command is refused with "Not connected". After two minutes a
modal, "Lost the control plane at <url>", offers "Keep trying" or "Quit". When the server says
it's shutting down, "The control plane stopped" opens at once, with "Keep trying" preselected and
reconnecting going on behind it; either modal closes once it's connected again. A token the server
refuses shows a message naming the token file, and the chat quits once it's closed, without
retrying; so does a connection that can't be made safely as asked: a server certificate that
isn't trusted, doesn't name the host or fails verification otherwise, a server speaking TLS to
a `ws://` URL or plaintext to a `wss://` one, or under mTLS a client certificate missing,
rejected or revoked, each shown with its message from the table above. A server closing the
connection before answering is taken as speaking TLS, or as refusing the client certificate, only
until the chat first connects; after that it's retried, as a server restarting, or a proxy whose
backend is down, closes connections that way too. Likewise "Disconnected", giving the reason, shows when the connection closes in a way
reconnecting would only repeat: a message over the size limit, sent either way, the server
refusing the chat's `Hello` as incompatible (a chat and a serve speaking different protocol
versions, as after upgrading one of them), or an event from the server the chat can't read.

**Finding the server.** Without `--connect`, `orbit chat` looks for the `orbit serve` running on
its state directory, from the run file there, and connects to it as `--connect` does, the
workspace picker highlighting the workspace of the repository it runs in, or offering to add it,
printing nothing extra: the backend flags stop
it with status 2, saying they belong on `orbit serve` or call for `--local`, and `--new` and
`--name` open a new session in the workspace picked. A run file whose process is gone, or a server that
can't be reached at all, is ignored, and the chat runs in-process as usual. A server found is never
bypassed: if it refuses the token, or the token file can't be read, the chat stops with status 2,
naming the token file, and if it refuses the handshake, such as a revoked client certificate or
one its client CA didn't sign, or a client certificate it requires and wasn't shown, the chat
stops with status 2 saying what's wrong, as listed in **TLS and connection errors** above, and that
`--local` runs one here instead. `--ca` given replaces the CA the run file records, and
`--token-file`, or `--cert` and `--key`, the token or the local client certificate, as they do
with `--remote`. Only servers of the same account on the same machine are found this way; for
any other, give `--connect` its URL, or name it in `[remotes]`. `--local` skips the search and
always runs in-process, taking the backend flags; it can't go with `--connect` or `--remote`.
A chat running in-process, with `--local` or with no server found, has nothing to show
`--token-file`, `--ca`, `--cert` or `--key`, so they stop it with status 2 rather than being
ignored. `--state-dir`, which it finds a server by, and the backend flags work as ever.

A server serving TLS is found too. Its run file records the CA to trust, `ca` in `[server]`, or
`client_ca` without one, and the hostname to connect by: one its certificate gives as a subject
alternative name, `localhost` first for a server listening on every address, then `127.0.0.1` for
`0.0.0.0`, or `::1` and then `127.0.0.1` for `::`; the host itself first for one on loopback,
then `localhost`; and the host itself otherwise. With no CA set, or a certificate that names none
of these, `orbit serve` starts anyway with a warning that local discovery won't work, saying why,
and chats here run in-process unless given `--connect`. Under mTLS the chat shows the client
certificate `local_client_cert` and `local_client_key` in `[server]` name, from the same
`config.toml`, rather than the token: make one with the client CA as in **Client certificates**
above, or the one `--cert` and `--key` give. Without either it stops with status 2, naming the two
keys, rather than running in-process;
a key others can read stops it with status 2 and the `chmod 600` that fixes it, as do files that
can't be read. A server found whose TLS handshake fails in a way that would fail again stops it with
status 2 too, saying why, rather than running in-process: the recorded CA didn't sign its
certificate (as when `client_ca` stands in for a missing `ca`), the certificate has expired, or
under mTLS the local client certificate is revoked or wasn't signed by the client CA. Only a server
that can't be reached at all leaves the chat in-process.

**Named remotes.** Each `[remotes.<name>]` table in your `config.toml` names a control plane, and
`orbit chat --remote <name>` connects to it as `--connect` would with its settings:

```toml
[remotes.work]
url = "wss://orbit.example.lan:7433/"  # wss://, or ws:// to loopback
ca = "tls/work-ca.pem"                  # verifies the server (default: the system's trusted CAs)
token_file = "work-token"               # the token to show (default: token in the config directory)
# or, for a server serving mTLS, a client certificate rather than the token:
# cert = "tls/laptop.pem"
# key = "tls/laptop-key.pem"            # chmod 600
```

A relative path is taken from the config directory, and `~` is expanded. `--ca` given beside
`--remote` replaces the remote's `ca`, and `--token-file`, or `--cert` and `--key`, its token or
certificate. A remote not configured stops it with status 2, listing the names that are (or saying
none are); so do an unknown key in a remote, a `url` that isn't `wss://` or `ws://`, `cert`
without `key` or the reverse, or `cert` and `key` with `token_file`, each naming the file and the
key. `--remote` can't go with `--connect`, and the backend flags belong on `orbit serve`, and
`--state-dir` stops it, as they do with `--connect`.

**Checking on it.** `orbit status` prints what a running control plane is doing, then exits: the
server's URL and version; each workspace it serves, by label and path, with its sessions, the
active one marked `active`, each `running` or `idle`, or `waiting for a coder: 2nd in line`
while its run waits for a coder's slot, and `run paused: usage limit on claude; starts again at
18:01` while its run is paused; the agents running, by workspace, role and task; and what turns have
cost in all, today and over the lifetime, in tokens and dollars, with credits beside them once any
were spent (`15,301,112 tokens · $12.10 · 0.62 credits`), and credits alone, without a token count, when no tokens were (`2.00 credits`):

```
orbit serve 0.1.0 at ws://127.0.0.1:7433/

Workspaces
  orbit  /home/me/code/orbit
    Oct 25 09:12 · active · running
    docs · idle · run paused: usage limit on claude; starts again at 18:01

Agents
  orbit · coder · task 3

Usage
  today     1,204,880 tokens · $0.84
  lifetime  15,301,112 tokens · $12.10
```

It asks the `orbit serve` running here, found as `orbit chat` finds it (see **Finding the
server** above), or the one `--connect <url>` or `--remote <name>` names, showing it the token or
client certificate `orbit chat` would, with the same `--token-file`, `--ca`, `--cert`, `--key`,
`--state-dir` and `--config-dir` (`--state-dir` can't go with `--connect` or `--remote`). It
connects as a frontend, says `Hello` as `orbit-status`, watches the control-plane stream (see
**Watching what runs** above), prints what it's told and disconnects. `--json` prints the same as
one JSON object instead: `url`, `server_version`, `workspaces` (each with `id`, `label`, `path`
and `sessions`, each with `id`, `name`, `active`, `state`, `waiting_for_coder`,
`coder_position`, `paused_until`, `paused_for` and `paused_runtime`), `agents` (each with `workspace`,
`workspace_label`, `session`, `agent_id`, `role` and `task_id`) and `usage` (`today` and
`lifetime`, each with `tokens`, `cost_usd` and `credits`). It exits with status 0 once it has printed; 1
when no `orbit serve` is running here, saying `No orbit serve is running for this account.`; and
2 when the control plane can't be asked, saying why: a connection, TLS or credential error, with
its message from **TLS and connection errors** above (a token refused says `The control plane
refused the token.`), a server that can't be reached, is shutting down, closes the connection or
refuses its `Hello`, usage totals it can't read, saying `The control plane couldn't read its usage
totals:` and the server's reason, or no answer within 10 seconds.

**Two machines.** To run the control plane on a server, `orbit.example.lan` (192.168.1.20), and
chat from a laptop under mutual TLS: on the server, make the CA, the server's certificate and the
laptop's bundle with `orbit certs` (see **Certificates** and **Bundles** above):

```sh
# On the server.
orbit certs init orbit.example.lan 192.168.1.20
orbit certs client laptop --bundle laptop.tar
```

put the `[server]` lines `init` printed in its `config.toml`, listening beyond loopback:

```toml
# The server's ~/.config/orbit/config.toml
[server]
host = "0.0.0.0"
tls = "mtls"
cert = "/home/me/.config/orbit/certs/server.pem"
key = "/home/me/.config/orbit/certs/server-key.pem"
client_ca = "/home/me/.config/orbit/certs/ca.pem"
```

and run `orbit serve`. Then fetch the bundle to the laptop over a trusted channel, unpack it,
keeping its permissions, add its remote to the laptop's `config.toml` and connect:

```sh
# On the laptop.
scp orbit.example.lan:laptop.tar . && ssh orbit.example.lan rm laptop.tar
mkdir -p -m 700 ~/.config/orbit/certs/laptop
tar -xpf laptop.tar -C ~/.config/orbit/certs/laptop && rm laptop.tar
cat ~/.config/orbit/certs/laptop/remote.toml >> ~/.config/orbit/config.toml
orbit chat --remote laptop
```

The remote is named `laptop`, for the certificate; rename its table, `[remotes.laptop]`, in the
laptop's `config.toml` to connect by another name, such as `orbit chat --remote work`.

Under `tls` instead (`tls = "tls"`, with `ca` in place of `client_ca`), there are no client
certificates or bundles: `orbit serve` makes the token on first start, and you copy `ca.pem` and
the token to the laptop over a trusted channel, keeping both readable by you alone, and name them
in a remote:

```sh
# On the laptop.
mkdir -p ~/.config/orbit/tls && chmod 700 ~/.config/orbit
scp orbit.example.lan:.config/orbit/certs/ca.pem ~/.config/orbit/tls/work-ca.pem
scp orbit.example.lan:.config/orbit/token ~/.config/orbit/work-token
chmod 600 ~/.config/orbit/work-token
```

```toml
# The laptop's ~/.config/orbit/config.toml
[remotes.work]
url = "wss://orbit.example.lan:7433/"
ca = "tls/work-ca.pem"
token_file = "work-token"
```

and connect with `orbit chat --remote work`. In all, the server keeps `ca.pem`, `server.pem` and
`server-key.pem`, and the token under `tls` (`ca-key.pem` is best moved off it once the laptop's
certificate is made, see **Keeping the CA's key offline** above); the laptop keeps its copy of
`ca.pem`, with `laptop.pem` and `laptop-key.pem` under `mtls`, or the token's copy under `tls`.

### Hosting in a container

The recommended way to host the control plane is in a container, built from this repository's
own files: `deploy/Dockerfile` makes an image of `orbit serve`, and `deploy/compose.yaml` runs it
over TLS. The image holds no credential: Claude's login, the token, the certificates and their
keys live in volumes, and `.dockerignore` keeps `.env`, `orbit-config`, keys and `.git` out of the
build.

The Dockerfile has three stages:

- `toolchain`, the tools the agents work with: Python 3.14, git, curl, Node.js LTS, the Claude
  Code CLI pinned by the `CLAUDE_CODE_VERSION` build argument, and uv.
- `orbit-bundle`, orbit itself: orbit's pinned uv downloads a Python 3.14 of orbit's own and
  installs orbit from the checkout with `uv sync --frozen --no-dev`, all into a self-contained
  `/opt/orbit`. The Python and the locked dependencies are installed in layers of their own
  before the checkout is copied, so a rebuild after an edit or a `git pull` reinstalls only
  orbit, until `pyproject.toml` or `uv.lock` changes.
- the final stage, built `FROM` the `BASE_IMAGE` build argument, which copies `/opt/orbit` in,
  writes `/usr/local/bin/orbit`, a `/bin/sh` launcher running `/opt/orbit/.venv/bin/python -I -m
  orbit`, and adds orbit's user, directories and environment.

`BASE_IMAGE` defaults to `toolchain`, so a plain build gives the same tools as before. Orbit runs
on its own private Python under `/opt/orbit`, whatever the base: only `orbit` goes on `PATH`, so
the agents' `python` and the tools their checks run are the base's, not orbit's. Orbit's Python
runs isolated (`-I`) in the launcher, the glibc check and the healthchecks, so a `PYTHONPATH` or
`PYTHONHOME` the base sets can't shadow orbit's locked packages or stop its interpreter, while
the agents orbit starts still see them. Compose passes
`BASE_IMAGE` from `ORBIT_BASE_IMAGE` (in `deploy/.env` or the shell), defaulting to `toolchain`;
setting it to a developer image of your own, one that supplies git and the agent CLI, puts orbit
on top of that toolchain instead.

The final stage works on any glibc Linux base, and installs nothing onto it but orbit: no git,
agent CLI, curl, Node or uv, and no package manager runs. It sets up as root, even when the base
ends as a user of its own, and ends as the build's `UID` and `GID`. A user the base already has
with that `UID` is reused, as is a group with that `GID`, with their entries left as they are;
otherwise it makes `orbit` for either. Either way `HOME` is `/home/orbit`, with orbit's
directories under it owned by those ids. Git trusts `/workspace` through the environment
(`GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_0` and `GIT_CONFIG_VALUE_0`), so a base without git still
builds. The base's own `ENTRYPOINT`, `CMD`, `HOME`, `ORBIT_*` variables and
`/usr/local/bin/orbit` are replaced by orbit's. The build stops with `orbit's layer needs a glibc
Linux base image` on a base orbit's Python can't run on, such as Alpine, and with `orbit's layer
needs groupadd and useradd in the base image (shadow-utils or passwd)` on one without those.

The compose file runs one service, `orbit`, as your user (`user: "${UID:-1000}:${GID:-1000}"`,
so the commits it makes in your checkout are yours), with these mounts:

| Mount | In the container | What |
| --- | --- | --- |
| the repository (`..`) | `/workspace` | the checkout `orbit serve --add /workspace` serves; git trusts it through `safe.directory` |
| `deploy/orbit-config` | `/home/orbit/.config/orbit` (`ORBIT_CONFIG_DIR`) | `config.toml`, the token and the certificates |
| the volume `orbit-state` | `/home/orbit/.local/state/orbit` (`ORBIT_STATE_DIR`) | the store and run files |
| the volume `claude-login` | `/home/orbit/.claude` (`CLAUDE_CONFIG_DIR`) | Claude Code's login |
| `~/.gitconfig`, read-only | `/home/orbit/.gitconfig` | your commit identity |

The `deploy/orbit-config` and `~/.gitconfig` mounts are binds in compose's long syntax with
`create_host_path: false`, so a missing source stops `docker compose up` with an error, rather
than Docker making it an empty root-owned directory on the host (which `orbit serve` can't write
its token to, and which at `~/.gitconfig` breaks git on the host too). So make
`deploy/orbit-config` before you start (step 1 below), and have a file at `~/.gitconfig`. If your
identity lives elsewhere, such as in `~/.config/git/config`, either make `~/.gitconfig` or point
the gitconfig mount's `source:` at another file, such as one holding just your identity:

```ini
[user]
	name = Your Name
	email = you@example.com
```

Bash doesn't export `UID` or `GID`, so unless your ids are 1000, run `export UID; export GID=$(id
-g)` first, or put both in `deploy/.env`; the image is built with the same ids.

To set it up, from the repository's top level, with no orbit work left from the host (see
**Switching between host and container** below):

1. Make the CA and the server's certificate as in **TLS** above, naming the host clients reach
   the server by, and put `server.pem` and `server-key.pem` in `deploy/orbit-config/tls`:

   ```sh
   mkdir -p deploy/orbit-config/tls && chmod 700 deploy/orbit-config
   cp server.pem server-key.pem deploy/orbit-config/tls/ && chmod 600 deploy/orbit-config/tls/server-key.pem
   ```

2. Write `deploy/orbit-config/config.toml`, serving TLS on every address inside the container with
   the paths as the container sees them:

   ```toml
   [server]
   host = "0.0.0.0"
   tls = "tls"   # or "mtls", with client_ca
   cert = "/home/orbit/.config/orbit/tls/server.pem"
   key = "/home/orbit/.config/orbit/tls/server-key.pem"
   ```

3. Log Claude in once, into the `claude-login` volume, or put `ANTHROPIC_API_KEY=...` in
   `deploy/.env` (kept out of git and the image) instead:

   ```sh
   cd deploy
   docker compose build
   docker compose run --rm --entrypoint claude orbit login
   ```

4. Start it: `docker compose up -d`. `orbit serve` takes the commit identity from your
   `~/.gitconfig`, and stops with status 2 if it has none (see **Serving the control plane**
   above). It makes the token in `deploy/orbit-config/token` on first start; `docker compose
   logs orbit` shows its line with the URL.

To connect from another machine, copy `ca.pem` and the token (under `mtls`, make the client its
certificate instead) as in **Two machines** above, name the server in `[remotes]`, and run
`orbit chat --remote work`.

The healthcheck asks `/readyz` inside the container every 30 seconds with orbit's private Python
(`/opt/orbit/.venv/bin/python -I`, so the base needn't have curl), leaving the certificate unchecked
as it connects to `127.0.0.1`. So `docker compose ps` shows the container healthy once `orbit
serve` answers 200: `pass` when it's serving, or `warn` (`read_only`) when another orbit owns the
repository. A 503 (`starting`, `shutting_down` or `storage_halted`, see **Health checks** above)
marks it unhealthy; storage halted needs your attention, not a restart.

To back up the store, back it up inside the container and copy the backup out:

```sh
docker compose exec orbit orbit db backup /home/orbit/.local/state/orbit/backup.db --force
docker compose cp orbit:/home/orbit/.local/state/orbit/backup.db ./orbit-backup.db
```

On a single Linux machine you can skip TLS: the compose file's commented variant uses the host's
network (`network_mode: host`, no `ports:`), with `host = "127.0.0.1"` and `tls = "off"` in
`config.toml`, and a healthcheck over `http://`. Frontends on the same machine then connect to
`ws://127.0.0.1:7433/` with the token in `deploy/orbit-config/token`.

A manual smoke test, after the setup above:

```sh
cd deploy
docker compose up -d --build
docker compose ps                     # healthy, once it's serving
curl -fsk https://127.0.0.1:7433/readyz   # {"status": "pass"}
orbit chat --connect wss://orbit.example.lan:7433/ --ca ca.pem --token-file orbit-config/token
```

What the container doesn't protect: the agents run inside it as the same user as `orbit serve`, so
they can read and change the control plane's own files, the token, the certificates' keys, the
store and Claude's login, like the rest of the container; the container keeps them from your host,
not from orbit's agents. And one container serves one repository: run workspaces that trust each
other differently in containers of their own, each with its own config, token and volumes.

**Switching between host and container.** Git records a worktree by its absolute path, and the
container sees your checkout at `/workspace`, not where it lives on the host, such as
`/home/me/code/orbit`. So the worktrees an `orbit chat` or `orbit serve` on the host made under
`.git/orbit` point at host paths the container doesn't have, and those the container makes point
at `/workspace`, which the host doesn't have: on the other side, git commands in them fail, and
a `git worktree prune` there drops their records as stale. Before you switch, either way, finish
or clean up orbit's work: no tasks running and nothing left in `.git/orbit`. And while the
container is working, don't run `git worktree prune` on the host, which would delete the records
of the container's live worktrees.

#### Building on your own image

To run orbit on top of your own developer image, name it in `ORBIT_BASE_IMAGE`, in `deploy/.env`
or the shell, and build as above; with `docker build` directly, pass it as `--build-arg
BASE_IMAGE=`:

```sh
echo 'ORBIT_BASE_IMAGE=my-dev:latest' >> deploy/.env
cd deploy && docker compose build
# or, from the repository's top level:
docker build -f deploy/Dockerfile --build-arg BASE_IMAGE=my-dev:latest -t orbit .
```

The base must be glibc Linux, and must provide git, the agent CLI your roles run on (such as
`claude`) and every tool your verification steps need, such as uv, compilers and linters: orbit
adds nothing but itself. When git is missing, `orbit serve --add /workspace` exits with status 2,
saying `Install git or put it on PATH: orbit needs it to work in a repository.`; when the agent
CLI is missing, it exits with status 2 saying which roles' runtime isn't on `PATH`. Logging Claude
in with `docker compose run --rm --entrypoint claude orbit login` (step 3 above) works only on a
base that has `claude`; otherwise put `ANTHROPIC_API_KEY=...` in `deploy/.env`, or log in however
your image's agent CLI does.

#### Adding orbit in your own Dockerfile

If you maintain a Dockerfile of your own, copy orbit in from the `orbit-bundle` stage instead.
Build that stage once, from the repository's top level:

```sh
docker build -f deploy/Dockerfile --target orbit-bundle -t orbit-bundle .
```

and add orbit's layer to your Dockerfile, with the same values as `deploy/Dockerfile`'s final
stage, so `deploy/compose.yaml`'s mounts still fit:

```dockerfile
FROM my-dev:latest

ARG UID=1000
ARG GID=1000
USER root

COPY --from=orbit-bundle /opt/orbit /opt/orbit
RUN rm -f /usr/local/bin/orbit \
    && printf '#!/bin/sh\nexec /opt/orbit/.venv/bin/python -I -m orbit "$@"\n' > /usr/local/bin/orbit \
    && chmod 755 /usr/local/bin/orbit

RUN { getent group "${GID}" >/dev/null || groupadd --gid "${GID}" orbit; } \
    && { getent passwd "${UID}" >/dev/null \
        || useradd --uid "${UID}" --gid "${GID}" --no-create-home --home-dir /home/orbit \
            --shell /bin/sh orbit; } \
    && install -d -o "${UID}" -g "${GID}" /home/orbit \
    && install -d -m 700 -o "${UID}" -g "${GID}" \
        /home/orbit/.config/orbit /home/orbit/.local/state/orbit /home/orbit/.claude

ENV HOME=/home/orbit \
    ORBIT_CONFIG_DIR=/home/orbit/.config/orbit \
    ORBIT_STATE_DIR=/home/orbit/.local/state/orbit \
    CLAUDE_CONFIG_DIR=/home/orbit/.claude \
    GIT_CONFIG_COUNT=1 \
    GIT_CONFIG_KEY_0=safe.directory \
    GIT_CONFIG_VALUE_0=/workspace

USER ${UID}:${GID}
WORKDIR /workspace
EXPOSE 7433
ENTRYPOINT ["orbit", "serve", "--add", "/workspace"]
CMD []
```

Rebuild `orbit-bundle` to update orbit; the same requirements on the base hold as above.

#### Smoke test

`deploy/smoke.sh`, run by hand from the repository's top level with Docker and BuildKit, builds the
image on the default base, `ubuntu:24.04` and `mcr.microsoft.com/devcontainers/base:ubuntu`, or on
the bases you name (`default` meaning the `toolchain` stage). On each it checks that `orbit --help`
runs, that the base's `python3`, if any, isn't orbit's under `/opt/orbit`, and, on a base without
git, that `orbit serve --add /workspace` on a throwaway repository exits with status 2 and the hint
to install git. It prints `PASS` or `FAIL` per base, exits non-zero if any failed, and removes the
`orbit-smoke:*` images it built unless `KEEP=1`:

```sh
deploy/smoke.sh
deploy/smoke.sh default my-dev:latest
KEEP=1 deploy/smoke.sh ubuntu:24.04
```

### Owning the repository

The first orbit to reach a repository, an `orbit serve` or an `orbit chat` running in-process,
owns it and runs its work; two orbits never both run work on one repository. It holds an
exclusive lock on `.git/orbit/workspace.lock` (`.orbit/workspace.lock` outside git), which names
its process id and, for `orbit serve`, its URL. The system lets go of the lock when the owner's
process ends, even in a crash, so the next orbit to start owns the repository. A lock that can't
be made stops orbit with status 2, naming the file. A chat connected to an `orbit serve` takes no
lock of its own: the server does.

Any other orbit started on the repository meanwhile is read-only. It opens with a note naming the
owner, such as "Read-only: an orbit chat, pid 4242 owns this repository. Tasks you run are queued
until this orbit owns it.", and the prompt's title carries a "read-only" mark. `orbit serve`'s
first line says so too, for each workspace it's read-only in, and the workspace's entry in its
catalog is marked read-only. Running
tasks (`ctrl+r`) and the triggers (`ctrl+g`, `ctrl+e`) are accepted and queued, in order, but
nothing runs: no task, review, startup check or `schedule` trigger. Those an owning orbit would refuse, such as a super
review with reviews off, are refused just the same. It notes no work left in `.git/orbit` by
earlier runs, since what's there may be the owner's running work. The planner, the sessions, drafts
and settings work as usual. The queue is dropped when the orbit exits, and when you switch
sessions, with a note saying how many queued commands were dropped, so you ask for them again in
the session you want them run in.

A read-only orbit tries the lock every 5 seconds. Once the owner has gone, it takes the lock and
asks, once, in a modal: "The repository is free". `y` takes it over: the orbit owns the
repository from then on, the "read-only" mark goes, `orbit serve` names its URL in the lock, a
note says "This orbit now owns the repository; queued work is running." and the work queued runs, in order, then the
`schedule` triggers start as they would on opening, those that came due while no orbit fired them
firing once; the `session_started` triggers don't fire again. `n` or `esc` stays
read-only: the orbit lets the lock go again, so another orbit can take it, and asks again once
another orbit has owned the repository and gone, or after 5 minutes if it's still free. Under `orbit serve`, every frontend connected asks, as does
one that connects while the question is open; once one answers, the others close the modal. An
orbit that owns the repository never asks.

### Telemetry

Orbit can export what it does as OpenTelemetry spans and metrics, to a collector over OTLP, to
stderr, or to files. It's off unless the user config turns it on, and then needs an extra that installs the
OpenTelemetry SDK: `orbit[telemetry]` for OTLP over HTTP, the console and the files, or
`orbit[telemetry-grpc]` for OTLP over gRPC.

```sh
uv tool install '/path/to/orbit[telemetry]'    # or: pip install 'orbit[telemetry]'
```

Telemetry configured without its extra stops `orbit chat` and `orbit serve` with status 2:
`Telemetry is configured but not installed: pip install 'orbit[telemetry]'`. With it off, orbit
imports nothing of the SDK. `[telemetry]` in the user config sets it up:

```toml
[telemetry]
exporter = "otlp"                 # "none" (the default), "otlp", "console" or "file"
endpoint = "http://localhost:4318"  # the collector's base URL; the exporter's default if unset
protocol = "http/protobuf"        # or "grpc"
headers_file = "otel-headers"     # headers sent to the collector; chmod 600
file_max_mb = 50                  # the file exporter's files grow to this size each
file_keep = 5                     # and this many are kept
metrics_interval_s = 60           # metrics are exported this often, in seconds
service_name = "orbit"            # the service.name spans and metrics are sent under
```

Over HTTP, orbit adds `/v1/traces` to `endpoint` for spans and `/v1/metrics` for metrics; over
gRPC it's used as it is, such as `collector:4317`. `headers_file` is taken from the config directory if relative, with `~`
expanded, and holds one `Name: value` per line, such as `Authorization: Bearer …`; blank lines and
lines starting with `#` are ignored. As it holds secrets, it must be readable by you alone: one
others can read stops orbit with status 2 and `run chmod 600 <path>`. The standard variables
override the configuration: `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` for spans and
`OTEL_EXPORTER_OTLP_METRICS_ENDPOINT` for metrics, each used as it is, or else
`OTEL_EXPORTER_OTLP_ENDPOINT`, a base URL, for `endpoint`; and `OTEL_EXPORTER_OTLP_HEADERS` and
then `OTEL_EXPORTER_OTLP_TRACES_HEADERS` for spans or `OTEL_EXPORTER_OTLP_METRICS_HEADERS` for
metrics (`name=value` pairs separated by commas) over the headers file's, header by header. An unknown key in `[telemetry]`, or a value it doesn't take, stops orbit
with status 2 and a message naming the file and the key.

`"console"` writes each span, and the metrics each `metrics_interval_s`, to stderr as JSON, and is
for `orbit serve` alone: as the TUI uses the terminal, `orbit chat`, running its own control plane
or joining one, stops with status 2 before the TUI starts, suggesting `"file"` or `"otlp"`
instead. `"file"` writes OTLP JSON, as the Collector's `otlpjsonfile` receiver reads it, to the
state directory, readable by you alone: spans, one `ExportTraceServiceRequest` per line, to
`telemetry/spans-*.jsonl`, and metrics, one `ExportMetricsServiceRequest` per line, to
`telemetry/metrics-*.jsonl`. Each starts a new file before one would grow past `file_max_mb`,
deleting its oldest so `file_keep` of each remain.

Every span is kept: there's no sampling. Spans describe the orbit that made them with
`service.name`, `service.version`, `service.namespace` (`orbit-serve`, or `orbit-chat` for a chat,
running its own control plane or joining one), `service.instance.id`, new each start, and
`host.name`, as do metrics. Spans are
batched and sent in the background, and metrics every `metrics_interval_s`; when `orbit chat`
closes, or `orbit serve` stops gracefully, orbit waits at most 5 seconds for the spans and metrics
not yet sent, then logs one warning naming how many spans it dropped, such as `Telemetry dropped 3 spans it couldn't export.` `orbit serve` logs warnings, from
orbit and OpenTelemetry alike (an unreachable collector, say, or a span file that can't be
written), to stderr. `orbit chat` keeps them
off the screen while the TUI runs, showing each kind (the same logger and message) once per run as
a transcript note (`⚠ Telemetry: …` for telemetry's), and prints every one to stderr, in order,
after it closes, followed by the dropped spans' warning. Orbit's unexpected errors are printed
after it closes with their tracebacks; those the conversation already shows aren't noted again,
while the rest, such as a failure flagging a workspace served or not as orbit cleans up after
another, are noted like any warning.

Each task the work lane runs is one span, `orbit.task`, starting its own trace: who the task is
(workspace, session, id, title, role, model and who queued it), what its turns cost in tokens,
dollars and credits, how long it waited for a coder's slot, its fix attempts and the checks its agent ran,
how verification and merging came out, and its final status and reason, with each verification
step, a give-up and a merge conflict as events, and its wait and run as child spans. Each command
a frontend sends is one span, `orbit.command`: its type, the workspace and session it's for, the
client that sent it and whether it was accepted or refused, with the code; it's a child of the
span whose trace context its envelope carries, if any, else it starts its own trace, and the
events it publishes carry its own. Each planner turn is one span, `orbit.planner.turn`, a child of
the `SendMessage` command's: the workspace, session and model, what the turn cost, the drafts it
proposed and how it ended. Each consulted turn runs in an `orbit.consultation` span, starting its
own trace linked to the asking turn's: who asked whom, how long it waited in line and how it
ended. The asker's turn hearing the replies starts its own trace too, linked to each
consultation's span. Each review, a reviewer's or a super reviewer's, is one span,
`orbit.review`, starting its own trace: who queued it, the commits, round and batch it reviewed,
its cap, the suggestions it made and had refused, and what it cost. Work that runs on in the background links
to what started it rather than nesting under it: each task's span links to the `RunTasks` (or,
for a configurator, `FireTrigger`) command that started its run, or to the review whose
suggestions it runs, and keeps that link when a run the usage limit or an API outage stopped
starts again; each review's links to the task whose landing made it due, or, for a super review,
to the
`FireTrigger` command or the landing that called for it. Each agent process is one span,
`orbit.agent.process`, under the task's run, the planner's turn or the review it works for: its
role, the skills its instructions delivered, how it exited, its turns, the tools it called, as
sorted names with their counts, and the skills' files it read with `read_skill`; each
call it makes to orbit's tools is a child span, `orbit.agent.request`, with the tool and whether
the reply was an error (a `read_skill` call's with the skill and file asked for,
`orbit.skill.name` and `orbit.skill.file`, refused or not), and each verification step a call
runs, verifying a `complete_task` claim or for `run_check`, is a child of that call, `orbit.verify.step`, with its name and result; a
call to a proxied MCP tool is a child `orbit.mcp.call`, linked to the agent's process, with the
server, the tool and how it came out, never its arguments or result. Each
run of the startup check is one span, `orbit.startup_check`, starting its own trace: the
workspace, how it came out (`passed`, `failed` or `cancelled`), the step that failed and whether
it added a draft task to fix it, with each step it ran a child `orbit.verify.step`. Each run of
a named set is one span, `orbit.check_set`, starting its own trace: the workspace, the set
(`orbit.verify.set`), how it came out and the step that failed, with each step it ran a child
`orbit.verify.step`. Each frontend's WebSocket to `orbit serve` is one span, `orbit.connection`, starting its own trace,
from when it's accepted until it's closed: where it connected from, the client and protocol
version its `Hello` gave, and, as events, that `hello`, a `reconnect` with the `seq` it catches up
from and how many were stamped since, each `attach` (with the workspace and session) and
`detach`, and the `close`, with its code and reason. Spans hold no prompts, agent messages, tool
arguments or replies, diffs or check output. [docs/telemetry.md](docs/telemetry.md) lists every span, attribute, event
and link.

Metrics come from the spans, recorded as each ends, for backends that can't derive them: how many
tasks ran, by final status, role and workspace (`orbit.tasks`); how long verification steps
(`orbit.verify.step.duration`, by step and result) and agent processes (`orbit.agent.duration`, by
role and runtime) ran; the tokens tasks, planner turns and reviews used, by model, kind of token
and role (`gen_ai.client.token.usage`), and what they cost, in dollars (`orbit.cost`) and in
credits (`orbit.credits`); and the suggestions
reviews made and had refused (`orbit.review.suggestions`). They go where the spans go, every
`metrics_interval_s` seconds, 60 unless set; a value that isn't a whole number of seconds, at
least 1, stops orbit with status 2 naming the key. With `exporter = "none"`, orbit records none.
Live gauges, read from the control plane as the metrics are exported, go with them: the agents
running, by role and workspace (`orbit.agents.active`), the tasks waiting for a coder's slot
(`orbit.queue.depth`), the pending tasks of each workspace's open session (`orbit.tasks.pending`),
the frontends connected (`orbit.frontends.connected`) and the bytes each workspace's sessions' events
take in the store (`orbit.event_log.size`). [docs/telemetry.md](docs/telemetry.md) lists every
metric, with its kind, unit, attributes and source.

With `exporter = "otlp"`, the agents orbit runs send the Claude Code CLI's own telemetry, its
metrics and logs, to the same collector, so they land beside orbit's. Each agent's environment
gets `CLAUDE_CODE_ENABLE_TELEMETRY=1`, `OTEL_METRICS_EXPORTER=otlp`, `OTEL_LOGS_EXPORTER=otlp`,
`OTEL_EXPORTER_OTLP_PROTOCOL` (the `protocol`), `OTEL_EXPORTER_OTLP_ENDPOINT` (the collector's base
URL: `OTEL_EXPORTER_OTLP_ENDPOINT` in orbit's environment, else `endpoint`, else OTLP's default,
`http://localhost:4318`, or `http://localhost:4317` over gRPC) and `OTEL_RESOURCE_ATTRIBUTES`,
labelling what it sends with `orbit.task.id` (the planner, having no task, has none),
`orbit.agent.id`, `orbit.role` and `orbit.workspace.id`. The headers are never passed, from the
headers file or the environment: an agent can run any command, so it could leak the collector's
key. Agents don't inherit `OTEL_EXPORTER_OTLP_HEADERS`, nor the traces', metrics' or logs' own
headers variables, so a collector that needs headers won't receive agents' telemetry. With
`"console"`, `"file"` or `"none"`, orbit passes agents none of these variables.

The TUI traces what the user does: each action that sends commands, such as pressing ctrl+r or
picking a session, is one span, `orbit.tui.action`, with `orbit.action` naming it (`run_tasks`,
`submit_prompt`, `pick_session` and so on), and every command it sends carries its trace context,
so their `orbit.command` spans are its children and one trace reads from the key pressed to what
its commands did. An action sending several commands, such as picking a session (`Attach`, then
`ActivateSession`), is one span; one sending nothing, such as hiding the sidebar, has none, and
what the TUI sends on its own, such as its `Hello`, carries no trace context. A chat running its
own control plane traces its TUI with the control plane's telemetry. A chat joining one
(`--connect`, `--remote`, or an `orbit serve` found running here) starts its own from the
`[telemetry]` in the user config where it runs, the frontend user's, as the control plane's
collector may be out of its reach, and flushes and stops it as it closes; without one, its
commands carry no trace context, and their `orbit.command` spans start traces of their own.

Traces connect from the key the user pressed onwards. An `orbit.tui.action` span is the parent
of the `orbit.command` spans of the commands it sent. A `SendMessage` command's span is the
parent of the `orbit.planner.turn` it asked for, which is the parent of the planner's
`orbit.agent.process`. Each task of the run a `RunTasks` command started is a trace of its own,
its `orbit.task` span linking to that command's; the task's run is the parent of the coder's
`orbit.agent.process`, which is the parent of the agent's `orbit.agent.request`s to orbit, each
the parent of the `orbit.verify.step`s it ran. A review a task's landing made due is a trace of its
own too, its `orbit.review` span linking to that task's and the parent of the reviewer's process;
the tasks running its suggestions link to the review in turn. So a task can be followed back to
the command that started its run, and that command to what the user did in the TUI. The startup
check and each connection are traces of their own, linked to nothing, as no command asks for
either.

## Development

Write tests first. Coverage is held at 100% (`fail_under` in `pyproject.toml`); only
untestable boilerplate is excluded (`__main__.py`, `assert_never` arms, `TYPE_CHECKING`).

```sh
uv run pytest --cov     # tests; fails below 100% coverage
uv run ruff check .     # lint
uv run ruff format .    # format
uv run mypy             # type-check
uv run lint-imports     # enforce frontend/backend separation
uv run lizard src tests -w -C 6 -L 100   # code quality: complexity and length per function
```

The limit of five parameters per function is held by `tests/test_parameter_limit.py`, which
`pytest` runs, rather than by Lizard.

Orbit's Kiro runtime is tested against what `kiro-cli` prints, captured in `tests/fixtures/kiro/`.
`uv run python scripts/capture_kiro_fixtures.py` captures it again, on a machine where
`kiro-cli` is installed and logged in: it serves orbit's MCP host with a test token, runs
`kiro-cli` with a temporary `~/.kiro/agents/orbit-capture.json` (orbit's tools and Kiro's
built-in `read`) for a plain reply, orbit's tools, Kiro's `read` tool, an outage and an unknown
model, and saves each run's output and exit code
with home paths, session ids, tokens and request ids replaced. The checks never run it, and
each run spends a few Kiro credits.

## Architecture

```
orbit.tui  ──Command──▶  orbit.protocol.Session  ──▶  orbit.agent
(Textual)  ◀──Event────                          ◀──  (agentic loop)
```

- `orbit.protocol`: pydantic models (`Command`s in, `Event`s out), the `Session`
  interface, the `Link` a session to a control plane elsewhere reports its state through (in
  `link`, with `NotConnected`), the WebSocket transport's close codes, 401 status, default
  message limit, `bearer_header` and its reader `bearer_token` (in `transport`), which the
  control plane, the MCP host and `orbit.client` share. It imports no other orbit package. `docs/protocol.md` describes the protocol, its conversation rules and
  codes, and `schema/protocol.schema.json` is its JSON Schema.
- `orbit.client`: the frontends' side of a control plane in another process. `WebSocketSession`
  (in `session`) is a `Session` over a WebSocket (the `websockets` library) that reconnects with
  backoff, but not after a close that would recur (1000 or 1009), sends its last `Hello` again
  with `since`, and reports how the link stands through
  `orbit.protocol`'s `Link`; `read_token` (in `token`) reads the token it shows, and `accepts`
  (in `probe`) asks a control plane whether it takes it; both open the WebSocket through
  `open_connection` (in `upgrade`), which raises `TokenRejected` on a 401. It imports no
  orbit package but `orbit.protocol`, and only `orbit.cli` imports it.
- `orbit.tracing`: the tracing port, standard library only. `Telemetry` starts `Span`s, each a
  child of the current span, which a `ContextVar` keeps (`current_span`), so it follows the
  code across awaits and into the tasks started under it, and linked to any others it's given;
  it carries the current span's trace context in an envelope (`carry`) and finds the remote
  span one carries (`carried`), knowing envelopes only as `Carrier`s. `NoTelemetry` records
  and carries nothing but still nests spans. `Gauges` reports live values, each gauge a
  callback read as metrics are collected; `NoGauges` reports nothing. It imports no orbit package, and neither
  `orbit.protocol` nor the backend's domain imports it. Trace context crosses the wire in the
  envelopes' `traceparent` and `tracestate`, which `orbit.protocol`'s `trace_carrier` and
  `with_trace_carrier` read and set.
- `orbit.wording`: wording the backend's domain and the frontend's view share, standard library
  only: `join_in_words` joins words as `a, b and c`. It imports no orbit package.
- `orbit.telemetry`: the tracing port over the OpenTelemetry SDK, the only package that imports
  `opentelemetry`, and only `orbit.cli` imports it. `TelemetrySettings` is the user config's
  `[telemetry]`; `start_telemetry` gives `Off`, importing nothing of OpenTelemetry, or an
  `OtelTelemetry` (in `otel`), whose spans nest under `orbit.tracing`'s current span and are
  batched to an OTLP, console or `OtlpJsonFileExporter` (in `file_exporter`) exporter, whose
  `MetricsFromSpans` (in `metrics`) records metrics from those spans as they end, exported every
  `metrics_interval_s` by the matching OTLP, console or `OtlpJsonMetricsFileExporter` exporter
  with the observable gauges its `OtelGauges` (in `gauges`) registers, and which carries trace
  context into and out of envelopes with the W3C propagator; each gives the CLI the `Gauges` it
  hands the control plane. It knows neither the
  backend nor the frontends.
- `orbit.agent`: backend, with no UI imports. Three layers, each importing only the ones below:
  - `external`: adapters that reach outside the backend. `ClaudeCliRunner` launches agents as
    `claude -p --output-format stream-json` runs connected to orbit (`run_agent`, and `converse`
    for the planner, which resumes its Claude session turn after turn); `McpHost` is orbit's
    MCP server, whose middleware lists each agent's own tools and passes its calls to proxied
    ones on; `StdioConnector` (in `mcp_stdio`) starts an external MCP server's command as a child
    process and speaks MCP with it, and `EnvironmentCredentials` (in `environment_credentials`)
    fills its variables in from orbit's environment, and `CredentialsFile` (in `credentials_file`)
    from `credentials.toml` in the config directory; `GitCoderTree` is the coder's worktree and its snapshots; `repository` finds the
    git repository a workspace is in, fingerprints it, and places orbit's directory in it
    (`orbit_dir`: `.git/orbit`, or `.orbit` outside git); `config_file` reads
    `.orbit/config.toml`, checking the skills its roles name, naming the file that named them,
    and that its `[[skills]]` paths are in the workspace, and for
    `orbit config show` what the configuration is resolved from
    (`read_config_sources`), and writes the configurator's checks into it (`write_checks`),
    starting a missing file from the reference config, and `role_instructions` the instructions files its roles and your
    personal roles name (`resolve_instructions`);
    `built_in_roles` reads the built-in roles from `instructions/roles.toml` and their
    instructions from the Markdown files it names (`read_instruction_files` names them);
    `skill_files` reads the skills shipped in `skills/` and the project's in `.orbit/skills/`,
    a folder each, file by file (`read_skill_library`), with the shipped skills' names
    (`skill_names`) and each file of a skill's folder (`skill_paths`);
    `reference_config` generates the reference config from the models and the built-in roles,
    every setting a project can change commented out at its default under what it does
    (`reference_config()`), and `uv run python -m orbit.agent.external.reference_config` writes
    it to `reference/config.toml`, the copy shipped with orbit, which a test keeps in step;
    `config_init` writes that copy to a project's `.orbit/config.toml` for `orbit init`
    (`init_config`), keeping a file it replaces as the next free numbered backup, and for
    `orbit init --update` adds to the file what it doesn't mention (`update_config`), and for
    `orbit init --roles` copies the built-in roles' instructions beside it and adds the
    commented-out lines that switch the roles to their copies (`add_roles`), and for
    `orbit init --skill` copies orbit's skills into the project's `.orbit/skills/`
    (`add_skills`), and for `orbit init --user` writes the user reference config,
    `reference/user-config.toml`, which `render_user_reference` generates from the user settings'
    models (`render_user_reference()`) and `uv run python -m orbit.agent.external.user_reference`
    writes, to your own `config.toml` (`init_user_config`), and for `orbit init --user --update`
    adds to that file what the user reference has that it doesn't mention (`update_user_config`); `checks`
    runs a verification step as a process (`run_step`); `processes` runs a program to completion
    without leaving it behind; `workspace`
    fingerprints the git working tree; `usage_api` fetches the Claude subscription's usage
    limits (`UsageApi`) with the token in `~/.claude/.credentials.json`; `local_zone` is the
    machine's local time zone as the C library tells it (`LocalZone`), which the `schedule`
    triggers' cron expressions are read in; `sqlite_store` is the
    `SessionStore` port's adapter (`SqliteStore`): saved sessions and each repository's super
    review count, record moves and schedules' last-fired times in `orbit.db` in the state directory, with `session_locks`' lock files while
    an orbit has a session open, `sqlite_schema` creating, migrating and opening the database,
    `sqlite_log` holding the events' log's statements, `sqlite_backup` copying it to a backup and `sqlite_errors` telling its errors apart;
    `directories` picks the state and config directories (`resolve_state_dir`,
    `resolve_config_dir`); `session_import` imports the session files
    older orbits saved in orbit's directory, under the names `session_files` gives. `WorkspaceLock`
    (in `workspace_lock`) is the lock the orbit owning a repository holds.
    `ControlPlaneServer` (in `control_plane`) is the server adapter: it serves `ControlPlane`
    over a WebSocket (starlette on uvicorn, through `embedded_server`'s `EmbeddedServer`, which
    leaves signals to the program), one `SessionConnection` per frontend that shows the token,
    turning frames into commands and events into frames, and traces each WebSocket it accepts
    in an `orbit.connection` span until it closes; `TokenFile` (in `token_file`) is the
    token it checks, read afresh for each frontend, and rotates it, `tls_warnings` (in `tls`) checks
    the server's TLS settings, key and certificate before it listens, with the messages in
    `tls_messages`, `RunFile` (in `run_file`) says where it listens, both written through
    `whole_files`, and `user_config` reads `[storage]`, `[server]`, `[remotes]` and `[roles]`.
  - `application`: `ControlPlane` (in `control_plane`) is what frontends connect to: each
    `SessionConnection` (in `connection`) from its `connect()` implements `Session`. It owns
    what's shared: the connections, the `Outbox` (in `outbox`), which stamps each event with its
    `seq`, the session it belongs to and the trace context of the span current, every stream's
    `Handshake` and the `UsageMonitor`; it routes every command to the `WorkspaceHost` of the
    workspace it's for, handling each in an `orbit.command` span (`command_span`, in
    `command_trace`) and recording a connection's `Hello`, attaching and detaching on its
    `orbit.connection` span (in `connection_trace`), and passes each host's events to the
    connections; `PlaneGauges` (in `plane_gauges`) registers its live gauges with the `Gauges`
    port; frontends add and
    remove workspaces through its
    `WorkspaceSource` port, which `orbit serve` fills and a local orbit doesn't. `WorkspaceHost` (in `workspace_host`) is one workspace's
    backend: its open session, lanes, agents and workspace lock; it takes the commands routed
    to it, asks the domain what follows, drives the ports and publishes its events.
    `SessionActivity`, `SessionSnapshots` and `CatalogEntries` (in `host_views`) assemble what
    the frontends see of it: what's in progress in its open session, the session's snapshot and
    the workspace's entry in the catalog. `Tasks` (in
    `tasks`) holds the `TaskBoard`, marks tasks running and finished, and is the one place that
    publishes the board, whole, once its callers have changed it. `WorkLane` (in `work_lane`) is
    the work lane: it runs the board's tasks one at a time, queues a fix after each failed step
    and lands work that passes, and `WorkTurns` (in `work_turns`) decides when it runs: when the
    user asks (`ctrl+r`, refused while verification is missing), when a review queues work
    unless the user held it, first for a configurator, which `configure-checks` queues or which
    waits as the workspace opens, queued by `set-up-verification` then or saved with the session,
    and again by itself once the usage limit
    that stopped it resets, timed by a
    `LimitPause` (in `limit_pause`), saying meanwhile until when, why and on which runtime it's
    paused, which
    `SessionStates` (in `session_state`) publishes with the session's state; each coder's task takes one of the control plane's
    `CoderSlots` (in `coder_slots`) first, and each is traced as an `orbit.task` span by
    `TaskTracing` (in `task_trace`), current while it runs so what runs it records on it, and
    linked to the span that started its run, which `WorkTurns` keeps for the run.
    `AgentRun` (in `agent_run`) sees one task through one agent, and a
    `ProposalTrial` (in `proposal_trial`) has the user decide on the checks a configurator
    proposes and tries those they accept; `AgentDesk` (in `desk`) launches agents and routes their calls by token,
    delivering each the skills it's given, in its instructions and through `read_skill`, with
    `SkillDelivery` (in `skill_delivery`), tracing each agent's process as an `orbit.agent.process` span and each of its calls as an
    `orbit.agent.request` child of it with `AgentTracing` (in `agent_trace`), and passing calls
    to MCP servers' tools to a `ToolProxy` (in `tool_proxy`), which owns the workspace's
    connections to the servers, lazy, shared or the agent's own, closed when idle, holds the
    calls that need the user's approval in the session's `ToolCallApprovals` (in
    `tool_call_approvals`), and traces each call as an `orbit.mcp.call` span, filling the
    servers' variables from
    `LayeredCredentials` (in `credentials`), orbit's environment first, then `credentials.toml`;
    `Verifier` (in `verifier`) runs the steps, each run for an agent's call timed as an
    `orbit.verify.step` child of the call's span; `Lander` (in `landing`) commits and merges
    verified work; every lane of the roles' but the one whose roles merge runs on a `LaneRunner`
    (in `lane_runner`), which starts its tasks by itself, one at a time, or for the review lane up
    to `review_slots` at once through `SideBySide` (in `orbit.execution.side_by_side`), unless a
    halt stops it,
    skipping those on the runtime whose pause the work lane waits out and, while verification is
    missing, as the session's `SessionGate` says, all but the configurator's, and `Lanes` (also
    there) holds the lanes by name; `TriggerEngine` (in `triggers`) fires the triggers on the
    events of a task's end, queuing their tasks; `ReviewLane` (in `review_lane`)
    finds the reviews due, which the lens triggers queue and it books into batches, queues
    the super review and runs them on its lane's runner, beside the work, each traced as
    an `orbit.review` span by `ReviewTracing` (in `review_trace`), and the lane's tasks of other
    roles as the runner runs any lane's; `StartupCheck`
    (in `startup_check`) runs the steps once on the base commit as orbit starts, each run traced
    as an `orbit.startup_check` span by `StartupTracing` (in `startup_trace`); `SetRuns` (in
    `set_runs`) runs the named sets triggers name, each in a snapshot of the base's latest
    commit, one run at a time with one more queued behind it, each run traced as an
    `orbit.check_set` span by `SetTracing` (in `set_trace`); `UsageMonitor`
    (in `usage_monitor`) fetches the usage limits on a schedule and after an agent's turn; these
    run their work through `Background` (in `lanes`), which reports a crash rather than
    losing it, and the work lane's and the planner's turns run through a `TurnSlot` each (also in
    `lanes`), which refuses a second turn and shows the lane busy while one runs;
    `FrontendReview` (in `proposals`) is where the user decides on proposed checks; `PlannerChat`
    (in `planner`) is the planner's conversation, running each turn and publishing how it ended;
    `PlannerSeat` (in `planner_seat`) is the planner's place in the session: it holds the current
    `PlannerChat` and its turns, starts, cancels and resets them, and closes the planners a
    switch or reset retired once that's done; each turn is traced as an `orbit.planner.turn`
    span by `PlannerTracing` (in `planner_trace`), current while it runs so the `PlannerChat`
    records on it; `SessionKeeper` (in `keeper`) is the open session:
    it saves it after every change once it's used, and opens, renames and deletes saved sessions
    through the store, each under its lock; `SessionSwitcher` (in `switcher`) switches the
    session between saved ones: it lists, opens, renames and deletes them through the keeper,
    opens another or a new one in place of the one open, and holds what the session's agents have
    spent, which `UsageAccounting` (in `usage_accounting`) adds each of their turns' cost to, by
    role and under the role consulting, and records; `WorkCommands` (in `work_commands`) handles the other commands, the prompts, tasks,
    board and agents' work, refusing those that name no such agent, lane or trigger, and
    queueing those that start work while the session is read-only; `Takeover` (in `takeover`)
    keeps whether the session is read-only, which the other parts read through it, tries a
    read-only session's workspace lock, through the `RepositoryLock` port, until the
    repository is free, and holds the offer of it until the user answers;
    `ReviewCount` (in `review_count`) keeps the repository's super review count apart from
    any one session; `Schedules` (in `schedules`) fires the `schedule` triggers once the
    workspace opens, or once a read-only orbit takes the repository over, on a `ScheduleClock` the CLI gives the machine's local time zone, and
    `FiredTimes` keeps the time each last fired; `RecordMoves` (in `record_moves`) moves a record a task names whose
    number another record took, keeping each move in the store and telling the planner; `SessionSettings` (in `settings`) holds the open session's settings, at
    first those given at startup (a session opened brings its saved ones, but for the pinned
    ones, which keep the given), and the models they may choose from; `outcome` and
    `ReportedOnce` (in `failures`) turn a failing call to the store into its error and report a
    failing save once, until a save works again; `Handshake` (in `handshake`) opens every stream:
    it refuses commands until `Hello`, answers it with `Welcome` and publishes what the frontend
    needs to show the session, then starts the background work. `ports` defines what it needs
    from outside (`AgentHost`, `AgentLauncher`, `CoderTree`, `StepRunner`, `Workspace`,
    `ProposalReview`, `UsageSource`, `ConfigWriter`, `SessionStore`).
  - `domain`: the rules, with no I/O: the `TaskBoard` (in `board`: task order, statuses, fix
    chains) and what a crash leaves of its tasks (`interrupted`), `endings` (why a task ended
    other than completed: a line for the board and the full text), `refusals` (`Refused`, a
    command the rules won't carry out, and why), `verification` (`StepProgress`, each
    verification step's status, kept by the `Verifier` and the startup check; when a task needs
    verifying, how many fixes to try per step, and the fix prompt), `usage_limits` (whether an
    agent's error says it hit Claude's usage limit, and when a run a runtime's limit or outage
    stopped starts again),
    `AgentTask` (in `agent_task`:
    what orbit replies to an agent, and when its work is verified), the `AgentRegistry` (in
    `agents`: agent ids and tokens), `roles` (built-in roles, loaded from their `roles.toml` and
    given their instructions, which of a role's fields go together, and the tasks orbit queues in
    them), `config` (`OrbitConfig`: the
    limits, roles, verification steps, setup and skills by path a project file sets over the built-in defaults, and the skills in effect), `skills` (`Skill`, `SkillFile` and `SkillLibrary`, a skill built from its folder's files with its `SKILL.md`'s front matter, `parse_front_matter`, checked as Claude Code checks skills, and the library of the package's skill folders with the project's laid over them file by file, `load_skill_library`; `check_role_skills`, which checks the skills a role names against the library; and `SkillMapping`, a `[[skills]]` entry, whose paths and skills `check_skill_mappings` checks against the paths in the project and the library), `layers` (the layers a setting comes from, the user config's role fields and personal roles, and each role resolved across them field by field), `config_report` (what `orbit config show` reports: each setting in effect by its dotted key with the layer it came from, and a key's settings; and the skill map, `skill_map`, where each role's agents get each skill), `config_update` (what `orbit init --update` adds to a project file from the reference config: the keys a table it has doesn't mention, after the table's last line, and the tables it lacks, at the end, never changing a line of it; and the lines `orbit init --roles` adds, pointing each built-in role at its copy of its instructions; and the checks the configurator writes, in place of a file's steps and setup without changing its other lines, or of the reference config's examples of them) and `config_errors` (`ConfigError`,
    and what's wrong with an invalid file or proposal), `server` (`ServerSettings`, the user config's `[server]` with its `TlsSettings`, which files each TLS mode needs, where now falls in a certificate's validity, and which hosts are loopback), `certificate_list` (what `orbit certs list` shows of each certificate: its expiry, days left, fingerprint and marks), `client_bundle` (what `orbit certs client --bundle` puts in a client's bundle: the CA, its certificate and key, and the `[remotes.<name>]` lines naming them where it's unpacked, which connect to a `wss://` URL alone), `remotes` (`RemoteSettings`, a `[remotes.<name>]` table, and which credentials go together), `ownership` (`WorkspaceOwner`, who a workspace lock names, and the read-only note), `checks` (the verification steps, the
    setup step that makes a fresh worktree ready, and the checks a configurator proposes),
    `setup_first` (which tasks wait while verification is missing, and why running them is
    refused), the `Catalog` (in `catalog`: the workspace and its sessions, the agents' roles, the triggers and
    the lanes), `ReviewPlanner` (in `reviews`: when to review, batches, rounds and caps),
    `review_sample` (which code files a super review samples, rotating through them:
    `CODE_EXTENSIONS`, `sample_files` and `with_sample`), commit
    messages (`commits`), `coder_tree` (how the coder's work is merged into the base branch, how
    its worktree catches up with that branch, and the notes on what earlier runs left) and `usage` (parsing the subscription's usage limits, and when to fetch
    them again). `sessions` holds the rules of saved sessions: the `SessionRecord` and its format
    (versioned, with upgrades from older ones, or why a file is unreadable), how the list of
    sessions summarizes and orders them, when one may be opened, renamed or deleted, and the
    notes and settings a resumed session starts with, and the note on sessions imported from an
    older orbit's files.
- `orbit.tui`: frontend. Sends commands and renders events. Imports only `orbit.protocol`, and
  `orbit.tracing` to trace the user's actions with the `Telemetry` the app is given.
  `view` holds its decisions and doesn't import Textual: `frontend` is the `Frontend` the app
  hands everything but Textual's part to (what it shows of each event, what the keys and prompts
  send, which window is selected), over `router`, which takes each event to the panes and hosts
  that show it, `commands`, the `CommandDesk` that sends commands and follows their outcomes,
  `actions`, which runs each user action as an `orbit.tui.action` span, started as it sends its
  first command, whose trace context the envelopes it sends carry (`carrying`), and `feed`, the
  `ConversationFeed` that turns events into the transcript's entries; `navigation`,
  `place`, `opening` and `catalog`, with the pickers' models (`session_picker`, `workspace_list`,
  `workspace_picker`, `explorer` and `typing_list`), are where the frontend is and how it moves;
  each window and modal has a model (`conversation`, `log`, `tab_strip`, `prompt`, `tasks`,
  `agents`, `panels`, `detail_views`, `working`, `history`, `task_editor`, `proposals`,
  `settings`, `storage`, `takeover`, `link` and `windows`); and the rest are the rules they share
  for what each piece reads as (`events`, `transcript`, `tool_calls`, `tabs`, `detail`, `diffs`,
  `diff_numbers`, `progress`, `rules`, `turns`, `sessions`, `workspaces`, `triggers`, `confirm`,
  `outcomes` and `common`). The widgets and modals show those models (`transcript`,
  `transcript_log`, `tabs`, `tasks`, `task_editor`, `reason`, `agents`, `panels`, `detail`,
  `working`, `proposals`, `sessions`, `workspaces`, `explorer`, `link`, `storage_halt`,
  `takeover` and `settings_pickers`), with `entries` for the renderables that draw an entry,
  `list_pane` for the list pane the lists share, `modal` for the slot holding a host's one modal,
  `footer` for the key footer and `widgets` for the building blocks they share; `event_stream`
  batches the backend's events so a flood still lets the screen repaint, and `app` is the Textual
  app that holds the widgets, does what only Textual does (focus, key bindings and screens) and
  hands the rest to `Frontend`.
- `orbit.cli`: the composition root, and the only place the two sides are wired together: it
  plugs the external adapters into a `WorkspaceHost`, builds a `ControlPlane` around it and
  hands that to the TUI, with the telemetry both trace with. It runs the backend on its own
  thread and event loop through
  `ThreadedSession` (from `orbit.execution.threads`), so neither side's work stalls the other. `orbit serve`
  plugs them in the same way but hands the `ControlPlane` to `ControlPlaneServer` instead, on the main thread's event loop. `orbit chat --connect` builds no
  backend: it hands the TUI an `orbit.client.WebSocketSession`, which runs on the TUI's own event
  loop, and telemetry of its own; neither does a chat that `discover_control_plane` finds a
  running `orbit serve` for.
  It's a module per command (`chat`, `serve`, `status`, `init`, `config` for `orbit config show`, and
  `maintenance` for `version`, `db` and `token`), with `backend` wiring the adapters for both chat
  and serve, `status_report` what `orbit status` reports and how it prints it, `config_text` how
  `orbit config show` prints the configuration and the skill map, `options` the options they share and `errors` how
  they exit; its `__init__` registers the commands on the app. `orbit status` joins a control
  plane as `orbit chat --connect` does, through an `orbit.client.WebSocketSession`, on an event
  loop of its own.

These rules are enforced by `lint-imports` (see `[tool.importlinter]` in `pyproject.toml`).
