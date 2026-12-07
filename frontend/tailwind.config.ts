import type { Config } from "tailwindcss";

// Workstation palette: flat layered surfaces, hairline dividers, no shadows (DaVinci Resolve / Linear grammar).
//   950 app frame · 900 panels · 800 interactive surfaces · 750 hover · 700 1px hairlines
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { 950: "#0A0C0F", 900: "#111419", 800: "#171B22", 750: "#1F252F", 700: "#262A33" },
        brand: { 400: "#5B9BFF", 500: "#3F7FF0", 600: "#2F6AD9" },
        ok: "#22c55e",
        warn: "#eab308",
        bad: "#ef4444",
      },
      borderRadius: { none: "0", sm: "2px", DEFAULT: "4px", md: "4px", lg: "4px", xl: "4px", "2xl": "4px" },   // crisp panels: nothing bubbly
      boxShadow: { sm: "none", DEFAULT: "none", md: "none", lg: "none", xl: "none", "2xl": "none" },
      fontFamily: {
        sans: ["Heebo", "Segoe UI", "Arial", "sans-serif"],
        mono: ["JetBrains Mono", "Cascadia Mono", "Consolas", "monospace"],
      },
    },
  },
  plugins: [],
} satisfies Config;
