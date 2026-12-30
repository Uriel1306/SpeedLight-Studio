import { useState } from "react";
import { formatBytes } from "../../i18n/he";
import { actions, learning, useApp } from "../../stores/app";
import { keyTierSuffix } from "../../stores/geminiKeys";
import type { AutoSetupStep } from "../../stores/reduce";
import { ErrorBanner } from "../common/ErrorBanner";
import { Badge, Bidi, Button, Card, ConfirmDialog, ItemIssues, Progress, SyncLive } from "../common/ui";

const STATUS_META: Record<AutoSetupStep["status"], { icon: string; label: string; tone: "neutral" | "info" | "ok" | "warn" | "bad" }> = {
  pending: { icon: "○", label: "ממתין", tone: "neutral" },
  running: { icon: "⏳", label: "רץ כעת", tone: "info" },
  done: { icon: "✓", label: "הושלם", tone: "ok" },
  skipped: { icon: "—", label: "דולג", tone: "warn" },
  error: { icon: "✕", label: "שגיאה", tone: "bad" },
};

/** Settings one-click card: cleanup stale temp/failure state -> download ASR model -> sync playlists -> AI insights. */
export function AutoSetupCard() {
  const { autoSetup, intel, modelDownload, job, engine, budget } = useApp();
  const busy = autoSetup.running || intel.running || Boolean(modelDownload && !modelDownload.finished) || job.status === "running" || job.status === "starting";
  const bytePct = autoSetup.doneBytes != null && autoSetup.totalBytes != null && autoSetup.totalBytes > 0
    ? Math.min(100, Math.round((autoSetup.doneBytes / autoSetup.totalBytes) * 100))
    : null;
  const done = autoSetup.done;
  const [confirmReset, setConfirmReset] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [resetMsg, setResetMsg] = useState("");
  const doReset = async () => {
    setResetting(true);
    try {
      await learning.resetInsights();
      setResetMsg("תובנות ודירוגי ה-AI אופסו. נתוני הסרטונים, המפתחות והתקציב נשארו.");
      setConfirmReset(false);
    } catch {
      setResetMsg("האיפוס נכשל. נסו שוב כשאין פעולה פעילה.");
      setConfirmReset(false);
    } finally {
      setResetting(false);
    }
  };

  return (
    <Card className="space-y-4" data-testid="auto-setup-card">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h2 className="font-semibold">הגדרה וסנכרון אוטומטי מלא</h2>
          <p className="text-[13px] text-slate-400">
            מנקה קבצים חלקיים ושגיאות סנכרון ישנות, מוודא שמודל התמלול מוכן, מסנכרן פלייליסטים מ-YouTube ו-TikTok ומפיק תובנות AI בלחיצה אחת.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button glow disabled={busy || engine.health !== "ready"} onClick={() => void actions.runAutoSetup()}>
            הגדרה וסנכרון אוטומטי מלא
          </Button>
          <Button variant="ghost" data-testid="reset-insights" disabled={busy || engine.health !== "ready"} onClick={() => setConfirmReset(true)}>
            אפס תובנות ודירוגי AI
          </Button>
          {autoSetup.running && (
            <Button variant="ghost" onClick={() => void actions.cancel()}>
              ביטול
            </Button>
          )}
        </div>
      </div>

      {confirmReset && (
        <ConfirmDialog testId="reset-insights-confirm" title="אפס תובנות ודירוגי AI" confirmLabel="אישור איפוס" busy={resetting} onConfirm={() => void doReset()} onCancel={() => setConfirmReset(false)}
          erase={<ul className="list-disc ps-4"><li>דירוגי ה-AI וההסברים שלהם</li><li>מדריך הסגנון של YouTube</li><li>תובנות השורטס של TikTok</li><li>מדריך החשיבה לעורך</li><li>תאריכי העדכון של המדריכים</li></ul>}
          keep={<ul className="list-disc ps-4"><li>נתוני הסרטונים: כותרות, צפיות, קישורים, משך ותאריכי פרסום</li><li>דירוגי והערות העורכת</li><li>מפתחות ה-API והתקרות לכל מפתח (<Bidi mono>cap_ils</Bidi>)</li><li>יומן ההוצאות</li></ul>} />
      )}
      {resetMsg && !confirmReset && <p role="status" data-testid="reset-insights-done" className="text-[12px] text-slate-300">{resetMsg}</p>}

      {(autoSetup.running || done || autoSetup.error) && (
        <div className="space-y-3 rounded-lg bg-ink-950 p-3 shadow-hair">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[13px]">
            <span role="status" data-testid="auto-setup-progress" className="font-medium text-slate-200">
              {autoSetup.running
                ? `${autoSetup.stepIndex}/4 · ${autoSetup.text || "מתחיל…"}${autoSetup.step === "insights" && (autoSetup.activeModel ?? budget?.active_model) ? ` · ${autoSetup.activeModel ?? budget?.active_model}${keyTierSuffix(budget?.active_key_tier, budget?.active_key_label)}` : ""}`
                : done
                  ? done.he_message
                  : autoSetup.error?.he_message ?? ""}
            </span>
            {bytePct != null && autoSetup.doneBytes != null && autoSetup.totalBytes != null ? (
              <span className="text-[12px] text-slate-300">
                <Bidi mono>{formatBytes(autoSetup.doneBytes)} / {formatBytes(autoSetup.totalBytes)} ({bytePct}%)</Bidi>
              </span>
            ) : autoSetup.running && autoSetup.percent != null ? (
              <span data-testid="auto-setup-percent" className="text-[12px] text-slate-300">
                <Bidi mono>
                  {autoSetup.doneItems != null && autoSetup.totalItems != null
                    ? `${autoSetup.doneItems}/${autoSetup.totalItems} (${autoSetup.percent}%)`
                    : `${autoSetup.percent}%`}
                </Bidi>
              </span>
            ) : null}
          </div>

          {bytePct != null && <Progress percent={bytePct} tone="info" />}

          {autoSetup.running && autoSetup.step === "sync" && autoSetup.currentTitle && autoSetup.totalItems != null && autoSetup.totalItems > 0 && (
            <SyncLive testId="auto-setup-sync-live" current={Math.min(autoSetup.totalItems, (autoSetup.doneItems ?? 0) + 1)} total={autoSetup.totalItems} title={autoSetup.currentTitle} stage={autoSetup.itemStage} percent={autoSetup.itemPercent} model={autoSetup.activeModel} />
          )}

          <ol data-testid="auto-setup-steps" className="space-y-1.5">
            {autoSetup.steps.map((st) => {
              const m = STATUS_META[st.status];
              const stepLivePct = st.id === "sync" && st.status === "running" && autoSetup.percent != null ? autoSetup.percent : null;
              return (
                <li key={st.id} data-testid={`auto-setup-step-${st.id}`} className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-white/[0.03] px-2.5 py-1.5 text-[12px]">
                  <span className="flex items-center gap-2 text-slate-200">
                    <span aria-hidden="true" className="font-mono">{m.icon}</span>
                    <span>{st.label_he}</span>
                  </span>
                  <span className="flex items-center gap-2">
                    {st.detail_he && stepLivePct == null && <span className="text-slate-400">{st.detail_he}</span>}{/* a running sync step's live line is already in the header: never twice in one row */}
                    {stepLivePct != null ? <Badge tone="info"><Bidi mono>{`${stepLivePct}%`}</Bidi></Badge> : <Badge tone={m.tone}>{m.label}</Badge>}
                  </span>
                  {stepLivePct != null && (
                    <div className="w-full pt-1">
                      <Progress percent={stepLivePct} tone="info" />
                    </div>
                  )}
                </li>
              );
            })}
          </ol>
        </div>
      )}

      {done?.ai_skipped_no_key && !autoSetup.running && (
        <div role="alert" data-testid="auto-setup-no-key" className="rounded-md bg-yellow-500/10 p-2.5 text-[12px] text-yellow-200 shadow-hair">
          ⚠ שלבים 1–3 הושלמו בהצלחה, אך הפקת תובנות AI דולגה כי עדיין לא הוזן מפתח Gemini API. הוסיפו ושמרו מפתח Gemini ברשימת המפתחות בכרטיס ״בינה מלאכותית״ למטה ולאחר מכן לחצו שוב.
        </div>
      )}

      {done && done.warnings.includes("E_BUDGET_CAP_REACHED") && !autoSetup.running && (
        <ErrorBanner testId="auto-setup-budget" code="E_BUDGET_CAP_REACHED" message="הגעת לתקרת התקציב שהגדרת. ניתן להגדיל או לאפס בכרטיס תקרת התקציב למטה." />
      )}
      {done && done.warnings.includes("E_API_DAILY_QUOTA") && !autoSetup.running && (
        <ErrorBanner testId="auto-setup-quota" code="E_API_DAILY_QUOTA" message="מכסת Gemini היומית (או כל המודלים החינמיים) נוצלה. הסרטונים והשלבים שהושלמו נשמרו — הזינו מפתח API אחר בכרטיס ״בינה מלאכותית״ למטה." onRetry={() => void actions.runAutoSetup()} />
      )}
      {done && done.warnings.includes("E_API_AUTH") && !autoSetup.running && (
        <ErrorBanner testId="auto-setup-auth" code="E_API_AUTH" message="מפתח ה-API של Gemini נדחה. הסרטונים והשלבים שהושלמו נשמרו — הזינו מפתח תקין בכרטיס ״בינה מלאכותית״ למטה." />
      )}

      {done && (done.item_issues?.length ?? 0) > 0 && !autoSetup.running && (
        <div role="alert" data-testid="auto-setup-issues" className="space-y-2 rounded-md bg-yellow-500/10 p-2.5 text-[12px] text-yellow-200 shadow-hair">
          <p>⚠ חלק מהסרטונים לא נקראו במלואם.</p>
          <ItemIssues issues={done.item_issues!} />
        </div>
      )}
      {done && done.errors.length > 0 && !autoSetup.running && (
        <div role="alert" data-testid="auto-setup-warnings" className="rounded-md bg-yellow-500/10 p-2.5 text-[12px] text-yellow-200 shadow-hair">
          <p>⚠ חלק מהפעולות הסתיימו עם שגיאות:</p>
          <pre dir="ltr" className="mt-1 max-h-24 overflow-auto whitespace-pre-wrap font-mono text-[11px] text-yellow-100/90">{done.errors.join("\n")}</pre>
        </div>
      )}

      {autoSetup.error && !autoSetup.running && (
        <ErrorBanner
          testId="auto-setup-error"
          code={autoSetup.error.code}
          message={autoSetup.error.he_message}
          technical={autoSetup.error.technical}
          onRetry={() => void actions.runAutoSetup()}
        />
      )}
    </Card>
  );
}
