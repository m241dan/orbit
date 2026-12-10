---
type: plan
title: Composer sizing requirements
status: in-progress
date: 2026-12-10
---

# Composer sizing requirements

The requirements agreed for two faults in the web app's composer; the tasks below build them.

## Goal

The web composer's text box stays one line high while typed text wraps, and shows a scroll bar
instead of growing: `promptRows` in `web/src/view/prompt.ts` counts newlines only, and since
`enter` sends, typed text never has any (`docs/web/prompt.md` describes this as intended). The
send button's up arrow sits off to the right of its circle: app.css's rule for old buttons,
`:where(button:not(.btn, .nav-item))`, pads it `0.25rem 1rem`, and `.composer .send` sets no
padding of its own, so its 32px border box leaves no room for the 16px icon, which overflows to the
right. Done when typing a long line with no newlines grows the box a line at a time as it wraps,
with no scroll bar, up to 8 lines, after which it scrolls; and the arrow's centre is the button's
centre.

## Behaviour

1. The box's height follows its text as laid out, wrapped lines included: one line when empty or
   short, a line more each time the text wraps or holds a newline, up to 8 lines (over counting
   newlines only: typed text never has any, which is the fault).
2. Past 8 lines the box stays 8 lines high and scrolls; below that it shows no scroll bar.
3. The box refits when its width changes, as when the window is resized or the side panel opens
   or closes, so text that wraps onto more or fewer lines grows or shrinks it (over refitting only
   on typing: a narrower window would leave a scroll bar).
4. Clearing the box, as an accepted prompt does, shrinks it back to one line.
5. The send button's arrow is centred in its circle, horizontally and vertically.
6. Everything else about the composer stays as it is: `enter` sends, `shift+enter` does nothing,
   pasted newlines are kept, and the TUI's prompt is untouched.

## Decided for you

7. The box is measured in the browser, its height set from its content's scroll height, the
   8-line cap kept in CSS (over CSS `field-sizing: content`: not supported in every browser the
   app serves).
8. The send button sets `padding: 0`, as `.btn-icon` does (over centring with offsets: the
   padding is the cause). Any other fixed-size icon button that the old-button rule pads the same
   way is fixed in the same change.

## How it will be built

1. This record.
2. Centre the send arrow: `.composer .send` sets `padding: 0`; a browser test pins the centring.
3. Grow the box with its wrapped text: `web/src/ui/Prompt.tsx` fits the text box's height to its
   content on every change of text and of width; `promptRows` goes; `docs/web/prompt.md` says how
   the box grows; this record's `status: done`.
