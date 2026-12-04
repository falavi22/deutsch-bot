# Deutsch flashcards

A small, dependency-free flashcard website for German practice.

## Open it

Open `index.html` in a browser. Keep `app.js` and `style.css` alongside it.

Alternatively serve the directory using any static web server. For example, from this directory with Python installed:

```bash
python3 -m http.server 8080 --bind 127.0.0.1
```

Then open http://localhost:8080 on that same machine.

## Features

- Add, edit, delete, and search cards.
- Shuffled practice: flip to reveal, then choose Got it or Practice again.
- Practice-again cards return later in the same session; progress resets for each session.
- JSON export and non-destructive import, with exact duplicate skipping.
- Responsive layout, keyboard-operable controls, no external dependencies or accounts.

## Storage

Cards are saved in browser localStorage, not on the server or in this project folder. Use the same browser and address/file location to access your cards. Browser privacy settings may prevent local file storage; if so, use a local web server. Export backups regularly, particularly before moving the app, changing browsers, or clearing browsing data. There is no multi-device sync or spaced-repetition scheduling in this first version.

## Telegram bot

`bot.py` provides a separate private Telegram bot using Python 3's standard
library and Telegram's HTTPS Bot API. It accepts only private messages from invited
accounts. Each account has separate cards, guided-entry state, and review sessions.
Single-use invitations expire after 24 hours; joining does not remove existing users.
Legacy cards are migrated to the configured owner, retaining their IDs.

Commands: `/start`, `/help`, `/add`, `/edit ID`, `/review`, `/list`, `/delete ID`, `/cancel`.
`/menu` and `/start` open a compact inline-button command menu. Help retains the
full guide with command buttons. Edit and Delete without an ID open a private,
paginated card picker; deletion from buttons requires confirmation. Menu Cancel
uses the full message router, so it also cancels media jobs. Telegram's native
Menu command list includes `/menu`; its appearance is controlled by Telegram.
Use `/list` to find a card ID, then `/edit ID`, or tap **Edit card** after revealing
a review answer. Send the updated German text, then the translation; `/skip` keeps
the current side. Both sides are saved together after the second step. `/cancel`
discards the draft. IDs and account ownership are preserved; duplicates are rejected.
Multiline quick entry also accepts a single `/add` followed by `German>\nEnglish;` blocks separated by a line containing only `#`. In this format, a final semicolon per block is optional; internal semicolons remain text.

Use `/add German text>English text; /add German text>English text;` to add one or many cards in a single message. Whitespace/newlines around entries and a trailing semicolon are allowed. Semicolons separate cards; each entry needs `>`. Invalid entries reject the whole batch; repeated German phrases are skipped even with a different translation, without changing their progress. Phrase matching ignores capitalization and extra whitespace, normalizes Unicode, and preserves punctuation and German letters. This applies to guided, legacy, and batch addition, including repeats within a batch, separately per account. New cards enable scheduled Start-button reminders. The older `/add German text | translation` and guided `/add` still work. Telegram review now prompts with the saved English translation and accepts German
text or voice answers. See spaced repetition below. Unfinished card entry and
active prompts reset on restart; saved review stages and due times do not.

The token and persistent SQLite database are outside this project in a private
state directory: `DEUTSCH_BOT_STATE`, default `~/.deutsch-bot` (token file
permissions 0600). Back up `cards.sqlite3` with SQLite's
backup API. Browser cards remain separate; automatic sync/import is not implemented
in the bot. Never commit the token or private database.

### Configuration

Copy `.env.example` to `.env` and set your own values; `run.sh` loads it.

| Variable | Required | Purpose |
|---|---|---|
| `DEUTSCH_BOT_OWNER_ID` | yes | Your numeric Telegram user ID (first authorised account) |
| `TELEGRAM_BOT_TOKEN` | one of the two | Bot token from @BotFather |
| `$DEUTSCH_BOT_STATE/token` | one of the two | Token file (0600), used when `TELEGRAM_BOT_TOKEN` is empty |
| `DEUTSCH_BOT_USERNAME` | no | If set, startup aborts when the token belongs to another bot |
| `DEUTSCH_BOT_STATE` | no | State directory, default `~/.deutsch-bot` |
| `DEUTSCH_BOT_PYTHON` | no | Interpreter, default `$DEUTSCH_BOT_STATE/venv/bin/python` |

Run with `./run.sh` after the media setup below. Only one instance can run at a time (file lock).
Automatic startup after a host restart is not configured; rerun the command
if the service stops. Telegram polling needs outbound HTTPS, no inbound port.

Tests: `python3 -m unittest discover -s . -p test_bot.py`.

## Independent voice/video lessons

Send German voice, audio, video, video notes, or an audio/video document to the bot.
For recordings longer than 10 minutes, first choose a 10-minute section (including the final shorter section). Choose **English or Persian** translation, then **1, 2, or 4 phrases per clip**. Each learning unit preserves a complete recognized sentence, even beyond six words. Pauses, recognition segments, and words such as “dein” are not sentence boundaries. Unpunctuated speech stays together rather than being cut into fragments. Audio uploads return audio clips; video uploads return **MP4 video clips only**, with German text and the selected translation in each video caption (no extra audio copies or transcript messages).

For audio uploads, every phrase is sent separately with its German text, selected translation, and an **Add flashcard** button. For video uploads, numbered phrases and translations appear in the video caption with a matching **Add flashcard** button for each phrase beneath the video. Saving is silent: only the tapped button changes to **✅Card Saved => Edit Card?**; tapping it runs the same `/edit ID` command handler for that saved card. Other phrase buttons remain unchanged. Saving enables automatic reviews. Duplicate German phrases link to the existing card and keep its schedule. Buttons use owner-scoped, persistent drafts in `media-cards.sqlite3` and saved-card links in `cards.sqlite3`, so delivered phrase buttons survive bot restarts and cannot save or edit another user's private phrase.

Delivery pauses after **exactly 10 phrases** when more remain, with **Continue** and **Stop** buttons. Four-phrase clips split as 4+4+2 at each checkpoint. Continue sends the next ten (or final remainder); stale/repeated continuation buttons do not queue duplicate batches. No completion message appears when all phrases have been delivered. Stop or `/cancel` frees pending temporary clips without deleting saved cards. Paused jobs free the worker for other accounts. No TXT transcript attachment is sent.

Limits: 19 MiB input, 24-hour source duration, at most 10 minutes processed per job, 1000 recognized short phrases, one job per account, one processing worker and three queued jobs. The selected section is processed before delivery starts; Continue controls sending, not transcription. Paused jobs keep temporary clips until Continue, Stop, cancellation, or process exit. Jobs/selections do not resume after restart; delivered flashcard buttons do. Temporary media is deleted after normal completion, failure or cancellation. Hard container kills may leave temporary media. Recognition, phrase boundaries and translations can be inaccurate, especially with singing/noise.

### No Codex dependency

The service talks directly to Telegram. Transcription runs locally using
[faster-whisper](https://github.com/SYSTRAN/faster-whisper); translation runs locally
using [Argos Translate](https://github.com/argosopentech/argos-translate).
FFmpeg cuts/re-encodes the clips. The models are downloaded once; ongoing media
processing requires no Codex account, OpenClaw agent turn, AI API key or paid API.
German → Persian is translated through English. Only Telegram carries user media;
no speech or transcript is sent to a model provider.

### Installation / restart

Use a dedicated Python 3.11+ virtual environment at `$DEUTSCH_BOT_STATE/venv`.
Install CPU-only PyTorch first (avoids large GPU dependencies), then requirements:

```sh
STATE_DIR="${DEUTSCH_BOT_STATE:-$HOME/.deutsch-bot}"
python3 -m venv "$STATE_DIR/venv"
"$STATE_DIR/venv/bin/pip" install torch --index-url https://download.pytorch.org/whl/cpu
"$STATE_DIR/venv/bin/pip" install -r requirements.txt
"$STATE_DIR/venv/bin/python" setup_models.py
./run.sh
```

`run.sh` sets the local model paths and offline mode. Never run two copies: the
existing lock rejects duplicate pollers. Keep `token`, `.env` and `cards.sqlite3` out of the
repository; never add them to source control. Downloading models and
installing dependencies needs internet access and several GB of free space.

Tests (dedicated virtualenv): `python -m unittest discover -s . -p 'test_*.py'`.

### Verified 2026-11-02

- 13 unit tests passed: existing cards and user isolation, media selection/cancel,
  size/duration guards, stale/cross-user callbacks, German sentence alignment,
  abbreviations, grouping and continuous coverage including the final remainder.
- With Python network connections blocked, a synthetic six-sentence German audio
  fixture produced three 2-sentence Ogg clips and English translations; a video
  fixture produced two 3-sentence MP4 clips and Persian translations. Outputs
  decoded successfully and durations matched their ranges.
- Recognition uses multilingual Whisper **small** (CPU INT8), not Codex. A
  synthetic-voice word was still misrecognized; this is not human-verified text.
- A real user-upload → Telegram clip-delivery check remains for the user's first
  sample.

### 10-minute sections (2026-11-02)

Only the chosen section is decoded for transcription and split into clips. Output
timestamps refer to the original recording. To process another section, resend
the recording and select it. The Telegram download size cap still applies to the
**whole upload**, not just the chosen section; larger videos must be compressed.

Section update checks: 16 unit tests passed. An offline 610-second fixture with
speech only after minute 10 produced two 3-sentence clips covering 600–610.84s
when selecting section 2. Missing-metadata duration probing also passed.

Video uploads now return audio-only Ogg/Opus voice clips by request. Section
selection, German text, translation, and original timestamps are unchanged.
The whole-upload size limit remains; extracting audio does not bypass it.

### Unpunctuated recordings and songs

Sparse one-sentence results for recordings of at least 15 seconds are retried
without the speech activity filter; the retry is retained only if it recovers
more words. Unpunctuated spans can use recognition segment boundaries or pauses
of at least one second as estimated phrase boundaries. The bot explicitly labels
this fallback. These are not guaranteed grammatical sentences; song recognition
and translation can remain inaccurate. Every group, including the remainder,
is delivered as audio plus translated text, without a TXT attachment.

### Short learning phrases (2026-11-03)

The 2/3/5 selection now counts short learning phrases, capped at six recognized
words each, even for long punctuated sentences. Clause markers, pauses and commas
are preferred within the cap; boundaries remain heuristic, not grammatical
guarantees. Each phrase is translated independently; all groups and the final
remainder are delivered. This does not improve song transcription accuracy.

### English → German spaced repetition (2026-11-03)

Adding a new card enables scheduled reminders; it does not ask immediately or append to an active session. Send `/review` to practice every saved card once in random order, including cards not yet due; practice does not change saved progress or due times. Use `/status` → **review now** for scheduled reviews through 23:59 today. Answer
in German by text or a Telegram voice message (60 seconds / 2 MB maximum).
The prompt uses the card's saved translation: use English on the back of cards.
`/cancel` stops the current session without grading unanswered cards. `/stop_review` has been removed. Five minutes without an answer also stops it. Voice submission and transcript confirmation each allow five minutes. Stopping keeps scheduled reminders enabled for unanswered cards.
`/pause` stops automatic reviews; adding a card resumes reminders. `/review` starts schedule-neutral random practice. `/cancel` stops the current
session (scheduled reminders remain enabled). Outside reviews, voice still opens
the existing lesson workflow.

- Correct: 3 hours → 10 hours → 1 day → 3 days → 5 days → 10 days, capped at 10 days.
- Wrong: move two interval positions backwards, floored at 3 hours. Revealing the
  answer counts as wrong. Intervals are measured from the answer time.
- Schedule and reminder enablement persist in SQLite, separately for every user.
  See the reminder-first schedule below. No host/container restart autostart exists.
- Matching is deterministic, not semantic AI: ignores capitalization, punctuation,
  and extra spaces, but preserves words, inflections, negation and umlauts. Save
  accepted variants as `Hallo / Guten Tag` on the German side. A rejected answer
  has an **Accept my answer instead** correction button, valid until another card
  is graded or an edit begins. This restores the progression from before the
  rejected answer, not from the penalized step.
- Voice uses the existing local faster-whisper model, in a bounded background
  queue with a subprocess timeout. Confirm the displayed transcript before grading;
  retry/cancel/recognition failure does not penalize a card. Late results and stale
  buttons cannot grade a different prompt. Recognition is not pronunciation scoring.
- Verified: 33 unit tests (review ladder, due boundaries, restart persistence,
  privacy, stale callbacks/results, confirmation, deletion/ID reuse, existing media).
- Live Telegram startup identity, singleton lock, one running poller, SQLite
  integrity and review schema verified. Actual Telegram voice
  upload/confirmation remains to be exercised by the user. Updated 2026-11-03:
  41 tests passed, including atomic quick-add batches, duplicate schedule
  preservation, and review queue integration.


### Reminder-first scheduled reviews (2026-11-04)

50 tests passed. Existing cards/progress preserved.

- New cards enable scheduling but do not open or append to a review session.
- Check due cards at 07:00, 10:00, 13:00, 16:00, 19:00, and 22:00 in the user's
  IANA timezone. Send only `# N Cards to review #` with a **Start** button.
  A delayed tick catches up within daytime (22:00's minute is the final window).
  Empty checks and successful reminders consume that slot, persisted across restart.
- Start opens the currently due, notified cards one by one. It cancels their
  missed-start deadline. `/review` still practices all cards in random order.
- A card not started within 24 elapsed hours of its first successful reminder
  counts wrong once: back two stages, minimum three hours. Repeated reminders
  never extend the deadline. Deadline processing is silent during quiet hours.
- Starting a session, then stopping or timing out after five minutes, does not
  count as a missed start. Unanswered cards can be reminded at the next check.
  `/pause` cancels outstanding deadlines and disables reminders.
- `reminders` persists per-user timezone, last slot, and Start token;
  `review_waiting` persists first notification per card. Existing schedule rows
  are preserved. Default timezone for newly initialized users is UTC.
- Multiline `/add` blocks separated by a hash-only line already accept no semicolons;
  this exact format is covered by the reminder test suite as well.

### Voice answer auto-accept (2026-11-04)

Matching voice transcripts now grade immediately and advance the review; only
unmatched transcripts request confirmation. Existing matching rules and stale
result protection remain in use. All 50 tests pass, including unmatched
confirmation, automatic acceptance, and duplicate result rejection. Live voice
upload flow not independently exercised.

### Review status and early start (2026-11-04)

`/status` shows the total cards, due-now count, reminder enablement, and upcoming
batches grouped by remaining minutes (rounded up). Up to eight batches have
individual Start now / Start early buttons; further cards are summarized, with
`/review` available for all cards. Countdown times are actual card due times,
not reminder delivery slots. Status never starts a review or missed-start timer.
Buttons are account-scoped, single-use in-memory snapshots; a fresh `/status` or
restart invalidates old buttons. Changed schedules are excluded at start. Active
reviews/entry cannot be overwritten. Starting removes missed-start deadlines only
for selected cards; normal grading schedules from answer time. Paused reminders
stay paused. Missed-start penalties still apply before an early start.

Verified: 56 tests passed. Live user button interaction remains unverified.

### Simplified status (2026-11-04)

Replaces countdown batches with N cards due now and M cards due today. Today
means later today (excluding due-now cards) in the configured timezone. Keeps
due-now and today-early Start buttons with the same snapshot safeguards. 57
tests passed, including Berlin midnight cutoff.

### Timeout review-message cleanup (2026-11-04)

Five-minute inactivity cleanup now deletes recorded bot review prompts, grading
feedback, verdict corrections and voice-confirmation/failure messages, then keeps
the existing stopped notice. User answers, commands, lessons, status and reminder
messages are untouched. Saved card progress and reminder scheduling are unchanged.
Message IDs are stored per user in `review_messages`, persist across restarts,
and are deleted through Telegram `deleteMessages` in batches of up to 100.
Records older than Telegram's 48-hour deletion window are discarded. API failure
leaves IDs for the next timeout and does not prevent the stopped notice.
Messages sent before this update were not recorded and cannot be cleaned this way.

60 tests passed, including cleanup scope, progress preservation, account
isolation, restart persistence, batch limits and failure recovery. SQLite backed
up before restart. Real chat timeout and deletion not independently exercised.

### Phrase duplicate prevention (2026-11-04)

New additions skip existing German phrases regardless of translation. Existing
cards, translations and review progress are unchanged; no old duplicates
removed. No schema migration or extra dependency is needed. 62 tests passed
covering all add paths, same-batch repeats, Unicode, account isolation and
preserved schedules. Startup identity, singleton and SQLite integrity verified;
live Telegram add interaction not independently tested.

### Repeated quick-add blocks (2026-11-04)

Quick entry accepts repeated `/add` lines in one message without semicolons or
hash separators, e.g. `/add\nHallo>Hello\n\n/add\nDanke>Thanks`. Existing
semicolon and hash formats remain supported. Entire batches validate before
saving; duplicate German phrases retain existing cards and progress. 64 tests
passed, including the exact new format, mixed separators, duplicates, and
malformed batches. Live chat addition was not independently exercised.

### Copyable card editing (2026-11-04)

`/edit ID` and the review Edit card button show an HTML-escaped, copyable
template: `/edit ID` followed by `German > English` on the next line. Sending
the modified command updates both sides atomically without changing the card ID
or schedule. Existing step-by-step editing and /skip remain available. Both
sides validate before saving; ownership checks and current-review refresh remain
enforced. 66 tests passed, including template escaping, round trip, validation,
duplicate conflicts, account isolation and progress preservation. Live chat
copy/paste interaction not independently exercised.

Edit prompt simplified at the user's request: only the copy/modify instruction and
copyable command remain; the step-by-step hint is removed. 20 bot tests passed.

### Review verdict confirmation (2026-11-04)

Checking text or a confirmed voice transcript now leaves the card open with Next;
mismatched answers also offer Accept my answer instead. Checking does not save a
grade. Next keeps the verdict, while Accept counts the answer as correct; either
choice computes the due time from the click, deletes recorded bot review messages,
and then shows the next card. User answers and unrelated messages are untouched.
Repeated/stale clicks cannot grade twice. Failed deletion remains queued for retry.

67 tests passed, including both choices, delayed save timing, cleanup before the
next prompt, duplicate clicks and voice confirmation. Real Telegram button
interaction remains unverified.

### Complete review cleanup (2026-11-04)

Review cleanup now also records incoming text/voice answers and voice submission
notices (including “Listening to your German answer…”). Next/Accept deletes
these alongside prompts, transcripts and verdicts before advancing. Commands and
unrelated chat content remain untouched. The existing timeout cleanup includes
these IDs too. 68 tests passed, including actual VoiceAnswers submission with a
mocked transport, both verdict choices, no premature deletion and command
preservation. Live Telegram deletion interaction remains unverified.

### Review counts and summaries (2026-11-04)

Each review prompt now shows reviewed and remaining cards in the current batch;
remaining includes the card on screen. Only Next/Accept commits a review and
increments the count; pending verdicts and deleted cards do not count as reviewed.
Counters reset for manual, scheduled, and early-start batches. Completion,
/stop_review, and five-minute inactivity send a retained summary with both counts.
Timeout/manual stop clean tracked review messages before sending the summary;
saved schedules remain intact and unfinished cards stay unchanged. Counts are
in-memory for the current session, not lifetime totals or all currently due cards.

71 tests passed, including completion, timeout, manual stop, pending verdicts,
stale clicks, deleted cards, and fresh sessions. Live Telegram interaction
unverified.

### Voice verdict notice cleanup (2026-11-04)

Check my answer now deletes tracked listening and transcript-confirmation notices
before showing the actual answer (❌ for mismatches), ✅🇩🇪 saved German phrase,
and the conditional next-review interval. Matching voice answers also clear their
listening notice. Prompt and incoming answer remain until Next/Accept, which still
commit scheduling and perform full cleanup. Failed deletions remain tracked for
later retry. No new dependency or schema migration.

Resumed saved implementation after quota interruption; 72 tests passed,
including notice-only deletion before verdict, matching voice path, unchanged
schedules and stale confirmation rejection. Live Telegram button/deletion
interaction remains unverified.

### Three review ratings (2026-11-04)

Replaced verdict buttons with 🟢 I was Correct (success style), 🟠 Medium (default
background; Telegram has no orange button style), and 🔴 Hard (danger style).
Correct always saves correct, Hard always saves wrong, and Medium preserves the
schedule row exactly, including stage and due time. All three count as reviewed,
clean recorded messages and advance once. Existing legacy callbacks remain
supported. Feedback shows both conditional intervals. 73 tests passed with the
deployed virtualenv, including all ratings across matching/mismatching/empty
answers, past/future Medium due times and replay. Live Telegram button
rendering/interaction unverified.

### Yellow Medium icon (2026-11-04)

Changed Medium icon to 🟡 at user request; scheduling unchanged. 20 bot tests
passed.

### Blue Medium button (2026-11-04)

Changed Medium to 🔵 with primary (blue) background at user request; scheduling
unchanged. 20 bot tests passed. Live button rendering unverified.

### Easy rating label (2026-11-04)

Renamed I was Correct to 🟢 Easy in the button, verdict and help text;
correct-rating behavior unchanged. Updated review assertions, including stale
Medium color expectations. 42 review/bot tests passed.

### Compact review prompt (2026-11-04)

Card prompts use `(reviewed/remaining) English: …` followed by a short reply
instruction, as requested. Stop/timeout behavior and completion summaries remain
unchanged. 22 review tests passed. Live Telegram rendering unverified.

### Fixed-total bold review prompt (2026-11-05)

Removed the English label; prompts use `(reviewed/total) 🇬🇧` and an HTML-escaped
bold-italic sentence. A leading flag in saved text is normalized. Each manual,
reminder, or status batch snapshots its total before starting; only the
numerator advances. Saved progress is unchanged. 59 bot/review/reminder/ status
tests passed, including fixed total after grading. Live Telegram rendering
unverified.

### Bold English on answer reveal (2026-11-05)

Answer feedback now starts with the English text in bold, a blank line, answer
verdict and German text, then a blank line before the rating intervals. HTML
escapes all card/user text. Scheduling and rating callbacks are unchanged. 73
full-suite tests passed; 23 review tests passed after adding reveal/escaping
coverage. Live Telegram rendering remains unverified.

### Daily review status and schedule-neutral practice (2026-11-05)

`/status` counts overdue cards and all cards due before the next local midnight
(including 23:59:59), using the account timezone (Europe/Berlin fallback). It
has **review now** and **review random cards** buttons. The first starts the
day’s due-card snapshot; changed schedules and other accounts are excluded. Zero
due cards shows “you reviewed all cards!”. Random practice and `/review` shuffle
all saved cards and never grade their schedule or clear reminder deadlines; the
answer screen has a Next button. `/cancel` or five-minute inactivity stops
practice. `/stop_review` was removed from commands/help/handling. No
skill_creator command exists in this application. 78 tests passed, including
Berlin midnight/DST boundaries, callback replay, account isolation, and
schedule/reminder preservation in practice. Live user button
rendering/interaction remains unverified.

### Review command consolidation (2026-11-05)

`/review` now opens today’s due-card count with **review now** and
**review random cards**. `/status` and direct-command random practice were
removed; random practice is available from the button and remains schedule-neutral.
All help, stale-button notices and command-menu entries use `/review`.

Verification: 79 tests passed in the dedicated virtualenv. Live user interaction
remains unverified.


### 2026-11-05 media phrase buttons and continuation

Added 1/2/4 phrase choices, MP4 plus Ogg for videos, exact 10-phrase delivery
checkpoints, and persistent owner-scoped Add flashcard buttons. 83 tests passed;
real synthetic MP4/Ogg encoding smoke passed (including final remainder).
Flashcard persistence/duplicate test passed again after connection lifecycle
cleanup. User-driven live Telegram upload/button interaction remains unverified.


### 2026-11-05 video-only caption delivery

Video uploads now return MP4 only, with numbered German phrases and translations
in each video caption and matching per-phrase flashcard buttons on the video. No
separate audio copy or transcript messages; audio-input behavior and 10-phrase
checkpoints unchanged. Removed redundant Ogg encoding for video. 83 tests
passed; multipart caption/keyboard encoding checked. Live Telegram
upload/rendering remains unverified.


### 2026-11-05 compact media prompts

Translation language is selected before phrase count. The count prompt is exactly
“How many phrases per clip?” with 1/2/4 buttons. Selecting a number deletes
the prompt and keyboard and sends only “Processing your recording locally…”.
The queued notice and duplicate worker status are removed. The processing status
is deleted after the first successful clip upload, or on job cleanup; failed
deletions cannot interrupt delivery. Video captions and flashcards are unchanged.

Verification: 85 tests passed, including prompt deletion, single processing
notice, and first-successful-upload cleanup for audio/video. Live Telegram
rendering remains unverified.


### 2026-11-05 meaningful sentence boundaries

Removed the hard six-word cap and heuristic splits at determiners, conjunctions,
pauses and Whisper segment starts. The existing local German pysbd segmenter
now supplies complete sentence units; unpunctuated spans remain intact and are
flagged as uncertain rather than cut arbitrarily. Translation and cutting use
the same full-sentence timestamps. 1/2/4 choices, 10-unit checkpoints, captions
and flashcards remain unchanged. Help and current lesson documentation updated.

86 tests passed, including the reported “Durch die Tür geht es in dein Zimmer.”
example, a pause/segment boundary before “dein”, subordinate clauses,
abbreviations, and unpunctuated speech. Live Telegram upload/rendering remains
unverified.

### 2026-11-05 silent lesson flashcard save and edit

Lesson Add flashcard buttons now save without a chat confirmation and change
only the tapped button to “Card Saved => Edit Card?”. The replacement uses the
existing private card editor. Persistent owner-scoped token-to-card links prevent
stale save callbacks from duplicating a card after it has been edited. Duplicate
phrases link to the existing card without changing its review schedule.

88 tests passed, including silent saves, preservation of sibling buttons, owner
isolation, existing-card links, editing, and restart persistence. Live Telegram
button rendering remains unverified.


### 2026-11-05 quiet completion and explicit saved-card edit command

Removed the final “Done: N clips covering the selected section.” message. Saved
lesson buttons now show “✅Card Saved => Edit Card?”; their owner-checked
callback dispatches through the same `/edit ID` command handler. Existing edit
buttons also retain compatibility. 88 tests passed, including silent final
delivery and identical button/command edit prompts. Live Telegram button
rendering remains unverified.

### 2026-11-05 saved-card callbacks on attached media

Fixed a routing bug where tapping Edit on a video/audio message reinterpreted
the callback's original attachment as a new recording and asked for a language.
MediaManager now ignores callbacks outside its media namespace, allowing the
existing owner-scoped `/edit ID` handler to send the copy/modify template.
Regression coverage uses an actual video-bearing callback and verifies editing
the same card without creating a media job. 89 tests passed.

### 2026-11-05 command button menu

Added `/menu` and a compact `/start` inline keyboard covering every registered
action; `/help` includes the full guide and the same buttons. Edit/Delete open
owner-scoped eight-card pages, with a confirmation before button deletion.
Menu actions re-enter the main router, including media cancellation. Existing
typed commands and saved-phrase edit callbacks remain supported.

94 tests passed, including menu actions, private card selection, pagination,
deletion confirmation, unauthorized access, and media cancellation routing.
Verified sole bot with exclusive bot.lock, Telegram identity, and live
registered commands including `/menu`. Client rendering remains unverified.

### 2026-11-05 bottom command keyboard

Clarified menu placement from the user's screenshot: `/menu`, `/start`, and `/help`
now show a persistent, resized two-column Telegram reply keyboard below the
composer, instead of inline command buttons attached to the message. Button
labels normalize to slash commands before pending card/media routing. Existing
inline callbacks (card editing, grading, and old menu messages) remain supported.

95 tests passed using the deployed virtualenv. Client-side appearance remains
unverified.

### 2026-11-05 card-picker navigation cleanup

Removed the inline Menu button from card pickers. Next/Back now edit the
originating picker message in place instead of sending another page into chat,
including navigation from existing picker messages. The persistent command
keyboard remains unchanged. Pagination regression checks verify both directions,
the same message ID, no extra sendMessage calls, and absence of the Menu button.
All 95 tests passed. Client-side interaction remains unverified.

### 2026-11-05 My Cards pagination

My Cards (`/list`) now uses the same eight-card button picker as Edit Cards,
with Next/Back updating the originating message and no inline Menu button.
Selecting a card opens its existing edit template. Owner-scoped queries keep
other users' cards out of each page. Existing suite: 95 tests passed; updated
menu suite: 7 tests passed, including My Cards navigation and isolation.
Client-side interaction remains unverified.

### 2026-11-05 My Cards range heading

My Cards now displays the visible ordinal range and owner-scoped total, e.g. `My
cards: 1–8 of 209 cards`, updating in place on Next/Back (9–16, 17–24, and the
final partial page). All 96 tests passed, including range updates and private
totals. Client rendering remains unverified.

### 2026-11-05 command-screen cleanup

Switching top-level commands clears the previous tracked command conversation
before sending the new screen, including Edit Cards → My Cards. Bot text and
user text IDs are stored per user in `command_messages`, surviving restarts.
Pagination continues editing in place. Cleanup batches at most 100 messages,
keeps failed deletions for retry, and drops records beyond Telegram's 48-hour
deletion window. No guessed history IDs, saved cards, or lesson clips are deleted.
Messages sent before this tracking update cannot be recovered from Telegram
history; interacted-with old picker screens are tracked going forward.
All 98 tests passed, including restart persistence, ordering, isolation, batching,
failure recovery, and existing pagination checks. Client rendering unverified.

### 2026-11-05 command cleanup keyboard repair

Deleting a command screen also deleted the message carrying Telegram's reply
keyboard. Every top-level command now replaces that carrier with a fresh
persistent keyboard before sending an inline-button screen. The incoming command
is included in cleanup immediately, and old card-picker callback sources are
tracked on interaction (not only pagination callbacks). Do not remove the keyboard
carrier without replacing it: inline keyboards cannot carry reply keyboards.

All 99 tests passed. Actual client rendering still requires user confirmation;
untracked historical messages cannot be retrieved from Telegram history.

### 2026-11-05 active-command heading

The persistent keyboard carrier now shows the selected command's button label
(for example `📚 Review`, `✏️ Edit card`, or `🗂 My cards`) instead of
`Choose a command:`. Start/menu use `🏠 Start`; Help still shows the guide.
Keyboard persistence and command-screen cleanup are unchanged.

### 2026-11-05 menu switches cancel the current activity

Every top-level menu command (reply keyboard, legacy menu callback, or matching
slash command) silently cancels current card entry/editing, review state and
media work before opening its screen. Saved cards and committed grades remain;
unsaved edits and uncommitted review verdicts are discarded. Media cancellation
uses the existing cancellation event/cleanup path. Stale review and voice-result
tokens cannot affect the new activity. Keyboard persistence and active-command
headings remain unchanged.

Verification: all 101 tests passed, including cancellation of active reviews,
unsaved edits, waiting/running media, and legacy menu callbacks. Telegram
startup and singleton lock confirmed. Client interaction not independently
observed.

### 2026-11-05 dismiss review summary on start

Both review-now and random-review callbacks delete their originating due-count /
automatic-reminders summary only after the first card has been sent. The separate
active-command heading retains the persistent bottom keyboard. Empty, stale, or
blocked starts retain the summary. Failed deletions are tracked for later review
cleanup; successful review cleanup also removes command-message tracking.

Verification: all 104 tests passed, including both callback paths, send-before-
delete ordering, empty-review handling, and deletion failure recovery. Startup
identity and exclusive lock confirmed. Telegram client interaction remains
unverified.

### 2026-11-05 Edit Card search

Edit Card includes a Search button, including empty-result screens. Search asks
for a word/sentence, then displays only the owner's matching German card fronts
with existing edit buttons and 8-card Next/Back pagination. Matching is literal
substring matching with Unicode normalization, case-folding, and whitespace
normalization; translations are not searched. No new dependencies or services.
Starting a search and displaying its results clear the tracked previous command
conversation and restore the persistent Edit Card keyboard carrier. Selecting a
match opens the normal editor; switching menu commands cancels search/reset filters.

Verification: all 107 tests passed, including Unicode/case-insensitive literal
search, owner isolation, filtered pagination, editor selection, tracked-message
cleanup/keyboard restoration, and cancellation. Startup identity and exclusive
lock confirmed. Client interaction not independently observed.

### 2026-11-05 simplify bottom menu

Removed Start and Cancel from the persistent reply keyboard. Slash commands and
legacy button handling remain available; switching menu commands still cancels
the current activity automatically. Scheduled reminder Start buttons are unchanged.
All 107 tests passed. Restarted the bot to apply the keyboard change; existing
Telegram keyboards refresh on the next menu command.

### 2026-11-05 further menu simplification

Delete card is also omitted from the persistent bottom keyboard. `/pause` and
`/cancel` are omitted from Telegram's registered slash-command list and Help.
Internal/legacy routing remains for compatibility and automatic cancellation;
the Pause reviews button is also removed following the user's next request. No
saved cards are deleted. The bottom menu retains Add card, Edit card, Review,
My cards, and Help.


### 2026-11-06 hourly reminders and explicit due dates

Reminder slots are hourly, 07:00 through 22:00 in the configured timezone
(Europe/Berlin by default). Each delivery counts only `schedule.due <= now`, not
all cards due later today. A successful replacement retires the previous tracked
reminder; no overdue cards clears the obsolete reminder. Reminder IDs are stored
separately in SQLite so replacement survives restart and does not clear unrelated
command screens. Failed sends preserve the previous slot/token and missed-start
deadlines; failed deletions remain tracked for retry. Starting any review clears
tracked reminders only after successfully sending the first card. The existing
24-hour first-reminder deadline is never extended by hourly replacements.

My Cards shows each card's due time. Rating feedback previews absolute Easy,
Medium and Hard dates; committing a rating shows the actual saved next-review
time. Dates use `06-Nov-2026 10:28` in the user's configured timezone, with English
month abbreviations independent of system locale. New cards with the legacy
zero due sentinel say `Due now (new card)` rather than displaying January 1970.
Random practice remains schedule-neutral. No new dependencies or services.


Verification: all 113 tests passed, covering every hourly slot, send-time due
boundaries, restart-safe replacement, stale buttons, failed delivery/deletion,
zero-due cleanup, original missed-start timestamps, and Berlin summer/winter
dates. Telegram client rendering was not observed. Pre-update historical
reminders have no dedicated stored reminder IDs; the new replacement tracking
applies to reminders sent by this version.


### 2026-11-06 simplify answer feedback

Removed Easy/Medium/Hard next-due previews from the answer/verdict message at
the user's request. The English prompt, verdict, German answer and all three rating
buttons remain. Actual saved next-review confirmation after committing a rating,
My Cards dates, scheduling and hourly reminder behavior are unchanged.

Verification: all 113 tests passed. Startup identity and exclusive singleton
lock confirmed. Client rendering not independently observed.

### 2026-11-06 omit post-rating due confirmation

Removed the separate `Next review: ...` message after grading at the user's request.
Grading proceeds directly to the next card or completion summary. Saved stages,
due times, My Cards dates, rating buttons and hourly reminders are unchanged.

Verification: all 113 tests passed. Telegram client rendering not independently
observed.

### 2026-11-06 Show answer replacement and card IDs

Show answer now clears tracked review messages before sending the answer card.
The replacement starts with `(ID N)` and the bold English prompt, then the verdict
and German answer. Rating buttons and saved schedules are unchanged. All answer
cards include the saved card ID; text/voice answer cleanup otherwise stays as before.

Verification: 113-test run found only two outdated voice-verdict text
assertions; updated for the ID prefix, then all 39 review/reminder tests passed.
Client rendering unobserved.


### 2026-11-06 Review counts due now

Review now shows `N cards due to review until now!`, with no automatic-reminder
status line. The review batch includes only `due <= now`, excluding cards due
later today. Random practice and automatic reminders are unchanged.
Verification: all 114 tests passed, including exact-now/future boundaries,
Berlin midnight/DST, selected deadline cleanup and schedule-neutral practice.

## Card folders

`🗂 My cards` (`/list`) opens a folder keyboard under the message box: **All** (every card, virtual), **General** (default), any custom folders, **➕ Create new folder**, and **⬅️ Main menu**. Tapping a folder lists its cards under the heading `🗂 My cards / <folder>`, with the usual paging. Existing cards were moved to General (`cards.folder_id`, `folders` table). `/add` first asks which folder to save into (or to create one); quick-add text is held until a folder is chosen. Cards added from audio/video "Add flashcard" buttons go to General. Folder names: 1–30 characters, unique per user, "All" reserved. Renaming/deleting folders is not implemented.

### 2026-11-06 My Videos (separate from flashcards)

`🎬 My Videos` (`/videos`) sits next to `🗂 My cards` in the main menu. It has its own folders (`video_folders` table) so videos and flashcards are no longer mixed. Folder keyboard: `General⁵ᵛ`, `Verbs²ᵛ`, … (superscript = number of videos), **➕ Create video folder**, **⬅️ Main menu**. Opening a folder says `🎬 My Videos / <folder>` with the video count and buttons **👁 Show** (5 videos per page, Next/Back, ⬅️ Folder), **🎲 Practise** (random order; Next reveals German + English caption), and — for user-created folders only — **✏️ Rename** and **🗑 Delete** (delete asks for confirmation and removes the folder's videos). General is fixed. **Save video only** under a clip now lists the My Videos folders (or creates one); **Add flashcard only** still lists card folders.

`🗂 My cards` and Review → Review my folders are flashcards only (no video counts, no Show button). Card folder labels are `General⁵`. Videos that had been saved under card folders were moved once into My Videos folders with the same names. Callback prefixes: `vopen`, `vshow`, `vfren`, `vfdel`, `vfdelyes`, `foldvid`, `mcf` (`kind` `c`/`v`).
