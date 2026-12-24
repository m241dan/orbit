import {
  type HTMLAttributes,
  type ReactNode,
  type RefObject,
  useEffect,
  useId,
  useRef,
} from "react";

type DialogHandlers = Pick<HTMLAttributes<HTMLDivElement>, "onKeyDown" | "onDragOver" | "onDrop">;

/**
 * Named by the title its children give the id they're handed, or by `label`. One that focuses
 * itself takes the focus as it opens, after its children's own effects.
 */
export function Dialog({
  children,
  className,
  overlay,
  role = "dialog",
  label,
  focusing = "none",
  ref,
  ...handlers
}: {
  readonly children: (titleId: string) => ReactNode;
  readonly className?: string;
  readonly overlay?: "switching";
  readonly role?: "dialog" | "alertdialog";
  readonly label?: string;
  readonly focusing?: "self" | "none";
  readonly ref?: RefObject<HTMLDivElement | null>;
} & DialogHandlers) {
  const titleId = useId();
  const own = useRef<HTMLDivElement>(null);
  const dialog = ref ?? own;
  useEffect(() => {
    if (focusing === "self") {
      dialog.current?.focus();
    }
  }, [focusing, dialog]);
  return (
    <div className={joinClasses("overlay", overlay)}>
      {/* biome-ignore lint/a11y/useAriaPropsSupportedByRole: the role is dialog or alertdialog, both modal */}
      <div
        className={joinClasses("dialog", className)}
        role={role}
        aria-modal="true"
        aria-labelledby={label === undefined ? titleId : undefined}
        aria-label={label}
        tabIndex={focusing === "self" ? -1 : undefined}
        ref={dialog}
        {...handlers}
      >
        {children(titleId)}
      </div>
    </div>
  );
}

function joinClasses(base: string, extra: string | undefined): string {
  return extra === undefined ? base : `${base} ${extra}`;
}
