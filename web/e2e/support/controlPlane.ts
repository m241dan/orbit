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

export const CONTROL_PLANE_URL = "wss://orbit.test:7433/";

export const VERSION = "0.0.0-test";

export type Payload = EventEnvelope["payload"];

type Command = CommandEnvelope["payload"];

export type CommandType = Command["type"];

export type CommandOf<T extends CommandType> = CommandEnvelope & {
  readonly payload: Extract<Command, { type: T }>;
};

export interface Where {
  readonly workspace: string | null;
  readonly session: string | null;
}

const NOWHERE: Where = { workspace: null, session: null };

export interface Served {
  readonly workspaces: readonly WorkspaceEntry[];
  readonly agents?: readonly AgentRef[];
  readonly triggers?: readonly TriggerEntry[];
  readonly transcripts?: Readonly<Record<string, readonly Payload[]>>;
  /**
   * Every `History` page is the last, holding the role's events just before the seq asked, and
   * empty for a role not listed.
   */
  readonly rolePages?: Readonly<Record<string, readonly Payload[]>>;
  /** 1 by default, leaving the seqs before it for role pages. */
  readonly firstSeq?: number;
  readonly snapshots?: Readonly<Record<string, Partial<Snapshot>>>;
  /** Sent after each Snapshot, as the handshake sends them. */
  readonly usage?: UsageChanged;
  readonly reports?: readonly ReportShown[];
  readonly directories?: Readonly<Record<string, DirectoryListing>>;
  readonly startDirectory?: string;
  readonly batches?: readonly BatchSummary[];
}

type Answer = (envelope: CommandEnvelope) => void;

function whereOf(envelope: CommandEnvelope): Where {
  return { workspace: envelope.workspace ?? null, session: envelope.session ?? null };
}

function seqBefore(served: Served): number {
  return (served.firstSeq ?? 1) - 1;
}

function commandOf<T extends CommandType>(envelope: CommandEnvelope, _type: T): CommandOf<T> {
  return envelope as CommandOf<T>;
}

/**
 * Serves one page across every WebSocket it opens; make one with `attach` before the page loads. It
 * only accepts the commands that change tasks or scenarios, fire triggers or cancel agents, leaving the journey
 * to push what follows.
 */
export class ControlPlane {
  readonly commands: CommandEnvelope[] = [];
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
    approve_scenarios: (envelope) => this.#accepted(envelope),
    answer_scenario: (envelope) => this.#accepted(envelope),
    remove_task: (envelope) => this.#accepted(envelope),
    show_task: (envelope) => this.#accepted(envelope),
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
  #workspaces: readonly WorkspaceEntry[];
  #reports: readonly ReportShown[];
  #storageHalt: string | null = null;
  #batches: readonly BatchSummary[];

  private constructor(served: Served) {
    this.#served = served;
    this.#seq = seqBefore(served);
    this.#workspaces = served.workspaces;
    this.#reports = served.reports ?? [];
    this.#batches = served.batches ?? [];
  }

  static async attach(page: Page, served: Served): Promise<ControlPlane> {
    const plane = new ControlPlane(served);
    await page.route("**/config.json", (route) =>
      route.fulfill({ json: { url: CONTROL_PLANE_URL, version: VERSION } }),
    );
    await page.routeWebSocket(/\/ws/, (socket) => plane.#connected(socket));
    return plane;
  }

  get seq(): number {
    return this.#seq;
  }

  sent<T extends CommandType>(type: T): CommandOf<T>[] {
    return this.commands
      .filter((envelope) => envelope.payload.type === type)
      .map((envelope) => commandOf(envelope, type));
  }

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

  accept(commandId: string): void {
    const envelope = this.#find(commandId);
    this.#answers[envelope.payload.type]?.(envelope);
  }

  refuse(commandId: string, message: string, code = "invalid"): void {
    this.push({ type: "command_refused", command_id: commandId, code, message }, NOWHERE);
  }

  push(payload: Payload, where: Where = this.#viewed): void {
    this.#seq += 1;
    const envelope: EventEnvelope = { seq: this.#seq, ...where, payload };
    this.#current().send(JSON.stringify(envelope));
  }

  /** Each `ResumeStorage` is refused with `retried` until `liftStorage`. */
  haltStorage(explanation: string, retried: string): void {
    this.#storageHalt = retried;
    this.push({ type: "error_occurred", code: "storage_failed", message: explanation });
  }

  liftStorage(): void {
    this.#storageHalt = null;
    const { workspace, session } = this.#viewed;
    const summary = this.#session(workspace, session ?? "");
    if (summary === undefined) {
      throw new Error("The page views no served session.");
    }
    this.#snapshot(this.#viewed, summary);
  }

  offerOwnership(): void {
    this.push({ type: "ownership_offered" });
  }

  reportClone(url: string, name: string, phase: string, percent: number | null): void {
    this.push({ type: "workspace_cloning", url, name, phase, percent, workspace: null }, NOWHERE);
  }

  /**
   * An `AddWorkspace` giving a URL alone is only accepted: a journey reports the clone with
   * `reportClone`, then serves it with this.
   */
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

  async close(code: number, reason = ""): Promise<void> {
    await this.#current().close({ code, reason });
  }

  #current(): WebSocketRoute {
    if (this.#socket === null) {
      throw new Error("The page opened no WebSocket.");
    }
    return this.#socket;
  }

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

  #received(envelope: CommandEnvelope): void {
    this.commands.push(envelope);
    if (!this.#held.has(envelope.payload.type)) {
      this.#answers[envelope.payload.type]?.(envelope);
    }
  }

  #find(commandId: string): CommandEnvelope {
    const envelope = this.commands.find((each) => each.command_id === commandId);
    if (envelope === undefined) {
      throw new Error(`The page sent no command ${commandId}.`);
    }
    return envelope;
  }

  #accepted(envelope: CommandEnvelope): void {
    this.push({ type: "command_accepted", command_id: envelope.command_id }, NOWHERE);
  }

  #welcome(envelope: CommandEnvelope): void {
    this.push(
      { type: "welcome", command_id: envelope.command_id, server_version: VERSION },
      NOWHERE,
    );
    this.#list();
  }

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

  #changeBatch(
    envelope: CommandOf<"stop_batch" | "resume_batch">,
    state: BatchSummary["state"],
  ): void {
    this.#putBatch(envelope.payload.name, state);
    this.#accepted(envelope);
  }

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

  #deletedBatch(envelope: CommandOf<"delete_batch">): void {
    const name = envelope.payload.name;
    this.#batches = this.#batches.filter((each) => each.name !== name);
    this.push({ type: "batch_deleted", name }, NOWHERE);
    this.#accepted(envelope);
  }

  #session(workspace: string | null, session: string): SessionSummary | undefined {
    const served = this.#workspaces.find((each) => each.id === workspace);
    return served?.sessions.find((each) => each.id === session);
  }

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

  #renamed(envelope: CommandOf<"rename_session">): void {
    const { session_id: id, name } = envelope.payload;
    this.#changeSessions(envelope, (sessions) =>
      sessions.map((each) => (each.id === id ? { ...each, name } : each)),
    );
  }

  #deleted(envelope: CommandOf<"delete_session">): void {
    const id = envelope.payload.session_id;
    this.#changeSessions(envelope, (sessions) => sessions.filter((each) => each.id !== id));
  }

  #view(envelope: CommandEnvelope, workspace: string | null, session: string): void {
    const summary = this.#session(workspace, session);
    if (summary === undefined) {
      this.refuse(envelope.command_id, `No session ${session}.`, "unknown");
      return;
    }
    this.#snapshot({ workspace, session }, summary);
    this.#accepted(envelope);
  }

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

  #attached(envelope: CommandOf<"attach">): void {
    this.#view(envelope, envelope.payload.workspace, envelope.payload.session);
  }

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

  #started(envelope: CommandOf<"new_session">): void {
    this.#made += 1;
    const summary = { id: `new-${this.#made}`, name: envelope.payload.name ?? "new session" };
    this.#snapshot({ workspace: whereOf(envelope).workspace, session: summary.id }, summary);
    this.#accepted(envelope);
  }

  #messaged(envelope: CommandOf<"send_message">): void {
    const { agent, text } = envelope.payload;
    this.push(
      { type: "message_sent", agent, text, command_id: envelope.command_id },
      whereOf(envelope),
    );
    this.#accepted(envelope);
  }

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

  #approved(envelope: CommandOf<"decide_approval">): void {
    const { consultation, decision } = envelope.payload;
    this.push({ type: "approval_decided", consultation, decision }, whereOf(envelope));
    this.#accepted(envelope);
  }

  #decidedCall(envelope: CommandOf<"decide_tool_call">): void {
    const { call, decision } = envelope.payload;
    const settled = decision === "allow" ? "allowed" : "declined";
    this.push({ type: "tool_call_decided", call, decision: settled }, whereOf(envelope));
    this.#accepted(envelope);
  }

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

  #shownReport(envelope: CommandOf<"show_report">): void {
    const report = this.#reports.find((each) => each.id === envelope.payload.id);
    if (report === undefined) {
      this.refuse(envelope.command_id, `No report ${envelope.payload.id}.`, "unknown");
      return;
    }
    this.push(report, whereOf(envelope));
    this.#accepted(envelope);
  }

  #deletedReport(envelope: CommandOf<"delete_report">): void {
    this.#reports = this.#reports.filter((each) => each.id !== envelope.payload.id);
    this.#accepted(envelope);
  }

  #resumed(envelope: CommandEnvelope): void {
    if (this.#storageHalt === null) {
      this.#accepted(envelope);
      return;
    }
    this.refuse(envelope.command_id, this.#storageHalt, "storage_failed");
  }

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

  #removed(envelope: CommandOf<"remove_workspace">): void {
    const id = envelope.payload.workspace;
    this.#workspaces = this.#workspaces.filter((each) => each.id !== id);
    this.#list();
    this.#accepted(envelope);
  }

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
