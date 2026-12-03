import { memo, useRef } from "react";
import gsap from "gsap";
import { useGSAP } from "@gsap/react";

gsap.registerPlugin(useGSAP);

/**
 * Low-key ambient Home backdrop powered by GSAP 3 + useGSAP:
 * - Soft breathing Pfizer Cobalt & Teal radial gradient washes
 * - Radial-masked architectural hairline grid with subtle intersection ticks
 * - Smoothly traveling gradient light-trails tipped with crisp minimalist arrows
 * - 100% GPU transforms/opacity, pointer-events: none, respects prefers-reduced-motion
 */
export const HomeAmbientBackdrop = memo(function HomeAmbientBackdrop({
  subtle = false,
}: {
  subtle?: boolean;
}) {
  const rootRef = useRef<HTMLDivElement>(null);

  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      mm.add("(prefers-reduced-motion: no-preference)", () => {
        // 1. Soft slow-breathing gradient mesh orbs
        gsap.to(".amb-orb-cobalt", {
          x: 56,
          y: -28,
          scale: 1.09,
          duration: 14,
          ease: "sine.inOut",
          repeat: -1,
          yoyo: true,
        });
        gsap.to(".amb-orb-teal", {
          x: -52,
          y: 34,
          scale: 1.12,
          duration: 17,
          ease: "sine.inOut",
          repeat: -1,
          yoyo: true,
        });
        gsap.to(".amb-orb-sky", {
          x: 28,
          y: 26,
          scale: 1.06,
          duration: 12,
          ease: "sine.inOut",
          repeat: -1,
          yoyo: true,
        });

        // 2. Smooth horizontal traveling gradient arrows along grid lines
        const hConfigs = [
          { sel: ".amb-arrow-h1", fromX: -220, toX: 1580, dur: 9.5, delay: 0 },
          { sel: ".amb-arrow-h2", fromX: 1580, toX: -220, dur: 11.2, delay: 2.6 },
          { sel: ".amb-arrow-h3", fromX: -220, toX: 1580, dur: 10.4, delay: 5.1 },
          { sel: ".amb-arrow-h4", fromX: 1580, toX: -220, dur: 12.0, delay: 1.3 },
        ];
        hConfigs.forEach(({ sel, fromX, toX, dur, delay }) => {
          const tl = gsap.timeline({ repeat: -1, repeatDelay: 1.6, delay });
          tl.fromTo(
            sel,
            { x: fromX, opacity: 0 },
            { x: fromX + (toX - fromX) * 0.14, opacity: 0.72, duration: dur * 0.14, ease: "power1.in" },
          )
            .to(sel, {
              x: fromX + (toX - fromX) * 0.86,
              opacity: 0.72,
              duration: dur * 0.72,
              ease: "none",
            })
            .to(sel, {
              x: toX,
              opacity: 0,
              duration: dur * 0.14,
              ease: "power1.out",
            });
        });

        // 3. Smooth vertical traveling gradient arrows on outer grid tracks
        const vConfigs = [
          { sel: ".amb-arrow-v1", fromY: -180, toY: 960, dur: 8.6, delay: 0.8 },
          { sel: ".amb-arrow-v2", fromY: 960, toY: -180, dur: 9.8, delay: 3.4 },
          { sel: ".amb-arrow-v3", fromY: -180, toY: 960, dur: 10.2, delay: 2.1 },
          { sel: ".amb-arrow-v4", fromY: 960, toY: -180, dur: 9.1, delay: 5.0 },
        ];
        vConfigs.forEach(({ sel, fromY, toY, dur, delay }) => {
          const tl = gsap.timeline({ repeat: -1, repeatDelay: 2.2, delay });
          tl.fromTo(
            sel,
            { y: fromY, opacity: 0 },
            { y: fromY + (toY - fromY) * 0.16, opacity: 0.62, duration: dur * 0.16, ease: "power1.in" },
          )
            .to(sel, {
              y: fromY + (toY - fromY) * 0.84,
              opacity: 0.62,
              duration: dur * 0.68,
              ease: "none",
            })
            .to(sel, {
              y: toY,
              opacity: 0,
              duration: dur * 0.16,
              ease: "power1.out",
            });
        });

        // 4. Whisper-soft intersection node pulses
        gsap.utils.toArray<SVGCircleElement>(".amb-node").forEach((node, idx) => {
          gsap.fromTo(
            node,
            { scale: 0.75, opacity: 0.16, transformOrigin: "center" },
            {
              scale: 1.55,
              opacity: 0.52,
              duration: 2.6 + (idx % 3) * 0.7,
              delay: idx * 0.65,
              ease: "sine.inOut",
              repeat: -1,
              yoyo: true,
              transformOrigin: "center",
            },
          );
        });
      });
    },
    { scope: rootRef },
  );

  return (
    <div
      ref={rootRef}
      className={`home-ambient${subtle ? " is-subtle" : ""}`}
      aria-hidden="true"
    >
      {/* Soft breathing Pfizer Cobalt & Teal ambient mesh orbs */}
      <div className="amb-orb amb-orb-cobalt" />
      <div className="amb-orb amb-orb-teal" />
      <div className="amb-orb amb-orb-sky" />

      {/* Architectural hairline gradient grid + traveling arrow signals */}
      <svg
        className="home-ambient-svg"
        viewBox="0 0 1440 860"
        preserveAspectRatio="xMidYMid slice"
        fill="none"
      >
        <defs>
          <pattern id="optGrid" width="72" height="72" patternUnits="userSpaceOnUse">
            <path
              d="M 72 0 L 0 0 0 72"
              stroke="#0000c9"
              strokeOpacity="0.065"
              strokeWidth="1"
            />
            <circle cx="0" cy="0" r="1.25" fill="#0000c9" fillOpacity="0.12" />
          </pattern>

          <linearGradient id="beamRight" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#0000c9" stopOpacity="0" />
            <stop offset="65%" stopColor="#0000c9" stopOpacity="0.34" />
            <stop offset="100%" stopColor="#0fbcb0" stopOpacity="0.82" />
          </linearGradient>

          <linearGradient id="beamLeft" x1="1" y1="0" x2="0" y2="0">
            <stop offset="0%" stopColor="#0fbcb0" stopOpacity="0" />
            <stop offset="62%" stopColor="#0068d1" stopOpacity="0.34" />
            <stop offset="100%" stopColor="#0000c9" stopOpacity="0.78" />
          </linearGradient>

          <linearGradient id="beamDown" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#0000c9" stopOpacity="0" />
            <stop offset="65%" stopColor="#0068d1" stopOpacity="0.3" />
            <stop offset="100%" stopColor="#0fbcb0" stopOpacity="0.75" />
          </linearGradient>

          <linearGradient id="beamUp" x1="0" y1="1" x2="0" y2="0">
            <stop offset="0%" stopColor="#0fbcb0" stopOpacity="0" />
            <stop offset="65%" stopColor="#0000c9" stopOpacity="0.28" />
            <stop offset="100%" stopColor="#0068d1" stopOpacity="0.72" />
          </linearGradient>

          <radialGradient id="gridFade" cx="50%" cy="46%" r="58%">
            <stop offset="0%" stopColor="#ffffff" stopOpacity="0.92" />
            <stop offset="56%" stopColor="#ffffff" stopOpacity="0.62" />
            <stop offset="100%" stopColor="#ffffff" stopOpacity="0" />
          </radialGradient>

          <mask id="optGridMask">
            <rect width="1440" height="860" fill="url(#gridFade)" />
          </mask>
        </defs>

        <g mask="url(#optGridMask)">
          {/* Base hairline blueprint grid */}
          <rect width="1440" height="860" fill="url(#optGrid)" />

          {/* Subtle horizontal traveling trails + minimalist arrow tips */}
          <g className="amb-arrow amb-arrow-h1" transform="translate(0, 144)">
            <rect x="0" y="-1" width="168" height="2" rx="1" fill="url(#beamRight)" />
            <path
              d="M 164 -4.5 L 171 0 L 164 4.5"
              stroke="#0fbcb0"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </g>

          <g className="amb-arrow amb-arrow-h2" transform="translate(0, 288)">
            <rect x="7" y="-1" width="150" height="2" rx="1" fill="url(#beamLeft)" />
            <path
              d="M 11 -4.5 L 4 0 L 11 4.5"
              stroke="#0000c9"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </g>

          <g className="amb-arrow amb-arrow-h3" transform="translate(0, 576)">
            <rect x="0" y="-1" width="184" height="2" rx="1" fill="url(#beamRight)" />
            <path
              d="M 180 -4.5 L 187 0 L 180 4.5"
              stroke="#0fbcb0"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </g>

          <g className="amb-arrow amb-arrow-h4" transform="translate(0, 720)">
            <rect x="7" y="-1" width="140" height="2" rx="1" fill="url(#beamLeft)" />
            <path
              d="M 11 -4.5 L 4 0 L 11 4.5"
              stroke="#0000c9"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </g>

          {/* Subtle vertical traveling trails + arrow tips flanking the hero */}
          <g className="amb-arrow amb-arrow-v1" transform="translate(216, 0)">
            <rect x="-1" y="0" width="2" height="126" rx="1" fill="url(#beamDown)" />
            <path
              d="M -4.2 122 L 0 129 L 4.2 122"
              stroke="#0fbcb0"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </g>

          <g className="amb-arrow amb-arrow-v2" transform="translate(360, 0)">
            <rect x="-1" y="7" width="2" height="110" rx="1" fill="url(#beamUp)" />
            <path
              d="M -4.2 11 L 0 4 L 4.2 11"
              stroke="#0000c9"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </g>

          <g className="amb-arrow amb-arrow-v3" transform="translate(1080, 0)">
            <rect x="-1" y="0" width="2" height="120" rx="1" fill="url(#beamDown)" />
            <path
              d="M -4.2 116 L 0 123 L 4.2 116"
              stroke="#0fbcb0"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </g>

          <g className="amb-arrow amb-arrow-v4" transform="translate(1224, 0)">
            <rect x="-1" y="7" width="2" height="128" rx="1" fill="url(#beamUp)" />
            <path
              d="M -4.2 11 L 0 4 L 4.2 11"
              stroke="#0000c9"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </g>

          {/* Subtle pulsing grid intersection markers */}
          <circle className="amb-node" cx="216" cy="144" r="3" fill="#0000c9" />
          <circle className="amb-node" cx="360" cy="288" r="2.6" fill="#0fbcb0" />
          <circle className="amb-node" cx="1080" cy="144" r="2.8" fill="#0fbcb0" />
          <circle className="amb-node" cx="1224" cy="288" r="3" fill="#0000c9" />
          <circle className="amb-node" cx="216" cy="576" r="2.8" fill="#0fbcb0" />
          <circle className="amb-node" cx="360" cy="720" r="2.5" fill="#0000c9" />
          <circle className="amb-node" cx="1080" cy="576" r="3" fill="#0000c9" />
          <circle className="amb-node" cx="1224" cy="720" r="2.6" fill="#0fbcb0" />
        </g>
      </svg>
    </div>
  );
});
