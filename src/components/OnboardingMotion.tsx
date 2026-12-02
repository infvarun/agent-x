import { useEffect, useRef, type CSSProperties, type ReactNode } from "react";
import { Icon } from "./Icons";

/** Returns true when the user prefers reduced motion (evaluated lazily, SSR-safe). */
export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Wait long enough for the success celebration to play before navigating away. */
export function celebrationPause(ms = 1250): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, prefersReducedMotion() ? 250 : ms));
}

const STEPS = ["Team", "Application", "Configure"] as const;

/**
 * 3-step onboarding progress rail (Team → Application → Configure).
 * The connector leading into the active step fills smoothly on mount, completed
 * dots pop into a check, and the active dot breathes with a soft halo.
 */
export function OnboardingStepper({ step }: { step: 0 | 1 | 2 }) {
  return (
    <ol className="onboard-stepper" aria-label="Workspace setup progress">
      {STEPS.map((label, i) => {
        const state = i < step ? "done" : i === step ? "active" : "todo";
        return (
          <li key={label} className={`onboard-step is-${state}`} aria-current={state === "active" ? "step" : undefined}>
            {i > 0 ? (
              <span className="onboard-step-line" aria-hidden="true">
                <span
                  className={`onboard-step-fill${i <= step ? " is-filled" : ""}${i === step ? " is-animating" : ""}`}
                />
              </span>
            ) : null}
            <span className="onboard-step-dot" aria-hidden="true">
              {state === "done" ? <Icon name="check" size={12} /> : <span>{i + 1}</span>}
            </span>
            <span className="onboard-step-label">{label}</span>
          </li>
        );
      })}
    </ol>
  );
}

/**
 * Smooth height expand/collapse using the CSS grid `0fr → 1fr` technique so content
 * can animate both open AND closed (no abrupt unmounts). Collapsed content is `inert`
 * so it can't receive focus or be read by assistive tech.
 */
export function Collapse({
  open,
  children,
  focusSelector = "input, select, textarea",
}: {
  open: boolean;
  children: ReactNode;
  focusSelector?: string;
}) {
  const innerRef = useRef<HTMLDivElement>(null);
  const wasOpen = useRef(open);

  useEffect(() => {
    if (open && !wasOpen.current) {
      // Focus the first field once the panel has begun expanding (avoids scroll jumps)
      const t = window.setTimeout(() => {
        innerRef.current?.querySelector<HTMLElement>(focusSelector)?.focus({ preventScroll: true });
      }, prefersReducedMotion() ? 0 : 220);
      wasOpen.current = open;
      return () => window.clearTimeout(t);
    }
    wasOpen.current = open;
  }, [open, focusSelector]);

  return (
    <div className={`onboard-collapse${open ? " is-open" : ""}`}>
      <div ref={innerRef} className="onboard-collapse-inner" inert={!open}>
        <div className="onboard-collapse-body">{children}</div>
      </div>
    </div>
  );
}

/** Stagger helper: returns the inline CSS variable consumed by `.stagger-item`. */
export function staggerStyle(index: number, extra?: CSSProperties): CSSProperties {
  return { ...(extra ?? {}), ["--i" as string]: Math.min(index, 10) } as CSSProperties;
}

const PARTICLE_COLORS = ["var(--pfizer)", "var(--yellow)", "var(--teal)", "var(--coral)", "var(--pfizer-bright)", "var(--success)"];

/**
 * Full-canvas success celebration: drawn check mark, expanding halo rings, a burst of
 * Miro sticky-note confetti and (optionally) an animated Team ⟶ App link line.
 */
export function SuccessCelebration({
  title,
  subtitle,
  link,
}: {
  title: string;
  subtitle?: string;
  link?: { from: string; to: string };
}) {
  return (
    <div className="onboard-success" role="status" aria-live="polite">
      <div className="onboard-success-orb">
        <span className="onboard-success-ring" />
        <span className="onboard-success-ring is-late" />
        {Array.from({ length: 14 }, (_, i) => (
          <span
            key={i}
            className="onboard-confetti"
            style={
              {
                "--a": `${(360 / 14) * i + (i % 2 ? 9 : 0)}deg`,
                "--d": `${62 + (i % 3) * 16}px`,
                "--c": PARTICLE_COLORS[i % PARTICLE_COLORS.length],
                "--delay": `${120 + (i % 4) * 30}ms`,
              } as CSSProperties
            }
          />
        ))}
        <svg className="onboard-success-check" viewBox="0 0 64 64" width="64" height="64" aria-hidden="true">
          <circle className="onboard-check-circle" cx="32" cy="32" r="29" />
          <path className="onboard-check-path" d="M19 33.5 L28 42 L45 23" />
        </svg>
      </div>

      {link ? (
        <div className="onboard-success-link" aria-hidden="true">
          <span className="onboard-link-chip">
            <Icon name="team" size={13} /> {link.from}
          </span>
          <span className="onboard-link-line">
            <span className="onboard-link-pulse" />
          </span>
          <span className="onboard-link-chip is-target">
            <Icon name="app" size={13} /> {link.to}
          </span>
        </div>
      ) : null}

      <strong className="onboard-success-title">{title}</strong>
      {subtitle ? <small className="onboard-success-subtitle">{subtitle}</small> : null}
    </div>
  );
}
