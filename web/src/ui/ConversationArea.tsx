import { type ReactNode, useLayoutEffect, useRef, useState } from "react";
import { fitDetail, type PaneFit } from "../view/detail";
import { measureLineHeight } from "./scrolling";

/**
 * The area the conversation and its detail pane share, measured as it's resized, telling
 * `children` where the pane fits: covering the conversation while the pane's `open` and the area
 * holds fewer than 20 of its lines, else below it. Before it's measured, or in a browser that
 * can't watch its size, the pane sits below.
 */
export function ConversationArea({
  open,
  children,
}: {
  readonly open: boolean;
  readonly children: (fit: PaneFit) => ReactNode;
}) {
  const area = useRef<HTMLDivElement>(null);
  const [measured, setMeasured] = useState<PaneFit>("below");
  useLayoutEffect(() => {
    if (typeof ResizeObserver === "undefined") {
      return;
    }
    // A layout effect runs once the area is rendered, so its ref is set.
    const shown = area.current as HTMLDivElement;
    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        setMeasured(fitDetail(entry.contentRect.height, measureLineHeight(shown)));
      }
    });
    observer.observe(shown);
    return () => observer.disconnect();
  }, []);
  return (
    <div className="conversation-area" ref={area}>
      {children(open ? measured : "below")}
    </div>
  );
}
