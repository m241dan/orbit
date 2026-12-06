/** The served workspaces listed. */

import { render, screen, within } from "@testing-library/react";
import { WorkspaceList } from "./WorkspaceList";

test("each workspace shows its label, its path and whether it's read-only", () => {
  render(
    <WorkspaceList
      workspaces={[
        {
          id: "w1",
          label: "one",
          path: "/src/one",
          readOnly: false,
          managed: false,
          sessions: [],
          agents: [],
          mappedSkills: [],
        },
        {
          id: "w2",
          label: "two",
          path: null,
          readOnly: true,
          managed: true,
          sessions: [],
          agents: [],
          mappedSkills: [],
        },
      ]}
    />,
  );

  const [one, two] = within(screen.getByRole("list", { name: "Workspaces" })).getAllByRole(
    "listitem",
  );
  expect(one?.textContent).toBe("one/src/one");
  expect(two?.textContent).toBe("tworead-only");
});

test("no workspaces served says so", () => {
  render(<WorkspaceList workspaces={[]} />);

  expect(screen.getByText("No workspaces are served.")).toBeTruthy();
});
