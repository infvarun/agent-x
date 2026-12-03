import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

export interface ResizableSidebarOptions {
  storageKey: string;
  defaultWidth: number;
  minWidth?: number;
  maxWidth?: number;
  /** Maximum fraction of viewport width the right sidebar may occupy (default 0.62). */
  maxViewportRatio?: number;
  /** Minimum width preserved for the left main pane (default 340). */
  minLeftWidth?: number;
}

function clampWidth(
  candidate: number,
  minWidth: number,
  maxWidth: number,
  maxViewportRatio: number,
  minLeftWidth: number,
): number {
  const vw = typeof window !== "undefined" ? window.innerWidth : 1440;
  const dynamicMax = Math.max(
    minWidth,
    Math.min(maxWidth, Math.floor(vw * maxViewportRatio), vw - minLeftWidth),
  );
  return Math.round(Math.max(minWidth, Math.min(dynamicMax, candidate)));
}

export function useResizableSidebar({
  storageKey,
  defaultWidth,
  minWidth = 300,
  maxWidth = 760,
  maxViewportRatio = 0.62,
  minLeftWidth = 340,
}: ResizableSidebarOptions) {
  const [width, setWidth] = useState<number>(() => {
    try {
      const saved = window.localStorage.getItem(storageKey);
      if (saved) {
        const parsed = Number(saved);
        if (Number.isFinite(parsed) && parsed > 0) {
          return clampWidth(parsed, minWidth, maxWidth, maxViewportRatio, minLeftWidth);
        }
      }
    } catch {
      // ignore storage errors
    }
    return clampWidth(defaultWidth, minWidth, maxWidth, maxViewportRatio, minLeftWidth);
  });

  const [dragging, setDragging] = useState(false);
  const widthRef = useRef(width);
  widthRef.current = width;

  const commitWidth = useCallback(
    (next: number) => {
      const clamped = clampWidth(next, minWidth, maxWidth, maxViewportRatio, minLeftWidth);
      setWidth(clamped);
      try {
        window.localStorage.setItem(storageKey, String(clamped));
      } catch {
        // ignore storage errors
      }
      return clamped;
    },
    [storageKey, minWidth, maxWidth, maxViewportRatio, minLeftWidth],
  );

  const resetWidth = useCallback(() => {
    commitWidth(defaultWidth);
  }, [commitWidth, defaultWidth]);

  // Keep width safely inside viewport if browser window shrinks
  useEffect(() => {
    const onResize = () => {
      setWidth((prev) => clampWidth(prev, minWidth, maxWidth, maxViewportRatio, minLeftWidth));
    };
    window.addEventListener("resize", onResize, { passive: true });
    return () => window.removeEventListener("resize", onResize);
  }, [minWidth, maxWidth, maxViewportRatio, minLeftWidth]);

  useEffect(() => {
    if (!dragging) return;
    document.body.classList.add("is-resizing-pane");
    return () => {
      document.body.classList.remove("is-resizing-pane");
    };
  }, [dragging]);

  return {
    width,
    dragging,
    setDragging,
    widthRef,
    commitWidth,
    resetWidth,
    minWidth,
    maxWidth,
  };
}

/**
 * Sleek VS Code / Linear vertical resize divider placed directly to the left of a right-docked
 * Copilot sidebar. Supports:
 * - Mouse drag & MacBook trackpad press/tap-drag (pointer capture, 60fps, zero iframe loss)
 * - Two-finger horizontal trackpad scroll directly on the divider bar
 * - Keyboard Left/Right arrow resizing (Shift for 48px steps)
 * - Double-click to reset to default width
 */
export function SidebarResizeHandle({
  label = "Resize Copilot sidebar",
  width,
  dragging,
  setDragging,
  widthRef,
  commitWidth,
  resetWidth,
  minWidth,
  maxWidth,
}: {
  label?: string;
  width: number;
  dragging: boolean;
  setDragging: (v: boolean) => void;
  widthRef: React.MutableRefObject<number>;
  commitWidth: (next: number) => number;
  resetWidth: () => void;
  minWidth: number;
  maxWidth: number;
}) {
  const handleRef = useRef<HTMLDivElement>(null);
  const dragStart = useRef<{ x: number; w: number } | null>(null);

  // Support two-finger horizontal trackpad scroll directly over the handle
  useEffect(() => {
    const el = handleRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (Math.abs(e.deltaX) > Math.abs(e.deltaY) && Math.abs(e.deltaX) > 0.5) {
        e.preventDefault();
        // Swiping left (deltaX > 0 on natural scroll or < 0) adjusts width smoothly
        commitWidth(widthRef.current - e.deltaX * 0.85);
      }
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [commitWidth, widthRef]);

  function onPointerDown(e: PointerEvent<HTMLDivElement>) {
    if (e.button !== 0 && e.pointerType === "mouse") return;
    e.preventDefault();
    dragStart.current = { x: e.clientX, w: widthRef.current };
    setDragging(true);
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // ignore
    }
  }

  function onPointerMove(e: PointerEvent<HTMLDivElement>) {
    if (!dragStart.current) return;
    const delta = dragStart.current.x - e.clientX;
    commitWidth(dragStart.current.w + delta);
  }

  function endDrag(e: PointerEvent<HTMLDivElement>) {
    if (!dragStart.current) return;
    dragStart.current = null;
    setDragging(false);
    try {
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    } catch {
      // ignore
    }
  }

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const step = e.shiftKey ? 48 : 20;
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      commitWidth(widthRef.current + step);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      commitWidth(widthRef.current - step);
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      resetWidth();
    }
  }

  return (
    <div
      ref={handleRef}
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuemin={minWidth}
      aria-valuemax={maxWidth}
      aria-valuenow={width}
      tabIndex={0}
      title="Drag or swipe horizontally to resize · Double-click to reset"
      className={`sidebar-resize-handle${dragging ? " is-dragging" : ""}`}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
      onDoubleClick={resetWidth}
      onKeyDown={onKeyDown}
    >
      <span className="sidebar-resize-grip" aria-hidden="true" />
    </div>
  );
}
