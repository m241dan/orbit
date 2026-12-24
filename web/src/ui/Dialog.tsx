import {
  type HTMLAttributes,
  type ReactNode,
  type RefObject,
  useCallback,
  useEffect,
  useId,
  useRef,
} from "react";

type DialogHandlers = Pick<HTMLAttributes<HTMLElement>, "onKeyDown" | "onDragOver" | "onDrop">;

/**
 * Named by the title its children give the id they're handed, or by `label`. One that focuses
 * itself takes the focus as it opens, after its children's own effects. Framed as a page, it's
 * its own element with only its own classes, over no overlay.
 */
export function Dialog({
  children,
  className,
  frame = "overlay",
  tag = "div",
  overlay,
  role = "dialog",
  label,
  focusing = "none",
  ref,
  ...handlers
}: {
  readonly children: (titleId: string) => ReactNode;
  readonly className?: string;
  readonly frame?: "overlay" | "page";
  readonly tag?: "div" | "section";
  readonly overlay?: "switching";
  readonly role?: "dialog" | "alertdialog";
  readonly label?: string;
  readonly focusing?: "self" | "none";
  readonly ref?: RefObject<HTMLElement | null>;
} & DialogHandlers) {
  const titleId = useId();
  const own = useRef<HTMLElement>(null);
  const dialog = ref ?? own;
  const attach = useCallback(
    (element: HTMLElement | null) => {
      dialog.current = element;
    },
    [dialog],
  );
  useEffect(() => {
    if (focusing === "self") {
      dialog.current?.focus();
    }
  }, [focusing, dialog]);
  const Element = tag;
  const element = (
    <Element
      className={frame === "page" ? className : joinClasses("dialog", className)}
      role={role}
      aria-modal="true"
      aria-labelledby={label === undefined ? titleId : undefined}
      aria-label={label}
      tabIndex={focusing === "self" ? -1 : undefined}
      ref={attach}
      {...handlers}
    >
      {children(titleId)}
    </Element>
  );
  return frame === "page" ? (
    element
  ) : (
    <div className={joinClasses("overlay", overlay)}>{element}</div>
  );
}

function joinClasses(base: string, extra: string | undefined): string {
  return extra === undefined ? base : `${base} ${extra}`;
}
