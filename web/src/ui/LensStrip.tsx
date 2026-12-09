import type { LensSquare, LensStrip as Strip } from "../view/lensStrip";
import { wordFindingCount, wordFixes } from "../view/lensStrip";

/**
 * The lens strip under a reviewed task's row, as `strip` says: its squares, each with its letter,
 * named and titled by its lens and how it looks (`Security: blocking`), the arrow to the merge
 * pass's square, if there's one, the count of findings (`3 findings`), if any, and the tasks
 * filed for them (`→ fixes #14, #15`), if any.
 */
export function LensStrip({ strip }: { readonly strip: Strip }) {
  const count = wordFindingCount(strip.count);
  const fixes = wordFixes(strip.fixes);
  return (
    <div className="review-strip">
      <span className="lenses">
        {strip.squares.map((square) => (
          <Square key={square.letter} square={square} />
        ))}
        {strip.merge === null ? null : (
          <>
            <span className="lens-arrow" aria-hidden="true">
              →
            </span>
            <Square square={strip.merge} />
          </>
        )}
      </span>
      {count === "" ? null : <span className="find-count">{count}</span>}
      {fixes === "" ? null : <span>{fixes}</span>}
    </div>
  );
}

/** A square of the strip, `square`: its letter, named and titled by its label. */
function Square({ square }: { readonly square: LensSquare }) {
  return (
    <span
      className={`lens ${square.look}`}
      role="img"
      aria-label={square.label}
      title={square.label}
    >
      {square.letter}
    </span>
  );
}
