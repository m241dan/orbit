---
type: concept
title: The web app's settings
description: The settings chips in the web app's composer, showing the model, effort, planner's depth and new tasks' tools of the role it talks to, and the model, tool access, effort and depth pickers ctrl+o, ctrl+l, ctrl+y, ctrl+e or a click on a chip open as menus above it, what each sends and where a refusal shows.
covers:
  - web/src/view/settings.ts
  - web/src/state/settings.ts
  - web/src/control/settings-keys.ts
  - web/src/ui/SettingsPicker.tsx
---

# The web app's settings

The web app shows and changes the session's settings as the TUI does (see
[Models and their aliases](../configuration/models.md),
[Workspace levels and web access](../runtimes/workspace-levels.md) and
[How deep the planner asks](../planning/depth.md)), ported from `orbit.tui.view.settings`
(`web/src/view/settings.ts`).

## The settings chips

In the [composer](prompt.md), beside its recipient chip, once the session's settings are
reported, chips show those of the conversational role the prompt talks to, the shown tab's or
else the planner's, each its setting's name and, in bold, its value:

```
model fable   effort high   depth behaviour   new tasks read + web
```

Its model, `default` for none; its effort, only when it has one; the planner's depth in effect,
only while the prompt talks to the planner; and the workspace level new tasks start with, with
` + web` when they get web access (`describeSettings`). The Snapshot's `settings` and
`role_settings` fill them, and `SettingsChanged` and `PlannerDepthChanged` keep them current.
Each chip's title names its setting and its key, as `Model (ctrl+o)` and
`New tasks' tools (ctrl+l)`, and a click opens its picker, as the key does.

## The pickers

Each picker is a menu, a dialog named `Model`, `Tool access`, `Effort` or `Depth`, anchored above
its chip, or at the end of the chips when no chip shows its setting (effort, while it has none),
opened on the option in force, which takes focus as it opens, even
when opened while typing in the prompt. `j`/`k` or the arrows move the highlight, `enter` or a
click picks, and `esc` closes it picking nothing. A click outside the menu, such as in the
prompt's text box, or focus moving out of it, as `tab` moves it, closes it too, picking nothing,
and so does showing another tab by a click on the strip or the recipient chip, since a picker
picks for the role it opened on (`showTabs` in `web/src/state/app.ts`). While
one is open, only its keys are bound, so `alt+t` and the other tab keys do nothing.

| Key | Picker | Offers | Sends |
|---|---|---|---|
| `ctrl+o` | Model | `default`, then the model choices the Snapshot and `SettingsChanged` list, each with the id it resolves to muted beside it when that's another | `UpdateSettings` for the role, with the model picked |
| `ctrl+l` | Tool access | `none`, `read`, `write`, `shell`, each with what it allows | `UpdateSettings` for the role, at the level picked, its web access kept |
| `ctrl+y` | Effort | `unset`, `low`, `medium`, `high`, `xhigh`, `max` | `UpdateSettings` for the role, with the effort picked |
| `ctrl+e` | Depth | `default (behaviour)`, naming the depth it gives, then every depth the protocol lists but `autonomous`: `technical`, `behaviour`, `product`, `auto` | `SetPlannerDepth`, `null` for the default |

The first three change the settings of the role the prompt talked to as the picker opened; the
depth is the planner's on any tab. A pick changes only its own setting of the settings as they
are when picked. The chips change once the control plane confirms with `SettingsChanged` or
`PlannerDepthChanged`, not before, and a refusal shows in the conversation as an error line, as
the TUI's does.

`ctrl+o` and `ctrl+l` work while typing in the prompt too, and the browser doesn't take them for
its address bar or its file dialog; `ctrl+y` and `ctrl+e` don't, as the TUI's prompt keeps them
for redo and for moving to the line's end. The keys bind while the app views a session with no
picker, modal or editor over it (`web/src/control/settings-keys.ts`).
