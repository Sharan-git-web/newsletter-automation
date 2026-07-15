# newslater

**An AI newsletter pipeline: give it a topic, it researches it, drafts it, designs it as an email, and sends it to your subscribers — with a mandatory human approval step before anything actually goes out.**

Built on the **WAT framework** (Workflows / Agents / Tools — see [CLAUDE.md](CLAUDE.md)): plain Python scripts do the deterministic work (API calls, templating, sending), and only the genuinely judgment-based step (turning raw research into newsletter copy) needs an LLM at all.

## What it does

Give it a topic and it runs this pipeline:

```
1. Research     -> tools/research_topic.py       Tavily search API, cached per topic
2. Draft        -> tools/draft_newsletter.py     Gemini text model writes subject/sections/CTA from raw research
3. Infographics -> tools/generate_infographic.py Gemini "Nano Banana" image model (currently disabled, see below)
4. Render       -> tools/render_newsletter.py    Jinja2 -> one email-safe HTML file
5. Preview      -> opened in your browser / shown as a Claude Artifact
6. APPROVAL GATE -> stops and waits for a human, every single run, no exceptions
7. Recipients   -> tools/get_recipients.py       reads your Google Sheet
8. Test send    -> tools/send_newsletter.py --test-mode   to yourself only
9. Batch send   -> tools/send_newsletter.py                to the full subscriber list
```

Every stage logs to `.tmp/logs/run.log` (JSON lines) so a failed run is debuggable after the fact.

## Quick start

```bash
git clone <this repo> && cd newslater
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```
Then complete the one-time [Setup](#setup) below (API keys + Google OAuth), and run:
```bash
python tools/run_newsletter.py "your topic here"
```
That single command researches, drafts, renders, opens the draft in your browser, and then — only after you type `y` twice — sends it. See [Usage](#usage) for the two ways to run this (terminal vs. talking to Claude).

## Setup

1. **Tavily** (research, free tier) — get a key at [app.tavily.com](https://app.tavily.com) → put it in `.env` as `TAVILY_API_KEY`
2. **Gemini** (drafting, and infographics once re-enabled) — get a key at [aistudio.google.com/apikey](https://aistudio.google.com/apikey) → `.env` → `GEMINI_API_KEY`
3. **Google Cloud OAuth** (Gmail send + Sheets read) — create a Cloud project, enable the **Gmail API** and **Google Sheets API**, create one OAuth Client ID (Desktop app type), download it and save as `credentials.json` in the project root
4. **Subscriber Google Sheet** — a header row with an `Email` column (case-insensitive); `Name`/`Company`/etc. are optional. Copy the Sheet ID from its URL into `.env` as `GOOGLE_SHEET_ID`. **The sheet must be shared with the Google account you'll authorize in the next step.**
5. `.env` → `SENDER_EMAIL` = the Gmail address you're sending from
6. Run the one-time auth flow — opens a browser, you approve access, it writes `token.json`:
   ```bash
   python tools/google_auth.py
   ```

Full SOP and edge-case handling live in [workflows/create_newsletter.md](workflows/create_newsletter.md) — this README is the map, that file is the actual instruction set the agent follows.

## Usage

**Option A — talk to Claude** (in this project directory, via Claude Code):
- *"Write me a newsletter about \<topic\>"* → runs research through render, shows you the draft, stops
- Ask for changes in plain language — it revises and re-renders
- *"Send it"* → sends a test to yourself, then the real batch once you confirm it looked right

**Option B — terminal only, no Claude involved:**
```bash
source .venv/bin/activate
python tools/run_newsletter.py "some topic"
```
It walks you through everything interactively:
```
[1/6] Researching 'some topic'...
[2/6] Drafting...
[3/6] Rendering...
[4/6] Review the draft that just opened in your browser.
      Press Enter once you've read it (Ctrl+C to quit without sending anything)...
[5/6] Loading recipients...
Send a TEST copy to yourself (you@gmail.com) now? [Y/n]: y
Did the test look right? Send to all N subscriber(s) now? [y/N]: y
```
Both confirmations are mandatory — there's no flag to skip them. Answering `n` (or Ctrl+C) at any point stops cleanly and leaves the draft on disk, along with the exact command to resume sending later.

Individual tools can also be run by hand for debugging:
```bash
python tools/research_topic.py "some topic"
python tools/draft_newsletter.py --research .tmp/research/<slug>.json
python tools/render_newsletter.py --content .tmp/output/<slug>_content.json
python tools/get_recipients.py
python tools/send_newsletter.py --meta .tmp/output/<slug>_<date>.meta.json --test-mode
```

## Project layout

```
tools/              deterministic Python scripts - the actual work
  run_newsletter.py     one-command orchestrator (research -> draft -> render -> send)
  research_topic.py     Tavily search, cached per topic
  draft_newsletter.py   Gemini text model -> newsletter copy
  generate_infographic.py  Gemini image model -> PNG (currently disabled)
  render_newsletter.py  Jinja2 -> email-safe HTML
  get_recipients.py     Google Sheet -> validated, deduped recipient list
  send_newsletter.py    Gmail API send with inline (cid) images
  google_auth.py        shared Google OAuth (Gmail + Sheets)
  _common.py            shared slugify/logging helpers
workflows/          markdown SOP the agent follows (create_newsletter.md)
templates/          Jinja2 email template
.tmp/               disposable working files (research cache, drafts, logs) - gitignored
.env                API keys/config - gitignored, never commit
credentials.json    Google OAuth client - gitignored
token.json          Google OAuth token, generated by google_auth.py - gitignored
```

## Known limitations

- **Infographics are off by default.** Gemini's image model requires a billing-enabled Google account even to use free credits — a fresh API key gets `429 RESOURCE_EXHAUSTED` with a hard `0` quota, not a rate limit. Newsletters currently ship with a text-only "Visual Diagram" section instead of a real image. To turn images back on, enable billing on the Google AI Studio project tied to `GEMINI_API_KEY`.
- **Google Sheet IDs are case-sensitive** — a single wrong-cased character (e.g. `O` vs `o`) produces a 404, not an auth error. Copy it directly from the sheet's URL.
- No unsubscribe handling beyond a `mailto:` link — fine for a small personal list, not compliant for a large/public mailing list.
