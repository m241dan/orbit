import { findStatusLook, type ShownStatus, type StatusShown } from "../view/status";

/**
 * The icon of `status`, a task's or a step's, or a look with its word, such as a batch
 * repository's: `orbit.css`'s `.status` shape for its look, named by its word, so it reads without
 * colour. A running one turns by CSS alone, so nothing redraws it to animate it.
 */
export function StatusIcon({ status }: { readonly status: ShownStatus | StatusShown }) {
  const { look, word } = typeof status === "string" ? findStatusLook(status) : status;
  return <span className={`status ${look}`} role="img" aria-label={word} />;
}
