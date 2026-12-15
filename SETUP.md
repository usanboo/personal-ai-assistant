# Setup guide

Target: an always-on Linux machine (an old laptop with Ubuntu is perfect; a small VPS works for the
core, but WhatsApp/browser/voice want ~4 GB+ RAM). Commands assume Ubuntu and the folder `~/assistant`.

> **Never paste passwords, tokens or login codes into a chat with an AI.** They go only into `.env`
> (or are typed by you into a login script running in your own terminal).

## 0. What you need
- A Claude subscription that includes Claude Code.
- A Telegram account (for the bot) and a phone.
- A Gmail account with 2-step verification (for an app password). Optional: an Exchange/Outlook mailbox,
  a second Gmail.
- A Google Cloud project (free) for the calendar service account.

## 1. Machine
```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-pip git ffmpeg
# Claude Code (see https://claude.com/claude-code for the current install command), then:
claude               # log in once interactively
claude setup-token   # prints a long-lived token → CLAUDE_CODE_OAUTH_TOKEN in .env
git clone https://github.com/<you>/personal-ai-assistant.git ~/assistant
cd ~/assistant
pip install --user -r requirements.txt   # or a venv; the bot runs with /usr/bin/python3 by default
```

## 2. Telegram bot
1. In Telegram open **@BotFather** → `/newbot` → copy the token → `TELEGRAM_TOKEN` in `.env`.
2. Start the bot once (step 6), send it `/start` — it replies with your chat id → `OWNER_CHAT_ID`.
   From then on it answers only you.

## 3. Secrets and personal settings
```bash
cp .env.example .env && chmod 600 .env          # fill in
cp config.example.json config.json && chmod 600 config.json
```
`config.json`:
- `owner` — one line about you (used in every prompt): who you are, city, study/work.
- `language` — language of all messages the assistant writes to you.
- `memory_file` — the bot's long-term memory note (created by you, can be empty; the bot fills it).
- `notes_dir`, `assistant_dir`, `schedule_url`, `moodle`, `browser_profiles` — only for the optional modules (leave as is otherwise).

**Gmail:** Google Account → Security → App passwords → 16 letters → `GMAIL_MAIN_PASS` (IMAP must be on).
**Exchange (optional):** `EWS_USER`, `EWS_PASSWORD`, `EWS_ADDRESS`, `EWS_SERVER` (e.g. `mail.example.edu`).

## 4. Calendar (service account — no token expiry)
1. Google Cloud Console → enable **Google Calendar API** → IAM → Service accounts → create → Keys → JSON.
2. Save it as `~/assistant/gcal_sa.json`, `chmod 600`.
3. Google Calendar → your calendar → *Share with specific people* → the service account's e-mail →
   **Make changes to events**.
4. `.env`: `GCAL_ID=<your calendar id, usually your Gmail address>`.
5. Test: `python3 gcal_list.py --days 7`.

## 5. The agent's working folder
```bash
python3 setup_workdir.py
```
Creates `work/CLAUDE.md` (the agent's instructions — **open it and fill in "About me"**) and
`work/.claude/settings.json` (the allow-list). Re-run it after you add a module.

Claude Code must trust the folder once: `cd ~/assistant/work && claude` → accept the trust dialog → exit.

## 6. Run as a service
```bash
sudo cp deploy/assistant.service.example /etc/systemd/system/assistant.service
sudo nano /etc/systemd/system/assistant.service      # replace YOURUSER
sudo systemctl daemon-reload && sudo systemctl enable --now assistant
journalctl -u assistant -f
```
Write to the bot: "what's in my inbox?", "what do I have tomorrow?". `/status` shows every part at a glance.

**Memory:** create the note from `memory_file` (e.g. `mkdir -p ~/notes/Assistant && touch ~/notes/Assistant/Memory.md`).
The bot adds facts to it when it learns something lasting or you say "remember…"; you can edit it any time.
**Models:** everyday chat runs on Sonnet; documents, letters, official topics, long messages and "think…" go to Opus
(`CLAUDE_OPUS_MODEL` in `.env` to change it). Opus uses your subscription's limits faster.

## 7. Proactive jobs (cron)
```bash
crontab -e      # paste the lines you want from deploy/crontab.example
python3 dozor.py --init     # remember the current state silently (first run)
python3 dozor.py --probe    # dry run: shows what it would send
python3 morning.py --probe
python3 weekly.py --probe
```
Make sure the machine's time zone is yours (`timedatectl set-timezone Europe/Berlin`).

---

## Optional modules

### 🎙️ Voice messages (local, free)
```bash
python3 -m venv .venv-asr && .venv-asr/bin/pip install -r requirements-voice.txt
HF_HUB_OFFLINE=0 .venv-asr/bin/python asr.py some_voice.ogg   # first run downloads the model (~640 MB)
sudo systemctl restart assistant
```
25 European languages, auto-detected. ~1 GB RAM while transcribing, freed afterwards.

### 🗨️ Your Telegram chats (read-only)
1. https://my.telegram.org → *API development tools* → create an app → api_id / api_hash.
2. Install and log in:
   ```bash
   python3 -m venv .venv-tg && .venv-tg/bin/pip install -r requirements-telegram.txt
   .venv-tg/bin/python tg_login.py     # YOU type api_id, api_hash, phone, the code, 2FA password
   python3 setup_workdir.py
   .venv-tg/bin/python tg_digest.py --probe
   ```
The session file is full access to your account: it stays on this machine (600, git-ignored).
Revoke any time: Telegram → Settings → Devices. Sending/forwarding/"mark as read" are disabled in code.

### 🟢 Your WhatsApp (read-only, via WhatsApp Web)
> ⚠️ Automating WhatsApp Web is against WhatsApp's terms. Reading once a day is low-risk but **not zero** —
> if this is your only number, think twice. Sending is disabled in code; never re-enable it.
```bash
sudo apt install -y nodejs npm
python3 -m venv .venv-web && .venv-web/bin/pip install -r requirements-web.txt
.venv-web/bin/playwright install chromium && sudo .venv-web/bin/playwright install-deps
cd wa && PUPPETEER_SKIP_DOWNLOAD=1 npm install && node login.js   # scan the QR: WhatsApp → Linked devices
cd .. && python3 setup_workdir.py
```
Reading never opens chats, so no blue ticks. The phone must be online at least every 14 days.

### 📄 Documents: read Word/Excel/PowerPoint, make PDF/Word
```bash
sudo apt install -y libreoffice-writer libreoffice-calc libreoffice-impress fonts-noto-core
python3 -m venv .venv-web && .venv-web/bin/pip install -r requirements-web.txt
.venv-web/bin/playwright install chromium && sudo .venv-web/bin/playwright install-deps
python3 setup_workdir.py
```
Send the bot a .docx/.xlsx/.pptx and ask about it; ask "make this a PDF" or "as a Word file" — it sends the file back.
Files it makes or saves live in `work/files/` (the only folder it may write to); cron cleans it after 14 days.

### 🌐 Read-only browser & Moodle deadlines
1. Install `.venv-web` + Chromium as above.
2. In `config.json` add a profile to `browser_profiles` (start page + allowed domains) and,
   for Moodle, a site to `moodle.sites` and course-name filters to `moodle.courses`.
3. At the machine's screen (needs a desktop session): `.venv-web/bin/python web_login.py <profile>` —
   log in yourself, the session is saved.
4. `python3 setup_workdir.py`; test: `.venv-web/bin/python elearning_deadlines.py --days 30`.
5. "Save this page and send it to me" — `web.py save` keeps a file as is or prints a page to PDF.
The browser only reads: no forms, no clicks on things that change something, private IPs blocked,
other domains blocked per profile.

### 📚 Notes / lecture notes
Put markdown notes into `notes_dir` (default `~/notes`) — e.g. sync your Obsidian vault with
Syncthing, `rsync`/`scp` from another computer, or a git repo. Then ask the bot about them.

**Obsidian via Google Drive (optional):** `deploy/notes_pull.sh.example` keeps the vault on the machine with rclone
every 15 minutes and sends the assistant's folder (`assistant_dir`) back. Create the notes `Deadlines.md`,
`Agreements.md`, `Chat digest.md` there — `vault_export.py` fills them below a marker; your text above it is kept.

### 🖥️ Ask the assistant from Claude Code on your PC
With SSH key access to the machine (ideally via Tailscale), on your PC:
```bash
# set ASSISTANT_SSH=you@<machine>  (and ASSISTANT_DIR if not ~/assistant), then:
claude mcp add --scope user assistant -- python /path/to/remote/assistant-mcp-server.py
```
Claude Code sessions get `ask_assistant` and `assistant_status`. Questions run READ-ONLY (no sending, no calendar
changes, no file writes) in a separate conversation and are logged to `ask.log`.

---

## Safety checklist (do not skip)
- [ ] `.env`, `config.json`, `gcal_sa.json`, `tg_user.*`, `wa_session/`, `browser_profiles/`, `rclone.conf` are `chmod 600/700`
      and listed in `.gitignore` — never commit them.
- [ ] `OWNER_CHAT_ID` is set (otherwise anyone who finds the bot could talk to it).
- [ ] You tested read-only first; you send mail only after reading the draft.
- [ ] SSH to the machine only with keys (ideally via a VPN like Tailscale); no open ports needed.
- [ ] If the bot token ever appears in logs or a chat — `/revoke` it in @BotFather.

## Make it yours
The pattern is always the same: a small script that does one thing, an allow-list rule in
`setup_workdir.py`, and a short section in `work/CLAUDE.md`. That's how every module here was added.
