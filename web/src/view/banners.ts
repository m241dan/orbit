export type BannerKind = "link" | "halt" | "viewing" | "paused";

export interface Banner {
  readonly kind: BannerKind;
  readonly text: string;
}

export const BANNER_ORDER: readonly BannerKind[] = ["link", "halt", "viewing", "paused"];

export type BannerTone = "warn" | "error" | "plain";

export const BANNER_TONES: Readonly<Record<BannerKind, BannerTone>> = {
  link: "warn",
  halt: "error",
  viewing: "plain",
  paused: "warn",
};

export const MAKE_ACTIVE_LABEL = "Make active";

export function listBanners(texts: Readonly<Record<BannerKind, string | null>>): Banner[] {
  return BANNER_ORDER.flatMap((kind) => {
    const text = texts[kind];
    return text === null ? [] : [{ kind, text }];
  });
}

export const DISCONNECTED_NOTE = "Disconnected from the control plane.";
