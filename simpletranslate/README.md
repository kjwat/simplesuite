# SimpleTranslate

Read the original with English immediately below each passage. Click a word or drag across a phrase to examine its grammar and meaning in context. The application is a native GTK4 program for Wayland and X11.

## Start on Ubuntu 24.04 LTS

Run these commands in the SimpleSuite checkout as your normal user.

```sh
./install-simpletranslate.sh
simpletranslate
```

You can also pass a file with `simpletranslate path/to/book.epub`, select SimpleTranslate from the desktop menu, or run `./run-simpletranslate.sh` directly in a prepared checkout. The checkout launcher uses system packages or an existing unpacked test runtime in `build/simpletranslate-runtime/usr`. It rebuilds the executable if the source changed.

Scriptorium installs the application on Linux and adds `alias translate='simpletranslate'` to the managed shell shortcuts. Open a new terminal and run `translate` or `translate path/to/book.epub`.

The standalone installer uses the suite's guarded package helper and [Ubuntu package list](ubuntu-packages.txt). Administrator authentication is needed for missing packages and system copying. It requests only missing packages, skips repository updates and refuses changes to installed packages. If the configured repositories cannot provide a safe transaction, resolve missing dependencies separately. On an already prepared machine use `./install-simpletranslate.sh --no-deps`.

The executable goes to `/usr/local/bin/simpletranslate`, the desktop entry to `/usr/local/share/applications` and the icon and manual to `/usr/local/share/simplesuite/simpletranslate`. No file defaults are changed. The complete Linux `make full` and `make install-full` targets include the program. The terminal suite remains independent.

Run `./uninstall-simpletranslate.sh` to remove the installed executable, launcher, icon and manual. User documents, credentials and shared packages are preserved. To remove the key, use **Settings → API → Forget this endpoint’s saved key** before uninstalling.

## First reading

1. Open an EPUB, PDF, UTF-8 or UTF-16 text, HTML or an image. You can also drop a file, paste text or an image, or choose **New text**. Imports are copied into the private library. Reopening identical content with the same segmentation and scan settings resumes that copy, including any edits.
2. In **Settings → Reading**, choose **Paragraphs** for prose or stanzas separated by blank lines. Choose **Lines** for a separate original row per verse line. Alignment and maximum passage length set the divisions for new imports and transcriptions. For a different division, change these preferences and reopen the original. In paragraph mode the reader also reflows likely printed prose wraps on PDF and OCR pages. Choose **Lines** to display every stored line break.
3. In **Document details & language**, supply the author, period or register and optional source-language override. Examples include Classical Greek, Medieval Latin, Medieval Italian, Old French, Middle French, Old English and Middle English. Leave the override empty for automatic identification. Initial language hints are heuristic or supplied by the book. The model identifies the source variety when translating.
4. For English and contextual lookups, configure the API below. To review a digital text before any translation, leave API access off or hide translations before opening it. Use **Correct original** to edit the selected passage. Edits replace its inline styling with plain text.
5. Click a word or drag across an expression within the same passage. The first line shows the selection, pronunciation or transliteration, part of speech and morphology when known. The popup then gives the lemma, syntactic function and meaning of this occurrence. Scroll sideways on a long heading to see the rest. Its copy button copies the selection. With the original focused, use the arrow keys to move by word and Return to open the lookup. Tab moves between controls and original passages.
6. Use **Library**, **Contents** or **Bookmarks & notes** to return to a text. Search covers the whole source, notes and cached English for the current settings. The passage counter opens a jump dialog. Long books use small groups of passages with **Continue reading** and **Earlier passages** controls. Page Down and Page Up cross groups automatically.

Both languages share one centered column, type size and line spacing. **Settings → Reading → Maximum column width** controls the width in units of the current font size. The default is 40 em, or 760 pixels at size 19. The column narrows to fit the window and respects the minimum side margins.

**Literal** follows the syntax and semantics closely. **Literary** aims for expressive English in the original register. **Interlinear** pairs short source phrases and English glosses. **Grammatical** gives an English rendering and explains difficult constructions.

The footer times each pass. **Reasoning** measures the wait until the first English text, including network time and the model’s initial structured fields. The API does not report a separate reasoning duration. **Translating** shows the running time while English appears. **Verifying** means a separate request is checking a complete draft. **Ahead** identifies background work.

**Settings → API → Prefetch upcoming passages** requests up to two more translation windows beyond the reading area by default. Set **Passages ahead** from 1 to 24 or switch prefetch off to avoid speculative charges. The **Concurrent requests** limit (1–8, initially 2) covers translation, verification and lookups. Each window may include multiple on-screen rows. Scans stop lookahead. Moving through a window, zooming or following an in-progress prefetch reuses its request.

Use the stop button next to the timer to cancel translation, verification and prefetch. Completed blocks remain readable as **Incomplete**. An unfinished block may disappear. A completed draft stays available if verification is interrupted. **Retry** explicitly requests a fresh pass for an incomplete window, or just the check for a saved draft. No automatic retry is made after a failed pass. Hiding English stops new automatic requests. Work already sent may complete and incur charges, even after cancellation. **Retranslate document** clears all translation modes, partial readings and saved drafts for this book after confirmation. It preserves word analyses.

### Reading poetry

**Document details & language → Text form** applies to the current document, including existing imports. **Automatic** looks for short connected lines and stanzas. Choose **Poetry** for long lines, unusual typography or an ambiguous scan. Choose **Prose** for short paragraphs that are being treated as verse. The **Align by** setting determines how new imports divide the page for display.

Prose and poetry use continuous readings grouped into blocks. As the service streams English, the reader displays each block under the last source row it covers. **Draft · unverified** marks a complete first pass while the second pass independently checks the source, grammar, meaning and literary English. Only a complete, validated revision replaces the draft. A revision may group the rows differently. Original line breaks stay intact. Search and exports use finished translations only.

The planner aims for 200–300 new source words, with preceding and following context up to about 850 words total. It prefers sentence boundaries even across pages. A heading, excluded passage or untranscribed scan stops the window. Short works and small model contexts can yield fewer words. One long stored row can exceed the target. Very long unpunctuated passages may need a split with nearby text supplied as reference.

Printed verse numbers remain in the original, annotations and exports. Recognized marginal numbers are dimmed and excluded from both model passes and word analysis. **Automatic** uses layout heuristics. Choose **Prose** to preserve ambiguous numbers in prose and **Poetry** for numbered verse. Verify unusual numbering, dates and OCR before translating.

In **Settings → API**, set **Translation model** and **Verification model** independently. A blank verification model follows the translation model. **Second-pass verification** is on by default. With it off, one request translates the continuous passage and groups the English for display. Each setting has its own cache.

**Each new translation window can incur one charge, or two with verification on.** A failed check leaves the draft in the reader. Avoid **Retranslate document** for a single error. The streaming format and smaller windows change translation cache keys, so earlier editions may need fresh translations. Books, corrected source text, positions, notes, bookmarks and prior usage stay local.

Page numbers, punctuation by themselves and standalone web addresses skip automatic translation. For other material such as a toolbar picked up by OCR, click the passage, choose **Correct original** and clear **Translate this passage**. The original remains available to read and search.

**Export bilingual text** accepts a filename ending in `.txt`, `.md` or `.html`. Exports include the original and available translations in the active mode. No API requests are made by the exporter. The status bar reports untranslated passages. Unread scans are identified by page number.

## Keyboard reference

| Keys | Action |
| --- | --- |
| Ctrl+O / Ctrl+V | Open / paste text or image |
| Ctrl+Shift+S | Capture a region |
| Ctrl+F / Ctrl+G | Search / go to passage |
| Ctrl+B / Ctrl+T | Toggle bookmark / English |
| Ctrl+, | Settings |
| Ctrl++ / Ctrl+- | Enlarge / reduce text |
| F11 / Escape | Toggle fullscreen / dismiss lookup |
| Page Up / Page Down | Previous / next passage |
| Alt+Left / Alt+Right | Previous / next chapter |

## Images and scanned books

Use Ctrl+Shift+S for the interactive XDG desktop screenshot portal. A working portal backend for the desktop is required. Drag over the returned capture to crop locally, or accept the whole image. The desktop portal may also save a separate screenshot according to desktop settings. Pasting a screenshot works independently of the portal.

Image imports and PDF pages without a text layer open an editable transcription. A scanned book is processed one page at a time so you can begin on the first page. Use **Read and correct this page** on subsequent pages. **Open PDF as scans** bypasses an unusable embedded text layer.

- Tesseract runs locally. Choose installed language codes such as `ita`, `grc`, `lat`, `fra`, `deu`, `rus`, `spa` or `eng`. Join codes with `+` for mixed text. The default is English. Choose the appropriate pack for the page. Settings lists installed packs.
- Tesseract groups words by block, paragraph and line and flags low-confidence readings. For difficult typography, columns, notes or marginalia, **Use Vision** asks for permission to send the page for diplomatic transcription. The model is asked to mark doubts with `[?]`. Re-running recognition replaces the text in the editor.
- Compare with the original, use **Full size** for details, correct the text and choose **Read corrected text**. The accepted text has the same translation, dictionary, search, bookmark and annotation behavior as a digital book. Expand **Original page** for comparison later.

## Service and privacy

API access starts **off**. Reading, editing, OCR, search and export work locally. Generated translation and analysis require a compatible model service. Configure a base URL such as `https://api.openai.com/v1` or `http://127.0.0.1:1234/v1`. URLs ending in `/chat/completions` are accepted. Choose model IDs available on that service, enter a key if required and enable requests. Translation requests use Chat Completions with `stream: true`, JSON blocks and server-sent events. Progressive previews need `passage_id` before `blocks` and `through` before `translation`. A server that returns ordinary JSON in the same response displays the result at completion. A server that rejects streaming gets no automatic fallback request. Word analysis and vision still use ordinary JSON responses. Local services must support `max_tokens`. OpenAI GPT-5 models use `max_completion_tokens` instead. Vision additionally requires image data URLs. The defaults are editable.

**Enabling requests can immediately transmit the open document’s text windows, metadata and draft English to the configured service.** Text requests include author, period, source-language hints and the target, with the selected occurrence for analysis. Vision sends one approved raster image and relevant metadata. Documents, screenshots and model output may contain private material. Choose a trusted service. Plain HTTP is unencrypted. Keys are scoped to the endpoint in the desktop Secret Service. If the keyring is unavailable, a newly supplied key is held in memory for the session. Settings and the library never store the key.

**Settings → API → Output tokens per translation or verification** starts at 16,384. This is a ceiling for each pass, including reasoning. Supported OpenAI GPT-5 models use low reasoning effort. The app also limits output to the space left after estimated input in **Context**. A native GPT-5 installation with the old 8,192 default uses 32,768 to leave room for the reply. Other existing context settings are retained. A provider can enforce a smaller limit.

**Settings → Usage** shows the last translation request’s model, stage, finish reason, input, output versus budget, available reasoning tokens and reasoning effort. If output hits the cap, raise Output tokens if appropriate. If the app had to reduce the allowance to fit the context, check the configured context against the model. If the service reports context exhaustion, reduce the request size. A length stop without sufficient usage data is reported as inconclusive. The footer distinguishes translation, verification and connection failures. Hover over the status for details.

Usage includes estimated USD spend. Enter input and output prices per million tokens for future calls. A single pair of rates applies to all models. A positive lifetime limit requires both prices. The client reserves estimated input and maximum output across concurrent requests. Tokenization, image pricing, provider-specific rates, unreported usage, failures and interruptions can affect costs. Cancelled streams may lack the final usage event and have only estimated counts. Use provider-side controls for a firm cap.

## Storage and implementation

- `$XDG_CONFIG_HOME/simpletranslate/settings.json` holds preferences. The default parent is `~/.config`.
- `$XDG_DATA_HOME/simpletranslate/` holds `library.sqlite3` and `originals/`. The default parent is `~/.local/share`. This local data is unencrypted. Removing a library item deletes its copy and associated readings, leaving the external original intact. Usage totals remain.
- `$XDG_CACHE_HOME/simpletranslate/` holds temporary clipboard and capture files. The default parent is `~/.cache`. Durable cached responses live in SQLite with the book. Their keys account for endpoint, model, prompt, language override, metadata and surrounding text. Analysis keys include the selected occurrence. Stale translations cannot repopulate a book after an explicit reset.

Python 3.12, GTK 4.10 or later via PyGObject, SQLite, PyMuPDF, EbookLib, lxml, Pillow and Tesseract are used on Ubuntu. The desktop portal and Secret Service use GIO and libsecret. The application uses Python's standard HTTP client. GTK stays on the main thread while imports, OCR, export, search, credential access and network calls run in workers.

## Verification

```sh
make simpletranslate
build/simpletranslate --check
make test-simpletranslate
PYTHONDONTWRITEBYTECODE=1 GDK_BACKEND=x11 xvfb-run -a python3 tests/simpletranslate/gtk_smoke.py
DESTDIR="$(mktemp -d)" ./install-simpletranslate.sh --copy-built
```

The GTK smoke test needs Xvfb and xauth for this X11 command. It uses disposable library data, generated source files, real Tesseract and a test-only HTTP fixture on loopback. Use an isolated display because the test exercises the clipboard. The fixture is excluded from the executable. The default test run skips the paid test in `test_ovid.py`. That opt-in test sends a short public Latin passage and its generated draft to the configured endpoint in two calls. Its word checks flag obvious errors. Read the complete output to assess grammar and literary quality.

## Limits

OCR and reading order need human review, especially with damaged prints, unusual fonts, mixed scripts, skew and complex layouts. Searchable PDFs use the text blocks supplied by PyMuPDF. The reader does not reconstruct every PDF layout, EPUB stylesheet, illustration or table. Plain text with legacy encodings may require conversion to UTF-8. Encrypted PDFs must be unlocked first. DRM-protected books are unsupported. EPUB expansion is limited to 512 MiB.

Word boundaries work best with space-separated scripts. The dictionary uses generated analysis, with no verified lexicon or citation database. Model support and accuracy for historic languages, morphology, etymologies and verse vary. Check important readings against a scholarly edition. No translation or dictionary model is bundled.
