import { act, fireEvent, screen, within } from "@testing-library/react";
import { openSession, pickFirstSession, receive, type Socket, serveApp } from "../testing/app";
import { WORKSPACE_ROLES } from "../testing/tabs";

function buildScenario(id: number, approval = "draft", status = "waiting"): object {
  return {
    type: "scenario_changed",
    scenario_id: id,
    title: `Scenario ${id} holds`,
    sentence: `Given ${id}, when it runs, then it holds.`,
    author: "planner",
    approval,
    status,
    needs: [],
  };
}

function openScenarios(scenarios: object[] = []): Socket {
  return openSession({ workspace: { agents: WORKSPACE_ROLES }, snapshot: { scenarios } }).socket;
}

function pickChecks(): void {
  const tabs = screen.getByRole("tablist", { name: "Panel" });
  fireEvent.click(within(tabs).getByRole("tab", { name: /^Checks/ }));
}

function getCard(): HTMLElement {
  return screen.getByRole("region", { name: "Scenarios" });
}

function findShownCard(): HTMLElement | null {
  return screen.queryByRole("region", { name: "Scenarios" });
}

function listRows(): string[] {
  return within(getCard())
    .getAllByRole("listitem")
    .map((row) => row.textContent ?? "");
}

function listApprovals(socket: Socket): object[] {
  return socket()
    .commands()
    .map(({ payload }) => payload)
    .filter((payload) => payload.type === "approve_scenarios");
}

function approveButtons(): HTMLButtonElement[] {
  return within(getCard()).getAllByRole("button", { name: "Approve" }) as HTMLButtonElement[];
}

test("with no scenarios, Checks has no Scenarios card", () => {
  openScenarios();

  pickChecks();

  expect(findShownCard()).toBeNull();
});

test("with only retired scenarios, Checks has no Scenarios card", () => {
  openScenarios([buildScenario(1, "draft", "retired")]);

  pickChecks();

  expect(findShownCard()).toBeNull();
});

test("the Scenarios card follows the merge holds card on Checks alone", () => {
  openScenarios([buildScenario(1)]);
  expect(findShownCard()).toBeNull();

  pickChecks();

  const sidebar = screen.getByRole("complementary", { name: "Sidebar" });
  expect(
    within(sidebar)
      .getAllByRole("region")
      .map((region) => region.ariaLabel),
  ).toEqual(["Verification steps", "Merge holds", "Scenarios"]);
});

test("each row shows its label, title, state and colour, the title and sentence in its tooltip", () => {
  openScenarios([
    buildScenario(1, "draft", "failing"),
    buildScenario(2, "approved", "passing"),
    buildScenario(3, "approved", "waiting"),
  ]);
  pickChecks();

  expect(listRows()).toEqual([
    "S1Scenario 1 holdsdraft · failingApprove",
    "S2Scenario 2 holdspassing",
    "S3Scenario 3 holdswaiting",
  ]);
  const title = within(getCard()).getByText("Scenario 1 holds");
  expect(title.title).toBe("Scenario 1 holds\nGiven 1, when it runs, then it holds.");
  expect(within(getCard()).getByText("draft · failing").className).toContain("tone-error");
  expect(within(getCard()).getByText("passing").className).toContain("tone-ok");
  expect(within(getCard()).getByText("waiting").className).not.toContain("tone-");
});

test("with one draft, the card counts it and Approve sends its id", () => {
  const socket = openScenarios([buildScenario(4), buildScenario(5, "approved")]);
  pickChecks();

  expect(within(getCard()).getByText("1 to approve")).toBeTruthy();
  expect(within(getCard()).queryByRole("button", { name: "Approve all" })).toBeNull();
  fireEvent.click(approveButtons()[0] as HTMLButtonElement);

  expect(listApprovals(socket)).toEqual([{ type: "approve_scenarios", scenario_ids: [4] }]);
});

test("with three drafts, Approve all sends all three ids in one command", () => {
  const socket = openScenarios([
    buildScenario(1),
    buildScenario(2, "approved"),
    buildScenario(3),
    buildScenario(6),
  ]);
  pickChecks();

  expect(within(getCard()).getByText("3 to approve")).toBeTruthy();
  fireEvent.click(within(getCard()).getByRole("button", { name: "Approve all" }));

  expect(listApprovals(socket)).toEqual([{ type: "approve_scenarios", scenario_ids: [1, 3, 6] }]);
});

test("scenarios changed after the Snapshot follow by id, and a later Snapshot replaces them", () => {
  const socket = openScenarios([buildScenario(1), buildScenario(2)]);
  pickChecks();

  receive(socket, buildScenario(1, "approved", "passing"));
  receive(socket, buildScenario(7));
  expect(listRows()).toEqual([
    "S1Scenario 1 holdspassing",
    "S2Scenario 2 holdsdraft · waitingApprove",
    "S7Scenario 7 holdsdraft · waitingApprove",
  ]);

  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" }, scenarios: [] });
  expect(findShownCard()).toBeNull();
});

test("a refused approval shows as other refusals do, and the row stays a draft", () => {
  const socket = openScenarios([buildScenario(4)]);
  pickChecks();
  fireEvent.click(approveButtons()[0] as HTMLButtonElement);
  const sent = socket()
    .commands()
    .find((envelope) => envelope.payload.type === "approve_scenarios");

  receive(
    socket,
    {
      type: "command_refused",
      command_id: sent?.command_id,
      code: "invalid",
      message: "Scenario S4 is retired.",
    },
    null,
  );

  expect(screen.getByText("Scenario S4 is retired.")).toBeTruthy();
  expect(listRows()).toEqual(["S4Scenario 4 holdsdraft · waitingApprove"]);
});

function openOldReadOnly(scenarios: object[]): Socket {
  const sessions = [
    { id: "old", name: "old", active: false, state: "idle" },
    { id: "new", name: "new", active: true, state: "idle" },
  ];
  const workspace = { id: "w1", label: "mine", sessions, agents: WORKSPACE_ROLES };
  const { socket } = serveApp({ workspaces: [workspace] });
  pickFirstSession();
  receive(socket, { type: "snapshot", session: { id: "old", name: "old" }, scenarios }, "old");
  return socket;
}

test("viewing read-only, the buttons are disabled and nothing is sent", () => {
  const socket = openOldReadOnly([buildScenario(1), buildScenario(2)]);
  pickChecks();

  const all = within(getCard()).getByRole("button", { name: "Approve all" }) as HTMLButtonElement;
  const buttons = [all, ...approveButtons()];
  for (const button of buttons) {
    fireEvent.click(button);
  }

  expect(buttons.map((button) => button.disabled)).toEqual([true, true, true]);
  expect(listApprovals(socket)).toEqual([]);
});

test("with the link down, the buttons are disabled and nothing is sent", () => {
  const socket = openScenarios([buildScenario(1), buildScenario(2)]);
  pickChecks();
  const sockets = socket();

  act(() => sockets.closeWith(1006));
  const all = within(getCard()).getByRole("button", { name: "Approve all" }) as HTMLButtonElement;
  const buttons = [all, ...approveButtons()];
  for (const button of buttons) {
    fireEvent.click(button);
  }

  expect(buttons.map((button) => button.disabled)).toEqual([true, true, true]);
  expect(listApprovals(socket)).toEqual([]);
});

test("with every scenario approved, the card counts nothing and offers no button", () => {
  openScenarios([buildScenario(1, "approved", "passing")]);
  pickChecks();

  expect(getCard().querySelector(".card-head")?.textContent).toBe("Scenarios");
  expect(within(getCard()).queryAllByRole("button")).toEqual([]);
});

const QUESTION = "Is a token expired at its expiry second, or only after it?";

function buildAsking(id: number): object {
  return { ...buildScenario(id, "approved", "disputed"), question: QUESTION };
}

function listAnswers(socket: Socket): object[] {
  return socket()
    .commands()
    .map(({ payload }) => payload)
    .filter((payload) => payload.type === "answer_scenario");
}

function getAnswerBox(id: number): HTMLInputElement {
  return within(getCard()).getByRole("textbox", { name: `Answer to S${id}` }) as HTMLInputElement;
}

function getAnswerButton(): HTMLButtonElement {
  return within(getCard()).getByRole("button", { name: "Answer" }) as HTMLButtonElement;
}

test("a scenario with a question shows it on its row, and the card counts it", () => {
  openScenarios([buildAsking(1), buildScenario(2, "approved", "passing")]);
  pickChecks();

  expect(listRows()).toEqual([
    `S1Scenario 1 holdsdisputed${QUESTION}Answer`,
    "S2Scenario 2 holdspassing",
  ]);
  expect(within(getCard()).getByText("1 question")).toBeTruthy();
});

test("typing an answer and clicking Answer sends it and empties the box", () => {
  const socket = openScenarios([buildAsking(3)]);
  pickChecks();

  expect(getAnswerButton().disabled).toBe(true);
  fireEvent.change(getAnswerBox(3), { target: { value: "At that second." } });
  fireEvent.click(getAnswerButton());

  expect(listAnswers(socket)).toEqual([
    { type: "answer_scenario", scenario_id: 3, answer: "At that second." },
  ]);
  expect(getAnswerBox(3).value).toBe("");
});

test("a blank answer can't be sent", () => {
  const socket = openScenarios([buildAsking(3)]);
  pickChecks();

  fireEvent.change(getAnswerBox(3), { target: { value: "   " } });
  fireEvent.click(getAnswerButton());

  expect(getAnswerButton().disabled).toBe(true);
  expect(listAnswers(socket)).toEqual([]);
});

test("viewing read-only, the answer box and button are disabled and nothing is sent", () => {
  const socket = openOldReadOnly([buildAsking(1)]);
  pickChecks();

  fireEvent.change(getAnswerBox(1), { target: { value: "At that second." } });
  fireEvent.click(getAnswerButton());

  expect([getAnswerBox(1).disabled, getAnswerButton().disabled]).toEqual([true, true]);
  expect(listAnswers(socket)).toEqual([]);
});

test("with the link down, the answer box and button are disabled", () => {
  const socket = openScenarios([buildAsking(1)]);
  pickChecks();
  const sockets = socket();
  fireEvent.change(getAnswerBox(1), { target: { value: "At that second." } });

  act(() => sockets.closeWith(1006));
  fireEvent.click(getAnswerButton());

  expect([getAnswerBox(1).disabled, getAnswerButton().disabled]).toEqual([true, true]);
  expect(listAnswers(socket)).toEqual([]);
});
