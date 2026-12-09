/**
 * Lightweight zero-rerender reactive bus connecting every chat composer and SSE stream
 * (HomeView, WorkspaceView, AppConfigView) to the single live Prime mascot.
 *
 * Modes:
 * - "idle"    : calm bob, natural blinking, subtle ambient mouse glance
 * - "reading" : leans in slightly, eyes & head smoothly follow user's typing caret left->right
 * - "working" : turns sideways (3/4 profile) typing rapidly on a glowing miniature laptop
 * - "happy"   : brief celebratory bounce & smiling crescent blink right when processing finishes
 *
 * Also broadcasts a compact transient status bubble below the Mascot
 * (e.g. "I am working on it!", "Please Approve", "Completed working!") that auto-dismisses in 8s.
 */

import { notifyIfUnfocused } from "./notifications";

export type MascotMood = "idle" | "reading" | "working" | "happy";
export type MascotBubbleTone = "info" | "working" | "approval" | "success" | "error";

export interface MascotBubble {
  id: number;
  text: string;
  tone: MascotBubbleTone;
}

export interface MascotSignal {
  mood: MascotMood;
  /** Horizontal reading gaze from -1 (far left) to +1 (far right) */
  gazeX: number;
  /** Vertical gaze from -1 (up) to +1 (down toward composer) */
  gazeY: number;
  /** Monotonic pulse incremented on every keystroke for tiny attentive micro-nod */
  keyPulse: number;
  /** Optional active source id for concurrent working scopes */
  workingCount: number;
  /** Tiny transient speech bubble shown below Mascot (auto-hides in 8s) */
  bubble: MascotBubble | null;
}

type Listener = (sig: MascotSignal) => void;

const listeners = new Set<Listener>();
const activeWorkers = new Set<string>();
let idleTimer: number | null = null;
let happyTimer: number | null = null;
let bubbleTimer: number | null = null;
let bubbleSeq = 0;
let suppressNextCompletionBubble = false;

const state: MascotSignal = {
  mood: "idle",
  gazeX: 0,
  gazeY: 0,
  keyPulse: 0,
  workingCount: 0,
  bubble: null,
};

function notify() {
  const snap: MascotSignal = { ...state, bubble: state.bubble ? { ...state.bubble } : null };
  listeners.forEach((fn) => fn(snap));
}

export function getMascotSignal(): MascotSignal {
  return { ...state, bubble: state.bubble ? { ...state.bubble } : null };
}

export function subscribeMascot(fn: Listener): () => void {
  listeners.add(fn);
  fn(getMascotSignal());
  return () => {
    listeners.delete(fn);
  };
}

/**
 * Show a tiny status speech bubble beneath the Mascot (auto-disappears after `durationMs`, default 8s).
 */
export function emitMascotStatus(
  text: string,
  tone: MascotBubbleTone = "info",
  durationMs = 8000,
  options?: { suppressNextComplete?: boolean },
) {
  const trimmed = text.trim();
  if (!trimmed) return;
  if (options?.suppressNextComplete) {
    suppressNextCompletionBubble = true;
  }
  bubbleSeq += 1;
  state.bubble = { id: bubbleSeq, text: trimmed, tone };
  notify();
  if (tone === "approval") {
    notifyIfUnfocused("Optimus Prime · Approval Required", trimmed, "optimus-approval");
  } else if (tone === "error") {
    notifyIfUnfocused("Optimus Prime · Attention Needed", trimmed, "optimus-error");
  }
  if (bubbleTimer !== null) window.clearTimeout(bubbleTimer);
  bubbleTimer = window.setTimeout(() => {
    bubbleTimer = null;
    if (state.bubble && state.bubble.id === bubbleSeq) {
      state.bubble = null;
      notify();
    }
  }, durationMs);
}

export function dismissMascotStatus() {
  if (bubbleTimer !== null) {
    window.clearTimeout(bubbleTimer);
    bubbleTimer = null;
  }
  if (state.bubble) {
    state.bubble = null;
    notify();
  }
}

/**
 * Report typing/caret position inside any textarea or input so Prime tracks the user's
 * words left-to-right as if reading them live.
 */
export function emitMascotReading(el: HTMLTextAreaElement | HTMLInputElement, pulseKey = true) {
  if (activeWorkers.size > 0) return;

  const val = el.value || "";
  const caret = el.selectionStart ?? val.length;
  const before = val.slice(0, caret);
  const lines = before.split("\n");
  const currentLine = lines[lines.length - 1] ?? "";

  // Approximate characters per visual line from textarea width so wrapped lines sweep cleanly L -> R
  const approxCols = Math.max(24, Math.min(98, Math.floor((el.clientWidth || 680) / 7.8)));
  const colInVisualLine = currentLine.length % approxCols;
  const visualRow = Math.floor(currentLine.length / approxCols) + (lines.length - 1);

  // When composer is empty and just focused, glance softly slightly left-down waiting for first letter
  const normX = val.length === 0 ? -0.35 : -0.92 + (colInVisualLine / Math.max(1, approxCols - 1)) * 1.84;
  // Subtle down-gaze toward the composer, drifting a hair lower on deeper lines
  const normY = Math.min(1, 0.55 + Math.min(visualRow, 4) * 0.1);

  if (happyTimer !== null) {
    window.clearTimeout(happyTimer);
    happyTimer = null;
  }

  state.mood = "reading";
  state.gazeX = Math.max(-1, Math.min(1, normX));
  state.gazeY = normY;
  if (pulseKey) state.keyPulse += 1;
  notify();

  if (idleTimer !== null) window.clearTimeout(idleTimer);
  idleTimer = window.setTimeout(() => {
    idleTimer = null;
    if (activeWorkers.size === 0 && state.mood === "reading") {
      state.mood = "idle";
      state.gazeX = 0;
      state.gazeY = 0;
      notify();
    }
  }, 2400);
}

/** Smoothly relax Prime back to idle gaze when user blurs composer (unless currently working). */
export function emitMascotBlur() {
  if (idleTimer !== null) {
    window.clearTimeout(idleTimer);
    idleTimer = null;
  }
  if (activeWorkers.size === 0 && state.mood === "reading") {
    state.mood = "idle";
    state.gazeX = 0;
    state.gazeY = 0;
    notify();
  }
}

/** Mark a named stream source (e.g. "home", "workspace", "config") as actively processing/working. */
export function setMascotWorking(sourceId: string, working: boolean) {
  const wasWorking = activeWorkers.size > 0;
  if (working) {
    activeWorkers.add(sourceId);
  } else {
    activeWorkers.delete(sourceId);
  }
  state.workingCount = activeWorkers.size;

  if (activeWorkers.size > 0) {
    if (idleTimer !== null) {
      window.clearTimeout(idleTimer);
      idleTimer = null;
    }
    if (happyTimer !== null) {
      window.clearTimeout(happyTimer);
      happyTimer = null;
    }
    state.mood = "working";
    state.gazeX = 0;
    state.gazeY = 0;
    if (!wasWorking) {
      suppressNextCompletionBubble = false;
      emitMascotStatus("I am working on it!", "working", 8000);
      return;
    }
    notify();
  } else if (wasWorking) {
    // Brief happy completion bounce & smile flash before relaxing to idle
    state.mood = "happy";
    state.gazeX = 0;
    state.gazeY = 0;
    if (suppressNextCompletionBubble) {
      suppressNextCompletionBubble = false;
      notify();
    } else {
      emitMascotStatus("Completed working!", "success", 8000);
      notifyIfUnfocused(
        "Optimus Prime · Completed",
        "Prime has finished working on your task. Click to view the result.",
        "optimus-complete",
      );
    }
    if (happyTimer !== null) window.clearTimeout(happyTimer);
    happyTimer = window.setTimeout(() => {
      happyTimer = null;
      if (activeWorkers.size === 0 && state.mood === "happy") {
        state.mood = "idle";
        notify();
      }
    }, 1500);
  }
}
