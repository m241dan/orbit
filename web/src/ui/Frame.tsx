import type { ReactNode } from "react";
import type { NavMode } from "../state/navRail";
import { BRAND_NAME, MENU_LABEL } from "../view/topBar";
import { Icon } from "./Icon";

export const NAV_ID = "nav";

export interface NavDrawer {
  readonly narrow: boolean;
  readonly open: boolean;
  readonly onToggle: () => void;
  readonly onClose: () => void;
}

export function Frame({
  nav,
  navMode,
  top,
  page = null,
  panel,
  drawer,
  children,
}: {
  readonly nav: ReactNode;
  readonly navMode: NavMode;
  readonly top: ReactNode | null;
  readonly page?: ReactNode | null;
  readonly panel: ReactNode | null;
  readonly drawer: NavDrawer;
  readonly children: ReactNode;
}) {
  return (
    <div
      className="app"
      data-panel={panel === null ? "closed" : "open"}
      data-nav={isDrawerOpen(drawer) ? "open" : "closed"}
      data-nav-mode={navMode}
    >
      {nav}
      <Scrim drawer={drawer} />
      <main className="main">
        {top ?? (drawer.narrow ? <CentreTop drawer={drawer} /> : null)}
        {children}
        {page}
      </main>
      {panel}
    </div>
  );
}

function isDrawerOpen(drawer: NavDrawer): boolean {
  return drawer.narrow && drawer.open;
}

function Scrim({ drawer }: { readonly drawer: NavDrawer }) {
  if (!isDrawerOpen(drawer)) {
    return null;
  }
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: the scrim is the mouse's; the menu button closes the drawer by key.
    // biome-ignore lint/a11y/useKeyWithClickEvents: the menu button closes the drawer by key.
    <div className="scrim" onClick={drawer.onClose} />
  );
}

function CentreTop({ drawer }: { readonly drawer: NavDrawer }) {
  return (
    <div className="centre-top">
      <MenuButton drawer={drawer} />
    </div>
  );
}

export function MenuButton({ drawer }: { readonly drawer: NavDrawer }) {
  return (
    <button
      type="button"
      className="btn btn-ghost btn-icon"
      aria-label={MENU_LABEL}
      aria-controls={NAV_ID}
      aria-expanded={drawer.open}
      onClick={drawer.onToggle}
    >
      <Icon name="MENU" />
    </button>
  );
}

export function LonePage({ children }: { readonly children: ReactNode }) {
  return (
    <main className="lone">
      <div className="nav-brand">
        <Brand />
      </div>
      {children}
    </main>
  );
}

export function Brand() {
  return (
    <h1 className="brand">
      <span className="logo" aria-hidden="true" />
      {BRAND_NAME}
    </h1>
  );
}
