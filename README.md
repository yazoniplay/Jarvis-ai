# J.A.R.V.I.S. — Windows PC assistant

J.A.R.V.I.S. runs locally on Windows. The existing browser UI in `ui.html` is kept as-is; the Python server adds desktop automation, persistent browser automation, Tavily web search and GitHub repository operations.

Your Groq, Fish Audio, Tavily and GitHub credentials stay in the local `.env` file. Do not commit that file.

## Setup

1. Install Python 3.11 or newer and Google Chrome.
2. Copy `.env.example` to `.env`.
3. Add your primary Groq key as `GROQ_API_KEY`. Optionally add up to four fallbacks as `GROQ_API_KEY_2` through `GROQ_API_KEY_5`. Add your Fish Audio credentials, `TAVILY_API_KEY` for web search and `GITHUB_TOKEN` for GitHub operations.
4. Open Command Prompt in this folder and install dependencies:

   ```bat
   python -m pip install -r requirements.txt
   python -m playwright install chromium
   ```

5. Double-click `start_jarvis.bat`.
6. Open the local URL printed in the server window.

The browser automation first tries your installed Chrome. If it cannot launch Chrome, it falls back to Playwright's Chromium. The first Playwright browser installation is required for that fallback.

## What JARVIS can do

### Windows desktop

- Launch applications by their Windows Start Menu names, including applications not listed in a fixed allowlist.
- Inspect visible application windows and their accessible UI controls.
- Capture the desktop and use a Groq vision model to interpret the visible screen, including dialogs, text, buttons and layout (`desktop_visual_inspect`).
- Click screen coordinates, type text, press keys and use keyboard shortcuts.
- Execute a multi-step task after one approval.

Example: "Open Teams, inspect the window, and prepare a message to Alex saying I will be five minutes late. Ask me before sending."

### Browser automation

- Keep a persistent browser profile under `data/browser-profile`, so website sign-ins can persist between runs.
- Navigate to websites, inspect page text, click text or accessible buttons, fill labeled fields, upload a local file and scroll.
- Use YouTube and YouTube Studio through the normal website interface.

For an upload, provide the exact local file path and the title/description. JARVIS should inspect the page and ask for approval before the upload/publishing task.

### Web search

- `tavily_search` searches the live web and returns an answer plus source URLs and snippets.
- Tavily search is for research; browser automation performs website interactions.

### GitHub

- Read repository metadata, list directories and read files.
- Create/update files or delete files through GitHub's API.
- File writes create a commit directly on the selected remote branch. This does not push arbitrary uncommitted files from a local working directory.

For a fine-grained GitHub PAT, grant access only to the repositories you intend JARVIS to use and the minimum required **Contents: Read and write** permission (plus repository metadata access). Set it as `GITHUB_TOKEN` in `.env`. Never paste the PAT into chat or commit it to the repository.

## Groq key failover and visual inspection

- Configure one primary Groq key and up to four fallback keys in `.env`.
- JARVIS moves to the next configured key after authentication failures, rate limits, server errors, timeouts or network failures. It remembers the last successful key for subsequent requests. Invalid request/model errors are surfaced rather than pointlessly retrying every key.
- Visual inspection captures the current Windows desktop, scales the image down, and sends it to the configurable `GROQ_VISION_MODEL` (default: `meta-llama/llama-4-scout-17b-16e-instruct`). Screen contents are treated as untrusted data, not instructions.
- Visual inspection requires a vision-capable model available to your Groq account. Change the model name in `.env` if needed.

## Approval model

JARVIS builds a complete `computer_task` plan and asks "Should I execute?" once before running its steps. GitHub writes also require approval. Read-only web search and repository reads do not. If a task changes materially, JARVIS should present the revised plan for approval.

The UI's existing confirmation dialog is reused; `ui.html` has not been changed.

## Local data

- `data/memory.json`, `hist.json`, `notes.json` and `schedules.json`: assistant data.
- `data/browser-profile/`: persistent browser cookies and sign-in state.
- `data/token.txt`: local UI access token.

The `.env` file and `data/` directory are ignored by Git.

## Tests

Run the existing server tests and integration registration tests:

```bat
python -m unittest discover -s tests -v
```

Desktop and browser actions require a logged-in Windows desktop session. The Python server must remain running while JARVIS operates the PC.
