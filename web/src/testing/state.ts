import { type AppEvent, type AppState, reduce } from "../state/app";

type Receipt = {
  session?: string | null;
  workspace?: string | null;
  at?: number;
  seq?: number;
};

type Attachment = {
  catalog?: AppEvent;
  workspace?: string;
  session?: string;
};

export function receive(
  payload: object,
  { session = "s1", workspace = "w1", at = 0, seq = 1 }: Receipt = {},
): AppEvent {
  const envelope = { seq, workspace, session, payload };
  return { kind: "received", envelope, at } as AppEvent;
}

export function reduceAll(state: AppState, ...events: (AppEvent | AppEvent["kind"])[]): AppState {
  return events.reduce<AppState>(
    (each, event) =>
      reduce(each, typeof event === "string" ? ({ kind: event } as AppEvent) : event),
    state,
  );
}

export function attachTo(
  snapshot: AppEvent,
  { catalog, workspace = "w1", session = "s1" }: Attachment = {},
): AppEvent[] {
  const attached: AppEvent = { kind: "attachSent", attach: { type: "attach", workspace, session } };
  return catalog === undefined ? [attached, snapshot] : [catalog, attached, snapshot];
}
