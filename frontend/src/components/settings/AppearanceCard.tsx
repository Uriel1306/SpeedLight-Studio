import { Card } from "../common/ui";
import { useAppearance, type TextSize, type Theme } from "../../stores/appearance";

const THEMES: [Theme, string][] = [["dark", "כהה"], ["light", "בהיר"]];
const SIZES: [TextSize, string][] = [["normal", "רגיל"], ["large", "גדול"], ["xlarge", "גדול מאוד"]];

function Seg<T extends string>({ label, value, items, onPick }: { label: string; value: T; items: [T, string][]; onPick: (v: T) => void }) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex gap-1 rounded-lg bg-ink-950 p-1 shadow-hair">
      {items.map(([id, text]) => (
        <button key={id} type="button" role="radio" aria-checked={value === id} onClick={() => onPick(id)}
                className={`h-7 rounded-md px-3 text-[13px] ${value === id ? "bg-brand-500 text-white" : "text-slate-400 hover:text-slate-100"}`}>{text}</button>
      ))}
    </div>
  );
}

export function AppearanceCard() {
  const a = useAppearance();
  return (
    <Card className="space-y-3" data-testid="appearance">
      <h2 className="font-semibold">מראה ונגישות</h2>
      <div className="flex flex-wrap items-center gap-3"><span className="w-36 text-[13px] text-slate-400">ערכת נושא</span><Seg label="ערכת נושא" value={a.theme} items={THEMES} onPick={a.setTheme} /></div>
      <div className="flex flex-wrap items-center gap-3"><span className="w-36 text-[13px] text-slate-400">גודל טקסט בממשק</span><Seg label="גודל טקסט בממשק" value={a.text} items={SIZES} onPick={a.setText} /></div>
    </Card>
  );
}

/** One-tap theme switch for the top bar. */
export function ThemeToggle() {
  const { theme, setTheme } = useAppearance();
  const light = theme === "light";
  return (
    <button type="button" data-testid="theme-toggle" aria-label={light ? "מעבר לערכת נושא כהה" : "מעבר לערכת נושא בהירה"} aria-pressed={light}
            onClick={() => setTheme(light ? "dark" : "light")} className="h-7 rounded-md px-2.5 text-[12px] text-slate-400 hover:bg-white/[0.06] hover:text-slate-100">
      {light ? "🌙 כהה" : "☀️ בהיר"}
    </button>
  );
}
