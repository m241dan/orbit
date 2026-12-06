/**
 * How tool calls and requests to orbit show, for now: one plain line naming the tool. The
 * TUI's tool call lines, with their spinners, results and details, take its place later.
 */

import type { AgentRequest, ToolCallStarted } from "../protocol";
import { agentLabelled, type Shown } from "./transcript";

/** `event`'s call as its one line: a tool call labelled with its agent, a request naming it. */
export function toolCallLine(event: ToolCallStarted | AgentRequest): Shown {
  if (event.type === "agent_request") {
    return [`${event.agent_id} → orbit ${event.tool}`, "request"];
  }
  return agentLabelled([event.name, "tool"], event.agent_id ?? null);
}
