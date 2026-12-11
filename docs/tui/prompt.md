---
type: concept
title: The prompt
description: The prompt box, whom it talks to, how it takes text, and what happens to text it can't send.
covers:
  - src/orbit/tui/widgets.py
  - src/orbit/tui/view/prompt.py
  - src/orbit/tui/view/seats.py
  - src/orbit/tui/view/attaching.py
  - src/orbit/tui/local_files.py
---

# The prompt

`i` jumps to the prompt and starts typing (vim-style insert mode), and `esc` stops. The prompt
talks to the conversational role whose tab is shown, and to the planner on any other tab: its
placeholder names the role (`Press i to talk to Planner, esc to stop typing`), its title reads
`Prompt · <role>`, with `busy` while that role answers and `read-only` while another orbit owns the
repository, and the settings under it are that role's.

The box wraps long text and grows up to 8 lines, then scrolls. Newlines can't be typed, but pasted
text keeps its newlines; `enter` sends.

Typing goes on while the role is busy; `enter` then warns `<role> is busy`, naming the one
answering, and keeps the text to send again once it's free. A prompt that's refused, or sent while
disconnected, leaves the conversation, and its text stays in the box, which clears only once a
prompt is accepted (and only if you haven't edited it since). In the conversation, an accepted
prompt shows as your prompt (see [The conversation](conversation.md)).

## Attaching files

`@path` in the prompt attaches a file on the TUI's own machine for the planner: the path is
relative to the TUI's working directory, `~` is expanded, and a path with spaces goes in quotes,
`@"my spec.md"`. An `@` starts a word; one not followed by an existing file (`ask @planner`)
stays text. A line above the prompt names each file attached, `spec.md · 12 KB  notes.txt · 1 KB`,
or why they can't be sent: a refusal of the attachment limits naming its file (`big.md: over
5 MB`; see [Conversations](../protocol/conversations.md)), or, while the prompt talks to another
role, `Architect can't take attachments; only the planner reads them.` Deleting a token removes
its file. There's no attach key.

`tab` while typing, with the cursor after an `@`, completes the path from the files and folders
on this machine: one match completes, a folder with its trailing `/` and a file without, and
several show above the prompt (`docs/  done.md`) until the text changes; a name with a space goes
in quotes. Hidden entries match only a part starting `.`. Elsewhere `tab` does what it did. A
listing that comes back after the user typed on completes nothing. `PathCompleter` in
`orbit.tui.view.attaching` holds these rules, against a prompt Protocol, and `ChatPrompt` only
forwards `tab` and its edits to it.

`enter` takes the tokens out of the text (`Plan this @docs/spec.md please` sends `Plan this
please`) and sends the files with it, read and base64-encoded off the event loop; a message may be
files alone. When they can't be sent, or one can't be read, nothing is sent: the text stays and the
line above the prompt says why. Switching the prompt's role (`ctrl+t`, another tab, another
workspace) or editing its text while the files are read sends nothing either, and the draft stays
to send again. The sent prompt shows a `📎 spec.md · 12 KB` line per file under
it (see [The conversation](conversation.md)).

