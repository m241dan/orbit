import type { CommandEnvelope } from "../protocol";

export const HELLO: CommandEnvelope = {
  command_id: "h1",
  payload: { type: "hello", client: "orbit-web 1.0", protocol_version: 3 },
};
export const ATTACH: CommandEnvelope = {
  command_id: "a1",
  payload: { type: "attach", workspace: "w", session: "s1" },
};
export const ATTACH_S2: CommandEnvelope = {
  command_id: "a2",
  payload: { type: "attach", workspace: "w", session: "s2" },
};
export const WATCH: CommandEnvelope = {
  command_id: "x1",
  payload: { type: "watch", streams: ["control_plane"] },
};
export const SEND: CommandEnvelope = {
  command_id: "m1",
  payload: { type: "send_message", agent: "planner", text: "hi" },
};
