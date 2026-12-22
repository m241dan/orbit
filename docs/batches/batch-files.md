---
type: concept
title: Batch files
description: The TOML file and repository list that describe a batch, the rules it's checked by, and orbit batch init and check.
covers:
  - src/orbit/protocol/batches.py
  - src/orbit/agent/domain/batch_file.py
  - src/orbit/agent/external/batch_paths.py
  - src/orbit/cli/batch.py
---

# Batch files

A batch runs one staged goal across many git repositories. You describe it in a TOML batch file
and a repository list beside it; `orbit batch init` writes a template of both, and
`orbit batch check` checks them on this machine without contacting a server; `orbit batch start`
starts one (see [Running batches](running-batches.md)).

## The batch file

```toml
name = "bug-sweep"
repos = "repos.txt"
parallel = 4
hub = "/home/me/code/findings"

[[stages]]
title = "Analyse"
goal = "Survey the repository: its languages, build, tests, and risky areas."
done = "A docs bundle describes the code and how it's checked."
handoff = "Add {repo} to the shared bundle from this summary: {summary}"
```

| Field | Meaning |
|---|---|
| `name` | The batch's name. Required. |
| `repos` | The repository list's file, relative to the batch file. Required. |
| `parallel` | How many repositories run at once: at least 1, 4 if unset. |
| `hub` | Optional: the repository stages hand their results to, relative to the batch file or absolute. |
| `[[stages]]` | The stages, in order; at least one. |
| `title` | The stage's title, which problems name it by. Required. |
| `goal` | What each repository's planner is asked to do in the stage. Required. |
| `done` | When the stage's goal is met. Required and not blank. |
| `handoff` | Optional: a task for the hub when the stage is done; it needs `hub`. |

Any other field is refused. A `handoff` may use the placeholders `{repo}`, `{path}` and
`{summary}`; any other `{…}` placeholder is an error naming it, and `{{` and `}}` stand for a
brace itself.

## The repository list

One repository per line: a path, relative to the list's file or absolute (`~` is expanded), or a
URL as adding a workspace accepts (`https://`, `ssh://`, `file://` or `user@host:path`). Blank
lines and lines starting with `#` are ignored.

`classify_entry` in `orbit.protocol.batches` tells each entry's kind (`EntryKind`) once for
every side: `clone_url` for a URL orbit can clone, `other_scheme` for anything else starting
with a scheme such as `ftp://` (refused), and `path` for the rest, including an entry like
`dir/x://y`, whose scheme isn't at its start.

The CLI reads the list and makes its paths and the hub absolute, so the batch it sends a server
holds the entries themselves, each an absolute path on the server's host or a URL. The CLI, and a
frontend that reads batch files where it runs, as orbit-tui does, read a batch file through one pure function,
`read_batch(path, base, read_text, expand_user)` in `orbit.protocol.batches`: the batch file is
anchored at `base`, the working directory, the list's file at the batch file's directory, and
its path entries at the list's directory, by `anchor_path` and `anchor_spec_paths`; each side
passes in how a file's text is read and how `~` is expanded, as only it knows the disk and the
home directory. A batch file that can't be read, or isn't text, is refused with the kind
`unreadable`, and a list that can't be read makes the batch `invalid`, as
`refuse_unreadable` words it, such as `Can't read the repository list /code/repos.txt: …`, and
each problem is said on its own line, its
severity first, by `word_problem` and `word_problems`, as `orbit batch check` prints them.

## The model

`orbit.protocol.batches` holds the wire model every side shares: `BatchSpec` (`name`, `repos`,
the list's entries, `parallel`, `hub` and `stages`), `StageSpec` (`title`, `goal`, `done` and
`handoff`), and `BatchProblem`, a problem's `severity` (`error` or `warning`), the stage title or
entry it `concerns`, and its `message`. `parse_batch_file(text, repos_text)` returns a
`BatchSpec`, or a `BatchFileError` whose `kind` is `not_toml` or `invalid`, with its problems; `read_batch`
adds `unreadable`, for a batch file it can't read. `orbit batch check` and `start` exit with
status 2 for `unreadable` and `not_toml`, and 1 for `invalid`.
`StartBatch` carries a `BatchSpec`, and `BatchChanged` and `Catalog.batches` carry it in each
`BatchSummary`; see [Batches on the wire](../protocol/batches.md).

## The rules

About the batch alone, in `find_spec_problems`, all errors, which `parse_batch_file` refuses with:

- an empty repository list, or no stages;
- a stage without `done`, naming the stage;
- a `handoff` without a `hub`, or with an unknown placeholder or an unpaired brace;
- the hub in the repository list, when both are absolute paths (a relative hub is anchored at
  the batch file and a relative entry at the list, so `check_batch` compares those once
  resolved);
- an entry with a scheme that isn't a URL orbit can clone, such as `http://`.

About the paths, in `check_batch` in `orbit.agent.domain.batch_file`, given each path's facts
(nothing there, not a repository, or a repository with its top level and fingerprint), read on
the paths' host by `read_path_facts` (the CLI calls it directly, and a server through its workspace
source's `read_path_facts`, applying only the errors):

- the same repository twice, by the same top level or a matching fingerprint (root commits and
  `origin`): a warning, and the second is ignored: `drop_repeats` drops it, and any entry listed
  twice word for word, a URL too, so `orbit batch start` sends the batch without it and a server
  starting one keeps only the first;
- a path that doesn't exist or isn't a git repository: a warning; when the batch runs, that
  repository fails and the others run;
- a hub that isn't a git repository, or is one of the listed repositories: an error.

A URL entry is checked only for its shape.

## orbit batch init

`orbit batch init <file>` writes a commented template like the example above to `<file>`, and,
when it's missing, a `repos.txt` beside it holding only commented example lines. It refuses to
overwrite an existing batch file, exiting with status 1 and saying so.

## orbit batch check

`orbit batch check <file>` reads the batch file and its repository list, and prints each problem
on its own line, `error:` or `warning:` first. It exits with status 0 when there are no errors
(warnings are allowed), 1 when there are, including a repository list it can't read or that
isn't text, and 2 when the batch file can't be read, isn't text or isn't TOML. It
contacts no server. A batch with no errors ends with its name and counts, such as
`Batch bug-sweep: 1 repository, 2 stages.`
