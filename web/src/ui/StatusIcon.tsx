import { findStatusLook, type ShownStatus, type StatusShown } from "../view/status";

export function StatusIcon({ status }: { readonly status: ShownStatus | StatusShown }) {
  const { look, word } = typeof status === "string" ? findStatusLook(status) : status;
  return <span className={`status ${look}`} role="img" aria-label={word} />;
}
