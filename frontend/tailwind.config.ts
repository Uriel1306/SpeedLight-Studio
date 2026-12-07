import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { 950: "#0B0D10", 900: "#13161C", 800: "#1B1F27", 700: "#2A303A" },
        brand: { 400: "#5B9BFF", 500: "#3F7FF0", 600: "#2F6AD9" },
        ok: "#22c55e",
        warn: "#eab308",
        bad: "#ef4444",
      },
      fontFamily: { sans: ["Segoe UI", "Heebo", "Arial", "sans-serif"] },
    },
  },
  plugins: [],
} satisfies Config;
