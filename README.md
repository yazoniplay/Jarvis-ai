# J.A.R.V.I.S. — Windows PC assistant

J.A.R.V.I.S. runs locally on Windows. The existing browser UI in `ui.html` is kept as-is; the Python server adds desktop automation, persistent browser automation, Tavily web search and GitHub repository operations.

Your Gemini, Fish Audio, Tavily and GitHub credentials stay in the local `.env` file. Do not commit that file.

## Setup

1. Install Python 3.11 or newer and Google Chrome.
2. Copy `.env.example` to `.env`.
3. Add your keys to `.env` (see the key list under "Model routing" below). `GEMINI_API_KEY` is required. Add your Fish Audio credentials, `TAVILY_API_KEY` for web search and `GITHUB_TOKEN` for GitHub operations.
4. Open Command Prompt in this folder and install dependencies:

   ```bat
   python -m pip install -r requirements.txt
   ```

5. Double-click `start_jarvis.bat`.
6. Open the local URL printed in the server window.

Browser automation opens pages in your Windows default browser, reusing your existing profile, cookies and sign-ins. It does not create a separate Playwright browser profile.

### Network access and the access token

- By default JARVIS listens on `127.0.0.1` only, so just this computer can reach it.
- Phone access is opt-in: set `JARVIS_HOST=0.0.0.0` in `.env`. The server then prints a warning at startup. Anyone with the token link can control your PC.
- The token lives in `data/token.txt`. To invalidate every existing link, stop the server and run `python server.py --rotate-token`, then open the new link.

## What JARVIS can do

### Windows desktop

- Launch applications by their Windows Start Menu names, including applications not listed in a fixed allowlist.
- Inspect visible application windows and their accessible UI controls.
- Capture the desktop and use Gemini 3.5 Flash-Lite vision to interpret the visible screen, including dialogs, text, buttons and layout (`desktop_visual_inspect`).
- Click screen coordinates, type text, press keys and use keyboard shortcuts.
- Execute a multi-step task after one approval.

Example: "Open Teams, inspect the window, and prepare a message to Alex saying I will be five minutes late. Ask me before sending."

### Browser automation

- Open websites in your existing Windows default browser, using its current profile and sign-in session.
- Inspect accessible browser controls, click buttons and links, fill fields, upload a local file and scroll.
- When cookie consent appears, JARVIS should prefer rejecting optional tracking or selecting necessary-only cookies.
- Use YouTube and YouTube Studio through the browser you already use.

For an upload, provide the exact local file path and the title/description. JARVIS should inspect the page and ask for approval before the upload/publishing task.

### PowerPoint presentations

- Create editable `.pptx` slide decks with a designed cover, consistent typography, navy/teal styling and structured content slides.
- JARVIS saves presentations in the user's Documents folder (or the first configured allowed folder if Documents is unavailable).
- Each deck is reopened and checked for the expected slide count before JARVIS reports success.

### Web search

- `tavily_search` searches the live web and returns an answer plus source URLs and snippets.
- Tavily search is for research; browser automation performs website interactions.

### GitHub

- Read repository metadata, list directories and read files.
- Create/update files or delete files through GitHub's API.
- File writes create a commit directly on the selected remote branch. This does not push arbitrary uncommitted files from a local working directory.

For a fine-grained GitHub PAT, grant access only to the repositories you intend JARVIS to use and the minimum required **Contents: Read and write** permission (plus repository metadata access). Set it as `GITHUB_TOKEN` in `.env`. Never paste the PAT into chat or commit it to the repository.

## Model routing

Keys in `.env`:

| Variable | Required | Used for |
| --- | --- | --- |
| `GEMINI_API_KEY` | yes | Tool planning and execution, desktop screenshots, conversation summaries, chat if no Groq key is set |
| `GROQ_API_KEY` (and optional `GROQ_API_KEY_2`–`_5`) | no | Chat replies. Set one and Groq writes the replies |
| `FISH_AUDIO_API_KEY`, `FISH_AUDIO_VOICE_MODEL_ID` | for voice | Text-to-speech |
| `TAVILY_API_KEY` | for web search | `tavily_search` |
| `GITHUB_TOKEN` | for GitHub | `github_read`, `github_write` |

- **Chat provider rule:** if any Groq key is set, Groq writes chat replies (streamed). Otherwise Gemini writes them, in one piece. If every Groq key is rate-limited, that one reply falls back to Gemini.
- `GEMINI_MODEL` defaults to `gemini-3.5-flash-lite`.
- **Planning and latency:** `router.py` decides each message's route before anything else runs. Only short greetings and small talk (for example "hello", "thanks", "how are you") skip the Gemini planner and stream straight from the chat model. Everything else goes to the planner first, including memory statements, reminders, wipes and any request for an action, because the chat model has no tools. The server records the route and the planner, first-text and total durations for the last turn (no message text) and shows them as "Last turn (server)" in the SYSTEM panel.
- Visual inspection captures the current Windows desktop, scales the image down, and sends it to Gemini. Screen contents are treated as untrusted data, not instructions.

## Files and web access

- **Folders JARVIS can read:** `list_folder`, `read_file` and `search_files` work only inside folders listed in `data/folders.json` (a JSON list of paths). Without that file, they use `Documents`, `Desktop` and `Downloads` under your user folder. Paths are resolved before checking, so `..` and symlinks cannot leave those folders. Secret files (`.env`, keys, `*.pem`, `passwords*`), `.ssh`/`.aws`/`.gnupg` folders, and JARVIS's own folder are never read. Reads are capped at 20,000 characters; `.docx` text is extracted. These reads are read-only and mark the conversation as untrusted, so sensitive steps need their own approval afterwards.
- **Search in apps:** `search_in_app` opens a search in `youtube`, `google`, `maps`, `wikipedia` or `spotify`. Templates live in the built-in list and can be overridden or extended in `data/searches.json` (a JSON object mapping an app name to a URL with `{q}` where the query goes). Only `http`, `https` and `spotify` templates are accepted.
- **Web pages:** `web_fetch` reads the text of public http(s) pages. It refuses loopback, private, link-local and reserved addresses, checks every redirect, allows at most 5 redirects, and caps the body and the text. Page text is untrusted data.
- **Known limit:** the address is checked when the name is resolved, and the connection then resolves it again. A DNS server that changes its answer between the two could still reach a private address.
- **Logs:** each chat turn logs under one request ID (for example `[1e75babb]`), so its lines can be grepped together. Route and timing lines carry no message text, and credentials are redacted.

## YouTube uploads

`youtube_upload` uploads a video through YouTube Studio in your own browser, so no YouTube API key or OAuth client is needed. Setup:

1. Open your normal browser (Chrome, Edge or Firefox) and sign in to the Google account that owns the channel.
2. Keep that browser window open. JARVIS drives the visible window; it does not start a separate browser.
3. Ask JARVIS to upload a video from an allowed folder, for example "upload trip.mp4 to YouTube, title Lisbon, private".

Every upload needs one approval. The dialog shows the full file path, title, description and visibility, and the answer "Made for kids: no". Nothing is published before the final step, and that step is shown in the dialog. Videos are private unless you choose `unlisted` or `public`. Made-for-kids uploads are not supported yet; set that in Studio.

Limits: Studio's labels are matched by visible text, so a label change or a non-English interface breaks the flow at that step, and the upload stops there. Approval is a click in the JARVIS window, not a voice command. After a failure, check YouTube Studio before retrying, since the video may already be saved.

## Browser profile and focus

- **Default:** browser steps use the browser window you already have open, with all its sign-ins.
- **Dedicated profile (recommended for automation):** set `JARVIS_BROWSER_PROFILE` in `.env` to the name of a Chrome profile you create for JARVIS (open Chrome, choose your profile icon, *Add*, and sign in only to the accounts JARVIS needs). Links then open in that profile only. If Chrome cannot be found, opening fails with a message; JARVIS does not fall back to your default profile.
- **Focus check:** before any click, keystroke or scroll, JARVIS confirms that the window in front is the one the plan started in. Browser input also needs a browser in front. If focus moves to a different app, the plan stops and nothing else is sent. Windows the plan opens itself (a browser link, an app launch) become the plan's window.
- **Limit:** the focus check runs on Windows only and has not been run against a live desktop yet.

## Approval model

JARVIS builds a complete `computer_task` plan and asks "Should I execute?" once before running its steps. GitHub writes also require approval. Read-only web search and repository reads do not. If a task changes materially, JARVIS should present the revised plan for approval.

The UI's existing confirmation dialog is reused; `ui.html` has not been changed.

## Local data

- `data/memory.json`, `hist.json`, `notes.json` and `schedules.json`: assistant data.
- Browser cookies and sign-in state remain in your normal browser profile.
- `GEMINI_API_KEY`: required for chat, task planning, execution and visual inspection; stored only in local `.env`.
- `data/token.txt`: local UI access token.

The `.env` file and `data/` directory are ignored by Git.

## Tests

Run the existing server tests and integration registration tests:

```bat
python -m unittest discover -s tests -v
```

Desktop and browser actions require a logged-in Windows desktop session. The Python server must remain running while JARVIS operates the PC.
