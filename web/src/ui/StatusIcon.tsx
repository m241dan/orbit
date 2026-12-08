import { findStatusLook, type ShownStatus } from "../view/status";

/**
 * The icon of `status`: `orbit.css`'s `.status` shape for its look, named by its word, so it reads
 * without colour. A running one turns by CSS alone, so nothing redraws it to animate it.
 */
export function StatusIcon({ status }: { readonly status: ShownStatus }) {
  const { look, word } = findStatusLook(status);
  return <span className={`status ${look}`} role="img" aria-label={word} />;
}
