"""Title ideas on their own: a retry-aware generator shared by the cut and the Review button, and `regenerate` (titles for a finished cut, no re-cut)."""
from __future__ import annotations

import json
import time
from typing import Callable

from ..core.atomic import write_bytes_atomic, write_json_atomic
from ..core.errors import EngineError
from ..core.log import log
from ..models.timeline import Decisions
from ..workspace import profiles
from . import jobs

RETRY_AFTER_SEC = 65.0                       # a per-minute quota recovers in about a minute; a daily one does not (the second try then fails too)
IDEA_WARNINGS = ("W_IDEAS_SKIPPED", "W_IDEAS_QUOTA")


def generate_with_retry(ctx, client, persona, tr, dec, *, sleep: Callable[[float], None] = time.sleep):
    """Title ideas from `client`. On a rate limit: wait a minute, then retry once on a FRESH client. A free-model rotation keeps the models it
    skipped for the rest of its job, so one per-minute 429 during the cut must not doom the ideas call."""
    from ..intelligence import auto_edit, channel_style

    try:
        return channel_style.generate_ideas(client, persona, tr, dec)
    except EngineError as e:
        if e.code != "E_API_RATE_LIMIT" or e.details.get("daily_quota"):          # a daily quota does not clear in a minute: do not wait for nothing
            raise
        log("titles", "title ideas rate-limited; retrying once on a fresh client", level="WARN", code=e.code)
        sleep(RETRY_AFTER_SEC)
        fresh = auto_edit.client_for(ctx, persona)
        if fresh is None:
            raise
        return channel_style.generate_ideas(fresh, persona, tr, dec)


def regenerate(ctx: jobs.JobContext) -> bool:
    """Titles for a finished auto cut: rewrites decisions.json and the titles file, and clears the idea warnings on success. -> whether ideas were made."""
    from ..intelligence import auto_edit, channel_style
    from . import decide

    st = ctx.state
    art = st.stages["decide"].artifacts.get("decisions")
    if st.mode != "auto" or not art:
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "titles", "reason": "not_an_auto_cut"})
    f = ctx.abs(art)
    tr = decide.load_transcript(ctx)
    dec = Decisions.model_validate_json(f.read_text(encoding="utf-8"))
    persona = auto_edit.effective(profiles.load_persona(ctx.project_dir, st.settings.persona_path).persona, st.settings)
    client = auto_edit.client_for(ctx, persona)
    if client is None:
        raise EngineError("E_LOCAL_ONLY")
    ideas = generate_with_retry(ctx, client, persona, tr, dec)
    if ideas is None:
        return False
    channel_style.apply_ideas(dec, ideas)
    write_json_atomic(f, json.loads(dec.model_dump_json()))
    st.stages["decide"].warnings = [w for w in st.stages["decide"].warnings if w not in IDEA_WARNINGS]
    ctx.save()
    write_bytes_atomic(ctx.project_dir / "output" / "YouTube_Titles_And_Description.txt", channel_style.render_titles_txt(dec).encode("utf-8"))
    return True
