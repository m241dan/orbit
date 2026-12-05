import "./theme.css";

/** The page frame, in the dark theme, while the app connects to the control plane. */
export function App() {
  return (
    <main className="frame">
      <h1 className="title">orbit</h1>
      <p className="status">Connecting…</p>
    </main>
  );
}
