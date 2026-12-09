/**
 * Browser / OS Desktop Notification helper (Windows Toast / macOS Notification Center).
 * Fires ONLY when the browser tab is hidden or out of focus so the user is notified
 * immediately when Optimus finishes a long-running task or pauses for approval.
 */

const ASKED_STORAGE_KEY = "optimus-notif-asked";

export type NotificationStatus = "supported-granted" | "supported-default" | "supported-denied" | "unsupported";

export function getNotificationStatus(): NotificationStatus {
  if (typeof window === "undefined" || typeof Notification === "undefined") {
    return "unsupported";
  }
  if (Notification.permission === "granted") return "supported-granted";
  if (Notification.permission === "denied") return "supported-denied";
  return "supported-default";
}

/**
 * Request desktop notification permission cleanly from a user gesture (e.g., first Send or Settings button).
 * When `force = false`, asks at most once per browser profile so we never nag.
 */
export async function ensureDesktopNotificationPermission(force = false): Promise<NotificationStatus> {
  if (typeof window === "undefined" || typeof Notification === "undefined") {
    return "unsupported";
  }
  if (Notification.permission !== "default") {
    return getNotificationStatus();
  }
  if (!force) {
    try {
      if (window.localStorage.getItem(ASKED_STORAGE_KEY) === "1") {
        return getNotificationStatus();
      }
      window.localStorage.setItem(ASKED_STORAGE_KEY, "1");
    } catch {
      // ignore storage errors
    }
  }
  try {
    await Notification.requestPermission();
  } catch {
    // ignore permission request errors
  }
  return getNotificationStatus();
}

/**
 * Show a native OS notification if (and only if) the browser window/tab is NOT currently focused.
 */
export function notifyIfUnfocused(title: string, body: string, tag = "optimus-task"): void {
  if (typeof window === "undefined" || typeof Notification === "undefined") return;
  if (Notification.permission !== "granted") return;

  const isUnfocused = document.hidden || !document.hasFocus();
  if (!isUnfocused) return;

  try {
    const n = new Notification(title, {
      body,
      icon: "/prime-mascot.png",
      tag,
    });
    n.onclick = () => {
      try {
        window.focus();
      } catch {
        // ignore
      }
      n.close();
    };
  } catch {
    // ignore OS notification failures
  }
}
