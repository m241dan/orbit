import {
  BANNER_TONES,
  type Banner,
  type BannerKind,
  type BannerTone,
  MAKE_ACTIVE_LABEL,
} from "../view/banners";
import { TRY_AGAIN_LABEL } from "../view/storage";
import { Icon, type IconName } from "./Icon";

const TONE_CLASSES: Readonly<Record<BannerTone, string>> = {
  warn: " warn",
  error: " error",
  plain: "",
};

const ICONS: Readonly<Record<BannerKind, IconName>> = {
  link: "LINK",
  halt: "WARNING",
  viewing: "EYE",
  paused: "PAUSE",
};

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
        <Icon name={ICONS[kind]} />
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
