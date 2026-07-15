# Workflow: Create & Send a Newsletter

## Objective
Given a topic (from the user in chat, or a scheduled trigger's stored config), research it, draft a newsletter, generate 2-4 supporting infographics, render a polished email-safe HTML newsletter, get explicit human approval, then send it to the subscriber list.

## Required Inputs
- **topic** (required) - what the newsletter is about
- **audience** (optional) - who it's for, affects tone/depth
- **tone/length** (optional) - defaults to a concise, informative newsletter voice

## One-Time Setup (must be done before this workflow can run end-to-end)
1. Get a free Tavily API key from [app.tavily.com](https://app.tavily.com) → set `TAVILY_API_KEY` in `.env`. Free tier is credit-limited (currently 1,000 searches/month) - each newsletter run uses one search call unless the topic is cache-hit.
2. Get a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey) → set `GEMINI_API_KEY` in `.env`.
3. Create a Google Cloud project, enable the **Gmail API** and **Google Sheets API**, configure the OAuth consent screen, create one OAuth Client ID (Desktop app) covering both, download it as `credentials.json` in the project root.
4. Create/identify the subscriber Google Sheet: a header row with an `Email` column (case-insensitive), optionally `Name`/`Company`/etc. Put its Sheet ID (from the sheet's URL) in `.env` as `GOOGLE_SHEET_ID`.
5. Set `SENDER_EMAIL` in `.env` (the Gmail account you'll authorize and send from).
6. Run `python tools/google_auth.py` once. This opens a browser for consent and writes `token.json`. Re-run any time auth needs to be redone (e.g. scopes changed).
7. Run `pip install -r requirements.txt`.

If any of steps 1-6 aren't done yet, tell the user what's missing before attempting the corresponding step below - don't guess or fake credentials.

## Steps

### 1. Capture intent
Confirm the topic (and audience/tone/length if given). If the topic is vague, ask a clarifying question rather than guessing.

### 2. Research
Run:
```
python tools/research_topic.py "<topic>"
```
This checks `.tmp/research/<slug>.json` first and reuses it if less than 24h old (pass `--force-refresh` to bypass, `--max-results N` to widen/narrow the source count). Tavily is a **search API, not an LLM** - it returns a short synthesized `answer` plus raw `results` (title/url/content snippet/score), not a pre-structured summary. It retries automatically on rate limits/transient errors. If it still fails, report the error to the user rather than fabricating research.

### 3. Draft
This is where the actual synthesis happens - Tavily only hands back raw material. There are two equivalent ways to do this step; use whichever fits the context:

**In chat**, read `answer` and every `results[].content` snippet, then write copy for this fixed structure (established by user preference - plain text headings, no emojis, no unlabeled intro paragraph):
- **Hook** - 1 short punchy paragraph
- **Why It Matters This Week** - 1 paragraph on current relevance
- **Explain the Concept** - 1-2 paragraphs, the core explanation
- **Visual Diagram** - 1-2 paragraphs describing the core mechanism/process as a text-based step flow (see the infographic-billing note in step 4 - this section exists because a real image currently isn't available)
- **Real-World Examples** - 2-4 short paragraphs, one example each
- **Industry Outlook** - 1 paragraph on where this is heading
- **Key Takeaway** - exactly 3 bullets (use the `bullets` field, not `paragraphs`)
- a subject line, preview/preheader text, a CTA (text + URL), and a sources list built from the `results[].title`/`url` you actually drew on

**Standalone**, run `python tools/draft_newsletter.py --research .tmp/research/<slug>.json` - it calls Gemini's text model with this exact same structure baked into the prompt and a JSON schema that enforces it, so output is consistent whether a human, Claude, or the script drafted it.

Either way: do not state a statistic or claim that isn't traceable to a `results[].content` snippet or the `answer` - if the research is thin on hard numbers, say so rather than inventing them. Never invent source URLs - only cite what's actually in `results`.

Assemble/save this into the content JSON shape `render_newsletter.py` expects (see its docstring), e.g. `.tmp/output/<slug>_content.json`. Leave `image_path` unset on sections until step 4 fills them in.

**Fully standalone shortcut**: `python tools/run_newsletter.py "<topic>"` chains steps 2-5 (research → draft → render → open in browser) in one command, no chat session required. It always stops before recipients/sending.

### 4. Generate infographics
For each chosen data point, run:
```
python tools/generate_infographic.py "<short descriptive prompt about this specific stat/point>" --slug <slug> --name <name>
```
- Keep prompts focused on one idea; the tool appends style guidance that limits on-image text (Nano Banana is a generative image model, not a chart engine - it reliably renders short titles/labels but garbles long text or exact numbers, so put precise numbers in the surrounding newsletter copy, not baked into the image).
- On success it prints the PNG path - set that section's `image_path` (plus `alt` and optional `caption`) in the content JSON.
- **If generation fails for a visual, log it and move on** - do not block the rest of the newsletter for one failed infographic. A newsletter with 2 infographics instead of 4 is fine; a newsletter that never renders is not.

### 5. Render
Run:
```
python tools/render_newsletter.py --content .tmp/output/<slug>_content.json
```
This produces `.tmp/output/<slug>_<date>.html` (the email-safe HTML) and a sidecar `.tmp/output/<slug>_<date>.meta.json` (status, assets/cid map, size, etc.). It warns if the HTML exceeds ~100KB (Gmail clips longer messages) - if that happens, trim copy or drop an infographic before proceeding.

### 6. Preview
Publish the rendered HTML as an Artifact (or otherwise show it) so the user can visually review the actual design, not just read a description of it.

### 7. Approval gate — STOP HERE
**Explicitly ask the user to approve before doing anything else.** This applies with no exceptions, including scheduled/automated runs (see "Scheduled Mode" below). Do not read recipients or send anything until the user says to proceed. If they ask for changes, go back to step 3/4/5 and re-render.

### 8. Load recipients (only after approval)
Run:
```
python tools/get_recipients.py
```
(Uses `GOOGLE_SHEET_ID` from `.env` by default.) This validates, trims, and dedupes emails, and carries through any extra columns (Name, Company, ...) for future personalization. Save the output to a temp file, e.g. `.tmp/output/<slug>_recipients.json`.

### 9. Test send
**Always send a test copy to yourself before the real batch.**
```
python tools/send_newsletter.py --meta .tmp/output/<slug>_<date>.meta.json --test-mode
```
Ask the user to confirm the test email looks right in actual Gmail (inline images rendering via `cid`, layout intact) before proceeding.

### 10. Batch send
Only after the user confirms the test looked good:
```
python tools/send_newsletter.py --meta .tmp/output/<slug>_<date>.meta.json --recipients-file .tmp/output/<slug>_recipients.json
```
Sends one message per recipient (not one message with everyone in To/Bcc). Failures for individual addresses are logged and don't abort the batch; a per-run summary is written to `.tmp/logs/<slug>_<date>_send_summary.json` and the meta file is updated with final status/recipient count.

## Scheduled Mode
A recurring run (set up via the `schedule` skill / CronCreate for a standing topic + cadence) executes **steps 1-6 only**, then stops at the approval gate (step 7) exactly like an interactive run. It never sends automatically. Leave the rendered draft + a summary for the user to review and explicitly trigger sending (steps 8-10) themselves next time they're available. If research or infographic generation fails outright in a scheduled run, log it and notify the user rather than sending a broken or empty draft.

## Logging
Every tool appends structured JSON-lines events to `.tmp/logs/run.log` via `tools/_common.py`'s `log_event()`: research started/cache_hit/completed/error, infographic started/completed/error, render started/completed/warning/error, recipients started/completed/error, send started/delivered/failed/completed. Check this log first when debugging a failed run.

## Edge Cases & Failure Handling
- **Tavily rate-limited, down, or out of free credits**: `research_topic.py` retries 3x with backoff; if it still fails, tell the user and stop rather than drafting from nothing.
- **Thin/empty research**: if `results` comes back sparse or `answer` is empty, say so to the user and ask whether to proceed with less data or try a narrower/broader topic.
- **Infographic generation fails**: skip that one visual, keep going (see step 4). Never let one failed image block the whole newsletter.
- **HTML over ~100KB**: `render_newsletter.py` logs a warning; trim content or drop a visual before sending.
- **Missing cid asset**: `send_newsletter.py` refuses to send if the HTML references a `cid:` with no matching attached asset - fix the content JSON / re-render rather than sending a broken image.
- **Never send a partially-rendered or unapproved email** - both are hard stops, not warnings.
- **Google auth expired**: `google_auth.py`'s `get_credentials()` auto-refreshes with the stored refresh token; only re-run the interactive flow if that fails.

## Learnings (update this section as the system improves)
- **2026-07-15**: Gemini's image model (`gemini-2.5-flash-image` / "Nano Banana") returns `429 RESOURCE_EXHAUSTED` with `limit: 0` on a fresh AI Studio API key - this is not a transient rate limit, it's a hard gate: image generation requires a billing-enabled Google account even to use free credits, unlike plain text Gemini calls. Retrying will not help until billing is enabled. Per user decision, infographics are being **skipped by default** until this is revisited - treat step 4 (Generate infographics) as optional and proceed straight to step 5 (Render) with no `image_path` set on any section if `generate_infographic.py` fails with this error, rather than retrying repeatedly. Do not re-attempt infographic generation on every run once it has failed for this reason once, to avoid wasting time re-discovering the same billing gate.
