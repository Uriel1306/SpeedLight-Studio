import { useCallback, useEffect, useRef, useState } from "react";

import { nav, storage, useApp } from "../../stores/app";
import { GAP_HE, getOnboardingGaps, readFlag, stepsToAsk, writeFlag, type GapId, type StepHandle } from "../../stores/onboarding";
import { Bidi, Button, Modal } from "../common/ui";
import { WarnTip } from "../common/WarnTip";
import { EditorProfileForm } from "../settings/EditorProfileForm";
import { GeminiKeysEditor } from "../settings/GeminiKeysEditor";
import { IntelligenceSection } from "../settings/IntelligenceSection";

const TITLE = "ברוכים הבאים! כמה פרטים לפני שמתחילים";
const INTRO: Record<GapId, string> = {
  ai_key: "המפתח נדרש כדי שהעורכת תחתוך פרקים ותציע שורטס. הוא נשמר רק במחשב הזה. מפתח Anthropic מוסיפים במסך ההגדרות.",
  show: "השם ונותני החסות עוזרים לעורכת להבין את התוכנית ולא לחתוך קטעי חסות.",
  prompt: "לא חובה. אפשר להשאיר את הפרומפט המוכן ולשנות אותו בכל זמן בהגדרות.",
  playlists: "העורכת לומדת את הסגנון שלכם מפלייליסטים ב-YouTube וב-TikTok. הסנכרון הראשון עשוי לקחת זמן.",
};

/** The second half of a double click must not answer the next step before it was seen. */
const once = (fn: () => void) => (e: { detail: number }) => { if (e.detail <= 1) fn(); };

/** First run only: asks for what is missing, one step at a time, with the same inputs and commands as Settings. Every step can be skipped. */
export function OnboardingDialog() {
  const state = useApp();
  const steps = state.onboardingSteps;
  const closed = useRef(false);                                    // also holds when localStorage cannot be written
  const wanted = closed.current || steps ? "" : stepsToAsk(state, readFlag(storage())).join();
  useEffect(() => { if (wanted) useApp.setState({ onboardingSteps: wanted.split(",") as GapId[] }); }, [wanted]);
  const close = useCallback(() => {
    closed.current = true;
    writeFlag(storage(), { ...readFlag(storage()), done: true });
    useApp.setState({ onboardingSteps: null });
  }, []);
  return steps?.length ? <Steps steps={steps} onClose={close} /> : null;
}

function Steps({ steps, onClose }: { steps: GapId[]; onClose: () => void }) {
  const syncing = useApp((s) => s.intel.running);
  const [i, setI] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [canContinue, setCanContinue] = useState(false);
  const [asking, setAsking] = useState(false);
  const step = useRef<StepHandle | null>(null);
  const run = useRef(0);                                           // a step that was skipped while saving must not move the pop-up when its answer arrives
  useEffect(() => () => { run.current = -1; }, []);
  const leave = useCallback(() => {                                // Escape or ✕: a half-written text is not thrown away by accident
    if (step.current?.dirty) setAsking(true);                       // asked in the footer: Tauri replaces window.confirm with an async one
    else onClose();
  }, [onClose]);
  const id = steps[i]!;
  const waiting = id === "playlists" && syncing;

  const next = (asked: boolean) => {
    run.current += 1;
    if (!asked) {
      const f = readFlag(storage());
      writeFlag(storage(), { ...f, skipped: [...new Set([...f.skipped, id])] });
    }
    if (i + 1 >= steps.length) return onClose();
    setI(i + 1); setSaving(false); setError(null); setCanContinue(false); setAsking(false);
  };
  const save = async () => {
    if (!step.current) return;
    const mine = ++run.current;
    setSaving(true); setError(null); setCanContinue(false);
    const r = await step.current.save().catch(() => ({ ok: false as const, error: "השמירה נכשלה. אפשר לנסות שוב או לדלג.", canContinue: false }));
    if (run.current !== mine) return;
    setSaving(false);
    if (r.ok) return next(!r.empty);
    setError(r.error); setCanContinue(!!r.canContinue);
  };

  return (
    <Modal title={TITLE} onClose={leave} footer={asking ? <>
      <Button key="stay" onClick={() => setAsking(false)}>להמשיך למלא</Button>
      <Button key="close" variant="danger" onClick={onClose}>לסגור בלי לשמור</Button>
      <span role="alert" className="text-[12px] text-yellow-300">מה שהקלדתם עוד לא נשמר.</span>
    </> : <>
      <Button onClick={once(() => void save())} disabled={saving || waiting}>{waiting ? "מסנכרן…" : saving ? "שומר…" : canContinue ? "המשך" : "שמור והמשך"}</Button>
      <Button variant="ghost" onClick={once(() => next(waiting))}>{waiting ? "המשך ברקע" : "דלג"}</Button>
      {error && <span role="alert" data-testid="onboarding-error" className="text-[12px] text-red-300">{error}</span>}
    </>}>
      <div key={id} data-testid="onboarding" data-step={id} className="space-y-3">
        <div>
          <p className="text-[12px] text-slate-500">שלב <Bidi mono>{i + 1}</Bidi> מתוך <Bidi mono>{steps.length}</Bidi></p>
          <h3 className="text-[14px] font-semibold text-slate-100">{GAP_HE[id]}</h3>
          <p className="text-[12px] text-slate-400">{INTRO[id]}</p>
        </div>
        {id === "ai_key" && <GeminiKeysEditor step={step} />}
        {(id === "show" || id === "prompt") && <EditorProfileForm onboarding={{ section: id, step }} />}
        {id === "playlists" && <IntelligenceSection step={step} />}
      </div>
    </Modal>
  );
}

/** Top bar: what was skipped and is still missing. The optional prompt never warns. */
export function SetupWarning() {
  const state = useApp();
  const missing = (getOnboardingGaps(state) ?? []).filter((g) => g.required);
  if (state.onboardingSteps || !missing.length) return null;
  return (
    <button type="button" data-testid="setup-warning" className="inline-flex h-6 items-center rounded-md px-1 hover:bg-white/[0.05]" onClick={() => nav.go("settings")}>
      <WarnTip text={`עוד לא הוגדרו: ${missing.map((g) => GAP_HE[g.id]).join(", ")}. לחצו להשלמה בהגדרות.`} />
    </button>
  );
}
