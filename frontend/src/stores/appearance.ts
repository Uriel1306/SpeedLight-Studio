import { create } from "zustand";

export type Theme = "dark" | "light";
export type TextSize = "normal" | "large" | "xlarge";
export const TEXT_SCALE: Record<TextSize, number> = { normal: 1, large: 1.15, xlarge: 1.3 };
const KEY = "ps.appearance";

const read = (): { theme: Theme; text: TextSize } => {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? "{}") as { theme?: string; text?: string };
    return { theme: v.theme === "light" ? "light" : "dark", text: v.text === "large" || v.text === "xlarge" ? v.text : "normal" };
  } catch { return { theme: "dark", text: "normal" }; }
};
const apply = (s: { theme: Theme; text: TextSize }) => {
  const el = document.documentElement;
  el.dataset["theme"] = s.theme;
  el.style.setProperty("--ts", String(TEXT_SCALE[s.text]));
  el.dataset["text"] = s.text;
};

interface Appearance { theme: Theme; text: TextSize; setTheme: (t: Theme) => void; setText: (t: TextSize) => void }
export const useAppearance = create<Appearance>((set, get) => ({
  ...read(),
  setTheme: (theme) => { set({ theme }); persist(get()); },
  setText: (text) => { set({ text }); persist(get()); },
}));
function persist(s: Appearance) {
  apply(s);
  try { localStorage.setItem(KEY, JSON.stringify({ theme: s.theme, text: s.text })); } catch { /* private mode: still applied for this session */ }
}
apply(useAppearance.getState());               // before the first paint
