import {
  BANNER_TONES,
  type Banner,
  type BannerKind,
  type BannerTone,
  MAKE_ACTIVE_LABEL,
} from "../view/banners";
import { TRY_AGAIN_LABEL } from "../view/storage";

/** The class suffix each tone draws a banner with. */
const TONE_CLASSES: Readonly<Record<BannerTone, string>> = {
  warn: " warn",
  error: " error",
  plain: "",
};

/** The path of each banner's icon, in a 24 by 24 box. */
const ICONS: Readonly<Record<BannerKind, string>> = {
  link: "M4 12a8 8 0 0 1 14-5.3M20 12a8 8 0 0 1-14 5.3M18 3v4h-4M6 21v-4h4",
  halt: "M12 3l10 18H2zM12 10v5M12 18v.01",
  viewing: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  paused: "M9 5v14M15 5v14",
};

/**
 * The `banners` over the composer, each a strip with an icon and its words: the link's says so
 * as a status, the storage halt's Try again calls `onRetry`, and the read-only view's Make
 * active calls `onActivate`.
 */
export function Banners({
  banners,
  onRetry,
  onActivate,
}: {
  readonly banners: readonly Banner[];
  readonly onRetry: () => void;
  readonly onActivate: () => void;
}) {
  const actions: Partial<Record<BannerKind, { label: string; run: () => void }>> = {
    halt: { label: TRY_AGAIN_LABEL, run: onRetry },
    viewing: { label: MAKE_ACTIVE_LABEL, run: onActivate },
  };
  return banners.map(({ kind, text }) => {
    const action = actions[kind];
    return (
      <div
        key={kind}
        className={`banner ${kind}${TONE_CLASSES[BANNER_TONES[kind]]}`}
        role={kind === "link" ? "status" : undefined}
      >
        <svg className="ico" viewBox="0 0 24 24" aria-hidden="true">
          <path d={ICONS[kind]} />
        </svg>
        <span className="banner-text">{text}</span>
        {action === undefined ? null : (
          <button type="button" className="btn btn-sm" onClick={action.run}>
            {action.label}
          </button>
        )}
      </div>
    );
  });
}
