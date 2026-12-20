/**
 * The real stack the full-stack journey runs against: a throwaway git repository served by
 * `orbit serve`, its agents played by `tests/fake_claude.py` through the stand-in runner of
 * `tests/local_runner.py`, and `orbit web` serving a build of the app in front of it, each in a
 * temp dir removed as the stack stops.
 */

import { execFileSync, spawn } from "node:child_process";
import {
  chmodSync,
  closeSync,
  mkdirSync,
  mkdtempSync,
  openSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

/** The web app's directory, and the repository holding it, where `uv run` finds orbit. */
const WEB_DIR = resolve(import.meta.dirname, "../..");
const REPO_ROOT = resolve(WEB_DIR, "..");

/** The environment variable carrying the running stack from the global setup to the rest. */
const STACK_VARIABLE = "ORBIT_STACK";

/** What the stand-in planner replies to every prompt. */
export const PLANNER_REPLY = "Hello from the stand-in planner.";

/** The name of the throwaway repository, which the workspace picker shows it by. */
export const PROJECT = "project";

/** How long a server may take to say it's ready, and to stop once asked to, in milliseconds. */
const READY_MS = 90_000;
const STOP_MS = 15_000;
const KILLED_MS = 5_000;
const POLL_MS = 100;

/** A server the stack started: its name, the process group `uv run` leads, and its output. */
export interface Server {
  readonly name: string;
  readonly pid: number;
  readonly log: string;
}

/** A running stack: its temp dir, the URL `orbit web` serves the app at, and its servers. */
export interface Stack {
  readonly root: string;
  readonly url: string;
  readonly servers: readonly Server[];
}

/** The dirs of a stack being started, all under `root`. */
interface Dirs {
  readonly root: string;
  readonly repo: string;
  readonly state: string;
  readonly config: string;
  readonly bin: string;
  readonly assets: string;
  readonly runner: string;
}

const SESSION_ID = "6f1c2a52-0d6e-4c1b-9a43-2b8e3f7d9c10";

/** The stand-in's lines for one turn, in `claude -p --output-format stream-json`'s shapes. */
const PLANNER_TURN = [
  {
    type: "system",
    subtype: "init",
    session_id: SESSION_ID,
    model: "x",
    mcp_servers: [{ name: "orbit", status: "connected", source: "dynamic" }],
  },
  {
    type: "assistant",
    message: { content: [{ type: "text", text: PLANNER_REPLY }] },
    session_id: SESSION_ID,
  },
  {
    type: "result",
    subtype: "success",
    is_error: false,
    result: PLANNER_REPLY,
    session_id: SESSION_ID,
  },
];

/** The environment the servers run in: the stand-in `claude` first on `PATH`, and an identity. */
function serverEnv(dirs: Dirs): NodeJS.ProcessEnv {
  return {
    ...process.env,
    PATH: `${dirs.bin}:${process.env.PATH ?? ""}`,
    ORBIT_STATE_DIR: dirs.state,
    ORBIT_CONFIG_DIR: dirs.config,
    GIT_AUTHOR_NAME: "Orbit E2E",
    GIT_AUTHOR_EMAIL: "e2e@orbit.test",
    GIT_COMMITTER_NAME: "Orbit E2E",
    GIT_COMMITTER_EMAIL: "e2e@orbit.test",
  };
}

/** The dirs of a new stack, made under a new temp dir. */
function makeDirs(): Dirs {
  const root = mkdtempSync(join(tmpdir(), "orbit-e2e-stack-"));
  const dirs = {
    root,
    repo: join(root, PROJECT),
    state: join(root, "state"),
    config: join(root, "config"),
    bin: join(root, "bin"),
    assets: join(root, "assets"),
    runner: join(root, "runner.sock"),
  };
  for (const dir of [dirs.repo, dirs.state, dirs.config, dirs.bin]) {
    mkdirSync(dir, { mode: 0o700 });
  }
  return dirs;
}

/** Make `dirs.repo` a git repository with one commit. */
function makeRepo(dirs: Dirs): void {
  const env = serverEnv(dirs);
  writeFileSync(join(dirs.repo, "README.md"), "# A project for the full-stack test\n");
  for (const args of [
    ["init", "-q", "-b", "main"],
    ["add", "."],
    ["commit", "-q", "-m", "Start"],
  ]) {
    execFileSync("git", args, { cwd: dirs.repo, env, stdio: "pipe" });
  }
}

/** Put a `claude` on `dirs.bin` that plays `tests/fake_claude.py` with the planner's turn. */
function makeClaude(dirs: Dirs): void {
  const scenario = join(dirs.root, "scenario.json");
  writeFileSync(scenario, JSON.stringify({ stdout: PLANNER_TURN.map((m) => JSON.stringify(m)) }));
  const python = execFileSync("uv", ["run", "python", "-c", "import sys; print(sys.executable)"], {
    cwd: REPO_ROOT,
    encoding: "utf8",
  }).trim();
  const fake = join(REPO_ROOT, "tests", "fake_claude.py");
  const claude = join(dirs.bin, "claude");
  writeFileSync(claude, `#!/bin/sh\nexec '${python}' '${fake}' '${scenario}' "$@"\n`);
  chmodSync(claude, 0o700);
}

/** Point orbit's runner, in `dirs.config`'s `config.toml`, at the stand-in's socket. */
function makeConfig(dirs: Dirs): void {
  const runner = JSON.stringify(`unix://${dirs.runner}`);
  writeFileSync(join(dirs.config, "config.toml"), `[habitats]\nrunner = ${runner}\n`);
}

/** Build the app into `dirs.assets`. */
function buildApp(dirs: Dirs): void {
  execFileSync("npx", ["vite", "build"], {
    cwd: WEB_DIR,
    env: { ...process.env, ORBIT_WEB_OUT: dirs.assets },
    stdio: "pipe",
  });
}

/** Start `uv run <args>` as `name`, leading its own process group, logging to the root. */
function startServer(dirs: Dirs, name: string, args: readonly string[]): Server {
  const log = join(dirs.root, `${name}.log`);
  const out = openSync(log, "w");
  const child = spawn("uv", ["run", ...args], {
    cwd: REPO_ROOT,
    env: serverEnv(dirs),
    detached: true,
    stdio: ["ignore", out, out],
  });
  closeSync(out);
  if (child.pid === undefined) {
    throw new Error(`${name} didn't start`);
  }
  return { name, pid: child.pid, log };
}

/** Whether any process of `server`'s group is left. */
function isRunning(server: Server): boolean {
  try {
    process.kill(-server.pid, 0);
    return true;
  } catch {
    return false;
  }
}

/** `server`'s output so far. */
export function outputOf(server: Server): string {
  try {
    return readFileSync(server.log, "utf8");
  } catch {
    return "";
  }
}

/** A promise settling after `ms` milliseconds. */
function pause(ms: number): Promise<void> {
  return new Promise((done) => setTimeout(done, ms));
}

/** The first value `probe` gives other than `undefined`, within `ms`, else `undefined`. */
async function poll<T>(probe: () => Promise<T | undefined>, ms: number): Promise<T | undefined> {
  const deadline = Date.now() + ms;
  while (Date.now() < deadline) {
    const value = await probe();
    if (value !== undefined) {
      return value;
    }
    await pause(POLL_MS);
  }
  return undefined;
}

/** The first group of `pattern` in `server`'s output once it prints it, failing if it exits. */
async function readyLine(server: Server, pattern: RegExp): Promise<string> {
  const found = await poll(async () => {
    if (!isRunning(server)) {
      throw new Error(`${server.name} exited before it was ready`);
    }
    return pattern.exec(outputOf(server))?.[1];
  }, READY_MS);
  if (found === undefined) {
    throw new Error(`${server.name} printed no ready line within ${READY_MS} ms`);
  }
  return found;
}

/** Whether `url` answers with a success. */
async function answers(url: string): Promise<true | undefined> {
  try {
    return (await fetch(url)).ok ? true : undefined;
  } catch {
    return undefined;
  }
}

/** Wait for `orbit serve`'s `/readyz` at `url` to pass. */
async function awaitReady(url: string): Promise<void> {
  const readyz = new URL("readyz", url.replace(/^ws/, "http")).href;
  if ((await poll(() => answers(readyz), READY_MS)) === undefined) {
    throw new Error(`${readyz} didn't pass within ${READY_MS} ms`);
  }
}

/** Start the stand-in runner, serving `LocalRuntime` on `dirs.runner`. */
function startRunner(dirs: Dirs): Server {
  return startServer(dirs, "runner", ["python", "-m", "tests.local_runner", dirs.runner]);
}

/** Wait for the stand-in runner (`server`) to say it answers on its socket. */
async function readyRunner(server: Server): Promise<void> {
  await readyLine(server, /(Stand-in runner listening on) /);
}

/** Start `orbit serve` on `dirs`, serving the repository on a port the system chooses. */
function startServe(dirs: Dirs): Server {
  return startServer(dirs, "orbit-serve", [
    "orbit",
    "serve",
    "--no-usage",
    "--add",
    dirs.repo,
    "--host",
    "127.0.0.1",
    "--port",
    "0",
    "--state-dir",
    dirs.state,
    "--config-dir",
    dirs.config,
  ]);
}

/** The URL `orbit serve` (`server`) serves at, once its `/readyz` passes. */
async function readyServe(server: Server): Promise<string> {
  const url = await readyLine(server, /Serving at (ws:\/\/\S+?\/):/);
  await awaitReady(url);
  return url;
}

/** Start `orbit web` on `dirs`, relaying to `upstream`, on a port the system chooses. */
function startWeb(dirs: Dirs, upstream: string): Server {
  return startServer(dirs, "orbit-web", [
    "orbit",
    "web",
    "--connect",
    upstream,
    "--token-file",
    join(dirs.config, "token"),
    "--listen",
    "127.0.0.1:0",
    "--assets",
    dirs.assets,
  ]);
}

/** Stop `server`: SIGINT, then SIGKILL to its group if it hasn't exited within a bound. */
async function stopServer(server: Server): Promise<void> {
  const exited = async () => (isRunning(server) ? undefined : true);
  try {
    process.kill(server.pid, "SIGINT");
  } catch {
    // It has exited already; its group may not have.
  }
  if ((await poll(exited, STOP_MS)) === undefined && isRunning(server)) {
    process.kill(-server.pid, "SIGKILL");
    await poll(exited, KILLED_MS);
  }
}

/** Stop `servers`, the last started first, then remove `root`. */
async function stopAll(root: string, servers: readonly Server[]): Promise<void> {
  for (const server of [...servers].reverse()) {
    await stopServer(server);
  }
  rmSync(root, { recursive: true, force: true });
}

/** `error`'s message, followed by each of `servers`' output. */
function withOutput(error: unknown, servers: readonly Server[]): Error {
  const outputs = servers.map((server) => `--- ${server.name} ---\n${outputOf(server)}`);
  return new Error([String(error), ...outputs].join("\n"));
}

/**
 * Start the servers on `dirs`, adding each to `servers` as it starts, so a failure stops it and
 * reports its output; the URL `orbit web` serves the app at, once all are ready.
 */
async function startServers(dirs: Dirs, servers: Server[]): Promise<string> {
  const runner = startRunner(dirs);
  servers.push(runner);
  await readyRunner(runner);
  const serve = startServe(dirs);
  servers.push(serve);
  const upstream = await readyServe(serve);
  const web = startWeb(dirs, upstream);
  servers.push(web);
  return readyLine(web, /orbit web serving (http:\/\/\S+) for /);
}

/**
 * Start the stack, recording it for the journey and the teardown; on failure, stop what started,
 * remove the temp dir and fail with the servers' output.
 */
export async function startStack(): Promise<void> {
  const dirs = makeDirs();
  const servers: Server[] = [];
  try {
    makeRepo(dirs);
    makeClaude(dirs);
    makeConfig(dirs);
    buildApp(dirs);
    const url = await startServers(dirs, servers);
    const stack: Stack = { root: dirs.root, url, servers };
    process.env[STACK_VARIABLE] = JSON.stringify(stack);
  } catch (error) {
    const failure = withOutput(error, servers);
    await stopAll(dirs.root, servers);
    throw failure;
  }
}

/** The stack the global setup started. */
export function runningStack(): Stack {
  const recorded = process.env[STACK_VARIABLE];
  if (recorded === undefined) {
    throw new Error("No stack is running: the global setup didn't start one");
  }
  return JSON.parse(recorded) as Stack;
}

/** Stop the stack the global setup started, if it started one, and remove its temp dir. */
export async function stopStack(): Promise<void> {
  const recorded = process.env[STACK_VARIABLE];
  if (recorded === undefined) {
    return;
  }
  const stack = JSON.parse(recorded) as Stack;
  await stopAll(stack.root, stack.servers);
  delete process.env[STACK_VARIABLE];
}
