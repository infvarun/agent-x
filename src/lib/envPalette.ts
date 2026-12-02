export interface EnvSwatch {
  hex: string;
  name: string;
}

/** 20 reserved unique environment colors — mirrors backend `ENV_COLOR_PALETTE`. */
export const ENV_COLOR_PALETTE: EnvSwatch[] = [
  { hex: "#0000c9", name: "Pfizer Cobalt" },
  { hex: "#059669", name: "Emerald" },
  { hex: "#d97706", name: "Amber" },
  { hex: "#dc2626", name: "Crimson" },
  { hex: "#7c3aed", name: "Violet" },
  { hex: "#0d9488", name: "Teal" },
  { hex: "#e11d48", name: "Rose" },
  { hex: "#4f46e5", name: "Indigo" },
  { hex: "#0891b2", name: "Cyan" },
  { hex: "#ea580c", name: "Burnt Orange" },
  { hex: "#334155", name: "Slate Steel" },
  { hex: "#c026d3", name: "Fuchsia" },
  { hex: "#65a30d", name: "Lime" },
  { hex: "#0284c7", name: "Cerulean" },
  { hex: "#9f1239", name: "Burgundy" },
  { hex: "#15803d", name: "Forest" },
  { hex: "#b45309", name: "Ochre" },
  { hex: "#7e22ce", name: "Royal Plum" },
  { hex: "#475569", name: "Graphite" },
  { hex: "#be185d", name: "Magenta" },
];

export const QUICK_ENV_PRESETS = ["Production", "Staging", "QA", "UAT", "Dev", "DR", "Sandbox"];

export function nextAvailableEnvColor(usedHexes: string[]): string {
  const taken = new Set(usedHexes.map((h) => h.trim().toLowerCase()));
  const found = ENV_COLOR_PALETTE.find((s) => !taken.has(s.hex.toLowerCase()));
  return found ? found.hex : ENV_COLOR_PALETTE[0].hex;
}

/** Darken a 6-digit hex color by `amount` (0..1) for crisp multi-stop gradients on App Hub nodes. */
export function darkenHex(hex: string, amount = 0.24): string {
  const clean = hex.replace("#", "").trim();
  if (clean.length !== 6) return "#000080";
  const r = Math.max(0, Math.round(parseInt(clean.slice(0, 2), 16) * (1 - amount)));
  const g = Math.max(0, Math.round(parseInt(clean.slice(2, 4), 16) * (1 - amount)));
  const b = Math.max(0, Math.round(parseInt(clean.slice(4, 6), 16) * (1 - amount)));
  return `#${r.toString(16).padStart(2, "0")}${g.toString(16).padStart(2, "0")}${b.toString(16).padStart(2, "0")}`;
}
