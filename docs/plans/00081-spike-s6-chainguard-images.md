---
type: plan
title: Spike S6, Chainguard images
status: done
date: 2026-12-14
---

# Spike S6, Chainguard images

Spike S6 of the Habitat Builder design (`.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`; this record stands without it): which Chainguard images Orbit can use for free, whether Wolfi's Podman can be the runner's, and whether Orbit and its runtimes run on `wolfi-base`. Step 11 (images and compose) follows its result. It changes no code.

## Why

- **Decision 34.** Every image Orbit chooses prefers a Chainguard image: Orbit's own `orbit`, `orbit-runner` and `orbit-bootstrap` on `cgr.dev/chainguard/wolfi-base`, adding git, Podman and the agent slice from Wolfi packages, and the stack's services (nginx, the OpenTelemetry collector, Tempo, Loki, Prometheus, Grafana). Builds pull `:latest` and record the digest. Only where no Chainguard image is available does Orbit use the upstream one.
- **Decision 4 and spike S1.** The runner holds a rootful Podman inside the rootless outer container, with the options S1 found (`docs/plans/00070-spike-s1-nested-podman.md`): today from `quay.io/podman/stable`.

## Questions

1. **Catalog.** Which of nginx, the OpenTelemetry collector, Tempo, Loki, Prometheus and Grafana are pullable from `cgr.dev/chainguard` without an account today, at `:latest`? For each: its image name, whether it's a drop-in for the stack's current image (entrypoint, user, config paths, ports, healthcheck tools such as `wget` or `curl`), and what the stack's files would have to change.
2. **Podman on Wolfi.** Does Wolfi package Podman (with `fuse-overlayfs`, `netavark`, `aardvark-dns`, `crun`, `conmon`), at which version, and does a `wolfi-base` image with it run rootful inside a rootless container with S1's options, including S1's inner `containers.conf` and cgroup steps: `podman run`, memory and pids limits, an `--internal` network, an overlay mount and `podman build`?
3. **Orbit on Wolfi.** On `wolfi-base` with git added, do Orbit's bundle (the `orbit-bundle` stage of `deploy/Containerfile`) and the runtimes from the `orbit-tools` stage (`claude`, `kiro-cli`, `uv`) run (`orbit --help`, `orbit serve --help`, `claude --version`, `kiro-cli --version`, `uv --version`)? What else does each need from Wolfi?

## Method

- Pulls, builds and runs go through the test Podman, `podman-remote --url "$ORBIT_TEST_CONTAINER_HOST"`, never plain `CONTAINER_HOST`, with `PODMAN_USERNS` unset and a `HOME` and `XDG_RUNTIME_DIR` the client owns (spike S1). Bind sources stay under `$ORBIT_TEST_SCRATCH`. Everything is labelled `orbit.test=spike-s6` and removed at the end, images included.
- The test Podman is itself a rootful Podman inside a rootless container, so question 2's test runs one level deeper than the runner will: say so, and say what the owner should check by putting the Wolfi image in place of `podman-test`'s `quay.io/podman/stable`.
- The catalog is read from Chainguard's own directory and confirmed by pulling each image anonymously.
- Scripts used stay out of the repository; the commands that matter are quoted in the results.

## Fallback

Debian slim for an image of Orbit's own where Wolfi falls short; today's image for a service with no free Chainguard image.

## Results

Run by orbit's coder on 2026-12-14 against the test Podman. Every pull, build and run below was observed; what Chainguard's catalog says is quoted from its pages, cited by URL.

### Result

**Catalog:** of the stack's six services, only nginx (`cgr.dev/chainguard/nginx`) and the OpenTelemetry collector (`cgr.dev/chainguard/opentelemetry-collector-contrib`) are free: both pulled anonymously at `:latest`, and their directory pages are filed under "Free". Tempo, Loki, Prometheus and Grafana are refused anonymously (`Requesting bearer token: received unexpected HTTP status: 403 Forbidden`), and their pages offer them only through the paid catalog or its Starter plan of five images. The collector is a drop-in but for one line (its image has no default `--config`, so compose must pass one); the stack's own config validates and starts on it. Chainguard's nginx is not a drop-in: it has no `stream` module, which orbit's TLS passthrough on 7433 needs, and no shell or `envsubst` to render `nginx.conf.template`; Wolfi's `nginx-mainline` with `nginx-mainline-mod-stream` and `gettext` on `wolfi-base` passes `nginx -t` with the stack's template. **Podman on Wolfi:** Wolfi packages Podman 6.0.2 with `fuse-overlayfs` 1.18, `netavark` and `aardvark-dns` 2.1.0, `crun` 1.30.1 and `conmon` 2.2.1. On `wolfi-base` it runs rootful inside the test Podman's container with S1's outer options and cgroup step: `podman run`, memory and pids limits, an out-of-memory kill, its own network namespace, egress, an `--internal` network refusing egress, an overlay mount and `podman build` all passed, given three things S1's image didn't need: storage through `fuse-overlayfs` (or `/var/tmp` on a volume) for `podman build`'s context, `--network host` (or `--isolation chroot`) for build steps, as Wolfi has no `pasta`, and, one level deeper only, an inner network on a subnet apart from the outer container's. Wolfi's own `containers.conf` keeps isolation on, so S1's override changed nothing here. **Orbit on Wolfi:** Orbit's bundle, `claude`, `kiro-cli` and `uv` run on `wolfi-base` with `git` added, needing nothing else from Wolfi: Python and `claude` link only glibc's core libraries, and `kiro-cli` and `uv` are static. `deploy/Containerfile`'s final stage, built on Wolfi through `BASE_IMAGE`, also needs `/usr/local/bin` made, `shadow` (for `useradd` and `groupadd`) and `posix-libc-utils` (for `getent`); with them it builds and `orbit serve` answers `/readyz`.

### Host

- Orbit's container: Ubuntu 26.10, uid 1001, `podman-remote` 5.8.6.
- Test Podman: server 5.6.2, rootful inside a rootless container, kernel 6.17.0-41-generic, cgroups v2 with the `cgroupfs` manager, `crun` 1.25, storage driver `overlay`, its containers on its default `podman` network, 10.88.0.0/16. It refuses `podman exec` into its containers (`crun: open /proc/<pid>/ns/mnt: Permission denied: OCI permission denied`), so every probe ran in the container's own command.
- Every command went through `podman-remote --url "$ORBIT_TEST_CONTAINER_HOST"` with `PODMAN_USERNS` unset and `HOME` and `XDG_RUNTIME_DIR` in a temporary directory, bind sources under `$ORBIT_TEST_SCRATCH`, each container and built image labelled `orbit.test=spike-s6`. Every container, image and scratch file made was removed at the end; the test Podman was left with the images it had before.
- Question 2's Podman runs one level deeper than the runner will: the runner's outer container is rootless on the owner's host, while here it was a container of the test Podman, itself a rootful Podman inside a rootless container.

### Versions and digests

Pulled anonymously at `:latest` on 2026-12-14; the digest is the image index's, which a build pinning `:latest@sha256:…` would record.

| Image | Version inside | Index digest |
| --- | --- | --- |
| `cgr.dev/chainguard/wolfi-base` | glibc 2.44, busybox | `sha256:bfabb3bc945076de490603cd5bd0592c5cc1ae32b5f98450816754a08bd0ab3b` |
| `cgr.dev/chainguard/nginx` | nginx 1.31.11 (mainline) | `sha256:0116459d97c4e1556bd987c32075802d49d4b64b90e4f4f0acf9c438fe20953f` |
| `cgr.dev/chainguard/opentelemetry-collector-contrib` | otelcontribcol 0.167.0 | `sha256:8947772922ebdb0c2ccf3574eca4171b234f69ccce5c20cce876006dfe6fce05` |

Also pulled anonymously, to confirm the free tier's reach: `static`, `busybox`, `git`, `python` and `node`. Refused anonymously with the same 403: `tempo`, `loki`, `prometheus`, `grafana`, `opentelemetry-collector`, `podman`, `nginx-unprivileged`, and the guesses `grafana-oss`, `grafana-loki`, `grafana-tempo`, `prometheus-server`, `otel-collector`, `loki-fips`, `tempo-fips` and `opentelemetry-collector-contrib-fips`.

Wolfi packages (from `apk search` in `wolfi-base` that day): `podman-6.0` 6.0.2-r2 (what `apk add podman` installs), `fuse-overlayfs` 1.18-r2, `netavark` 2.1.0-r7, `aardvark-dns` 2.1.0-r5, `crun` 1.30.1-r0, `conmon` 2.2.1-r4, `containers-common` 0.70.0-r0, `nftables` 1.1.7-r1, `git` 2.56.1-r4, `shadow` 4.20.4-r0, `posix-libc-utils` 2.44, `nginx-mainline` and `nginx-mainline-mod-stream` 1.31.11-r0, `opentelemetry-collector-contrib` 0.167.0-r0, `loki-3.7` 3.7.1-r2, `prometheus-3.12` 3.12.0-r1. No package was found for `passt` (pasta), `catatonit`, Tempo or Grafana.

### 1. Catalog

Chainguard's directory files nginx ([nginx](https://images.chainguard.dev/directory/image/nginx/overview)), the collector ([opentelemetry-collector-contrib](https://images.chainguard.dev/directory/image/opentelemetry-collector-contrib/overview)) and `wolfi-base` ([wolfi-base](https://images.chainguard.dev/directory/image/wolfi-base/overview)) under "Free", the category of the [Free directory](https://images.chainguard.dev/directory/category/free). The pages of [Tempo](https://images.chainguard.dev/directory/image/tempo/overview), [Loki](https://images.chainguard.dev/directory/image/loki/overview), [Prometheus](https://images.chainguard.dev/directory/image/prometheus/overview) and [Grafana](https://images.chainguard.dev/directory/image/grafana/overview) carry no "Free" label and show only `cgr.dev/ORGANIZATION/<name>:latest`, with the banner "Start with 5 free container images … Catalog Starter gives your team 5 production-grade container images, free forever, with no contract or sales call", which needs an account. The [registry overview](https://www.chainguard.dev/docs/chainguard/containers/registry) describes public Free images available to everyone, and authentication for the rest. The anonymous pulls agreed with the labels in every case:

```sh
podman-remote --url "$ORBIT_TEST_CONTAINER_HOST" pull -q "cgr.dev/chainguard/${name}:latest"
```

| Service | Today's image | Chainguard image | Free | Drop-in, or what changes |
| --- | --- | --- | --- | --- |
| nginx | `docker.io/nginxinc/nginx-unprivileged:1.30.4-alpine` | `cgr.dev/chainguard/nginx` | yes | No. Built `--with-stream=dynamic` but ships no module (`/usr/lib/nginx/modules/` is empty): the stack's template fails `nginx -t` with `unknown directive "stream"`, while its `http` block alone passes. It has no shell, no `envsubst` and no entrypoint script, so `templates/` isn't rendered and `NGINX_ENTRYPOINT_LOCAL_RESOLVERS` does nothing: the resolver would have to be written into the config some other way. Entrypoint `/usr/sbin/nginx`, user 65532, default config logging to `/var/log/nginx`; the stack's config sets its own pid and temp paths in `/tmp`, so those carry over. No `wget` or `curl`, but the stack gives nginx no healthcheck. |
| OpenTelemetry collector | `docker.io/otel/opentelemetry-collector-contrib:0.164.0` | `cgr.dev/chainguard/opentelemetry-collector-contrib` | yes | Yes, with `command: ["--config=/etc/otelcol-contrib/config.yaml"]`: the upstream image's command passes `--config /etc/otelcol-contrib/config.yaml`, Chainguard's has none and stops with `Error: at least one config flag must be provided`. Entrypoint `/usr/bin/otelcol-contrib`, user 65532 (compose already sets the user to `${UID}:${GID}`), the same config path. `deploy/observability/otel-collector.yaml` passes `validate` and the collector logs `Everything is ready` as uid 1000 with the archive mounted. No shell, `wget` or `curl`; the stack gives it no healthcheck. |
| Tempo | `docker.io/grafana/tempo:2.10.10` | `cgr.dev/chainguard/tempo` | no | Not tried: refused anonymously. Wolfi has no Tempo package. |
| Loki | `docker.io/grafana/loki:3.7.10` | `cgr.dev/chainguard/loki` | no | Not tried: refused anonymously. Wolfi's `loki-3.7` is 3.7.1, older than the stack's 3.7.10. |
| Prometheus | `docker.io/prom/prometheus:v3.15.1` | `cgr.dev/chainguard/prometheus` | no | Not tried: refused anonymously. Wolfi's newest is `prometheus-3.12`, older than the stack's 3.15.1. |
| Grafana | `docker.io/grafana/grafana:12.4.16` | `cgr.dev/chainguard/grafana` | no | Not tried: refused anonymously. Wolfi has no Grafana package. |

nginx from Wolfi packages, for the stream module:

```dockerfile
FROM cgr.dev/chainguard/wolfi-base:latest
RUN apk add --no-cache nginx-mainline nginx-mainline-mod-stream gettext
USER 65532
```

With `load_module /usr/lib/nginx/modules/ngx_stream_module.so;` before the stack's template, its resolver filled in, `nginx -t` passed as uid 65532 (`syntax is ok`, `test is successful`), and `envsubst` is at `/usr/bin/envsubst`. It wasn't started against the stack.

### 2. Podman on Wolfi

The image:

```dockerfile
FROM cgr.dev/chainguard/wolfi-base:latest
RUN apk add --no-cache podman fuse-overlayfs netavark aardvark-dns crun conmon iptables
COPY containers-override.conf /etc/containers/override.conf
ENV CONTAINERS_CONF_OVERRIDE=/etc/containers/override.conf
VOLUME /var/lib/containers
```

with S1's inner override as `containers-override.conf`. `netavark` and `aardvark-dns` install under `/usr/libexec/podman`; `nftables` came as a dependency, and `netavark`'s firewall driver uses `nft`. Each run took S1's outer options, with S1's cgroup step at the start of the script it ran; the test Podman accepted them, so no nested run was refused for its own options:

```sh
podman-remote --url "$ORBIT_TEST_CONTAINER_HOST" run --rm --label orbit.test=spike-s6 \
  --device /dev/fuse --cap-add SYS_ADMIN,NET_ADMIN \
  --security-opt unmask=/sys/fs/cgroup --security-opt unmask=/proc/sys \
  -v "$ORBIT_TEST_SCRATCH/s6/storage-fuse.conf:/etc/containers/storage.conf:ro" \
  -v "$ORBIT_TEST_SCRATCH/s6/final.sh:/final.sh:ro" localhost/s6-podman sh /final.sh
```

Inside, `podman info` reported `rootless=false`, the `cgroupfs` manager, cgroups v2 and `netavark`. What differed from S1's `quay.io/podman/stable`:

- **Isolation is already on.** Wolfi's `containers.conf` sets none of `netns`, `userns`, `ipcns`, `utsns`, `cgroupns` or `cgroups`, so they keep Podman's defaults. With `CONTAINERS_CONF_OVERRIDE` unset, `--memory 64m` still gave `memory.max` 67108864, `--pids-limit 100` gave `pids.max` 100, and the inner container had its own network namespace. The cgroup step was run every time, as S1 found it needed; it wasn't tried without.
- **Storage.** Wolfi's `storage.conf` uses native overlay, with no `mount_program`. With `/var/lib/containers` on the image's volume (ext4 underneath), native overlay ran containers and overlay mounts, but `podman build` couldn't overlay its context, as buildah puts the upper directory in `/var/tmp` on the container's own overlay root: `creating overlay scaffolding for build context directory: mount overlay:/var/tmp/buildah-context-…/merge, data: lowerdir=/ctx,upperdir=/var/tmp/…/upper,…,userxattr: invalid argument`, the same with the context on the volume. Either fix passed: `-v /var/tmp` (an anonymous volume), or a `storage.conf` sending overlay through `fuse-overlayfs`, as S1's image does:

  ```toml
  [storage]
  driver = "overlay"
  [storage.options.overlay]
  mount_program = "/usr/bin/fuse-overlayfs"
  mountopt = "nodev,fsync=0"
  ```

- **Build steps' network.** The container's uid map is partial (`0 1001 1`, `1 165536 65536`), so buildah takes itself for rootless and starts a `RUN` step's network with `pasta`, which Wolfi doesn't package: `setup network: could not find pasta, the network namespace can't be configured`. `--network bridge` or a named network gives `setup network: cannot use networks as rootless`. A step fetching `https://cgr.dev/` built with `--network host` or `--isolation chroot`; `--network none` builds steps that need no network (the fetch fails, exit 1). S1's image has `pasta`, which is why S1's plain `podman build` passed. `podman run` isn't affected: it uses `netavark` bridges.
- **Subnets, one level deeper only.** The inner default network is 10.88.0.0/16, as is the test Podman's network the outer container sat on (its address 10.88.0.91), so the inner default network reached nothing, by name or address (`wget: download timed out` to `http://1.1.1.1/`). A network made with `--subnet 10.77.0.0/24` reached `https://cgr.dev/` (with the outer container's resolver, `10.89.0.1`, copied in), and an `--internal` one on 10.78.0.0/24 refused it (`bad address 'cgr.dev'`; `Network unreachable` by address). The runner's outer container sits on the host's rootless network, so it shouldn't meet this, but a `default_subnet` under `[network]` in the runner's `containers.conf` would rule it out.

### 3. Orbit on Wolfi

`deploy/Containerfile`'s `orbit-tools` and `orbit-bundle` stages were built as they are (`podman-remote build --label orbit.test=spike-s6 -f deploy/Containerfile --target orbit-tools -t localhost/s6-orbit-tools .`, the same for `orbit-bundle`), then copied onto `wolfi-base` with `apk add --no-cache git` and orbit's launcher. All six commands exited 0: `git --version` (2.56.1), `orbit --help`, `orbit serve --help`, `claude --version` (2.1.304), `kiro-cli --version` (2.32.0; `kiro-cli-chat --version` too) and `uv --version` (0.13.0, musl).

What each binary needs, from `/usr/lib/ld-linux-x86-64.so.2 --list`:

| Binary | Needs |
| --- | --- |
| Orbit's Python (uv's managed CPython 3.14.8, glibc build) | `libc`, `libm`, `libpthread`, `libdl`, `libutil`, `librt`: all in `wolfi-base`'s glibc 2.44. Its `ssl` (OpenSSL 3.5.9, its own) and `sqlite3` import, as does `orbit.cli`. |
| `claude` | `libc`, `libm`, `libpthread`, `libdl`, `librt`: in `wolfi-base`. |
| `kiro-cli`, `kiro-cli-chat`, `kiro-cli-term` | nothing: statically linked (the musl build). |
| `uv` | nothing: static musl. |

The final stage of `deploy/Containerfile`, built with `--build-arg BASE_IMAGE=<a Wolfi base>`, needed more than the binaries do, one failure at a time:

| Base | Result |
| --- | --- |
| `wolfi-base` + `git` | Fails at the launcher: `/bin/sh: line 0: can't create /usr/local/bin/orbit: nonexistent directory`. `wolfi-base` has `/usr/local` but no `/usr/local/bin`. |
| the same, `mkdir -p /usr/local/bin` | Fails at the check `orbit's layer needs groupadd and useradd in the base image (shadow-utils or passwd)`: busybox has `adduser` only. |
| + `shadow` | Builds, but `getent: not found` twice: the `getent … \|\| groupadd/useradd` steps always create, so a base already holding the ids would fail. |
| + `shadow` + `posix-libc-utils` | Builds. Runs as `uid=1000(orbit) gid=1000(orbit)`; the six commands exit 0; `orbit serve` writes its default config and token and answers `http://127.0.0.1:7433/readyz` with 200 within 2 s (plain HTTP, as the default config has no TLS; the stack's turns it on). |

`wolfi-base` has no `bash` and no `rg`; neither was needed by the commands above.

### Tests run

| Test | Result |
| --- | --- |
| Anonymous pull of `nginx`, `opentelemetry-collector-contrib`, `wolfi-base` | pulled |
| Anonymous pull of `tempo`, `loki`, `prometheus`, `grafana` | 403 Forbidden |
| Stack's nginx template on `cgr.dev/chainguard/nginx`, `nginx -t` | `unknown directive "stream"`; the `http` block alone passes |
| Stack's nginx template on Wolfi `nginx-mainline` + `mod-stream`, `nginx -t` | passes |
| Stack's collector config on Chainguard's collector, `validate` and start | passes; ready, given `--config` |
| Wolfi Podman, nested: `podman run --rm alpine echo` | ran |
| `--memory 64m` | `memory.max` 67108864 |
| `--pids-limit 100` | `pids.max` 100 |
| `--memory 32m`, allocating 200 MB | killed, exit 137 |
| Own network namespace | inner `net:[…]` apart from the outer's; `eth0` 10.77.0.2/24 on a made network |
| Egress, default network | none: the subnet clashed with the outer container's (one level deeper only) |
| Egress, network on 10.77.0.0/24 | `https://cgr.dev/` reached |
| `podman network create --internal` (10.78.0.0/24) | egress refused (wget exit 1) |
| `-v <dir>:/w:O`, writing a file in `/w` | write seen inside, the lower directory untouched |
| `podman build`, Wolfi's native overlay | context overlay `invalid argument` |
| `podman build`, `fuse-overlayfs` storage or `/var/tmp` a volume, `--network host` | built |
| `podman build`, default network for `RUN` | `could not find pasta` |
| `podman build` with a fetching `RUN`: `--network host` / `--isolation chroot` / `none` / `bridge` | built / built / fetch fails / `cannot use networks as rootless` |
| Limits and own netns without S1's override | held |
| Orbit's bundle and tools on `wolfi-base` + `git`: the six commands | exit 0 |
| `deploy/Containerfile` final stage on `wolfi-base` + `git` + `shadow` + `posix-libc-utils` + `/usr/local/bin` | builds; commands exit 0; `/readyz` 200 |

### Recommendation for step 11

- **`orbit`:** `cgr.dev/chainguard/wolfi-base:latest` with `apk add git shadow posix-libc-utils`, and `/usr/local/bin` made before orbit's launcher is written (`install -d /usr/local/bin` in the final stage costs nothing on other bases). Orbit's bundle stays as it is (uv's own glibc Python), and so do the `orbit-tools` binaries. Agents' toolchains (the `toolchain` stage's Python, Node and Playwright libraries) weren't tried on Wolfi: keep that stage on Debian, the fallback, until they are.
- **`orbit-runner`:** `wolfi-base` with `apk add podman fuse-overlayfs` (bringing `netavark`, `aardvark-dns`, `crun`, `conmon` and `nftables`), a `storage.conf` sending overlay through `fuse-overlayfs` (or `/var/tmp` on a volume), `VOLUME /var/lib/containers`, S1's cgroup step at start, and S1's outer options. Keep S1's `containers.conf` override as a guard, though Wolfi's defaults already isolate. Give `[network] default_subnet` a range unlikely to meet the host's. Builds need `--network host` or `--isolation chroot` while Wolfi has no `pasta`; with `--network host` a build's `RUN` steps reach whatever the runner's container reaches, so the runner's own network decides what a build can fetch. Orbit's bundle goes in as for `orbit`.
- **`orbit-bootstrap`:** `wolfi-base` with what `orbit` needs (`git`, `shadow`, `posix-libc-utils`, `/usr/local/bin`); nothing in this spike tested it apart from that.
- **Services:** the collector moves to `cgr.dev/chainguard/opentelemetry-collector-contrib:latest` with `command: ["--config=/etc/otelcol-contrib/config.yaml"]`. nginx stays on `docker.io/nginxinc/nginx-unprivileged`, as Chainguard's free nginx can't pass orbit's TLS through; an image of Orbit's own on `wolfi-base` with `nginx-mainline`, `nginx-mainline-mod-stream` and `gettext` would serve, at the cost of rendering the resolver into the config itself. Tempo, Loki, Prometheus and Grafana stay on today's upstream images: none is free from Chainguard, and Wolfi's Loki and Prometheus trail the stack's versions.
- **For the owner to check by hand:** put the Wolfi Podman image in place of `podman-test`'s `quay.io/podman/stable` and rerun S1's tests on the owner's host, including egress on the default network and `podman build` (whether the outer container's uid map makes buildah want `pasta` there too); whether builds through `--network host` are acceptable under the stack's network rules; a logged-in Claude and Kiro turn on the Wolfi `orbit` image, as their agents' shells may want `bash`; and whether the Starter plan's five images are worth an account for Tempo, Loki, Prometheus and Grafana.

### Not covered

- The services weren't run as a stack: neither the Wolfi nginx nor Chainguard's collector was started with compose, behind nginx, or with Tempo, Loki and Prometheus to send to.
- The paid Tempo, Loki, Prometheus and Grafana images weren't pulled, so whether they would be drop-ins is unknown.
- The runner's real depth: Wolfi Podman ran inside the test Podman's container, not in a rootless container on the owner's host, and on a non-SELinux host only.
- Supplying `pasta` some other way (a binary from another distribution) wasn't tried.
- Agents' runs on Wolfi with a login, the `toolchain` stage, the `web` stage (`orbit web`, on Debian) and arm64.
