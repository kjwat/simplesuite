# SimpleTranslate handoff

## Current state

SimpleTranslate 1.0.0 lives in `/home/keelan/simplesuite`. Read the repository's `AGENTS.md` before extending it. This is a Linux-only addition to the complete desktop build with its own independent Ubuntu installer. Changes remain uncommitted.

Launch from any directory with `simpletranslate` or `simpletranslate path/to/book.epub`. The system executable is `/usr/local/bin/simpletranslate`. The installed desktop launcher and icon use the same program. The unpacked libraries in `build/simpletranslate-runtime` are optional checkout artifacts. The installed program uses Ubuntu packages and works independently of the checkout. After a source change, rebuild, test and refresh the installed executable with `./install-simpletranslate.sh --no-deps` on this host. Follow [the README](README.md) for a fresh installation.

No document is needed to start. API requests default to off. Ctrl+, opens Settings. Configure the exact endpoint, credentials, models, prices and consent in the API and Usage tabs. UI tests must use a private display, temporary XDG directories and a local endpoint. Never put test completions or API keys in the production package.

## Streaming revision, 14 December 2026

The streaming build is installed under `/usr/local/bin/simpletranslate`. The installed executable and manual matched the checkout build and README byte for byte. The executable SHA-256 is `54025f1b7bc39ed313f0147824e6a2d9d5fc9425e78e7848d4507d5cbd963aa3`. The no-dependency build used the installer’s `--copy-built` step with desktop authentication. No packages were installed or updated. The installed executable passed `--check` and its packaged modules passed the isolated X11 streaming workflow. The staged full-suite installation and rollback regression passed. Restart any older open instance to load this build. No live session was restarted.

**Do not run any paid tests or relaunch the live library for validation.** The user stopped paid testing. This revision was exercised only with offline fixtures and private loopback servers. Keep `SIMPLETRANSLATE_LIVE_OVID` unset. The last installed version before this revision read one complete JSON response and waited for both passes. It had no SSE support.

### Failure diagnosis

The read-only inspection of the user’s usage table found one GPT-5.4 request at 20:17:55 UTC on 14 December (row 127). The provider reported 1,328 prompt tokens and 4,000 completion tokens, with the estimated flag off. The displayed error was emitted exclusively for `finish_reason=length`. The old client did not save the raw finish reason or a reasoning-token breakdown. The exact number of reasoning tokens is unknown.

Reconstructing the request locally with the old installed executable and settings for the 43-row scan yielded 286 words in eight units, `max_completion_tokens=4000`, medium reasoning effort and 8,192 configured context tokens. It exhausted the output allowance at 5,328 total tokens. There was no saved draft, final translation or second GPT-5.4 call. The new planner keeps this entire short passage together. The new offline payload uses 16,384 output tokens and low effort. No source text or credentials were copied to test fixtures.

### Current behavior

- Translation and optional verification use Chat Completions with `stream=true`. Native OpenAI requests also ask for the final usage event. `streaming.py` reads SSE deltas, validates the echoed ID before preview, and decodes finished blocks and partial English strings including JSON escapes. A compatible service returning ordinary JSON in the same response still works. An unsupported stream never triggers a second request. Lookups and vision remain single JSON requests.
- Both passes now use the same ordered block schema. The first pass still reads the complete passage for grammar and literary meaning. The reviewer receives the continuous draft reconstructed from its blocks. Verification cannot replace any text until its entire answer passes ID, order, coverage and length validation. Printed numbers, source rows and Pango offsets are unchanged. Group boundaries may change on review. Previous translation keys can differ because the prompt, context limit and window plan changed.
- `syntax.py` targets 200–300 source words and retains up to about 850 including reference words. A long single row can exceed the target. The current viewport comes first. Settings → API can disable lookahead or set 1–24 additional translation windows. The old default 3 becomes 2, and 0 remains off. Each window can cost two requests. The existing 1–8 concurrency limit and spending reservations still apply. Work already sent may incur charges after cancellation. Hidden English prevents new automatic passes.
- `api.Client.step` performs at most one request. GTK dispatches independent passes through bounded workers, with one flight per document, generation and contextual digest. The main loop samples the latest preview every 50 ms. The initial reasoning timer includes network time and JSON fields before English. Provider reasoning time alone is unavailable. The stop button cancels automatic work, including a socket waiting for response headers. DNS, connection setup and TLS negotiation can take time to unwind.
- The SQLite `partial` cache contains only complete first-pass blocks. A `draft` is a complete first pass awaiting review. Only `translation` entries go to search and export. Failed and cancelled passes keep a `failure` marker across reopening. Retry is explicit. It restarts a partial window or sends just the review if a draft exists. Retranslate clears all four kinds and advances the generation. Incomplete English in an open JSON string is transient.
- The API tab allows 256–128,000 output tokens per pass, initially 16,384. The request is also bounded by available configured context and known model caps. Legacy native GPT-5 settings with 8,192 context move to 32,768. Other existing context limits are retained. The supported native GPT-5 translation models use low effort. Output budget changes alone leave the draft key intact. Settings → Usage shows the latest request details from the new nullable `usage.details` column, including finish reason, budget, reported counts and reasoning tokens when available. Interrupted usage is estimated if the final event never arrives.
- The server can report output exhaustion, provider context exhaustion, or a length stop without enough data to identify a cause. The reader distinguishes these cases and identifies translation, verification and network errors. No automatic retry or fallback call is issued.

### Offline checks

51 offline tests passed with one paid test skipped. The private X11 and nested Wayland workflows used a real loopback SSE connection held open between events. They verified partial English before completion, word lookup during the pause, zoom and navigation, cancellation, reloading completed blocks, preserving the full draft on truncated review, verification-only Retry, grouped replacement, two-window lookahead, repeated identical passages and opt-out. The nested compositor still emits its previously documented transient-window warning. No provider speed, live reasoning-token split or literary-quality comparison was measured. The local test logs are in ignored `build/st-check/latency/`.

## Previous installed revision, 14 December 2026 (historical)

The previous application and manual matched their build under /usr/local before the streaming revision. The live session was deliberately left alone. Do not launch against the real library for testing because automatic translation may incur charges. **The user stopped all further paid testing.** No more API tests are authorized.

- The user approved GPT-5.4 for translation if it passed, then explicitly accepted the contextual interpretation of *confessam* in the GPT-5.4 result. The saved translation model is now `gpt-5.4`. Analysis and vision settings are unchanged. Existing installs use their saved settings. New installations retain the previous default model.
- Settings → API contains Translation model, Second-pass verification and Verification model. Verification starts enabled. An empty verification model follows the translation model. A separate name selects another model at the same endpoint. With verification disabled, a single call translates and groups the passage. Model selection, accounting and output schema are applied per request. The optional price fields are shared across models and cannot represent differing prices accurately.
- `syntax.py` preserves original rows and verse-number offsets, projects cleaned text for requests and plans windows of around 520 target words with up to 850 words including reference context. Section boundaries, untranscribed scans, exclusions and token limits can shorten a window. Extremely long unpunctuated passages may still require a split.
- `api.py` drafts continuous English. Optional verification checks the source and revises the draft for grammar and literary English. Both modes align consecutive source units into blocks, each displayed once below its last original row. `Task.display` maps each block for the reader, search and exports. Empty covered rows belong to the block below. Drafts survive a failed review for Retry. Cache keys distinguish verification settings and both models. The version 2 database migration invalidates pre-review translations on first startup. The dictionary requires lemma, morphology, syntax and contextual meaning. Keep its compact header and omit examples.

### Validation

All 44 offline tests passed, with the live test skipped. The GTK workflow passed on X11 and nested Wayland. The installed binary passed `--check`. On an isolated copy the migration expired 122 pre-review translations and preserved unrelated records. The 43-row scan produced eight source units in one window. Cleaned requests, cache replay and all three export formats passed offline. The final controls and prompt edits were validated offline only.

### Ovid comparison and interpretation

Judge grammatical roles, narrative coherence and idiomatic English. Do not optimize for exact wording. In this passage “acknowledged defeat” is a defensible interpretation of *confessam*, as is self-revelation. A rendering that embraces an abstract confession or makes Achilles the person being filled is a substantive error. The regression in `tests/simpletranslate/test_ovid.py` checks these errors and allows alternative readings. It does not prove general translation quality.

The earlier live comparison used eight calls on public Latin from Metamorphoses XI.257–265 and its drafts in temporary databases. The separate eight-call experiment on invented verses predates this revision. All authorizations are exhausted. Historical raw logs under ignored `build/st-check/syntax/live-ovid.log` include obsolete literal-match failures. No new calls were made after the user stopped paid testing.

| Model | Input / output tokens | Outcome |
| --- | --- | --- |
| GPT-4.1 mini | 1554 / 265 | Misassigned Achilles and mishandled the participle |
| GPT-4.1 mini with construction prompt | 1875 / 729 | Still misread the ablative complement |
| GPT-5.4 mini | 1870 / 6380 | Improved roles and iteration, with less explicit imagery |
| GPT-5.4 | 2039 / 3380 | Accepted after contextual assessment. Rendered repeated transformation, the embrace and the conception of Achilles. |

## Installer and display

Scriptorium stages the Linux desktop payload through `scripts/install-simplesuite.sh` in full and filtered installations. The canonical desktop alias comes from `program-manifest.sh`. Scriptorium's main installer adds `translate` to the shell alongside its other commands. The Debian/Ubuntu package check runs before staging. Other Linux families need the Python, GTK and OCR dependencies provisioned. Test the integration from the Scriptorium tree with `sh tests/install-simpletranslate-check.sh`, `bash tests/install-system-paths-check.sh` and the isolated `bash tests/offline-workflow-check.sh`.

Translation puts the source first and candidate English last on the wire, limits surrounding excerpts, and validates an echoed identifier on both passes. Use `api.cached_translations` for search and export. The `source` role keeps a passage readable while suppressing its automatic translation.

`ReadingColumn` supplies a natural width in em for both labels in each pair. Its minimum comes from GTK so the window can shrink. PDF and OCR prose reflow is display-only and preserves character offsets for Pango hit tests. Check wide and narrow windows, out-of-order completions, zoom and the source-only switch when changing this code.

## Source map

- `app.py` and `__main__.py` start GTK, register shortcuts, load the library, apply preferences and retrieve endpoint-specific keys. `widgets.py` provides native controls and bounded background workers.
- `text.py`, `importers.py` and `ocr.py` handle Unicode selection, segmentation, HTML and EPUB traversal, PDF blocks, image rendering and Tesseract TSV grouping. `inputs.py` and `capture.py` handle dropped files, paste, portal capture, cropping and the per-page review dialog.
- `reading.py` maps Pango byte positions to Python text offsets, draws a small group of paired passages, manages lookup popovers and schedules translations. Stale callbacks are ignored after navigation. `dialogs.py` contains library browsing, search, notes, metadata, export and settings.
- `library.py` owns the XDG data directory, SQLite schema, import fingerprints, persistent answers, usage, bookmarks and exports. `streaming.py` handles the server event stream and preview parsing. `api.py` builds the actual model prompts and contextual hashes, shares concurrent requests, reserves estimated spend and validates completions. `settings.py` handles XDG config and Secret Service. Credentials are excluded from JSON.
- `package.py` builds a zipapp from application modules only. The suite Makefile, standalone install and uninstall scripts, assets, suite uninstaller and existing full-payload regression cover distribution. Keep the full build and standalone path in sync.

## Reproduce the checks here

Use a shell in the checkout. The SDK and Xvfb paths below were present during this run and are temporary. On a fully provisioned host, use its installed dependencies instead.

```sh
cd /home/keelan/simplesuite
export PATH="/tmp/simplepdf-parity-test/tools/usr/bin:$PATH"
simpletranslate --check
export PKG_CONFIG_PATH=/tmp/scriptorium-sdk-check.G34pxdk9/usr/lib/x86_64-linux-gnu/pkgconfig
export PYTHONDONTWRITEBYTECODE=1 LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}"
unset SIMPLETRANSLATE_LIVE_OVID
make test-simpletranslate
desktop-file-validate assets/org.simplesuite.Simpletranslate.desktop
build/st-check/try.sh python3 tests/simpletranslate/gtk_smoke.py
sh build/st-check/wayland.sh
make test-suite-full
```

The two ignored display harnesses use Xvfb and a nested Mutter compositor with isolated display settings. The tracked GTK test itself creates a disposable library, generated images and a loopback Chat Completions fixture. The Wayland harness also needs the extracted Mutter binaries under `/tmp/simplepdf-parity-test/mutter-test`. Rebuild the test environment if those paths are gone. The standalone install test creates a temporary DESTDIR and verifies uninstallation preserves an unrelated file.

## Verification of earlier versions

- All 37 unit and installation tests passed on Ubuntu 24.04. Tests include digital and mixed PDFs, EPUB spine order, all requested image families, Unicode and verse boundaries, actual OCR, contextual keys, concurrent request reuse, failed responses, SQLite persistence, budgets, exports and key exclusion.
- The structured response update was tested offline. Checks included the serialized schema, 11-line field order, legacy group reuse, partial reply followed by Retry on both displays, and mapping numbered test fragments on an isolated copy of a 43-passage scan. No more paid calls were made.
- The GTK integration test passed on X11 and nested Wayland with local test responses. Real Tesseract, corrected text, both clipboard forms, vision request formatting, anchored lookups and navigation were exercised. X11 pointer testing selected “Nel mezzo” in a Dante excerpt. Keyboard tests exercised bookmark, passage, translation, search, settings and font controls.
- An isolated GNOME keyring passed endpoint-specific save, lookup and erase checks. A private D-Bus fixture verified the portal request and returned URI handling. The live GNOME session advertises the Screenshot interface. No live desktop capture was taken.
- Standalone staging and removal, desktop-file validation, the generated-inventory upgrade and rollback regression and the complete Linux install-full staging run passed. The complete stage contained 39 executable entries. The subsequent live installation used the guarded package helper. Before and after dpkg snapshots confirmed 16 missing dependencies added with no existing package changes or removals.
- The installed executable matched the tested build. Verified the bare terminal command, opening a relative filename and an interactive lookup on an isolated display with accessibility enabled. The earlier GTK accessible-text assertion did not recur.
- Nested Mutter emitted a window-stack assertion when transient windows closed. A minimal GTK parent and child reproduced the compositor warning independently. The application workflow still completed on both display backends.

## Remaining validation and limits

The installation tests use no production API requests. A separate earlier authorized eight-request comparison on original test verses used GPT-4.1 mini in Literary mode. Grouping resolved a French role reversal and a Latin passive. One later Latin subject still changed and the model flattened Italian line breaks. The final revision strengthens subject instructions and reconstructs internal line breaks by ID. These last changes were tested offline. The live test used a temporary database, with 2,407 input and 398 output tokens reported by the provider. Test the live screenshot chooser interactively on the target desktop. The service must support Chat Completions and structured JSON output. There is no verified lexicon. Generated etymologies need scholarly review.

Scanned books are transcribed one page at a time. OCR language packs and manual corrections matter. Complex page layout, unsupported scripts, damaged typography and legacy text encodings can give poor readings. Exports use available translations only. See the README for operation, data paths and the full list of limitations.
