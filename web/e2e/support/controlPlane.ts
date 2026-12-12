/**
 * A scripted control plane, standing in for `orbit web` and the orbit behind it: it serves the
 * page's `/config.json` and answers its WebSocket as the protocol says, recording every command
 * the page sends, so a journey can push events, refuse commands and drop the connection. It
 * accepts the commands that change the task list, leaving the journey to push the tasks,
 * confirms a change of settings or depth with the event the backend sends, settles a decision on a
 * consultation or a call held for approval with the event the backend sends, renames and
 * deletes saved sessions, listing them again in a `Catalog`, lists, shows and deletes the
 * workspace's reports, halts the session viewed because storage failed, refusing to resume
 * it until a journey lifts the halt, lists the directories it's told of, and adds workspaces by
 * their path at once, or by a URL, leaving the journey to report the clone's progress and serve
 * it; it keeps batches, starting, stopping, resuming and deleting them as the commands say, and
 * finishes one when a journey says. It activates the session an `ActivateSession` names, listing
 * it as the active one, and offers a read-only workspace's repository when a journey says,
 * taking it over or letting it go as `TakeOwnership` answers. It answers a `History` with the
 * events a journey gave its role, if any, in one last page.
 */

import { expect, type Page, type WebSocketRoute } from "@playwright/test";
import type {
  AgentRef,
  BatchSummary,
  CommandEnvelope,
  DirectoryListing,
  EventEnvelope,
  ReportShown,
  SessionSummary,
  Snapshot,
  TriggerEntry,
  UsageChanged,
  WorkspaceEntry,
} from "../../src/protocol";

/** The control plane's URL `/config.json` names, which the app shows while it's linked. */
export const CONTROL_PLANE_URL = "wss://orbit.test:7433/";

/** Orbit's version `/config.json` names. */
export const VERSION = "0.0.0-test";

/** An event the control plane sends. */
export type Payload = EventEnvelope["payload"];

type Command = CommandEnvelope["payload"];

/** The type of a command the page sends, such as `"send_message"`. */
export type CommandType = Command["type"];

/** A command envelope holding a command of the type `T`. */
export type CommandOf<T extends CommandType> = CommandEnvelope & {
  readonly payload: Extract<Command, { type: T }>;
};

/** The workspace and session an event is of, `null` for a control-plane event. */
export interface Where {
  readonly workspace: string | null;
  readonly session: string | null;
}

const NOWHERE: Where = { workspace: null, session: null };

/** What the control plane serves: its workspaces, its triggers and each session's transcript. */
export interface Served {
  readonly workspaces: readonly WorkspaceEntry[];
  /** The agents running, which the control-plane stream lists as it starts; none by default. */
  readonly agents?: readonly AgentRef[];
  readonly triggers?: readonly TriggerEntry[];
  /** The events each session's Snapshot holds, by the session's id, oldest first. */
  readonly transcripts?: Readonly<Record<string, readonly Payload[]>>;
  /**
   * The events each conversational role's `History` page holds, by role, oldest first, just
   * before the seq it asks before; every page is the last, and empty for any other.
   */
  readonly rolePages?: Readonly<Record<string, readonly Payload[]>>;
  /** The seq the first event sent takes, 1 by default, leaving earlier ones for role pages. */
  readonly firstSeq?: number;
  /** What else each session's Snapshot says, such as what it spent, by the session's id. */
  readonly snapshots?: Readonly<Record<string, Partial<Snapshot>>>;
  /** The latest usage limits, sent after each Snapshot as the handshake sends them. */
  readonly usage?: UsageChanged;
  /** The workspace's reports, newest first. */
  readonly reports?: readonly ReportShown[];
  /** The directories on the server's host, by their path, each as `ListDirectory` lists it. */
  readonly directories?: Readonly<Record<string, DirectoryListing>>;
  /** The directory `ListDirectory` lists without a path, where browsing starts. */
  readonly startDirectory?: string;
  /** The batches the server keeps, in the `Catalog`. */
  readonly batches?: readonly BatchSummary[];
}

/** How the control plane answers a command it isn't told to hold. */
type Answer = (envelope: CommandEnvelope) => void;

/** The workspace and session `envelope` names. */
function whereOf(envelope: CommandEnvelope): Where {
  return { workspace: envelope.workspace ?? null, session: envelope.session ?? null };
}

/** The seq before the first event sent, as `served` says it starts. */
function seqBefore(served: Served): number {
  return (served.firstSeq ?? 1) - 1;
}

/** `envelope`'s command, which the caller knows is of the type `T`. */
function commandOf<T extends CommandType>(envelope: CommandEnvelope, _type: T): CommandOf<T> {
  return envelope as CommandOf<T>;
}

/**
 * The control plane serving `served` to one page, across every WebSocket the page opens. Make
 * one with `ControlPlane.attach`, before the page loads.
 */
export class ControlPlane {
  /** Every command the page sent, in order, on every connection. */
  readonly commands: CommandEnvelope[] = [];
  /** The URL of each WebSocket the page opened, in order. */
  readonly urls: string[] = [];
  readonly #served: Served;
  readonly #held = new Set<CommandType>();
  readonly #answers: Partial<Record<CommandType, Answer>> = {
    hello: (envelope) => this.#welcome(envelope),
    attach: (envelope) => this.#attached(commandOf(envelope, "attach")),
    activate_session: (envelope) => this.#activated(commandOf(envelope, "activate_session")),
    new_session: (envelope) => this.#started(commandOf(envelope, "new_session")),
    send_message: (envelope) => this.#messaged(commandOf(envelope, "send_message")),
    watch: (envelope) => this.#watched(commandOf(envelope, "watch")),
    history: (envelope) => this.#paged(commandOf(envelope, "history")),
    add_task: (envelope) => this.#accepted(envelope),
    edit_task: (envelope) => this.#accepted(envelope),
    accept_task: (envelope) => this.#accepted(envelope),
    remove_task: (envelope) => this.#accepted(envelope),
    fire_trigger: (envelope) => this.#accepted(envelope),
    cancel_agent: (envelope) => this.#accepted(envelope),
    update_settings: (envelope) => this.#settled(commandOf(envelope, "update_settings")),
    set_planner_depth: (envelope) => this.#deepened(commandOf(envelope, "set_planner_depth")),
    rename_session: (envelope) => this.#renamed(commandOf(envelope, "rename_session")),
    delete_session: (envelope) => this.#deleted(commandOf(envelope, "delete_session")),
    decide_approval: (envelope) => this.#approved(commandOf(envelope, "decide_approval")),
    decide_tool_call: (envelope) => this.#decidedCall(commandOf(envelope, "decide_tool_call")),
    list_reports: (envelope) => this.#listedReports(envelope),
    show_report: (envelope) => this.#shownReport(commandOf(envelope, "show_report")),
    delete_report: (envelope) => this.#deletedReport(commandOf(envelope, "delete_report")),
    resume_storage: (envelope) => this.#resumed(envelope),
    list_directory: (envelope) => this.#listedDirectory(commandOf(envelope, "list_directory")),
    add_workspace: (envelope) => this.#added(commandOf(envelope, "add_workspace")),
    remove_workspace: (envelope) => this.#removed(commandOf(envelope, "remove_workspace")),
    start_batch: (envelope) => this.#startedBatch(commandOf(envelope, "start_batch")),
    stop_batch: (envelope) => this.#changeBatch(commandOf(envelope, "stop_batch"), "stopped"),
    resume_batch: (envelope) => this.#changeBatch(commandOf(envelope, "resume_batch"), "running"),
    delete_batch: (envelope) => this.#deletedBatch(commandOf(envelope, "delete_batch")),
    take_ownership: (envelope) => this.#owned(commandOf(envelope, "take_ownership")),
  };
  #socket: WebSocketRoute | null = null;
  #seq = 0;
  #watching = false;
  #viewed: Where = NOWHERE;
  #made = 0;
  /** The workspaces served now, as renames and deletes leave them. */
  #workspaces: readonly WorkspaceEntry[];
  /** The reports served now, newest first, as deletes leave them. */
  #reports: readonly ReportShown[];
  /** Why the session viewed is halted because storage failed; none while it isn't. */
  #storageHalt: string | null = null;
  /** The batches kept now, as stops, resumes and deletes leave them. */
  #batches: readonly BatchSummary[];

  private constructor(served: Served) {
    this.#served = served;
    this.#seq = seqBefore(served);
    this.#workspaces = served.workspaces;
    this.#reports = served.reports ?? [];
    this.#batches = served.batches ?? [];
  }

  /** A control plane serving `served` to `page`, answering its `/config.json` and `/ws`. */
  static async attach(page: Page, served: Served): Promise<ControlPlane> {
    const plane = new ControlPlane(served);
    await page.route("**/config.json", (route) =>
      route.fulfill({ json: { url: CONTROL_PLANE_URL, version: VERSION } }),
    );
    await page.routeWebSocket(/\/ws/, (socket) => plane.#connected(socket));
    return plane;
  }

  /** The last `seq` sent. */
  get seq(): number {
    return this.#seq;
  }

  /** The commands of the type `type` the page sent, in order. */
  sent<T extends CommandType>(type: T): CommandOf<T>[] {
    return this.commands
      .filter((envelope) => envelope.payload.type === type)
      .map((envelope) => commandOf(envelope, type));
  }

  /** The command of the type `type` the page sends at `index` among them, once it has. */
  async next<T extends CommandType>(type: T, index = 0): Promise<CommandOf<T>> {
    await expect
      .poll(() => this.sent(type).length, { message: `The page sends ${type} #${index + 1}` })
      .toBeGreaterThan(index);
    const envelope = this.sent(type)[index];
    if (envelope === undefined) {
      throw new Error(`The page sent no ${type} #${index + 1}.`);
    }
    return envelope;
  }

  /** Answer no command of the type `type` until a journey accepts or refuses it by id. */
  hold(type: CommandType): void {
    this.#held.add(type);
  }

  /** Answer the command `commandId` as the control plane would. */
  accept(commandId: string): void {
    const envelope = this.#find(commandId);
    this.#answers[envelope.payload.type]?.(envelope);
  }

  /** Refuse the command `commandId`, saying `message`, coded `code`. */
  refuse(commandId: string, message: string, code = "invalid"): void {
    this.push({ type: "command_refused", command_id: commandId, code, message }, NOWHERE);
  }

  /** Send `payload`, an event of `where`, by default the workspace and session last shown. */
  push(payload: Payload, where: Where = this.#viewed): void {
    this.#seq += 1;
    const envelope: EventEnvelope = { seq: this.#seq, ...where, payload };
    this.#current().send(JSON.stringify(envelope));
  }

  /**
   * Halt the session viewed because storage failed, for `explanation`, sending the halting
   * `ErrorOccurred`; each `ResumeStorage` is refused with `retried` until `liftStorage`.
   */
  haltStorage(explanation: string, retried: string): void {
    this.#storageHalt = retried;
    this.push({ type: "error_occurred", code: "storage_failed", message: explanation });
  }

  /** Lift the halt, sending the session viewed's Snapshot again, its `storage_halt` null. */
  liftStorage(): void {
    this.#storageHalt = null;
    const { workspace, session } = this.#viewed;
    const summary = this.#session(workspace, session ?? "");
    if (summary === undefined) {
      throw new Error("The page views no served session.");
    }
    this.#snapshot(this.#viewed, summary);
  }

  /** Offer the repository of the workspace viewed, which another orbit owned, freed now. */
  offerOwnership(): void {
    this.push({ type: "ownership_offered" });
  }

  /**
   * Report how far the clone of `url`, named `name`, has got: `phase`, and `percent` through it
   * when git says.
   */
  reportClone(url: string, name: string, phase: string, percent: number | null): void {
    this.push({ type: "workspace_cloning", url, name, phase, percent, workspace: null }, NOWHERE);
  }

  /** Serve `workspace`, the clone of `url` made, listing it, then report the clone done. */
  serveClone(url: string, workspace: WorkspaceEntry): void {
    this.#workspaces = [...this.#workspaces, workspace];
    this.#list();
    const name = workspace.label;
    this.push(
      {
        type: "workspace_cloning",
        url,
        name,
        phase: "Done",
        percent: 100,
        workspace: workspace.id,
      },
      NOWHERE,
    );
  }

  /**
   * Finish the batch `name`, sending `BatchChanged` with it `finished`, then `BatchFinished` with
   * its repositories `done`, `stuck` and `failed`, counted.
   */
  finishBatch(name: string): void {
    const batch = this.#putBatch(name, "finished");
    const count = (state: string) => batch.repos.filter((each) => each.state === state).length;
    this.push(
      {
        type: "batch_finished",
        name,
        done: count("done"),
        stuck: count("stuck"),
        failed: count("failed"),
      },
      NOWHERE,
    );
  }

  /** Close the page's WebSocket with `code` and `reason`, as the relay would. */
  async close(code: number, reason = ""): Promise<void> {
    await this.#current().close({ code, reason });
  }

  /** The socket the page has open now. */
  #current(): WebSocketRoute {
    if (this.#socket === null) {
      throw new Error("The page opened no WebSocket.");
    }
    return this.#socket;
  }

  /** Take `socket`, the page's new connection, in place of any before it. */
  #connected(socket: WebSocketRoute): void {
    this.#socket = socket;
    this.#watching = false;
    this.urls.push(socket.url());
    socket.onMessage((message) => {
      if (socket === this.#socket && typeof message === "string") {
        this.#received(JSON.parse(message) as CommandEnvelope);
      }
    });
  }

  /** Record `envelope`, and answer it unless its type is held. */
  #received(envelope: CommandEnvelope): void {
    this.commands.push(envelope);
    if (!this.#held.has(envelope.payload.type)) {
      this.#answers[envelope.payload.type]?.(envelope);
    }
  }

  /** The command `commandId` the page sent. */
  #find(commandId: string): CommandEnvelope {
    const envelope = this.commands.find((each) => each.command_id === commandId);
    if (envelope === undefined) {
      throw new Error(`The page sent no command ${commandId}.`);
    }
    return envelope;
  }

  /** Accept `envelope`, after the events its handling sent. */
  #accepted(envelope: CommandEnvelope): void {
    this.push({ type: "command_accepted", command_id: envelope.command_id }, NOWHERE);
  }

  /** Welcome the page's `Hello`, then list what's served. */
  #welcome(envelope: CommandEnvelope): void {
    this.push(
      { type: "welcome", command_id: envelope.command_id, server_version: VERSION },
      NOWHERE,
    );
    this.#list();
  }

  /** List what's served now, in a `Catalog`. */
  #list(): void {
    this.push(
      {
        type: "catalog",
        agents: [],
        lanes: [],
        triggers: [...(this.#served.triggers ?? [])],
        workspaces: [...this.#workspaces],
        batches: [...this.#batches],
      },
      NOWHERE,
    );
  }

  /**
   * Put the batch `name` in `state`, sending `BatchChanged` with it; the batch as it is now.
   * Throws if there's no such batch.
   */
  #putBatch(name: string, state: BatchSummary["state"]): BatchSummary {
    const kept = this.#batches.find((each) => each.name === name);
    if (kept === undefined) {
      throw new Error(`No batch ${name}.`);
    }
    const batch = { ...kept, state };
    this.#batches = this.#batches.map((each) => (each.name === name ? batch : each));
    this.push({ type: "batch_changed", batch }, NOWHERE);
    return batch;
  }

  /** Put the batch a `StopBatch` or `ResumeBatch` names in `state`, then accept `envelope`. */
  #changeBatch(
    envelope: CommandOf<"stop_batch" | "resume_batch">,
    state: BatchSummary["state"],
  ): void {
    this.#putBatch(envelope.payload.name, state);
    this.#accepted(envelope);
  }

  /**
   * Keep the batch a `StartBatch` describes, running, each repository queued at its first stage,
   * in place of any of its name, sending `BatchChanged` with it, then accept it.
   */
  #startedBatch(envelope: CommandOf<"start_batch">): void {
    const spec = envelope.payload.spec;
    const repos = (spec.repos ?? []).map((repo) => ({
      repo,
      workspace_id: null,
      stage: 0,
      state: "queued" as const,
      reason: "",
      phase: 0,
    }));
    const batch: BatchSummary = { name: spec.name, spec, state: "running", repos };
    this.#batches = [...this.#batches.filter((each) => each.name !== spec.name), batch];
    this.push({ type: "batch_changed", batch }, NOWHERE);
    this.#accepted(envelope);
  }

  /** Drop the batch a `DeleteBatch` names, sending `BatchDeleted`, then accept it. */
  #deletedBatch(envelope: CommandOf<"delete_batch">): void {
    const name = envelope.payload.name;
    this.#batches = this.#batches.filter((each) => each.name !== name);
    this.push({ type: "batch_deleted", name }, NOWHERE);
    this.#accepted(envelope);
  }

  /** The session `session` of the workspace `workspace`, if it's served. */
  #session(workspace: string | null, session: string): SessionSummary | undefined {
    const served = this.#workspaces.find((each) => each.id === workspace);
    return served?.sessions.find((each) => each.id === session);
  }

  /**
   * Change the sessions of the workspace `envelope` names by `change`, list them again, then
   * accept `envelope`.
   */
  #changeSessions(
    envelope: CommandEnvelope,
    change: (sessions: readonly SessionSummary[]) => SessionSummary[],
  ): void {
    const workspace = whereOf(envelope).workspace;
    this.#workspaces = this.#workspaces.map((each) =>
      each.id === workspace ? { ...each, sessions: change(each.sessions) } : each,
    );
    this.#list();
    this.#accepted(envelope);
  }

  /** Rename the session a `RenameSession` names. */
  #renamed(envelope: CommandOf<"rename_session">): void {
    const { session_id: id, name } = envelope.payload;
    this.#changeSessions(envelope, (sessions) =>
      sessions.map((each) => (each.id === id ? { ...each, name } : each)),
    );
  }

  /** Delete the session a `DeleteSession` names. */
  #deleted(envelope: CommandOf<"delete_session">): void {
    const id = envelope.payload.session_id;
    this.#changeSessions(envelope, (sessions) => sessions.filter((each) => each.id !== id));
  }

  /** Show `session` of `workspace`, then accept `envelope`; refuse it if there's no such session. */
  #view(envelope: CommandEnvelope, workspace: string | null, session: string): void {
    const summary = this.#session(workspace, session);
    if (summary === undefined) {
      this.refuse(envelope.command_id, `No session ${session}.`, "unknown");
      return;
    }
    this.#snapshot({ workspace, session }, summary);
    this.#accepted(envelope);
  }

  /**
   * Send the Snapshot of `summary`, the session of `where`, with its transcript and what else it
   * says, then the latest usage limits, if any.
   */
  #snapshot(where: Where, summary: SessionSummary): void {
    const transcript = (this.#served.transcripts?.[summary.id] ?? []).map((payload) => {
      this.#seq += 1;
      return { seq: this.#seq, ...where, payload };
    });
    this.#viewed = where;
    this.push({
      type: "snapshot",
      session: summary,
      agents: [],
      busy: {},
      model_choices: [],
      review: null,
      settings: {},
      steps: [],
      tasks: [],
      transcript,
      storage_halt: this.#storageHalt,
      active: summary.active === true,
      ...this.#served.snapshots?.[summary.id],
    });
    if (this.#served.usage !== undefined) {
      this.push(this.#served.usage, NOWHERE);
    }
  }

  /** Show the session an `Attach` names. */
  #attached(envelope: CommandOf<"attach">): void {
    this.#view(envelope, envelope.payload.workspace, envelope.payload.session);
  }

  /**
   * Make the session an `ActivateSession` names the active one of its envelope's workspace,
   * listing it so, then show it, live; refuse it if there's no such session.
   */
  #activated(envelope: CommandOf<"activate_session">): void {
    const { workspace } = whereOf(envelope);
    const id = envelope.payload.session;
    if (this.#session(workspace, id) !== undefined) {
      this.#workspaces = this.#workspaces.map((each) =>
        each.id === workspace
          ? { ...each, sessions: each.sessions.map((one) => ({ ...one, active: one.id === id })) }
          : each,
      );
      this.#list();
    }
    this.#view(envelope, workspace, id);
  }

  /**
   * Answer the offer of the repository as a `TakeOwnership` does: taking it, the workspace viewed
   * no longer read-only, listed so, or letting it go; then accept it.
   */
  #owned(envelope: CommandOf<"take_ownership">): void {
    if (envelope.payload.take) {
      const { workspace } = this.#viewed;
      this.#workspaces = this.#workspaces.map((each) =>
        each.id === workspace ? { ...each, read_only: false } : each,
      );
      this.push({ type: "ownership_taken" });
      this.#list();
    } else {
      this.push({ type: "ownership_declined" });
    }
    this.#accepted(envelope);
  }

  /** Show a new, empty session, named as the `NewSession` says. */
  #started(envelope: CommandOf<"new_session">): void {
    this.#made += 1;
    const summary = { id: `new-${this.#made}`, name: envelope.payload.name ?? "new session" };
    this.#snapshot({ workspace: whereOf(envelope).workspace, session: summary.id }, summary);
    this.#accepted(envelope);
  }

  /** Show the prompt a `SendMessage` sends, then accept it. */
  #messaged(envelope: CommandOf<"send_message">): void {
    const { agent, text } = envelope.payload;
    this.push(
      { type: "message_sent", agent, text, command_id: envelope.command_id },
      whereOf(envelope),
    );
    this.#accepted(envelope);
  }

  /** Start the control-plane stream, if a `Watch` asks for it anew, then accept it. */
  #watched(envelope: CommandOf<"watch">): void {
    const watching = (envelope.payload.streams ?? []).includes("control_plane");
    if (watching && !this.#watching) {
      this.push({ type: "agents_changed", agents: [...(this.#served.agents ?? [])] }, NOWHERE);
      this.push(
        { type: "usage_totals", workspaces: [], total: { today: {}, lifetime: {} } },
        NOWHERE,
      );
    }
    this.#watching = watching;
    this.#accepted(envelope);
  }

  /** Confirm an `UpdateSettings` with the `SettingsChanged` it brings, then accept it. */
  #settled(envelope: CommandOf<"update_settings">): void {
    const { role = "planner", settings } = envelope.payload;
    const snapshot = this.#served.snapshots?.[this.#viewed.session ?? ""];
    this.push(
      {
        type: "settings_changed",
        role,
        settings,
        model_choices: snapshot?.model_choices ?? [],
        model_ids: snapshot?.model_ids ?? {},
      },
      whereOf(envelope),
    );
    this.#accepted(envelope);
  }

  /**
   * Confirm a `SetPlannerDepth` with the `PlannerDepthChanged` it brings, the role's depth being
   * `behaviour`, then accept it.
   */
  #deepened(envelope: CommandOf<"set_planner_depth">): void {
    const depth = envelope.payload.depth;
    this.push(
      {
        type: "planner_depth_changed",
        depth,
        in_effect: depth ?? "behaviour",
        default: "behaviour",
      },
      whereOf(envelope),
    );
    this.#accepted(envelope);
  }

  /** Settle the consultation a `DecideApproval` decides with its `ApprovalDecided`, then accept it. */
  #approved(envelope: CommandOf<"decide_approval">): void {
    const { consultation, decision } = envelope.payload;
    this.push({ type: "approval_decided", consultation, decision }, whereOf(envelope));
    this.#accepted(envelope);
  }

  /** Settle the call a `DecideToolCall` decides with its `ToolCallDecided`, then accept it. */
  #decidedCall(envelope: CommandOf<"decide_tool_call">): void {
    const { call, decision } = envelope.payload;
    const settled = decision === "allow" ? "allowed" : "declined";
    this.push({ type: "tool_call_decided", call, decision: settled }, whereOf(envelope));
    this.#accepted(envelope);
  }

  /** List the reports served now, newest first, then accept the `ListReports`. */
  #listedReports(envelope: CommandEnvelope): void {
    const reports = this.#reports.map(({ id, title, author, time }) => ({
      id,
      title,
      author,
      time,
    }));
    this.push({ type: "reports_listed", reports }, whereOf(envelope));
    this.#accepted(envelope);
  }

  /** Show the report a `ShowReport` names, then accept it; refuse it if there's no such report. */
  #shownReport(envelope: CommandOf<"show_report">): void {
    const report = this.#reports.find((each) => each.id === envelope.payload.id);
    if (report === undefined) {
      this.refuse(envelope.command_id, `No report ${envelope.payload.id}.`, "unknown");
      return;
    }
    this.push(report, whereOf(envelope));
    this.#accepted(envelope);
  }

  /** Delete the report a `DeleteReport` names, then accept it. */
  #deletedReport(envelope: CommandOf<"delete_report">): void {
    this.#reports = this.#reports.filter((each) => each.id !== envelope.payload.id);
    this.#accepted(envelope);
  }

  /** Refuse a `ResumeStorage` while storage is halted, as the writes still fail; else accept it. */
  #resumed(envelope: CommandEnvelope): void {
    if (this.#storageHalt === null) {
      this.#accepted(envelope);
      return;
    }
    this.refuse(envelope.command_id, this.#storageHalt, "storage_failed");
  }

  /**
   * List the directory a `ListDirectory` names, or the starting one, then accept it; refuse it if
   * the journey told of no such directory.
   */
  #listedDirectory(envelope: CommandOf<"list_directory">): void {
    const path = envelope.payload.path ?? this.#served.startDirectory ?? "/";
    const listing = this.#served.directories?.[path];
    if (listing === undefined) {
      this.refuse(envelope.command_id, `Nothing at ${path}.`, "unknown");
      return;
    }
    this.push(listing, NOWHERE);
    this.#accepted(envelope);
  }

  /**
   * Serve the workspace at the path an `AddWorkspace` gives, with no session yet, listing it, then
   * accept it; accept one giving a URL alone, leaving the clone to the journey.
   */
  #added(envelope: CommandOf<"add_workspace">): void {
    const path = envelope.payload.path ?? null;
    if (path !== null) {
      this.#made += 1;
      const label = path.split("/").at(-1) ?? path;
      this.#workspaces = [
        ...this.#workspaces,
        { id: `added-${this.#made}`, label, path, sessions: [] },
      ];
      this.#list();
    }
    this.#accepted(envelope);
  }

  /** Stop serving the workspace a `RemoveWorkspace` names, listing the rest, then accept it. */
  #removed(envelope: CommandOf<"remove_workspace">): void {
    const id = envelope.payload.workspace;
    this.#workspaces = this.#workspaces.filter((each) => each.id !== id);
    this.#list();
    this.#accepted(envelope);
  }

  /**
   * Answer a `History` with the last page, holding its role's events just before the seq it asks
   * before, if a journey gave its role any, else none, then accept it.
   */
  #paged(envelope: CommandOf<"history">): void {
    const { session, before_seq: before, role } = envelope.payload;
    const payloads = this.#served.rolePages?.[role ?? ""] ?? [];
    const events = payloads.map((payload, index) => ({
      seq: before - payloads.length + index,
      session,
      payload,
    }));
    this.push(
      { type: "history_page", session, role: role ?? null, events, more: false },
      whereOf(envelope),
    );
    this.#accepted(envelope);
  }
}
