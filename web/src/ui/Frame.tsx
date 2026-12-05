import type { ReactNode } from "react";

/** The page frame, in the dark theme, headed `orbit`, around `children`. */
export function Frame({ children }: { readonly children: ReactNode }) {
  return (
    <main className="frame">
      <h1 className="title">orbit</h1>
      {children}
    </main>
  );
}
