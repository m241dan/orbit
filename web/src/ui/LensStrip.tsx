import type { LensSquare, LensStrip as Strip } from "../view/lensStrip";
import { wordFindingCount, wordFixes } from "../view/lensStrip";

export function LensStrip({ strip }: { readonly strip: Strip }) {
  const count = wordFindingCount(strip.count);
  const fixes = wordFixes(strip.fixes);
  return (
    <div className="review-strip">
      <span className="lenses">
        {strip.squares.map((square) => (
          <Square key={square.letter} square={square} />
        ))}
        <Step square={strip.provers} />
        <Step square={strip.merge} />
      </span>
      {count === "" ? null : <span className="find-count">{count}</span>}
      {fixes === "" ? null : <span>{fixes}</span>}
    </div>
  );
}

function Step({ square }: { readonly square: LensSquare | null }) {
  if (square === null) {
    return null;
  }
  return (
    <>
      <span className="lens-arrow" aria-hidden="true">
        →
      </span>
      <Square square={square} />
    </>
  );
}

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
