"""SRT / TXT / timecodes report derived from the transcript through the offset map (ARCHITECTURE §6.5).

Hebrew: every cue line starts with U+200F (RLM) when `rtl_mode: rlm`; the file has a UTF-8 BOM when `bom: true`.
TXT timestamps are wrapped in LRI…PDI so they do not mirror inside an RTL line.
"""
from __future__ import annotations

from fractions import Fraction

from ..core import offsets as off
from ..core import timebase as tb
from ..models.timeline import OffsetMap
from ..models.transcript import Transcript

RLM, LRI, PDI = "\u200f", "\u2066", "\u2069"
GAP_SPLIT_SEC = Fraction(4, 5)


def _srt_ts(t: Fraction) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def kept_words(tr: Transcript, omap: OffsetMap) -> list[tuple[Fraction, Fraction, str, int]]:
    """(master_start, master_end, text, segment_index) for every word that survived the cut, in master order."""
    rate = off.rate_of(omap)
    out = []
    for w in tr.words:
        fs = tb.time_to_frame(tb.float_to_fraction(w.start), rate, "floor")
        ms = off.src_frame_to_master(omap, "V1", fs)
        if ms is None:
            continue
        fe = tb.time_to_frame(tb.float_to_fraction(w.end), rate, "ceil")
        me = off.src_frame_to_master(omap, "V1", max(fs, fe - 1))
        t0 = tb.frame_to_time(ms, rate)
        t1 = tb.frame_to_time((me if me is not None else ms) + 1, rate)
        seg = next(i for i, sg in enumerate(omap.segments) if sg.master_in <= ms < sg.master_in + sg.length)
        out.append((t0, max(t1, t0 + Fraction(1, 25)), w.text, seg))
    out.sort(key=lambda x: x[0])                          # a re-ordered cut: master order, not transcript order
    return out


CUE_MAX_CHARS = 36            # rolling captions: a cue is at most ~36 characters ...
CUE_MAX_SEC = 2.2             # ... or ~2.2 seconds, whichever comes first, so it never blankets the picture
ONE_LINE_CHARS = 20


def _balanced_lines(text: str, one_line: int = ONE_LINE_CHARS) -> list[str]:
    """1 line up to `one_line` characters, otherwise 2 lines split at the word boundary nearest the middle."""
    toks = text.split()
    if len(text) <= one_line or len(toks) < 2:
        return [text]
    best = min(range(1, len(toks)), key=lambda i: abs(len(" ".join(toks[:i])) - len(" ".join(toks[i:]))))
    return [" ".join(toks[:best]), " ".join(toks[best:])]


def build_cues(words: list[tuple[Fraction, Fraction, str, int]], max_chars: int = 42, max_lines: int = 2,
               max_cps: float = 17.0, cue_chars: int = CUE_MAX_CHARS,
               cue_sec: float = CUE_MAX_SEC) -> list[tuple[Fraction, Fraction, list[str]]]:
    cues, cur = [], []
    budget = min(cue_chars, max_chars * max_lines)

    def flush() -> None:
        if not cur:
            return
        text = " ".join(w[2] for w in cur)
        lines = _balanced_lines(text, min(ONE_LINE_CHARS, max_chars))
        t0, t1 = cur[0][0], cur[-1][1]
        need = Fraction(int(len(text) / max_cps * 1000), 1000)     # reading speed: stretch short cues
        cues.append((t0, max(t1, t0 + need), lines[:max_lines]))
        cur.clear()

    for w in words:
        if cur and (w[3] != cur[-1][3] or w[0] - cur[-1][1] > GAP_SPLIT_SEC or len(" ".join(x[2] for x in cur + [w])) > budget
                    or float(w[1] - cur[0][0]) > cue_sec):
            flush()
        cur.append(w)
        if w[2].endswith((".", "?", "!", "…")):
            flush()
    flush()
    for i in range(len(cues) - 1):                                  # never overlap the next cue
        if cues[i][1] > cues[i + 1][0]:
            cues[i] = (cues[i][0], cues[i + 1][0], cues[i][2])
    return cues


def write_srt(cues, rtl: bool = True, bom: bool = True) -> bytes:
    out = []
    for i, (a, b, lines) in enumerate(cues, 1):
        body = "\n".join((RLM + ln) if rtl else ln for ln in lines)
        out.append(f"{i}\n{_srt_ts(a)} --> {_srt_ts(b)}\n{body}\n")
    return (("\ufeff" if bom else "") + "\n".join(out)).encode("utf-8")


ASS_VERTICAL_CHARS, ASS_HORIZONTAL_CHARS = 20, 38      # per line: ~18-22 characters keep a 56px line inside a 1080px-wide vertical frame


def wrap_cue(text: str, width: int, max_lines: int = 2) -> list[list[str]]:
    """Greedy word wrap into lines of at most `width` characters, grouped into chunks of at most `max_lines` lines: a long cue becomes several
    short ones instead of one block that overflows the frame."""
    lines: list[str] = []
    cur = ""
    for tok in text.split():
        if cur and len(cur) + 1 + len(tok) > width:
            lines.append(cur)
            cur = tok
        else:
            cur = f"{cur} {tok}".strip()
    if cur:
        lines.append(cur)
    return [lines[i:i + max_lines] for i in range(0, len(lines), max_lines)] or [[]]


def _ass_ts(t: Fraction) -> str:
    cs = int(t * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def write_ass(cues, vertical: bool = True, rtl: bool = True) -> bytes:
    """Burn-in subtitles as ASS: a fixed PlayRes (1080x1920 vertical / 1920x1080 horizontal), `WrapStyle: 2` (no automatic wrap: lines are ours),
    bottom-centre `Alignment: 2` with `MarginV: 260` (above the app UI), font 56, at most 2 short lines per cue."""
    w, h = (1080, 1920) if vertical else (1920, 1080)
    width = ASS_VERTICAL_CHARS if vertical else ASS_HORIZONTAL_CHARS
    head = ("[Script Info]\nScriptType: v4.00+\n" f"PlayResX: {w}\nPlayResY: {h}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, "
            "StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Arial,56,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,0,2,60,60,260,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    out = [head]
    for a, b, lines in cues:
        chunks = wrap_cue(" ".join(lines), width)
        total = sum(len(" ".join(c)) for c in chunks) or 1
        t = a
        for c in chunks:
            dt = (b - a) * Fraction(len(" ".join(c)), total)
            body = "\\N".join((RLM + ln) if rtl else ln for ln in c)
            out.append(f"Dialogue: 0,{_ass_ts(t)},{_ass_ts(t + dt)},Default,,0,0,0,,{body}\n")
            t += dt
    return ("\ufeff" + "".join(out)).encode("utf-8")


def _hms(t: Fraction) -> str:
    s = int(t)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def write_txt(tr: Transcript, omap: OffsetMap, bom: bool = True) -> bytes:
    """One line per kept sentence: `⁦[HH:MM:SS]⁩ text` at the master time of the sentence's first kept word."""
    rate = off.rate_of(omap)
    lines = []
    for s in tr.sentences:
        ws = [w for w in tr.words if s.w0 <= w.id <= s.w1]
        kept = [w for w in ws if off.src_frame_to_master(omap, "V1", tb.time_to_frame(tb.float_to_fraction(w.start), rate, "floor")) is not None]
        if not kept:
            continue
        mf = off.src_frame_to_master(omap, "V1", tb.time_to_frame(tb.float_to_fraction(kept[0].start), rate, "floor"))
        lines.append((mf, f"{LRI}[{_hms(tb.frame_to_time(mf, rate))}]{PDI} {RLM}{' '.join(w.text for w in kept)}"))
    lines = [ln for _, ln in sorted(lines, key=lambda x: x[0])]
    return (("\ufeff" if bom else "") + "\n".join(lines) + "\n").encode("utf-8")


def tc(frame: int, rate: tb.Rate) -> str:
    fps = max(1, round(rate.num / rate.den))
    return f"{frame // (fps * 3600):02d}:{frame // (fps * 60) % 60:02d}:{frame // fps % 60:02d}:{frame % fps:02d}"


def _edl_tc(frame: int, rate: tb.Rate) -> str:
    fps = max(1, round(rate.num / rate.den))
    return f"{frame // (fps * 3600):02d}:{frame // (fps * 60) % 60:02d}:{frame // fps % 60:02d}:{frame % fps:02d}"


def edl_events(omap: OffsetMap) -> list[str]:
    """CMX3600-style event list of the master (one event per segment): reel V1 for source cuts, the asset key for inserts.
    Source times are the ORIGINAL source frames, so an editor can re-conform the same cut in any NLE."""
    rate = off.rate_of(omap)
    L = []
    for i, s in enumerate(omap.segments, 1):
        n = s.length
        if s.kind == "source":
            reel, a, b = "V1", s.src_in, s.src_out
        else:
            reel, a, b = (s.asset or "ASSET")[:8].upper(), 0, n
        L.append(f"{i:03d}  {reel:<8} AA/V  C        {_edl_tc(a, rate)} {_edl_tc(b, rate)} "
                 f"{_edl_tc(s.master_in, rate)} {_edl_tc(s.master_in + n, rate)}")
        if s.kind == "asset":
            L.append(f"* FROM CLIP NAME: {s.asset}")
    return L


def youtube_chapters(omap: OffsetMap, min_sec: int = 10, min_count: int = 3) -> list[tuple[int, str]]:
    """0:00 + every SPONSOR / SPONSOR_END / BEAT / CHAPTER (AI chapters) marker. YouTube needs >= 3 chapters, the first at 0:00 and each >= 10 s; otherwise []."""
    rate = off.rate_of(omap)
    fps = max(1, round(rate.num / rate.den))
    pts = {0: "פתיחה"}
    for m in sorted(omap.markers, key=lambda m: m["master_frame"]):
        if m["category"] in ("SPONSOR", "SPONSOR_END", "BEAT", "CHAPTER"):
            f, label = int(m["master_frame"]), (m.get("note") or m["category"]).strip() or m["category"]
            if f == 0:
                pts[0] = label                                    # a programme that opens with a sponsor keeps that label
            else:
                pts.setdefault(f, label)
    frames = sorted(pts)
    out: list[tuple[int, str]] = []
    for f in frames:
        if out and f - out[-1][0] < min_sec * fps:
            continue
        out.append((f, pts[f]))
    if out and omap.master_frames - out[-1][0] < min_sec * fps and len(out) > 1:
        out.pop()
    return out if len(out) >= min_count else []


def _yt_ts(frame: int, rate: tb.Rate) -> str:
    sec = int(frame * rate.den // rate.num)
    h, m, s = sec // 3600, sec // 60 % 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def write_timecodes(omap: OffsetMap, keep_conf: dict[str, str] | None = None) -> bytes:
    """`timecodes_report.txt`: segments (master <-> source), markers, EDL mapping, YouTube chapters."""
    rate = off.rate_of(omap)
    L = [f"# master {omap.fps.num}/{omap.fps.den} fps — {tc(omap.master_frames, rate)} total", ""]
    for i, s in enumerate(omap.segments, 1):
        if s.kind == "source":
            c = (keep_conf or {}).get(s.keep or "", "")
            L.append(f"{i:03d} SOURCE {s.keep or ''} master {tc(s.master_in, rate)}–{tc(s.master_in + s.length, rate)}"
                     f"  src {tc(s.src_in, rate)}–{tc(s.src_out, rate)}  J={s.audio_lead_frames}f {c}".rstrip())
        else:
            L.append(f"{i:03d} ASSET  {s.asset} master {tc(s.master_in, rate)}–{tc(s.master_in + s.length, rate)}")
    if omap.markers:
        L += ["", "# markers"]
        L += [f"{m['category']:5} {tc(m['master_frame'], rate)}  {m['note']}" for m in sorted(omap.markers, key=lambda m: m["master_frame"])]
    if omap.audio_patches:
        L += ["", "# audio patches (room tone)"]
        L += [f"PATCH {tc(p['master_in'], rate)}–{tc(p['master_in'] + p['frames'], rate)}" for p in omap.audio_patches]
    L += ["", "# EDL (CMX3600 mapping)", "TITLE: PodcastStudio master", "FCM: NON-DROP FRAME", ""] + edl_events(omap)
    ch = youtube_chapters(omap)
    if ch:
        L += ["", "# YouTube chapters"] + [f"{_yt_ts(f, rate)} {t}" for f, t in ch]
    return ("﻿" + "\n".join(L) + "\n").encode("utf-8")
