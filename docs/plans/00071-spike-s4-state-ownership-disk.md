---
type: plan
title: Spike S4, Kiro state, file ownership and disk use
status: done
date: 2026-12-13
---

# Spike S4, Kiro state, file ownership and disk use

Spike S4 of the Habitat Builder design (`.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`; this record stands without it): what Kiro keeps in its state directory, which user mapping lets Orbit commit files a run's container wrote, and what each mapping costs in disk. Steps 7 (runs in habitats) and 8 (container lifecycle) follow its result. It changes no code.

## Why

- **Decision 21.** Each turn's container mounts only a runtime's login and conversation files from a per-identity state volume; for Kiro that is `~/.local/share/kiro-cli`, mounted whole. Everything else in the container's home is written fresh each turn, so a compromised turn can't plant something that runs next turn. That holds only if that directory holds nothing that runs.
- **Decisions 18 and 30.** A run's checkout is a directory on a volume that `orbit` and the runner share at the same path. The coder's container writes into it as the identity user `orbit-agent`, and Orbit, as its own user, commits what it finds there, without sudo.
- **Decision 15.** Every turn gets a fresh container. On this host Podman makes a full ID-mapped copy of an image the first time a container runs from it under a user mapping other than the image's own (`storage-chown-by-maps`, seen in spike S1 under keep-id). If the mapping differs per container, as `--userns=auto` may choose a new range each time, every turn could copy its habitat image again.

## Questions

1. **Kiro state.** Beside login and conversations, does `~/.local/share/kiro-cli` hold anything that runs or changes how Kiro behaves next time: hooks, settings, agent configs, MCP server configs, scripts, or anything Kiro reads at start-up?
2. **File ownership.** In a container from the test Podman, a non-root user (a numeric uid such as 1000, standing in for `orbit-agent`) writes files and directories into a bind-mounted directory under `$ORBIT_TEST_SCRATCH`. Which uid and gid do they have as seen from Orbit's container, under each mapping: no user namespace (the rootful runner's default), `--userns=keep-id` (with `uid=` and `gid=` as needed), `--userns=auto`, and a fixed `--uidmap`/`--gidmap`? Can Orbit's user then `git add`, `git commit` and delete them in that checkout without sudo, including files a tool made owner-only (mode 600, directories 700)? Does git need `safe.directory`?
3. **Disk use.** Under each mapping of question 2, how much storage does the test Podman use after the first container from an image, after a second, and after ten, each a fresh container removed when it ends? Is the ID-mapped copy made once per image and mapping, or once per container? Is it reclaimed when the containers are removed, only by a prune, or never? Does `--userns=auto` reuse a mapping across containers, and can it be made to (`--userns=auto:size=…`, a fixed range)? Use an image of realistic size (a few hundred MB, such as a Debian image with a toolchain installed), and report both `podman system df` and the graph root's real use (`du`), since the copies may not show in `df`.

## Method

- Every test runs against the test Podman, `podman-remote --url "$ORBIT_TEST_CONTAINER_HOST"`, never plain `CONTAINER_HOST`, with `PODMAN_USERNS` unset and a `HOME` and `XDG_RUNTIME_DIR` the client owns (spike S1). Bind sources stay under `$ORBIT_TEST_SCRATCH`, the same path in Orbit's container and in the test Podman. Everything started is labelled `orbit.test=spike-s4` and removed at the end, images included; nothing is left running.
- Question 1 reads the directory's layout by file and table names only, from a kiro-cli install and Kiro's own documentation. It never copies a credential, token or conversation content into this record.
- Scripts used stay out of the repository; the commands that matter are quoted in the results.
- The test Podman runs rootful inside a rootless outer container with `fuse-overlayfs` storage, as the runner will (spike S1). The results say where a finding might differ on another host.

## Fallback

If no mapping lets Orbit's user commit what a run wrote, collect by `git diff --binary` run inside the container and applied by Orbit. If every mapping that works copies the image per container, choose one that copies once per image (one fixed range for all runs) and say what that gives up.

## Results

Run by orbit's coder on 2026-12-13 against the test Podman.

### Result

**Kiro state:** `~/.local/share/kiro-cli` holds things that run: a 107 MB `node` executable and `kas/<version>/node_modules`, both extracted by kiro-cli, plus the login token and Kiro's state in `data.sqlite3`. In kiro-cli 2.32 conversations aren't kept there at all; they're in `~/.kiro/sessions` and `~/.kiro/session-index`, beside the settings, agents and hooks that change how Kiro behaves. So the directory can't be mounted whole. **File ownership:** what decides it is which uid the container's user maps to in the test Podman. Orbit's user (uid 1001 in Orbit's container) is the test Podman's root (uid 0). Files that a container user mapped to that uid writes belong to Orbit, which can add, commit and delete them without sudo, mode 600 and 700 included, with no `safe.directory` needed. Two runs did that: a `--uidmap 1000:0:1` (`--userns=auto:uidmapping=1000:0:1` gives the same map), and a container running as root with no user namespace. Every other mapping left files owned by 999, 1000 or 21000, so Orbit couldn't index the 600 file or delete the 700 directory. The container user couldn't even write into Orbit's checkout until the checkout was opened to everyone. `--userns=keep-id` doesn't run on the rootful test Podman. On this host, any user-namespaced container runs only with the host's pid and network namespaces (see below). **Disk:** no mapping that runs makes an ID-mapped copy. fuse-overlayfs maps ids at mount time, so a fresh container costs about 90 KiB, removed with the container, whatever the mapping. The image costs its own size (about 466 MB) once. The one path that copies is keep-id, and it fails here partway through without leaving anything behind.

### Host

- Orbit's container: Ubuntu 26.10, uid 1001, uid map `0→1 (1001), 1001→0 (1), 1002→1002 (64535)` in the outer rootless namespace. So Orbit's uid 1001 is that namespace's 0, the host user.
- Test Podman: `podman-remote` 5.6.2 client and server (`quay.io/podman/stable`, Fedora 43), rootful (`rootless: false`) inside the stack's rootless outer container, kernel 6.17.0-41-generic, storage driver `overlay` through `fuse-overlayfs` 1.13 (`mountopt = "nodev,fsync=0"`), graph root `/var/lib/containers/storage`. Its namespace holds 65537 ids (`0→host 1001`, `1..65536→host 165536…`), and `/etc/subuid` gives `root:1:65535` with no `containers` entry.
- kiro-cli 2.32.0 (with `kiro-cli-chat` and `kiro-cli-term`), from Orbit's image.
- Test image: `localhost/s4-habitat:1`, `debian:bookworm-slim` with `build-essential git python3`, 466 MB by `podman images`.
- Every test ran as `podman-remote --url "$ORBIT_TEST_CONTAINER_HOST"`, with `PODMAN_USERNS` and `CONTAINER_HOST` unset and `HOME` and `XDG_RUNTIME_DIR` in a temp directory, and every container labelled `orbit.test=spike-s4`. Bind sources were under `$ORBIT_TEST_SCRATCH` (`/var/lib/orbit-test`), apart from the graph root, bound read-only to measure it, and the test Podman's `/etc`, bound read-only once to read `subuid` and `storage.conf`.

### 1. Kiro state

`~/.local/share/kiro-cli` of a logged-in kiro-cli 2.32.0, by name, size and mode only:

| Entry | What it is |
| --- | --- |
| `data.sqlite3` (600) | tables `migrations`, `history` (shell commands, cwd, host), `auth_kv` (key `kirocli:social:token`), `state` (keys `api.codewhisperer.profile`, `migration.kiro.completed`, `telemetry-cognito-credentials`, telemetry ids and dates), `conversations` and `conversations_v2` (both empty), `extracted_kas_versions`, `pinned_bin_versions` |
| `node` (755, 107 490 552 bytes), `node.sha256` | a Node.js executable kiro-cli extracts and runs |
| `kas/<version>-<sha256>/node_modules` | 39 JavaScript packages, among them `@kiro`, `@vscode`, `@cedar-policy`, `onnxruntime-node` (native code), and a `.lock`. `extracted_kas_versions` records the version in use |
| `knowledge_bases/<name>/models` | knowledge-base indexes and embedding models |
| `run/turn-markers`, `run-receipts/.reaper.lock`, `.refresh.lock`, `telemetry-export-drops.lock` | run bookkeeping and locks |

- **Things that run.** `node` and `kas/*/node_modules` are code that kiro-cli executes. A turn that can write them could plant something the next turn runs, unless kiro-cli checks them against its own copy at every start. `node.sha256` and the version-pinning tables suggest it checks something. Whether a changed `node` or package is detected wasn't tested, as that needs a logged-in turn (`kiro-cli chat --no-interactive` under a fresh `HOME` stops at login, after writing only `data.sqlite3` and `~/.kiro/settings/cli.json`).
- **Things that steer.** `state`'s `api.codewhisperer.profile` and the pinned-version tables change which profile and which extracted version the next start uses.
- **Where the rest is.** Conversations for this version are in `~/.kiro/sessions/<id>` and `~/.kiro/session-index/*.jsonl`, with `~/.kiro/logs`. What Kiro's docs list as changing its behaviour is in `~/.kiro`: `settings/cli.json`, `settings/mcp.json`, `agents/`, `hooks/`, `prompts/`, `steering/` ([Kiro CLI configuration](https://kiro.dev/docs/cli/chat/configuration/), [settings reference](https://kiro.dev/docs/cli/reference/settings/)). None of this is in `~/.local/share/kiro-cli`.

### 2. File ownership

Each test made a git repository as Orbit's user under `$ORBIT_TEST_SCRATCH`, bound it at the same path, and had the container's user (1000:1000) modify a tracked file, create files in the top and a subdirectory, create a 700 directory with a 600 file and a 600 file at the top, and run `git status`. Orbit then ran `git add -A`, `git commit` and `rm -rf`. "Opened" means the checkout was first `chmod -R a+rwX`, so writing didn't depend on the mapping.

```sh
podman-remote --url "$ORBIT_TEST_CONTAINER_HOST" run --rm --label orbit.test=spike-s4 \
  --uidmap 0:1:1000 --uidmap 1000:0:1 --uidmap 1001:1001:64536 \
  --gidmap 0:1:1000 --gidmap 1000:0:1 --gidmap 1001:1001:64536 \
  --pid=host --network=host --user 1000:1000 -v "$S:$S" -w "$S" localhost/s4-habitat:1 sh -c '…'
```

- **User namespaces need the host's pid and network here.** Every user-namespaced run (`--userns=auto`, `--uidmap`) with its own pid namespace fails with `crun: mount 'proc' to 'proc': Operation not permitted`, and `--pid=host` alone fails with `failed to bind mount ns at /run/user/0/netns/…: permission denied`. With `--pid=host --network=host` they run. Spike S1 unmasked only `/proc/sys` in the outer container, and the kernel refuses a fresh `proc` mount in a new user namespace while the parent's `/proc` has masked paths. The likely cure is `--security-opt unmask=ALL` or `--privileged` on the outer container, but that wasn't tried, as the test Podman's own options are the stack's. An inner `--security-opt unmask=ALL` or `--cgroupns=host` doesn't help. So the ownership results for user namespaces below were taken with host pid and network, which a run can't use (S1's network rules need its own network).
- **`--userns=keep-id` doesn't start on the rootful test Podman**, with or without `uid=1000,gid=1000`: `creating an ID-mapped copy of layer "cefcba4c…": storage-chown-by-maps: lchown etc/gshadow: invalid argument`. That's the error spike S1 saw through `PODMAN_USERNS`.
- **`--userns=auto`** gives `0→1 (1024)`, so container uid 1000 is the test Podman's 1001, which Orbit sees as 1000. `--userns=auto:uidmapping=1000:0:1,gidmapping=1000:0:1` gives `0→1 (1000), 1000→0 (1), 1001→1001 (23)`, the same as the fixed map that works.
- **Git.** When Orbit owns the files, `git add -A` and `git commit` work, the 600 file and the 700 directory are committed, and `rm -rf` clears them. When another uid owns them, git warns `could not open directory 'private/': Permission denied`, then `error: open("key600.txt"): Permission denied` / `unable to index file`, nothing is committed, and `rm -rf` fails on `private`. Orbit's own git never needed `safe.directory`, as the repository stays Orbit's. Git *inside* the container needs it whenever the container's user isn't the repository's owner: `fatal: detected dubious ownership in repository`.

### 3. Disk use

Measured after each step by `podman system df` and by `du -sxk` of the graph root, bound read-only into an `alpine` container, together with the number of layer directories in `overlay/`. Each "container" is a fresh `podman run --name … localhost/s4-habitat:1 sh -c 'echo x > /tmp/turn'`, left in place until "rm" (`podman rm -f`), followed by `podman system prune -f --filter label=orbit.test=spike-s4`. The `alpine` image (8.6 MB) was there before the spike and stays.

| Step | none, `--user 1000:1000` | `--userns=auto` ¹ | fixed map `1000:0:1` ¹ |
| --- | --- | --- | --- |
| Before (image built) | 485 164 KiB, 5 layers, df Images 475 MB | | |
| After 1st container | 485 264 KiB, 6 layers, df Containers 12.4 kB | 485 396 KiB, 6 | 485 404 KiB, 6 |
| After 2nd | 485 376 KiB, 7 | 485 480 KiB, 7 | 485 492 KiB, 7 |
| After 10th | 486 196 KiB, 15, df Containers 124.1 kB | 486 160 KiB, 15 | 486 216 KiB, 15 |
| After rm | 485 312 KiB, 5, df Containers 0 B | 485 316 KiB, 5 | 485 336 KiB, 5 |
| After system prune | 485 312 KiB, 5 | 485 316 KiB, 5 | 485 336 KiB, 5 |

¹ with `--pid=host --network=host`, as above.

- **No ID-mapped copy for any mapping that runs.** Each container adds one layer directory, its own upper layer, of about 85–100 KiB, and `rm` takes it away. The layer count never rises past one per container, and `podman inspect` of an `auto` container shows `IDMappings {[0:1:1024] [0:1:1024]}` over the image's shared lower layers. fuse-overlayfs does the mapping when it mounts, so the copy spike S1 met isn't made per container, per image or at all on this host.
- **keep-id is the copying path**, and here it fails during the copy. After two failed keep-id runs the graph root was unchanged (485 336 KiB, 5 layers), so the failed copy is cleaned up.
- **Removing the images** (`podman rmi` of the test image and its `debian` base, then `podman image prune -f`) brought the graph root to 9 288 KiB, 3 layers. The image cost about 466 MB, once.
- **`--userns=auto` ranges.** Three containers running at once got `0→1`, `0→1025` and `0→2049` (1024 each). Containers run one after another all got `0→1` again, so `auto` reuses the first free range. `--userns=auto:size=2000` gives `0→1 (2000)`. `size=70000` fails, `not enough unused IDs in user namespace`, because the test Podman's namespace holds only 65537 ids. Since no copy is made, a changing range costs no disk here.

### Tests run

| Test | uids seen by Orbit | Git outcome | Bytes used |
| --- | --- | --- | --- |
| none, `--user 1000:1000` | can't write (Orbit's 755 checkout) | nothing to commit | ~90 KiB per container |
| none, `--user 1000:1000`, opened | 999 | 600 file not indexed, 700 dir unreadable, `rm` fails | |
| none, `--user 0:0` (root) | 1001 | added, committed, removed | |
| `--userns=keep-id[:uid=1000,gid=1000]` | doesn't start (`lchown etc/gshadow: invalid argument`) | | nothing left |
| `--userns=auto`, own pid/net | doesn't start (`mount proc: Operation not permitted`) | | |
| `--userns=auto` ¹, opened | 1000 | 600 file not indexed, `rm` fails | ~90 KiB per container |
| `--uidmap 0:20000:2000` ¹, opened | 21000 | 700 dir unreadable | |
| `--uidmap 1000:0:1` …, own pid/net | doesn't start (`mount proc`) | | |
| `--uidmap 1000:0:1` … ¹ | 1001 | added, committed, removed; container's git works | ~90 KiB per container |
| `--userns=auto:uidmapping=1000:0:1,…` ¹ | (map `1000→0`, as above) | | |

### Recommendation for steps 7 and 8

- **User mapping.** Map the identity user to the uid that owns Orbit's checkout, as the test Podman sees it. Here that's its root, uid 0: `--uidmap 1000:0:1` with the rest of the container's ids mapped away from 0 (`--uidmap 0:1:1000 --uidmap 1001:1001:…`, same for gids). `--userns=auto:uidmapping=1000:0:1,gidmapping=1000:0:1` gives the same map with ranges Podman picks. Don't rely on keep-id on a rootful runner. Before steps 7 and 8 can use a user namespace, the runner's outer container needs to let one mount `proc` and bind its network namespace. This record first guessed `--security-opt unmask=ALL` would do; the [owner's check](#owners-check-2026-12-14) found it doesn't alone, and that `unmask=/proc/*` and `unmask=/sys/fs/cgroup` with `SYS_PTRACE` added to S1's capabilities do. With those, the mapping above runs with its own pid and network namespaces, and the agent runs as the mapped non-root user.
- **Collecting.** With that mapping, Orbit can collect from the checkout directly, with `git add -A` and `git commit` as its own user, without sudo or `safe.directory`. The `git diff --binary` fallback isn't needed. Git run inside the container needs `safe.directory` for the checkout whenever the identity user isn't mapped to the checkout's owner.
- **Kiro's state.** Don't mount `~/.local/share/kiro-cli` whole: it carries `node` and `kas/*/node_modules`, which run. Mount only `data.sqlite3` (login and state) from the state volume. Mount the conversation files, `~/.kiro/sessions` and `~/.kiro/session-index`, with it, as they aren't in that directory. Let `node` and `kas` be extracted fresh each turn, or come from the habitat image. Keep `~/.kiro/settings`, `agents`, `hooks`, `prompts` and `steering` out of the volume, written fresh each turn. Mounting a lone SQLite file needs its `-wal` and `-shm` beside it, or a directory holding just them.
- **Disk.** On fuse-overlayfs, with this mapping or any other that runs, an image costs its size once (about 466 MB here), and a turn costs about 90 KiB of container layer plus what it writes, reclaimed when its container is removed. No prune is needed for ID-mapped copies, and a fixed range isn't needed for disk.

### Owner's check, 2026-12-14

Run by the owner, each in a temporary copy of `podman-test` with only its `cap_add` and `security_opt` changed, with the fixed map and user of question 2 and neither `--pid=host` nor `--network=host`:

```sh
podman-remote --url "$ORBIT_TEST_CONTAINER_HOST" run --rm \
  --uidmap 0:1:1000 --uidmap 1000:0:1 --uidmap 1001:1001:64536 \
  --gidmap 0:1:1000 --gidmap 1000:0:1 --gidmap 1001:1001:64536 \
  --user 1000:1000 …
```

| Outer container's options | Outcome |
| --- | --- |
| S1's (`SYS_ADMIN`, `NET_ADMIN`; `unmask=/sys/fs/cgroup`, `unmask=/proc/sys`) | fails: `crun: mount 'proc' to 'proc': Operation not permitted` |
| `unmask=ALL` | fails: `failed to bind mount ns at /run/user/0/netns/…: permission denied` |
| S1's plus `SYS_PTRACE` | fails on the `proc` mount again |
| `unmask=/proc/*` and `unmask=/sys/fs/cgroup`, plus `SYS_PTRACE` | works |
| `unmask=ALL` plus `SYS_PTRACE` | works, but wider than needed |
| `privileged` | works, but wider than needed |

- **In the working runs** the probe file is owned by 1001 as Orbit sees it, the process runs as 1000:1000 with no effective capabilities, it has its own `eth0`, and `--memory` and `--pids-limit` are applied.
- **Decision.** Run agents as the mapped non-root user, not root. Give step 11's runner service the same options as `podman-test` now has (`cap_add: [SYS_ADMIN, NET_ADMIN, SYS_PTRACE]`, `unmask=/sys/fs/cgroup`, `unmask=/proc/*`), not `privileged`.

### Not covered

- Whether kiro-cli detects a changed `node` or `kas` package at start (needs a logged-in turn), and what a turn writes to `knowledge_bases`.
- User-namespaced runs with their own pid and network namespaces, and whether `unmask=ALL` on the outer container allows them. The guess that it would was wrong: see the [owner's check](#owners-check-2026-12-14), which found the options that do.
- Hosts where Podman uses native overlay (kernel idmapped mounts) or `vfs` rather than fuse-overlayfs. There the ID-mapped copy may come back per image and mapping, so measure again before relying on these numbers. Also rootless runners, and runners where Orbit's uid isn't the test Podman's root, which shifts the map's target.
- Images with ids above the `auto` range (Debian's `nobody`, 65534, falls outside `auto`'s default 1024).
