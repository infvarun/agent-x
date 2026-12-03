import { memo, useEffect, useId, useRef, useState } from "react";
import gsap from "gsap";
import { useGSAP } from "@gsap/react";
import { getMascotSignal, subscribeMascot, type MascotMood } from "../lib/mascotBus";

gsap.registerPlugin(useGSAP);

/**
 * Living 3D-shaded Prime bear-bot mascot (faithful to `public/prime-mascot.png`)
 * powered by GSAP 3 + `@gsap/react` (`useGSAP`, `gsap.quickTo`, `gsap.matchMedia`):
 *
 * - idle    : glossy white/cobalt bear-bot, gentle bob, natural blink, soft pointer glance
 * - reading : leans slightly forward and smoothly tracks typing caret left -> right
 * - working : swivels sideways (3/4 profile) typing rapidly on a glowing Pfizer laptop
 * - happy   : brief joyful hop & smiling crescent eyes when a response completes
 */
export const InteractiveMascot = memo(function InteractiveMascot({
  size = 46,
  reactive = true,
}: {
  size?: number;
  reactive?: boolean;
}) {
  const uid = useId().replace(/:/g, "");
  const rootRef = useRef<HTMLSpanElement>(null);
  const frontHeadRef = useRef<SVGGElement>(null);
  const frontEyesRef = useRef<SVGGElement>(null);
  const frontBlinkRef = useRef<SVGGElement>(null);
  const frontMouthRef = useRef<SVGPathElement>(null);
  const frontGroupRef = useRef<SVGGElement>(null);
  const workGroupRef = useRef<SVGGElement>(null);

  const [mood, setMood] = useState<MascotMood>(() => (reactive ? getMascotSignal().mood : "idle"));

  // QuickTo tweeners for ultra-smooth 60fps eye & head tracking
  const eyeXTo = useRef<gsap.QuickToFunc | null>(null);
  const eyeYTo = useRef<gsap.QuickToFunc | null>(null);
  const headRotTo = useRef<gsap.QuickToFunc | null>(null);
  const headYTo = useRef<gsap.QuickToFunc | null>(null);
  const headXTo = useRef<gsap.QuickToFunc | null>(null);
  const moodRef = useRef<MascotMood>(mood);
  moodRef.current = mood;
  const lastPulseRef = useRef(0);

  // Set up persistent GSAP quickTo functions, idle bob, natural blink, & ambient pointer glance
  useGSAP(
    () => {
      if (frontEyesRef.current) {
        eyeXTo.current = gsap.quickTo(frontEyesRef.current, "x", { duration: 0.22, ease: "power3.out" });
        eyeYTo.current = gsap.quickTo(frontEyesRef.current, "y", { duration: 0.22, ease: "power3.out" });
      }
      if (frontHeadRef.current) {
        headRotTo.current = gsap.quickTo(frontHeadRef.current, "rotation", { duration: 0.34, ease: "power3.out" });
        headYTo.current = gsap.quickTo(frontHeadRef.current, "y", { duration: 0.28, ease: "power3.out" });
        headXTo.current = gsap.quickTo(frontHeadRef.current, "x", { duration: 0.3, ease: "power3.out" });
      }

      const mm = gsap.matchMedia();
      mm.add("(prefers-reduced-motion: no-preference)", () => {
        // Gentle ambient float on outer front wrapper
        gsap.to(".pm-float", {
          y: -2.2,
          duration: 2.2,
          ease: "sine.inOut",
          repeat: -1,
          yoyo: true,
        });

        // Natural double-safe periodic blink
        const blinkTl = gsap.timeline({ repeat: -1, repeatDelay: 3.8 });
        blinkTl
          .to(frontBlinkRef.current, {
            scaleY: 0.08,
            duration: 0.09,
            ease: "power2.in",
            transformOrigin: "50% 50%",
          })
          .to(frontBlinkRef.current, {
            scaleY: 1,
            duration: 0.13,
            ease: "power2.out",
            transformOrigin: "50% 50%",
          });
      });

      // Subtle mouse glance when idle
      if (reactive) {
        const onMove = (e: PointerEvent) => {
          if (moodRef.current !== "idle" || !rootRef.current) return;
          const rect = rootRef.current.getBoundingClientRect();
          const cx = rect.left + rect.width / 2;
          const cy = rect.top + rect.height / 2;
          const dx = Math.max(-1, Math.min(1, (e.clientX - cx) / 420));
          const dy = Math.max(-1, Math.min(1, (e.clientY - cy) / 360));
          eyeXTo.current?.(dx * 3.8);
          eyeYTo.current?.(dy * 2.4);
          headRotTo.current?.(dx * 4.2);
          headXTo.current?.(dx * 1.4);
        };
        window.addEventListener("pointermove", onMove, { passive: true });
        return () => window.removeEventListener("pointermove", onMove);
      }
    },
    { scope: rootRef, dependencies: [reactive] },
  );

  // Subscribe to global reading / working / happy mascot bus
  useEffect(() => {
    if (!reactive) return;
    return subscribeMascot((sig) => {
      setMood(sig.mood);
      if (sig.mood === "reading") {
        // Track typing caret smoothly left -> right as if reading closely
        eyeXTo.current?.(sig.gazeX * 7.6);
        eyeYTo.current?.(sig.gazeY * 4.4);
        headRotTo.current?.(sig.gazeX * 7.8);
        headXTo.current?.(sig.gazeX * 2.4);
        headYTo.current?.(2.6);

        // Attentive micro-bounce on each keystroke
        if (sig.keyPulse !== lastPulseRef.current) {
          lastPulseRef.current = sig.keyPulse;
          if (frontHeadRef.current) {
            gsap.fromTo(
              frontHeadRef.current,
              { scaleY: 1.032, scaleX: 0.98 },
              {
                scaleY: 1,
                scaleX: 1,
                duration: 0.16,
                ease: "power2.out",
                overwrite: "auto",
                transformOrigin: "50% 60%",
              },
            );
          }
        }
      } else if (sig.mood === "idle") {
        eyeXTo.current?.(0);
        eyeYTo.current?.(0);
        headRotTo.current?.(0);
        headXTo.current?.(0);
        headYTo.current?.(0);
      }
    });
  }, [reactive]);

  const isWorking = mood === "working";
  const isHappy = mood === "happy";
  const prevWorkingRef = useRef(isWorking);

  // Pose transitions & calm sideways laptop typing loop — strictly keyed on `isWorking`
  // so idle <-> reading focus/blur transitions NEVER touch or flash the laptop group!
  useGSAP(
    () => {
      const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const wasWorking = prevWorkingRef.current;
      prevWorkingRef.current = isWorking;

      if (isWorking) {
        gsap.set(frontGroupRef.current, { autoAlpha: 0 });
        gsap.fromTo(
          workGroupRef.current,
          { autoAlpha: 0, scale: 0.92, x: 6 },
          {
            autoAlpha: 1,
            scale: 1,
            x: 0,
            duration: reduced ? 0.01 : 0.42,
            ease: "power3.out",
            transformOrigin: "50% 55%",
          },
        );

        if (!reduced) {
          // Calm, smooth, unhurried alternating paw typing on the laptop keyboard
          gsap.to(".pm-paw-left", {
            y: -1.7,
            rotation: -3.8,
            duration: 0.36,
            ease: "sine.inOut",
            repeat: -1,
            yoyo: true,
            transformOrigin: "20% 70%",
          });
          gsap.to(".pm-paw-right", {
            y: -1.8,
            rotation: -4.2,
            duration: 0.36,
            delay: 0.18,
            ease: "sine.inOut",
            repeat: -1,
            yoyo: true,
            transformOrigin: "20% 70%",
          });

          // Relaxed breathing head sway while concentrating
          gsap.to(".pm-work-head", {
            y: 1.1,
            rotation: 1.6,
            duration: 1.55,
            ease: "sine.inOut",
            repeat: -1,
            yoyo: true,
            transformOrigin: "45% 75%",
          });

          // Smooth unhurried reading scan across the laptop screen
          const scanTl = gsap.timeline({ repeat: -1 });
          scanTl
            .to(".pm-work-eyes", { x: 2.1, y: -0.2, duration: 1.15, ease: "sine.inOut" })
            .to(".pm-work-eyes", { x: -0.7, y: 0.5, duration: 0.52, ease: "sine.inOut" })
            .to(".pm-work-eyes", { x: 2.3, y: 0.4, duration: 1.3, ease: "sine.inOut" })
            .to(".pm-work-eyes", { x: -0.8, y: -0.1, duration: 0.48, ease: "sine.inOut" });

          // Soft calm cyan glow breathing onto Prime's visor
          gsap.fromTo(
            ".pm-screen-glow",
            { opacity: 0.36 },
            {
              opacity: 0.66,
              duration: 2.2,
              ease: "sine.inOut",
              repeat: -1,
              yoyo: true,
            },
          );

          // Gentle slow upward drift for tiny data sparks above the screen
          gsap.utils.toArray<SVGElement>(".pm-spark").forEach((sp, i) => {
            gsap.fromTo(
              sp,
              { y: 2, x: 0, opacity: 0, scale: 0.55, transformOrigin: "center" },
              {
                y: -13 - i * 2,
                x: (i - 1) * 3,
                duration: 2.45 + i * 0.35,
                delay: i * 0.85,
                ease: "sine.out",
                repeat: -1,
                repeatDelay: 0.55,
                keyframes: [
                  { opacity: 0, scale: 0.5, duration: 0 },
                  { opacity: 0.72, scale: 0.98, duration: 0.85 },
                  { opacity: 0, scale: 0.68, duration: 1.6 },
                ],
              },
            );
          });
        }
      } else {
        // Strictly keep laptop hidden; only animate front arrival when returning from working
        gsap.set(workGroupRef.current, { autoAlpha: 0 });
        if (wasWorking && !reduced) {
          gsap.fromTo(
            frontGroupRef.current,
            { autoAlpha: 0, scale: 0.92 },
            {
              autoAlpha: 1,
              scale: 1,
              x: 0,
              duration: 0.38,
              ease: "power3.out",
              transformOrigin: "50% 50%",
            },
          );
        } else {
          gsap.set(frontGroupRef.current, { autoAlpha: 1, scale: 1, x: 0 });
        }
      }
    },
    { scope: rootRef, dependencies: [isWorking], revertOnUpdate: true },
  );

  // Brief gentle celebratory nod right after processing completes (never touches laptop group)
  useGSAP(
    () => {
      if (!isHappy) return;
      const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      if (reduced || !frontHeadRef.current) return;
      gsap.fromTo(
        frontHeadRef.current,
        { y: 0, scale: 1 },
        {
          y: -3.5,
          scale: 1.05,
          duration: 0.32,
          ease: "sine.inOut",
          yoyo: true,
          repeat: 1,
          transformOrigin: "50% 50%",
        },
      );
    },
    { scope: rootRef, dependencies: [isHappy] },
  );

  // Subtle widening when working sideways on laptop so the bear-bot + laptop stay crisp & legible
  const stageWidth = isWorking ? Math.round(size * 1.92) : Math.round(size * 1.12);
  const stageHeight = Math.round(size * 1.06);

  // Mouth curve per mood: friendly smile (idle), small focused curious smile (reading), big joyful grin (happy)
  const mouthPath =
    mood === "happy"
      ? "M 50 67 Q 60 77 70 67"
      : mood === "reading"
        ? "M 54 68.5 Q 60 72.5 66 68.5"
        : "M 51.5 67.5 Q 60 74.5 68.5 67.5";

  return (
    <span
      ref={rootRef}
      className={`prime-mascot-stage is-${mood}`}
      data-mascot-mood={mood}
      style={{
        width: stageWidth,
        height: stageHeight,
      }}
      aria-hidden="true"
    >
      <svg
        width={stageWidth}
        height={stageHeight}
        viewBox={isWorking ? "0 0 184 100" : "0 0 120 112"}
        fill="none"
        className="prime-mascot-live-svg"
        style={{ overflow: "visible", display: "block" }}
      >
        <defs>
          {/* Glossy 3D white bear-bot shell gradient */}
          <radialGradient id={`${uid}-shell`} cx="38%" cy="24%" r="74%">
            <stop offset="0%" stopColor="#ffffff" />
            <stop offset="68%" stopColor="#f1f4fb" />
            <stop offset="100%" stopColor="#d3daea" />
          </radialGradient>

          {/* Pfizer Cobalt ear & visor bezel */}
          <linearGradient id={`${uid}-cobalt`} x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stopColor="#2638f5" />
            <stop offset="52%" stopColor="#0000c9" />
            <stop offset="100%" stopColor="#00008d" />
          </linearGradient>

          {/* Deep glossy dark-navy visor screen */}
          <radialGradient id={`${uid}-visor`} cx="42%" cy="26%" r="76%">
            <stop offset="0%" stopColor="#141e5e" />
            <stop offset="52%" stopColor="#070d36" />
            <stop offset="100%" stopColor="#03051c" />
          </radialGradient>

          {/* Specular glass reflection on visor */}
          <linearGradient id={`${uid}-gloss`} x1="15%" y1="0%" x2="65%" y2="100%">
            <stop offset="0%" stopColor="#ffffff" stopOpacity="0.34" />
            <stop offset="45%" stopColor="#9ceeff" stopOpacity="0.06" />
            <stop offset="100%" stopColor="#ffffff" stopOpacity="0" />
          </linearGradient>

          {/* Cyan eye glow */}
          <filter id={`${uid}-glow`} x="-40%" y="-40%" width="180%" height="180%">
            <feGaussianBlur stdDeviation="2.1" result="b" />
            <feMerge>
              <feMergeNode in="b" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>

          {/* Soft laptop screen light cone hitting Prime's visor */}
          <linearGradient id={`${uid}-cone`} x1="100%" y1="50%" x2="0%" y2="40%">
            <stop offset="0%" stopColor="#67e8f9" stopOpacity="0.46" />
            <stop offset="55%" stopColor="#2dd4bf" stopOpacity="0.16" />
            <stop offset="100%" stopColor="#2dd4bf" stopOpacity="0" />
          </linearGradient>

          {/* Laptop metallic base */}
          <linearGradient id={`${uid}-metal`} x1="0%" y1="0%" x2="0%" y2="100%">
            <stop offset="0%" stopColor="#e2e8f0" />
            <stop offset="100%" stopColor="#94a3b8" />
          </linearGradient>

          {/* Soft ground drop shadow */}
          <radialGradient id={`${uid}-shadow`} cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#050038" stopOpacity="0.22" />
            <stop offset="100%" stopColor="#050038" stopOpacity="0" />
          </radialGradient>
        </defs>

        {/* ===================== POSE A: FRONT-FACING (IDLE / READING / HAPPY) ===================== */}
        <g ref={frontGroupRef} style={{ visibility: isWorking ? "hidden" : "visible", opacity: isWorking ? 0 : 1 }}>
          <ellipse cx="60" cy="105" rx="34" ry="4.5" fill={`url(#${uid}-shadow)`} />

          <g className="pm-float">
            <g ref={frontHeadRef} style={{ transformOrigin: "60px 58px" }}>
              {/* Left & Right bear ears */}
              <circle cx="24" cy="26" r="16.5" fill={`url(#${uid}-shell)`} stroke="#cfd6e6" strokeWidth="1" />
              <circle cx="24.8" cy="27" r="10.2" fill={`url(#${uid}-cobalt)`} />

              <circle cx="96" cy="26" r="16.5" fill={`url(#${uid}-shell)`} stroke="#cfd6e6" strokeWidth="1" />
              <circle cx="95.2" cy="27" r="10.2" fill={`url(#${uid}-cobalt)`} />

              {/* Side ear-cup headphones */}
              <rect x="7" y="45" width="9" height="27" rx="4.5" fill={`url(#${uid}-cobalt)`} />
              <rect x="104" y="45" width="9" height="27" rx="4.5" fill={`url(#${uid}-cobalt)`} />

              {/* Main rounded white head shell */}
              <rect
                x="12"
                y="17"
                width="96"
                height="82"
                rx="41"
                fill={`url(#${uid}-shell)`}
                stroke="#d5dceb"
                strokeWidth="1.2"
              />
              {/* Soft upper shell rim highlight */}
              <path
                d="M 32 23 Q 60 15 88 23"
                stroke="#ffffff"
                strokeWidth="2.8"
                strokeLinecap="round"
                opacity="0.9"
              />

              {/* Cobalt visor bezel frame + signature right notch */}
              <rect x="20" y="29" width="80" height="58" rx="28" fill={`url(#${uid}-cobalt)`} />
              <path d="M 96 50 Q 106 58 96 66 Z" fill={`url(#${uid}-cobalt)`} />

              {/* Signature tiny gold 4-point star on right bezel */}
              <path
                d="M 100.3 54.4 L 101.3 57 L 103.9 58 L 101.3 59 L 100.3 61.6 L 99.3 59 L 96.7 58 L 99.3 57 Z"
                fill="#ffd02f"
              />

              {/* Dark glossy navy visor glass */}
              <rect x="25" y="34" width="70" height="48" rx="23" fill={`url(#${uid}-visor)`} />
              {/* Curved specular gloss reflection */}
              <path
                d="M 31 53 C 32 39, 44 36, 62 36 C 72 36, 79 38, 84 42 C 70 43, 47 46, 31 59 Z"
                fill={`url(#${uid}-gloss)`}
              />

              {/* Animated Glowing Cyan Eyes & Smile (clipped inside visor) */}
              <g ref={frontEyesRef} filter={`url(#${uid}-glow)`}>
                <g ref={frontBlinkRef}>
                  {mood === "happy" ? (
                    <>
                      <path
                        d="M 38 56 Q 44.5 48 51 56"
                        stroke="#9ceeff"
                        strokeWidth="4.2"
                        strokeLinecap="round"
                        fill="none"
                      />
                      <path
                        d="M 69 56 Q 75.5 48 82 56"
                        stroke="#9ceeff"
                        strokeWidth="4.2"
                        strokeLinecap="round"
                        fill="none"
                      />
                    </>
                  ) : (
                    <>
                      <rect
                        x="38.5"
                        y={mood === "reading" ? "49.5" : "48"}
                        width="11"
                        height={mood === "reading" ? "13.5" : "15.5"}
                        rx="5.5"
                        fill="#9ceeff"
                      />
                      <rect
                        x="70.5"
                        y={mood === "reading" ? "49.5" : "48"}
                        width="11"
                        height={mood === "reading" ? "13.5" : "15.5"}
                        rx="5.5"
                        fill="#9ceeff"
                      />
                      {/* Tiny white eye catchlights for extra life */}
                      <circle cx="42" cy={mood === "reading" ? "53.2" : "52"} r="1.7" fill="#ffffff" opacity="0.85" />
                      <circle cx="74" cy={mood === "reading" ? "53.2" : "52"} r="1.7" fill="#ffffff" opacity="0.85" />
                    </>
                  )}
                </g>

                <path
                  ref={frontMouthRef}
                  d={mouthPath}
                  stroke="#9ceeff"
                  strokeWidth="3.2"
                  strokeLinecap="round"
                  fill="none"
                />
              </g>
            </g>
          </g>
        </g>

        {/* ===================== POSE B: SIDEWAYS 3/4 PROFILE WORKING ON LAPTOP ===================== */}
        <g ref={workGroupRef} style={{ visibility: isWorking ? "visible" : "hidden", opacity: isWorking ? 1 : 0 }}>
          {/* Subtle grounded desk shadow */}
          <ellipse cx="94" cy="91" rx="74" ry="5.5" fill={`url(#${uid}-shadow)`} />

          {/* Clean floating desk line */}
          <rect x="26" y="85" width="136" height="4" rx="2" fill="#dbe2f0" />

          {/* Soft cyan screen glow light-cone hitting Prime's visor */}
          <polygon
            className="pm-screen-glow"
            points="141,38 134,80 68,66 74,34"
            fill={`url(#${uid}-cone)`}
            opacity="0.45"
          />

          {/* Tiny white bear-bot seated torso (sideways facing right) */}
          <path
            d="M 32 85 C 32 64, 42 56, 58 56 C 72 56, 80 65, 80 85 Z"
            fill={`url(#${uid}-shell)`}
            stroke="#cfd6e6"
            strokeWidth="1.2"
          />
          {/* Cobalt chest accent badge */}
          <path d="M 65 67 L 75 67 L 73 73 L 65 73 Z" fill={`url(#${uid}-cobalt)`} opacity="0.85" />

          {/* Sideways 3/4-profile Prime Bear-Bot Head (facing right toward laptop) */}
          <g className="pm-work-head">
            {/* Far-side right bear ear (tucked behind in perspective) */}
            <circle cx="80" cy="19" r="11.5" fill={`url(#${uid}-shell)`} stroke="#cfd6e6" strokeWidth="1" />
            <circle cx="81.5" cy="19.8" r="6.8" fill={`url(#${uid}-cobalt)`} />

            {/* Main rounded head turned slightly right */}
            <rect
              x="24"
              y="12"
              width="70"
              height="56"
              rx="28"
              fill={`url(#${uid}-shell)`}
              stroke="#cfd6e6"
              strokeWidth="1.2"
            />
            {/* Upper head gloss */}
            <path d="M 38 16.5 Q 58 11 76 16.5" stroke="#ffffff" strokeWidth="2.4" strokeLinecap="round" />

            {/* Near-side left bear ear */}
            <circle cx="40" cy="17" r="12.5" fill={`url(#${uid}-shell)`} stroke="#cfd6e6" strokeWidth="1" />
            <circle cx="41.8" cy="17.8" r="7.4" fill={`url(#${uid}-cobalt)`} />

            {/* Angled 3/4 cobalt visor bezel */}
            <rect x="46" y="21" width="47" height="39" rx="19" fill={`url(#${uid}-cobalt)`} />
            {/* Sideways glossy dark navy visor */}
            <rect x="50.5" y="24.8" width="40" height="31.5" rx="15.5" fill={`url(#${uid}-visor)`} />
            {/* Cyan reflection sheen on visor edge from laptop */}
            <path
              className="pm-screen-glow"
              d="M 80 26 C 88 28, 90 36, 89 47 C 87 52, 83 55, 79 55 C 83 47, 84 35, 80 26 Z"
              fill="#67e8f9"
              opacity="0.28"
            />
            {/* Visor top gloss */}
            <path
              d="M 55 37 C 56 28, 64 26, 76 26 C 68 30, 61 33, 55 41 Z"
              fill={`url(#${uid}-gloss)`}
            />

            {/* Rapidly scanning glowing cyan eyes (sideways profile) */}
            <g className="pm-work-eyes" filter={`url(#${uid}-glow)`}>
              <rect x="61.5" y="34.5" width="7.2" height="10.2" rx="3.6" fill="#9ceeff" />
              <rect x="77.5" y="34.5" width="6.2" height="9.8" rx="3.1" fill="#9ceeff" />
              {/* Determined tiny concentration line/smile */}
              <path d="M 68 49 Q 73 51.5 78 48.8" stroke="#9ceeff" strokeWidth="2.3" strokeLinecap="round" fill="none" />
            </g>

            {/* Near-side cobalt ear-cup headphone + gold star emblem */}
            <rect x="27" y="32" width="12" height="20" rx="6" fill={`url(#${uid}-cobalt)`} />
            <path
              d="M 33 38.2 L 33.9 40.9 L 36.6 41.8 L 33.9 42.7 L 33 45.4 L 32.1 42.7 L 29.4 41.8 L 32.1 40.9 Z"
              fill="#ffd02f"
            />
          </g>

          {/* Animated Typing Bear-Bot Paws reaching onto the laptop keyboard */}
          <g className="pm-paw-right">
            <rect x="74" y="69" width="27" height="10" rx="5" fill="#e5eaf5" stroke="#c7d0e2" strokeWidth="1" />
            <circle cx="99" cy="74" r="5" fill={`url(#${uid}-shell)`} stroke="#c7d0e2" strokeWidth="1" />
          </g>
          <g className="pm-paw-left">
            <rect x="68" y="72" width="28" height="10.5" rx="5.2" fill={`url(#${uid}-shell)`} stroke="#cfd6e6" strokeWidth="1" />
            <circle cx="94" cy="77.2" r="5.2" fill="#ffffff" stroke="#cfd6e6" strokeWidth="1" />
          </g>

          {/* Sleek Open Pfizer Laptop (angled facing Prime!) */}
          <g className="pm-laptop">
            {/* Keyboard base deck */}
            <rect x="92" y="79" width="52" height="6" rx="2.8" fill={`url(#${uid}-metal)`} stroke="#94a3b8" strokeWidth="0.7" />
            {/* Tiny keycaps silhouette */}
            <rect x="97" y="77.4" width="32" height="2.1" rx="1" fill="#334155" />

            {/* Angled Laptop Lid (Pfizer Cobalt metallic back facing right, glowing inner edge facing left) */}
            <path
              d="M 136 80 L 149 36 C 149.8 33.4, 152.2 32.2, 154.6 33 L 157.5 34 C 159.4 34.7, 160.2 36.8, 159.5 38.9 L 145 82.5 Z"
              fill={`url(#${uid}-cobalt)`}
              stroke="#00008d"
              strokeWidth="0.8"
            />
            {/* Glowing cyan inner screen bezel facing Prime */}
            <line x1="136.5" y1="78" x2="148.8" y2="37.5" stroke="#67e8f9" strokeWidth="2.4" strokeLinecap="round" />
            {/* Tiny crisp glowing Pfizer-style star/diamond logo on lid back */}
            <circle cx="151.5" cy="56" r="2.2" fill="#9ceeff" opacity="0.92" />
          </g>

          {/* Floating mini data sparks drifting up from active laptop screen */}
          <g filter={`url(#${uid}-glow)`}>
            <circle className="pm-spark" cx="122" cy="34" r="2.1" fill="#0fbcb0" />
            <path
              className="pm-spark"
              d="M 131 24 L 132 26.8 L 134.8 27.8 L 132 28.8 L 131 31.6 L 130 28.8 L 127.2 27.8 L 130 26.8 Z"
              fill="#ffd02f"
            />
            <rect className="pm-spark" x="112" y="26" width="7" height="2.2" rx="1.1" fill="#4f6dff" />
          </g>
        </g>
      </svg>
    </span>
  );
});
