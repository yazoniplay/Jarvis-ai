# J.A.R.V.I.S. — PC server edition

Runs on your computer with **Python only (standard library, nothing to install)**.
Your keys stay in `.env`; memory, notes and schedules are saved in `data/`.
Alarms and wake-ups fire from the server, so they work with no browser tab open.

## Setup (2 minutes)
1. Unzip this folder anywhere.
2. Copy `.env.example` to `.env` and fill in your Groq key, Fish Audio key and voice model ID.
3. Double-click `start_jarvis.bat` (Windows) or run `python3 server.py`.
4. Open the link printed in the window (`http://127.0.0.1:3000/?t=...`). It contains your private access token; the page remembers it.

Keep the server window open. To start it automatically, put a shortcut to `start_jarvis.bat` in
`shell:startup` (press Win+R, type `shell:startup`).

## Phone
- Put `JARVIS_HOST=0.0.0.0` in `.env`, restart, and open the second link printed (`http://<PC-IP>:3000/?t=...`) on your phone while on the same Wi-Fi. If Windows asks, allow Python through the firewall for private networks.
- Typing and voice replies work. The page's microphone button does NOT work over plain http on a phone (browsers require https); use your phone keyboard's dictation key instead.
- Anyone with the link (it contains the token) can use your assistant and your API credit. Don't share it; delete `data/token.txt` and restart to get a new one.

## What it can do
Chat with memory that persists, alarms/wake-ups/routines (say "wake me at 7 every weekday"), notes, system info, open websites, and launch apps from an allowlist (edit `data/apps.json`; e.g. `"chrome": ["cmd","/c","start","chrome"]`).
Scheduled messages are spoken on the PC's speakers (set `JARVIS_PC_AUDIO=0` to disable; then an open browser page speaks them instead).

## Limits
- The computer must be on and awake, and the server running. It cannot wake a sleeping or powered-off PC, and a phone won't ring from this; keep a phone alarm as backup for anything critical.
- Schedules that come due while the server is off are skipped.
- Not implemented: calendar sync, web search, reading files, controlling arbitrary programs.

## Tests
`python -m unittest discover tests` — runs against fake Groq/Fish servers (no keys or credit used).
