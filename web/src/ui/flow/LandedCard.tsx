import type { OrbitalTask } from "../../view/flow/orbital";
import { countNoun } from "../../view/workspaces";

/** The Landed card's heading, and its region's name. */
export const LANDED_TITLE = "Landed";

/**
 * The Landed card at the top of the right panel, listing the `tasks` folded into Orbital's landed
 * spoke by id and title, counted beside its heading; a click on one told to `onTask`.
 */
export function LandedCard({
  tasks,
  onTask,
}: {
  readonly tasks: readonly OrbitalTask[];
  readonly onTask: (id: string) => void;
}) {
  return (
    <section className="card landed" aria-label={LANDED_TITLE}>
      <div className="card-head">
        <h2>{LANDED_TITLE}</h2>
        <span className="sub">{countNoun(tasks.length, "task")}</span>
      </div>
      <div className="card-body">
        <ol className="landed-tasks">
          {tasks.map((task) => (
            <li key={task.id}>
              <button type="button" data-task={task.id} onClick={() => onTask(task.id)}>
                <span className="tid">{task.id}</span> {task.title}
              </button>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
