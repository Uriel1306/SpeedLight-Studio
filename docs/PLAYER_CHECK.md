# Real-player check of Hebrew captions (manual, ~2 minutes)

Automated tests assert the bytes (UTF-8 BOM, `U+200F` RLM at the start of every text line, CRLF-free blocks). Only a real player proves
the rendering. Run after any change to `export/captions_writer.py` and before each release.

```powershell
cd backend
.venv\Scripts\python.exe scripts\make_player_check.py $env:TEMP\player_check
```

Open `player_check.mp4` in **VLC** and in the **Windows media player** (the same-name `.srt` loads automatically; otherwise load it by hand).

| # | Expect | VLC | Windows |
|---|--------|-----|---------|
| 1 | Hebrew letters (not `×©×œ×•×`): the BOM was honoured | | |
| 2 | Line 1 reads right-to-left, `!` at the LEFT end of the line | | |
| 3 | `100%` and the parentheses sit on the correct sides (no mirrored brackets) | | |
| 4 | The English words in cue 2 keep their order and do not flip the sentence | | |
| 5 | Quotes `״ ״`, `—` and `ג'ינס` render, not boxes | | |
| 6 | Cues change at 0 s, 2 s, 4 s with the picture (the burned-in test clock) | | |

Failure notes: mojibake = BOM missing; mirrored punctuation = RLM missing (`subtitles.rtl_mode: rlm`); wrong timing = see `offset_map.json`.
