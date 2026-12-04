# Engineering decisions

The key design choices, what they achieve, and where to find them in the code
(modules in `app/`, scripts in `scripts/`).

## Local AI

| Decision | Effect | Where |
|---|---|---|
| Local models (faster-whisper, pysbd, Argos Translate, FFmpeg) instead of AI APIs | Speech and transcripts never go to a model provider; no API key or usage cost | `media_pipeline.py`, `voice_review.py`, `scripts/run.sh` (`HF_HUB_OFFLINE=1`) |
| Whisper on CPU with int8 quantisation, `small` by default | Runs without a GPU; model size configurable via `WHISPER_MODEL` | `config.py`, `WhisperModel(..., device='cpu', compute_type='int8')` |
| Complete sentences as study units | Clips never cut a sentence by word count or pause; unpunctuated speech stays together and is marked as uncertain | `media_pipeline.learning_phrases` |
| Second recognition pass without the voice filter when the result is sparse | Music or quiet speech is not discarded | `media_pipeline.process` |
| Exact answer matching after normalisation, no fuzzy or AI grading | Wrong articles, endings, negation or word order are not accepted | `review.matches` |

## Runtime and reliability

| Decision | Effect | Where |
|---|---|---|
| Long polling with a standard-library core | Outbound HTTPS only: no web server, inbound port or certificate | `bot.main`, `media_bot.TelegramAPI` |
| Media jobs in subprocesses with a bounded queue (3), a 30-minute timeout and process-group kill | Long jobs never block the bot; time and resources are bounded; `/cancel` stops a running job | `media_bot.MediaManager` |
| Voice model in a long-lived worker that exits after 10 idle minutes | The model stays loaded between answers; memory is released when idle | `voice_review.VoiceAnswers` |
| Voice results written on the polling thread; media drafts in a separate database with short-lived connections | The main SQLite connection is used by one thread only | `voice_review.py`, `media_bot.py` |
| Fixed review ladder 3 h → 10 h → 1 d → 3 d → 5 d → 10 d | Deterministic due times; mistakes bring a card back sooner | `review.INTERVALS`, `review.next_stage` |
| Schema created and migrated at every start | Updates apply to existing data automatically | `Bot.__init__` |
| Bot messages tracked and deleted when a screen changes | The chat stays clean; only recorded message IDs are deleted | `Bot.clear_command_messages` |

## Security and deployment

| Decision | Effect | Where |
|---|---|---|
| Invite-only access, per-user queries, one-time button tokens | Accounts are isolated; stale or replayed buttons do nothing | `MultiUserBot`, `Bot` |
| Polling errors logged by exception type only; token removed from the environment before workers start | Tokens, URLs and speech stay out of logs and child processes | `bot.main` |
| All settings from environment variables, validated before startup | No personal data in the code; invalid values fail fast with a clear message | `config.py`, `.env.example` |
| Models downloaded at first start into a volume, not baked into the image | Smaller image; a new `WHISPER_MODEL` needs no rebuild; later starts need no download | `scripts/setup_models.py`, `compose.yaml` volume |
| spaCy sentence cache for Argos built from the installed package | Translation works without network access | `scripts/setup_models.py` (`ensure_spacy_cache`) |
| Non-root container, `umask 077`, no secrets in the image | State files are private to the bot user | `Dockerfile`, `.dockerignore` |

## Review cycle

```
card added (due now)
  → hourly reminder 07:00–22:00 (account timezone), due cards only
  → not started within 24 h of the first reminder → counts as wrong
  → prompt: English side · answer: German, typed or spoken
  → exact match after normalisation → result with word-level correction
  → Easy: one step up · Medium: same step, again in 30 min · Hard: two steps back
```
