import { NotConnected } from "../link/session";
import type { CommandEnvelope, CommandRefused } from "../protocol";
import { CommandDesk, type Spot } from "./desk";

const ATTACH = { type: "attach" as const, workspace: "w2", session: "s2" };

function deskOver(spot: Spot = { workspace: "w1", session: "s1" }, down = false) {
  const sent: CommandEnvelope[] = [];
  const shown: CommandRefused[] = [];
  let count = 0;
  const desk = new CommandDesk({
    send: (envelope) => {
      if (down) {
        throw new NotConnected();
      }
      sent.push(envelope);
    },
    newId: () => {
      count += 1;
      return `c${count}`;
    },
    spot: () => spot,
    show: (refused) => shown.push(refused),
  });
  return { desk, sent, shown };
}

function refusal(commandId: string, message = "No such session"): CommandRefused {
  return { type: "command_refused", command_id: commandId, code: "unknown", message };
}

test("each command goes under a fresh id, naming where the app is", () => {
  const { desk, sent } = deskOver();

  desk.send({ type: "cancel_turn" });
  desk.send({ type: "cancel_turn" });

  expect(sent).toEqual([
    { command_id: "c1", workspace: "w1", session: "s1", payload: { type: "cancel_turn" } },
    { command_id: "c2", workspace: "w1", session: "s1", payload: { type: "cancel_turn" } },
  ]);
});

test("a Watch names no workspace or session", () => {
  const { desk, sent } = deskOver();

  expect(desk.send({ type: "watch", streams: ["control_plane"] })).toBe(true);

  expect(sent[0]).toMatchObject({ workspace: null, session: null });
});

test("an Attach names the workspace and session it views", () => {
  const { desk, sent } = deskOver({ workspace: null, session: null });

  desk.send(ATTACH);

  expect(sent[0]).toMatchObject({ workspace: "w2", session: "s2" });
});

test("a command sent at a spot names that spot, not where the app is", () => {
  const { desk, sent } = deskOver();
  const why = vi.fn();

  desk.send({ type: "cancel_turn" }, { spot: { workspace: "w2", session: "s2" }, why });
  desk.send({ type: "cancel_turn" });
  desk.answer(refusal("c1"));

  expect(sent.map(({ workspace, session }) => ({ workspace, session }))).toEqual([
    { workspace: "w2", session: "s2" },
    { workspace: "w1", session: "s1" },
  ]);
  expect(why).toHaveBeenCalledWith("No such session");
});

test("a refusal reaches what awaits its command, with its message", () => {
  const { desk, shown } = deskOver();
  const why = vi.fn();
  const code = vi.fn();
  const refused = vi.fn();
  desk.send(ATTACH, { why, code, refused });

  desk.answer(refusal("c1"));

  expect(why).toHaveBeenCalledWith("No such session");
  expect(code).toHaveBeenCalledWith("unknown");
  expect(refused).toHaveBeenCalled();
  expect(shown).toEqual([]);
});

test("a refusal nothing takes is shown", () => {
  const { desk, shown } = deskOver();
  desk.send(ATTACH);

  desk.answer(refusal("c1"));
  desk.answer(refusal("c9"));

  expect(shown.map((each) => each.command_id)).toEqual(["c1", "c9"]);
});

test("a refusal of a send awaiting only its acceptance is shown, Not connected too", () => {
  const { desk, shown } = deskOver();
  const accepted = vi.fn();
  desk.send({ type: "delete_report", id: 7 }, { accepted });
  desk.answer(refusal("c1", "No report 7."));
  const down = deskOver(undefined, true);
  down.desk.send({ type: "run_tasks" });

  expect(accepted).not.toHaveBeenCalled();
  expect(shown.map((each) => each.message)).toEqual(["No report 7."]);
  expect(down.shown.map((each) => each.message)).toEqual(["Not connected"]);
});

test("an acceptance reaches what awaits its command, once", () => {
  const { desk } = deskOver();
  const accepted = vi.fn();
  desk.send(ATTACH, { accepted });

  desk.answer({ type: "command_accepted", command_id: "c1" });
  desk.answer({ type: "command_accepted", command_id: "c1" });

  expect(accepted).toHaveBeenCalledTimes(1);
});

test("sending while the link is down is refused saying Not connected", () => {
  const { desk } = deskOver(undefined, true);
  const why = vi.fn();

  expect(desk.send(ATTACH, { why })).toBe(false);

  expect(why).toHaveBeenCalledWith("Not connected");
});

test("a superseded command's late outcome reaches nothing of it", () => {
  const { desk } = deskOver();
  const first = { why: vi.fn(), accepted: vi.fn(), supersedes: true };
  const second = { why: vi.fn(), supersedes: true };
  desk.send(ATTACH, first);
  desk.send(ATTACH, second);

  desk.answer(refusal("c1"));
  desk.answer({ type: "command_accepted", command_id: "c1" });
  desk.answer(refusal("c2", "Gone"));

  expect(first.why).not.toHaveBeenCalled();
  expect(first.accepted).not.toHaveBeenCalled();
  expect(second.why).toHaveBeenCalledWith("Gone");
});

test("a superseded command's late refusal shows nowhere, and the latest's reaches its why", () => {
  const { desk, shown } = deskOver();
  const first = { why: vi.fn(), supersedes: true };
  const second = { why: vi.fn(), supersedes: true };
  desk.send(ATTACH, first);
  desk.send(ATTACH, second);

  desk.answer(refusal("c1"));
  desk.answer(refusal("c2", "Gone"));

  expect(first.why).not.toHaveBeenCalled();
  expect(shown).toEqual([]);
  expect(second.why).toHaveBeenCalledWith("Gone");
});

test("a refusal of a command nothing awaited is shown", () => {
  const { desk, shown } = deskOver();

  desk.answer(refusal("c7"));

  expect(shown.map((each) => each.command_id)).toEqual(["c7"]);
});

test("a failure other than the link being down isn't caught", () => {
  const desk = new CommandDesk({
    send: () => {
      throw new TypeError("broken");
    },
    newId: () => "c1",
    spot: () => ({ workspace: null, session: null }),
    show: () => {},
  });

  expect(() => desk.send(ATTACH)).toThrow("broken");
});
