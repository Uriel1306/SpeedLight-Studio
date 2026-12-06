import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { 950: "#0b1020", 900: "#111833", 800: "#1a2347", 700: "#26325f" },
        brand: { 500: "#3b82f6", 600: "#2563eb", 400: "#60a5fa" },
        ok: "#22c55e",
        warn: "#eab308",
        bad: "#ef4444",
      },
      fontFamily: { sans: ["Segoe UI", "Heebo", "Arial", "sans-serif"] },
    },
  },
  plugins: [],
} satisfies Config;
