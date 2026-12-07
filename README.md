# 🎙️ סטודיו במהירות האור (PodcastStudio AI)

עורך פודקאסטים מצולמים לשולחן העבודה (Windows), עבור יוצרים דוברי עברית. המערכת לוקחת הקלטה גולמית של שעתיים, מנקה אותה, בוחרת שורטס ומכינה מאסטר לעריכה ב-Premiere או DaVinci Resolve. **הכול רץ אצלכם במחשב**, וקבצי הווידאו המקוריים לא עולים לענן.

> © גוגיאל — כל הזכויות שמורות

Hebrew-first, local-first. מדריך משתמש קצר בעברית: [docs/USER_GUIDE_HE.md](docs/USER_GUIDE_HE.md).

---

## ✨ יכולות עיקריות

- **תמלול עברי מקומי** עם `ivrit-ai` / `faster-whisper`, ללא PyTorch. רמת הדיוק נשלטת על ידי `asr.beam_size` (5 = דיוק מרבי, 1 = טיוטה מהירה), ואפשר להוסיף `asr.hotwords` לשמות ומונחים.
- **שני מצבים:**
  - **Rough-Cut Report Executor**: מבצע דוח עריכה של עורך תוכן (`.txt` / `.docx`) עם זמני חיתוך, בלי שום API וללא אינטרנט.
  - **AI Auto-Edit & Shorts Hunter**: ניקוי אוטומטי (שתיקות, חזרות, סטיות) וחיפוש שורטס. עובד בחלונות זזים בשיטת Map-Reduce (חלון 18 דקות, צעד 9 דקות), מסנן חפיפות בסף **70%** (נשלט על ידי המחוון בהתאמה האישית), שומר על קטעי חסות (Sponsor Shield), ונופל אוטומטית למודלי Gemini Flash חינמיים (**Free AI Auto-Fallback**).
- **התאמה אישית ללא YAML**: מחוונים ובחירות בעברית ב"התאמה אישית של העורכת" כותבים את `profiles/editorial_persona.yaml` בעצמם.
- **ספריית שורטס גלובלית** (`profiles/shorts_library/`), משותפת לכל הפרויקטים: דירוג של 1–5 כוכבים עם הסבר, שמות ייחודיים, ייבוא מ-URL דרך `yt-dlp` או מקובץ MP4 מקומי, ובחירה לכל פרויקט מה לכלול.
- **נגן מובנה** עם גלילה לפי HTTP Byte-Range, כתוביות עבריות חיות (WebVTT), כפתורי ‎±1 מילה להזזת גבולות חיתוך, ותצוגה מקדימה של כל שורט.
- **ייצוא**: מאסטר MP4 ו-SRT עברי (UTF-8 BOM + RLM), דוח זמנים, תמליל, ציר זמן ל-Premiere (`.xml`), DaVinci Resolve (`.fcpxml`), `.otio` ו-`Markers_Resolve.edl`.

---

## 🧭 איך זה עובד

| שלב | מה נעשה | קלט | פלט עיקרי |
| :--- | :--- | :--- | :--- |
| 1. Ingest | נרמול מדיה, שמע 48kHz / 16kHz, מעטפת אנרגיה, דגימת חדר שקט | `input/` | `.studio/cache/` |
| 2. Transcribe | תמלול עברי בתהליך נפרד, עם המשך מנקודה שנקטעה | שמע 16kHz | `.studio/transcript.json` |
| 3. Decide | החלטות עריכה ושורטס (Rough-Cut או AI) | תמלול + דוח / פרסונה | `.studio/decisions.json` |
| 4. Review | בדיקה אנושית (אופציונלי), עם עצירה לפני ייצוא | החלטות | `.studio/review.json` |
| 5. Optimize | מיפוי הזמנים לרשת פריימים מדויקת | החלטות + נכסים | `.studio/offset_map.json` |
| 6. Export | מאסטר, כתוביות, שורטס, ציר זמן | מיפוי הזמנים | `output/` |

כל שלב כותב מפתח מטמון דטרמיניסטי. שינוי הגדרה מריץ מחדש רק את השלבים שהושפעו.

---

## 🚀 התחלה מהירה

### דרישות מוקדמות
- **Python 3.11+** עם `FFmpeg` ו-`FFprobe` ב-`PATH`
- **Node.js 20+**
- **Rust + Microsoft C++ Build Tools**, נדרש רק לבניית מעטפת Tauri (ראו למטה)
- **אופציונלי:** מפתח Gemini (יש שכבה חינמית) או Anthropic לשורטס אוטומטיים

### התקנה

```powershell
# 1. סביבת Python של המנוע
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
# לפיתוח ובדיקות (pytest וכלי בדיקה נוספים):
# .venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# 2. תלויות ממשק המשתמש
cd ..\frontend
npm install
```

### הרצה מקומית (לפני בניית Rust)

שני תהליכים, בשני חלונות:

```powershell
# חלון 1: גשר שרת מקומי (127.0.0.1 בלבד)
cd backend
.venv\Scripts\python.exe -m podcast_engine dev-server --port 8765 --workspace C:\Podcasts
```

```powershell
# חלון 2: ממשק המשתמש בדפדפן
cd frontend
npm run dev
```

פתחו את `http://localhost:1420` (זו הכתובת שה-Vite מגדיר). הבאנר בראש המסך מאשר שהגשר מחובר. בלי הגשר הממשק עובד על נתוני דמה.

### ספריית שורטס מקישורים
`yt-dlp` מותקן כחלק מ-`requirements.txt` (בגרסה מוצמדת). לבדיקה: `.venv\Scripts\python.exe -m yt_dlp --version`.
אם `yt-dlp` חסום מהרשת שלכם, המערכת תציג הודעה בעברית ואפשר להעלות MP4 ידנית.

### בדיקות

```powershell
# backend (מתוך תיקיית backend)
.venv\Scripts\python.exe -m pytest tests\unit -q
.venv\Scripts\python.exe scripts\gen_schemas.py --check

# frontend (מתוך תיקיית frontend)
npm test
npm run build
```

---

## 📦 אריזה לשולחן העבודה (Tauri)

הצעדים האלה דורשים Rust ו-PyInstaller:

```powershell
# 1. בדיקות מעטפת Rust
cd frontend\src-tauri
cargo test
cargo clippy --all-targets -- -D warnings

# 2. FFmpeg בגרסת LGPL (נעילה לפי hash)
cd ..\..\backend
.venv\Scripts\python.exe scripts\fetch_ffmpeg.py --url <LGPL-zip-URL> --sha256 <hash>

# 3. חבילת המנוע
.venv\Scripts\python.exe scripts\bundle_sidecar.py

# 4. מסך הבנייה
cd ..\frontend
npm run tauri build

# 5. בדיקת שחרור
cd ..\backend
.venv\Scripts\python.exe scripts\verify_release.py --smoke
```

`<LGPL-zip-URL>` ו-`<hash>` מוגדרים בכוונה כמציינים מקום: הם נקבעים בעת הבנייה, לא בקוד.

---

## 🗂️ מבנה הפרויקט

```
backend/podcast_engine/   מנוע Python (ingest, transcribe, decide, review, export)
backend/scripts/          כלי בנייה, סכמות, מחלצי דוגמאות שורטס
backend/tests/            unit / integration
frontend/src/             ממשק React בעברית (RTL)
frontend/src-tauri/       מעטפת Tauri v2 (Rust)
docs/                     מדריך משתמש, ארכיטקטורה, היסטוריית החלטות
```

לפרטי מודולים: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). מצב הפרויקט והצעדים הבאים: [HANDOFF.md](HANDOFF.md).
