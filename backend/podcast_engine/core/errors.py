"""Engine error catalogue: stable codes, retryability, Hebrew UI messages (ARCHITECTURE §6.6).

The UI translates by `code` (frontend i18n); `he_message` here is the default text sent over IPC and
used by the CLI, so every code has one and a test enforces it.
"""
from __future__ import annotations

from .log import scrub

# code -> (Hebrew message, retryable)
CATALOG: dict[str, tuple[str, bool]] = {
    "E_NOT_READY_FOR_MORE_SHORTS": ("אפשר להפיק שורטס נוספים רק לפרק שכבר עבר עריכה אוטומטית עם AI והופק", False),
    "E_CUT_OUTDATED": ("ההגדרות, התמלול או מדריכי הערוץ השתנו מאז שהחיתוך הזה נוצר. העריכות שלך נשמרו ולא הופעל דבר", False),
    "E_LOCAL_ONLY": ("הפרויקט במצב מקומי בלבד (NDA): לא נשלח מידע לשירותי ענן", False),
    "E_ASR_INIT": ("אתחול התמלול נכשל: סוג החישוב הנדרש לא נתמך במחשב זה", False),
    "E_ASR_CRASH": ("מנוע התמלול קרס. ניתן להמשיך מהקטע האחרון שהושלם", True),
    "E_WORKSPACE_NOT_FOUND": ("תיקיית סביבת העבודה לא נמצאה. ייתכן שהכונן החליף אות", True),
    "E_WORKSPACE_NOT_WRITABLE": ("אין הרשאת כתיבה לתיקיית סביבת העבודה", False),
    "E_WORKSPACE_MARKER_MISMATCH": ("התיקייה שנבחרה שייכת לסביבת עבודה אחרת", False),
    "E_STORAGE_UNAVAILABLE": ("הכונן אינו זמין (נותק באמצע העבודה?). חברו אותו שוב והמשיכו", True),
    "E_FS_UNSUPPORTED": ("מערכת הקבצים (FAT32) אינה תומכת בקבצים גדולים מ-4GB. בחרו כונן NTFS או exFAT", False),
    "E_SOURCE_CHANGED": ("קובץ המקור השתנה מאז העיבוד האחרון", False),
    "E_INPUT_NOT_SETTLED": ("הקובץ עדיין מועתק או נעול. המתינו לסיום ההעתקה", True),
    "E_PROTOCOL": ("הודעה לא תקינה בין הממשק למנוע", False),
    "E_INIT_REQUIRED": ("המנוע טרם אותחל", False),
    "E_BUSY": ("עיבוד אחר כבר רץ", True),
    "E_SOURCE_NOT_FOUND": ("קובץ המקור לא נמצא", False),
    "E_UNSUPPORTED_MEDIA": ("סוג הקובץ אינו נתמך", False),
    "E_FFPROBE": ("קריאת פרטי המדיה נכשלה", False),
    "E_YTDLP_MISSING": ("רכיב ההורדה yt-dlp לא מותקן. ניתן להעלות את הסרטון כקובץ MP4 מקומי במקום", False),
    "E_DOWNLOAD_BLOCKED": ("ההורדה נכשלה או נחסמה על ידי האתר. הורידו את הסרטון ידנית והעלו אותו כקובץ MP4", True),
    "E_DUPLICATE_NAME": ("כבר יש שורט בשם הזה בספרייה. בחרו שם אחר", False),
    "E_NO_AUDIO": ("בסרטון אין רצועת שמע. הוסיפו קובץ שמע חיצוני או בחרו סרטון אחר", False),
    "E_EMPTY_INPUT": ("הקובץ ריק (0 בתים). ייתכן שההעתקה נכשלה, נסו להעתיק אותו מחדש", False),
    "E_CORRUPT_MEDIA": ("הקובץ פגום או שאינו קובץ וידאו/שמע תקין", False),
    "E_DISK_SPACE": ("אין מספיק מקום פנוי בדיסק", False),
    "E_LOW_RAM": ("אין מספיק זיכרון פנוי", True),
    "E_MODEL_MISSING": ("מודל התמלול לא נמצא. הורידו אותו במסך ההגדרות", False),
    "E_MODEL_DOWNLOAD": ("הורדת המודל נכשלה", True),
    "E_INVALID_ARGUMENT": ("ערך לא תקין בהגדרות", False),
    "E_API_KEY_MISSING": ("חסר מפתח API לספק הבינה המלאכותית שנבחר", False),
    "E_API_AUTH": ("מפתח ה-API נדחה על ידי הספק", False),
    "E_BUDGET_CAP_REACHED": ("הגעת לתקרת התקציב שהגדרת. ניתן להגדיל או לאפס בהגדרות", False),
    "E_JOB_STALLED": ("העבודה נתקעה ולא התקדמה זמן רב, ולכן נעצרה. אפשר להפעיל אותה שוב מיד", True),
    "E_API_RATE_LIMIT": ("חרגתם ממכסת הבקשות. נסו שוב בעוד רגע", True),
    "E_API_DAILY_QUOTA": ("מכסת ה-AI היומית (או כל המודלים החינמיים) נוצלה. כל ההתקדמות והתמלול נשמרו בבטחה — הזינו מפתח API אחר בהגדרות או המשיכו מאוחר יותר", True),
    "E_API_OVERLOADED": ("השירות עמוס כרגע", True),
    "E_API_MODEL_UNAVAILABLE": ("המודל שנבחר אינו קיים או שאין למפתח גישה אליו", False),
    "E_API_REFUSAL": ("הספק סירב לעבד את התוכן", False),
    "E_API_NETWORK": ("אין חיבור לרשת", True),
    "E_API_BAD_REQUEST": ("ספק ה-AI דחה את הבקשה (פורמט או הגדרות לא תקינים)", False),
    "E_API_UNEXPECTED": ("הקריאה לספק ה-AI נכשלה בשגיאה לא צפויה", True),
    "E_API_SDK_MISSING": ("רכיב ה-SDK של ספק הבינה המלאכותית חסר בהתקנה. התקינו מחדש את התוכנה", False),
    "E_LLM_INVALID_OUTPUT": ("תשובת הבינה המלאכותית אינה תקינה", True),
    "E_REPORT_PARSE": ("לא ניתן לקרוא את דוח העריכה", False),
    "E_REPORT_EMPTY": ("דוח העריכה ריק", False),
    "E_ASSET_MISSING": ("קובץ נכס חסר (פתיח/ביט)", False),
    "E_PATH_POLICY": ("הנתיב אינו מותר", False),
    "E_PROJECT_LOCKED": ("הפרויקט פתוח בתהליך אחר", True),
    "E_STATE_CORRUPT": ("קובץ מצב הפרויקט פגום", False),
    "E_ENCODER_MISSING": ("ל-FFmpeg המצורף אין מקודד H.264 זמין", False),
    "E_RENDER_FAILED": ("יצירת הסרטון נכשלה", True),
    "E_OUTPUT_LOCKED": ("קובץ התוצר נעול על ידי תוכנה אחרת", True),
    "E_CANCELLED": ("העיבוד בוטל", False),
    "E_PERSONA_INVALID": ("קובץ הפרסונה אינו תקין", False),
    "E_ASSETS_INVALID": ("מפת הנכסים אינה תקינה", False),
    "E_CHUNK_PLAN": ("תכנון קטעי התמלול נכשל", False),
    "E_NOT_IMPLEMENTED": ("הפעולה טרם מומשה", False),
    "E_TIMELINE_EMPTY": ("לא נותרו קטעים לשמירה לפי הדוח", False),
    "E_REPORT_MISSING": ("לא נבחר דוח עריכה למצב רף קאט", False),
    "E_INTERNAL": ("שגיאה פנימית במנוע", False),
}

# warnings (never raised; emitted as `warning` events)
WARNINGS: dict[str, str] = {
    "W_AUDIO_SYNC_LOW": "לא נמצא סנכרון אמין בין האודיו החיצוני לווידאו. הוחל סנכרון אפס. בדקו ידנית שהקול והתמונה תואמים",
    "W_LLM_REMOVAL_CAP": "המודל הציע להסיר יותר ממחצית הפרק. בוצעו רק ההסרות שנכנסות במגבלה, והשאר נשארו בפרק",
    "W_BUDGET_FALLBACK_FREE": "תקרת התקציב בתשלום נוצלה — ממשיך אוטומטית במודל חינמי",
    "W_AI_SKIPPED_NO_KEY": "לא הוגדר מפתח API, לכן התובנות האוטומטיות דולגו. השורט נשמר בספרייה",
    "W_AI_SKIPPED": "ניסוח התובנות האוטומטי נכשל. השורט נשמר בספרייה בלעדיו",
    "W_PERSONA_SYNC_FAILED": "הספרייה נשמרה, אך עדכון קובץ הפרסונה נכשל. בדקו את הפרסונה בהגדרות",
    "W_LOW_RAM": "מעט זיכרון פנוי. סגרו דפדפנים ותוכנות כבדות כדי להאיץ את העיבוד",
    "W_CACHE_REDIRECTED": "קבצי העבודה הזמניים הועברו לכונן אחר כי אין מספיק מקום בכונן הפרויקט",
    "W_CHUNK_NO_SILENCE": "לא נמצאה שקיקה בין קטעי התמלול; נוספה חפיפה קצרה",
    "W_INSIGHTS_FAILED": "הסרטונים נסרקו, אבל עדכון התובנות בעזרת ה-AI נכשל. אפשר ללחוץ ״רענן תובנות״ שוב",
    "W_IDEAS_SKIPPED": "רעיונות הכותרות והתקציר לא נוצרו הפעם (החיתוך עצמו תקין)",
    "W_CUES_FAILED": "זיהוי חיתוכי המצלמה נכשל. העריכה ממשיכה, והחיבורים יסומנו לבדיקה ידנית",
    "W_TOPIC_MAP_FALLBACK": "מפת הנושאים לא הייתה שמישה, ולכן הפרק חולק לקטעים שווים. כדאי לבדוק את הקטעים שהוסרו",
    "W_EPISODE_UNDER_MIN": "הפרק הערוך קצר מאורך המינימום. אפשר להחזיר נושאים במפת הנושאים",
    "W_EPISODE_OVER_TARGET": "הפרק עדיין ארוך מיעד האורך: לא נמצא קיצוץ נוסף שלא פוגע בחסות או מקצר יותר מדי. אפשר להסיר נושאים ידנית",
    "W_SEAM_CHECK_SKIPPED": "בדיקת ההקשר בחיבורים לא רצה הפעם (החיתוך עצמו תקין)",
    "W_BOUNDARY_SKIPPED": "בדיקת הרצף בין החיתוכים לא רצה הפעם (החיתוך עצמו תקין)",
    "W_IDEAS_QUOTA": "מכסת Gemini החינמית נגמרה לפני שנוצרו הכותרות. לחצו ״צור כותרות״ מאוחר יותר, או בחרו מודל אחר",
    "W_LLM_FREE_TIER": "בגרסה החינמית של Gemini גוגל עשויה להשתמש בתוכן לשיפור המוצרים שלה",
    "W_VFR_DETECTED": "קצב הפריימים של הווידאו אינו קבוע (VFR)",
    "W_NO_ROOM_TONE": "לא נמצא קטע שקט מספיק לשימוש כרעש חדר",
    "W_VFR_CONFORMED": "הווידאו הומר לקצב פריימים קבוע (CFR) לפני העריכה",
    "W_REVIEW_AUTO_APPROVED": "הסקירה אושרה אוטומטית (ממשק CLI)",
    "W_REVIEW_OVERRIDES_STALE": "ההחלטות השתנו מאז הסקירה הקודמת, ולכן שינויי הסקירה הישנים לא הוחלו",
    "W_ASSET_MISSING": "קובץ נכס חסר: הוא לא ייכנס לסרטון",
    "W_ANCHORS_NEED_REVIEW": "חלק מעוגני הדוח אינם ודאיים ודורשים בדיקה",
    "W_TIER_CHANGED": "זיכרון פנוי השתנה: תוכנית העיבוד עודכנה",
    "W_JOIN_REENCODED": "חיבור ללא קידוד מחדש לא היה אפשרי: הווידאו קודד מחדש",
    "W_SHORTS_UNDER_MIN": "נמצאו פחות קליפים מהמינימום שהוגדר בפרסונה",
    "W_LLM_UNKNOWN_ID": "המודל החזיר מזהי משפט לא קיימים; הם התעלמו",
    "W_AUTO_LOCAL_ONLY": "מצב מקומי בלבד: בוצע ניקוי דטרמיניסטי בלבד, ללא הצעות בינה מלאכותית וללא קליפים",
    "W_STAGE_NOT_IMPLEMENTED": "שלבים נוספים טרם מומשו בגרסה זו",
    "W_SYNC_SKIPPED": "סנכרון האודיו לא בוצע הפעם. הווידאו נשמר ללא סנכרון, ואפשר לבדוק אותו ידנית",
    "W_SMARTCUT_FALLBACK": "חיתוך חכם לא זמין, נעשה קידוד מלא",
}


def _scrub_deep(v: object) -> object:
    """Recursively scrub every string inside dicts/lists/tuples (exception text in `details` may echo an API key)."""
    if isinstance(v, str):
        return scrub(v)
    if isinstance(v, dict):
        return {k: _scrub_deep(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_scrub_deep(x) for x in v]
    if isinstance(v, tuple):
        return tuple(_scrub_deep(x) for x in v)
    return v


class EngineError(Exception):
    def __init__(self, code: str, he_message: str | None = None, *, retryable: bool | None = None,
                 details: dict | None = None, stage: str | None = None):
        default_msg, default_retry = CATALOG.get(code, CATALOG["E_INTERNAL"])
        self.code = code
        self.he_message = he_message or default_msg
        self.retryable = default_retry if retryable is None else retryable
        self.details = details or {}
        self.stage = stage
        super().__init__(f"{code}: {self.he_message} {self.details or ''}".strip())

    def to_payload(self) -> dict:
        tech = str(self.details.get("technical") or "") or f"{self.code} {self.details}".strip()
        p = {"code": self.code, "retryable": self.retryable, "he_message": self.he_message,
             "details": _scrub_deep(self.details), "error_code": self.code, "message_he": self.he_message,
             "technical_detail": scrub(tech)[:900]}
        if self.stage:
            p["stage"] = self.stage
        return p


class Cancelled(EngineError):
    def __init__(self, stage: str | None = None):
        super().__init__("E_CANCELLED", stage=stage)
