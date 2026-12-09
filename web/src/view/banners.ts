/**
 * The banners over the composer: the strips saying the link is down, the session halted because
 * storage failed, the session's viewed read-only, and its run is paused, in that order.
 */

/** What a banner says: the link down, the storage halt, a read-only view, or a usage pause. */
export type BannerKind = "link" | "halt" | "viewing" | "paused";

/** A banner over the composer: what it's of, `kind`, and its words, `text`. */
export interface Banner {
  readonly kind: BannerKind;
  readonly text: string;
}

/** The order banners show in when several apply, the most pressing first. */
export const BANNER_ORDER: readonly BannerKind[] = ["link", "halt", "viewing", "paused"];

/** How a banner is drawn: amber for a warning, red for an error, or plain. */
export type BannerTone = "warn" | "error" | "plain";

/** The tone each banner is drawn in: the link down and the pause warn, the halt is an error. */
export const BANNER_TONES: Readonly<Record<BannerKind, BannerTone>> = {
  link: "warn",
  halt: "error",
  viewing: "plain",
  paused: "warn",
};

/** The label of the read-only banner's button, offering to make the session the active one. */
export const MAKE_ACTIVE_LABEL = "Make active";

/** The banners for the words `texts` gives each kind, in `BANNER_ORDER`, leaving out those with none. */
export function listBanners(texts: Readonly<Record<BannerKind, string | null>>): Banner[] {
  return BANNER_ORDER.flatMap((kind) => {
    const text = texts[kind];
    return text === null ? [] : [{ kind, text }];
  });
}

/** What the page shown once the user disconnected says. */
export const DISCONNECTED_NOTE = "Disconnected from the control plane.";
