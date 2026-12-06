/** The spinner in front of what runs: its arc turned by CSS, so nothing redraws it. */
export function Spinner() {
  return (
    <>
      <span className="spinner" aria-hidden="true">
        ◜
      </span>{" "}
    </>
  );
}
