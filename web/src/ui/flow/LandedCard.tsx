import type { TitledTask } from "../../view/tasks";
import { countNoun } from "../../view/wording";

export const LANDED_TITLE = "Landed";

export function LandedCard({
  tasks,
  onTask,
}: {
  readonly tasks: readonly TitledTask[];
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
