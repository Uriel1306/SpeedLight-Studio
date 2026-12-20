const YT_HOSTS = new Set(["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"]);
const YT_ID = /^[A-Za-z0-9_-]{11}$/;
const URL_SCHEME = /^[a-zA-Z][a-zA-Z0-9+.-]+:/;

export function isUrlSource(raw: string): boolean {
  return URL_SCHEME.test(raw.trim().replace(/^"(.*)"$/, "$1"));
}

/** Extract an 11-char YouTube video id (including watch?v=...&list=... links), or return a Hebrew validation error. */
export function validateYoutubeVideoUrl(raw: string): { ok: true; id: string; url: string } | { ok: false; error: string } {
  const s = raw.trim().replace(/^"(.*)"$/, "$1");
  if (!s || s.length > 2048 || /[\x00-\x1f\x7f\s]/.test(s)) return { ok: false, error: "קישור ה-YouTube אינו תקין" };
  let u: URL;
  try {
    u = new URL(s);
  } catch {
    return { ok: false, error: "קישור ה-YouTube אינו תקין" };
  }
  const host = u.hostname.toLowerCase().replace(/\.$/, "");
  if ((u.protocol !== "http:" && u.protocol !== "https:") || u.username || u.password || !YT_HOSTS.has(host)) {
    return { ok: false, error: "נתמכים רק קישורים לסרטוני YouTube" };
  }
  const parts = u.pathname.split("/").filter(Boolean);
  let id = "";
  if (host === "youtu.be") id = parts[0] ?? "";
  else if (parts[0] === "watch" || parts.length === 0) id = u.searchParams.get("v") ?? "";
  else if (parts.length >= 2 && (parts[0] === "shorts" || parts[0] === "live" || parts[0] === "embed")) id = parts[1] ?? "";
  if (!YT_ID.test(id)) {
    if (parts[0] === "playlist" || u.searchParams.has("list")) {
      return { ok: false, error: "יש להדביק קישור לסרטון YouTube בודד (לא לפלייליסט שלם)" };
    }
    return { ok: false, error: "לא נמצא מזהה סרטון תקין בקישור ה-YouTube" };
  }
  return { ok: true, id, url: s };
}
