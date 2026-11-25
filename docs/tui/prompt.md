---
type: concept
title: The prompt
description: The prompt box, whom it talks to, how it takes text, and what happens to text it can't send.
covers:
  - src/orbit/tui/widgets.py
  - src/orbit/tui/view/prompt.py
  - src/orbit/tui/view/seats.py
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
