import type { Config } from "tailwindcss";

// M18 studio palette (docs/DESIGN_SYSTEM.md): obsidian canvas, layered surfaces lifted by a 1px top-edge hairline + soft shadow,
// 6 px controls / 8 px panels / 10 px media, one accent glow for the screen's primary action and the active playback item.
//   950 canvas · 900 surface-1 · 800 surface-2 · 750 surface-3 (pressed / selected) · 700 rare dividers
const HAIR = "inset 0 1px 0 rgba(255,255,255,0.07)";
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { 950: "#090B0E", 900: "#11141B", 800: "#171C26", 750: "#1E2430", 700: "#262D3A" },
        brand: { 400: "#5B9BFF", 500: "#3F7FF0", 600: "#2F6AD9" },
        ok: "#22c55e",
        warn: "#eab308",
        bad: "#ef4444",
      },
      borderRadius: { none: "0", sm: "4px", DEFAULT: "6px", md: "6px", lg: "8px", xl: "10px", "2xl": "14px" },
      boxShadow: {
        hair: HAIR,
        "elev-1": `${HAIR}, 0 1px 2px rgba(0,0,0,0.4)`,
        "elev-2": "inset 0 1px 0 rgba(255,255,255,0.09), 0 8px 24px -12px rgba(0,0,0,0.7)",
        "elev-3": "inset 0 1px 0 rgba(255,255,255,0.1), 0 24px 64px -16px rgba(0,0,0,0.8)",
        glow: "inset 0 1px 0 rgba(255,255,255,0.18), 0 0 0 1px rgba(63,127,240,0.45), 0 6px 20px -6px rgba(63,127,240,0.55)",
        none: "none",
      },
      transitionTimingFunction: { studio: "cubic-bezier(0.2, 0, 0, 1)" },
      transitionDuration: { DEFAULT: "150ms" },
      fontFamily: {
        sans: ["Heebo", "Segoe UI", "Arial", "sans-serif"],
        mono: ["JetBrains Mono", "Cascadia Mono", "Consolas", "monospace"],
      },
    },
  },
  plugins: [],
} satisfies Config;
