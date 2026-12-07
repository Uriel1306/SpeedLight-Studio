# CLAUDE.md

See [AGENTS.md](AGENTS.md) — it is the single source of project instructions (invariants, commands, Builder-Critic workflow, model routing).
## Token-Efficiency Rules (Mandatory)
- **Targeted Reads Only:** Never read entire large files when `grep`/line-ranges suffice; never re-read files already inspected in this turn.
- **Terse Output:** Keep tool-call narration to 1 short sentence max; no long recaps.
- **Fast Verification During Iteration:** Run only affected unit tests (`pytest tests/unit/test_X.py -q` / `npx vitest run X`) while coding. Run the slow full integration suite ONLY once at the very end of a milestone on an idle machine.
- **No Unsolicited Refactors:** Touch only files directly required by the task.