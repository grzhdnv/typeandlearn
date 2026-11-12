# Web text import

From the library, choose **Add Text**, paste a public HTTPS article or individual
YouTube video URL into **Import from URL**, and choose **Fetch Preview**. The
caption-language selector applies to videos; articles use their HTML language
when it is supported. Review/edit the title, author/channel and source text, or
keep only an excerpt. Choose a text language and submit through normal intake.
Fetching replaces the current draft only on success. It does not create a text,
queue work, call AI, download video/audio, or change existing saved content.

## YouTube setup

Set `YTDLP_PATH` in the ignored `.env` to the absolute path of an approved yt-dlp
executable or launcher, then restart the backend. This dependency is optional for text and article intake.

The importer first inspects track metadata, prefers publisher captions in the
selected language, and otherwise uses original automatic captions. It does not
silently select YouTube's automatic translations into the requested language.
Original English/French/German/Italian/Spanish tracks are supported. Watch,
youtu.be, Shorts, live-video and embed links are normalized to one watch URL.
Channel and playlist URLs show an actionable individual-video-link message.

The CLI runs without shell interpolation, user config, cookies, playlist traversal,
updates or media downloads. Each command has a 60-second timeout, no retries and
an isolated temporary folder; all temporary files are deleted after preview.
YouTube can still block requests or change its caption access. Missing tracks,
unavailable videos and blocked requests offer manual transcript pasting.

Caption tags/timestamps and known non-speech labels (such as `[musik]` and
`[Applaus]`) are removed from the editable draft. Unrelated bracketed words remain.
Timing-aware cleanup removes frozen redraws and carried top lines from YouTube's
rolling display frames, including those whose times touch rather than overlap.
Newly spoken identical bottom rows and ordinary contiguous repetitions remain.
Raw cues retain the original text as source evidence.

Paragraphs use speech pauses, explicit speaker tags and sentence groups. Per-word
caption times help identify pauses hidden by long display durations. Unpunctuated
speech has a 140-word paragraph fallback. These are inferred, editable breaks;
no punctuation or speaker labels are invented. Words, spelling and punctuation are not rewritten or repaired.
Automatic captions can contain transcription and punctuation mistakes: correct
these in the preview or use a short excerpt before submitting. Speech recognition,
subtitle-file upload, channel browsing and synchronized playback are future work.

## Articles

Uses the already-installed BeautifulSoup dependency to extract article-body,
article or main paragraphs/headings, with a paragraph-based body fallback.
Navigation, scripts, forms and semantic sidebars are removed. Title/author/language
come from page metadata. Extraction is deliberately reviewable: unusual layouts,
references, captions and subscription notices can still need editing. JavaScript,
authenticated and paywalled content may fail; paste readable text instead.

Fetches only public HTTPS destinations on port 443, checks every redirect and all
resolved addresses, and pins the chosen public address while retaining TLS hostname
verification. No browser session or cookies are used. HTML is limited to 4 MB,
extracted text to 200,000 characters, redirects to five hops, response reads to a
45-second overall deadline (individual socket operations also time out), and
concurrent previews to two per process. The endpoint requires the normal owner
authentication. These are local prototype limits, not a distributed rate limiter.

## Persistence and verification

`POST /texts/import-preview` returns an unsaved draft and source evidence.
`POST /texts` optionally accepts `source_import`, which normal owner-scoped intake
stores in the existing `intake_options` JSON. It includes canonical/final URL,
source kind, extracted title/author/language, caption type, original extracted text,
and caption cues. The edited practice body remains `source_text`. Full text readback
exposes `source_import`; practice links back to the original article/video.
Account export already includes the intake JSON and deletion removes it with the
text. No migration is required and older records remain compatible.

Regression coverage includes rolling-caption fidelity, original-track selection,
manual-caption preference, SSRF/redirect protection, TLS address pinning, actionable
failures, preview without persistence/inference, source retention through processing,
edited text after reload, retry without draft loss, mobile fit and duplicate-submit
prevention. Browser tests mock only extraction and use real isolated intake/storage.

Rolling caption tests cover repeated fragments across adjacent frames. Fetch a new preview to review changes to an existing transcript.
