---
type: concept
title: Secret files
description: The one owner of the rule that a secret file and the directories above it keep other users out (orbit.protocol.privacy), the masks it uses, the owner-only file and directory modes and their umask-default counterparts, and which secrets go by it.
covers:
  - src/orbit/protocol/privacy.py
  - src/orbit/agent/external/real_paths.py
  - src/orbit/agent/external/whole_files.py
---

# Secret files

Every secret orbit reads from a file, the token, `credentials.toml`, TLS private keys, telemetry
headers and the runner's `--auth-file`, is checked by the rules in `orbit.protocol.privacy`, a
Domain module on the standard library alone, so the protocol, the client and telemetry can use
it as well as the backend:

- `is_too_open`: the file lets its group or others in at all, any bit of `0o077`
  (`GROUP_OR_OTHERS`), execute included. A secret file must be `chmod 600` or tighter.
- `can_others_write`: a directory its group or others can write to (`0o022`,
  `GROUP_OR_OTHERS_WRITE`), so they could replace the file in it. The token's and
  `credentials.toml`'s directories are refused by it outright.
- `can_others_swap`: such a directory without the sticky bit, so they could rename what's in it.
  Each directory up the auth file's real path is refused by it, so `/tmp` passes.
- `is_foreign`: an owner but the reader or root.

The same module names the modes orbit gives what it keeps for its user alone, once, for every
adapter and telemetry: `PRIVATE_FILE` (`0o600`) for a file and `PRIVATE_DIRECTORY` (`0o700`) for
a directory, and `READABLE_FILE` (`0o644`) for a file anyone may read but only its owner write,
such as a certificate or the runner's registries drop-in, and `EXECUTABLE_FILE` (`0o755`) for one
anyone may also run, such as a tracked executable in Orbit's copy of the spec folder. Beside them are the modes that leave the
rest to the umask: `SHARED_FILE`
(`0o666`) and `SHARED_DIRECTORY` (`0o777`). `whole_files.choose_creation_mode` says which a
temporary file is created with: owner-only when a mode will be `fchmod`-ed onto it, so no one else
can open it before that mode is applied, and `SHARED_FILE` otherwise; `whole_files` and
`confined_files` both create their temporaries through it. A new mode orbit applies is named there too, beside these, rather than in an adapter; the
runner's socket umask, for one, is `SHARED_DIRECTORY` less its `PRIVATE_FILE` mode, and `TMP_DIRECTORY` (`0o1777`) is the mode of a run's `/tmp` workroom, which any user in a command's container may write in.

`check_private_path` walks a file's `PathEntry`s, each directory of its real path from `/` down
and then the file, and words the first that fails, naming the secret by a `SecretFile`: the noun
it was given by, what it holds and who reads it. `orbit runner` checks `--auth-file` through it
([The runner](../habitats/runner.md)), stating the path with `read_real_path`, in
`orbit.agent.external.real_paths`, which resolves symlinks, stats each step, returns none for a
missing file and turns any other `OSError` into `PathUnreadable`.
