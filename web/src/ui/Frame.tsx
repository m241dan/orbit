import type { ReactNode } from "react";
import type { NavMode } from "../state/navRail";
import { BRAND_NAME, MENU_LABEL } from "../view/topBar";
import { Icon } from "./Icon";

/** The id of the nav, which the menu button opens as a drawer on a narrow window. */
export const NAV_ID = "nav";

/**
 * Whether the window is narrow, the nav a drawer, and whether that drawer is open, and what
 * toggles and closes it.
 */
export interface NavDrawer {
  readonly narrow: boolean;
  readonly open: boolean;
  readonly onToggle: () => void;
  readonly onClose: () => void;
}

/**
 * The page's three columns: `nav` on the left, `children` in the centre, under `top`, the top bar,
 * while there is one, which holds the menu button opening the nav as a drawer while `drawer` says
 * the window is narrow, else under that button alone, with `page` filling the centre over them
 * while there is one, and `panel` on the right, while there is one; a click beside the open drawer
 * closes it. The nav shows in `navMode`, a rail of icons, its column narrowed, while it's `rail`.
 */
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

/** Whether the nav's `drawer` is open: while the window is narrow, the nav a drawer. */
function isDrawerOpen(drawer: NavDrawer): boolean {
  return drawer.narrow && drawer.open;
}

/** The scrim beside the nav's `drawer`, while it's open, closing it on a click. */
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

/** The menu button alone at the centre's top, while there's no top bar to hold it. */
function CentreTop({ drawer }: { readonly drawer: NavDrawer }) {
  return (
    <div className="centre-top">
      <MenuButton drawer={drawer} />
    </div>
  );
}

/** The menu button, toggling the nav's `drawer`. */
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

/** A page alone, without the columns: the brand over `children`, centred. */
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

/** Orbit's logo and name. */
export function Brand() {
  return (
    <h1 className="brand">
      <span className="logo" aria-hidden="true" />
      {BRAND_NAME}
    </h1>
  );
}
