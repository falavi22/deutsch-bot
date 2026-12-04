# Reasoning

The main engineering decisions and the evidence for them. A reason is given
only where the code or the original documentation states it; otherwise the
row says what the code does.

## Decisions

| Decision | Reason (as documented) | Evidence |
|---|---|---|
| Local models (faster-whisper, Argos Translate, pysbd, FFmpeg) instead of AI APIs | No AI account, API key or paid API; no speech or transcript sent to a model provider | `media_bot.py` docstring; `run.sh` sets `HF_HUB_OFFLINE=1`; offline check in `STATUS.md` |
| Whisper `small`, CPU, int8 | Not documented; runs without a GPU | `WHISPER_MODEL` default; `device='cpu', compute_type='int8'` |
| Exact answer matching after normalisation, no fuzzy or AI grading | Do not "fuzzy-match away negation, wrong articles, inflections or word order" | `review.py` `matches()` comment |
| Complete sentences as study units | Word counts, conjunctions, segment starts and pauses do not prove a thought is complete | `media_pipeline.learning_phrases` docstring; replaced a six-word cap in development |
| Retry recognition without voice filtering when the result is sparse | Music or quiet speech can be removed by the filter | comment in `media_pipeline.process` |
| Fixed review ladder 3 h … 10 d; wrong = two steps back | Not documented | `review.py` `INTERVALS`, `next_stage` |
| Heavy work in subprocesses, bounded queues (3), timeouts, process-group kill | Not documented; bounds time and resources, and `/cancel` can stop a running job | `media_bot.run` (30 min), `voice_review` (180 s), queue `maxsize=3` |
| Voice model kept in a long-lived child that exits after 10 idle minutes | "Keeps the Whisper model loaded; exits when idle to free RAM" | `voice_review.transcribe_file` comment |
| Voice results are written by the polling thread; the media worker uses its own connection and database | Not documented beyond the comments | `voice_review` docstring ("DB writes stay on the polling thread"), `media_bot.draft` comment |
| Long polling, standard-library core | Outbound HTTPS only, no inbound port | `bot.py` docstring, `getUpdates` loop |
| SQLite, schema created and migrated at every start | Not documented; existing data is migrated in place | `Bot.__init__` |
| Never log exception text, URLs or speech | Exception text may contain credential-bearing URLs; never print private speech | comments in `bot.main` and `media_pipeline` |
| Bot messages are tracked and deleted when a screen changes | "So the chat does not fill up"; only recorded IDs, never guessed history | comments in `show_saved_videos`, `clear_command_messages`; Telegram's 48-hour deletion window |
| Configuration only through environment variables | Prepared for public release: no personal IDs or paths in the code | `config.py`, `.env.example` |
| Docker: models downloaded at first start into a volume, not baked into the image | Smaller image; a changed `WHISPER_MODEL` needs no rebuild | `docker-entrypoint.sh`, `setup_models.py` |

## Review cycle

```
card added (due now)
  → hourly reminder 07:00–22:00, only cards already due
  → Start within 24 h? ── no ──► counts as wrong (two steps back)
  → prompt: English side; answer: German text or voice (local Whisper)
  → match after normalisation? show result and correction
  → Easy: one step up · Medium: same step, again in 30 min · Hard: two steps back
  → next due time; 5 minutes without an answer ends the session
```

## Limitations
See Limitations in `README.md` and the open points in `STATUS.md`.
