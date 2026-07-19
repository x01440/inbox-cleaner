# Inbox Cleaner

A local desktop app that scans your Gmail inbox, groups old mail by category and
sender (with message counts and space used), and lets you **bulk-trash**
commercial mail or **archive** mail from real people to a `people-archive` label.

- **Backend:** Python + FastAPI (`backend/`)
- **Frontend:** React + TypeScript + Vite (`frontend/`)
- **Auth:** Google OAuth (local loopback flow), token cached on disk
- **Runs locally** — nothing is hosted, your mail metadata never leaves your machine
- Only messages **≥ 3 months old** are scanned (`INBOX_OLDER_THAN_MONTHS`, a setting)
- Deletion moves messages to **Trash** (recoverable ~30 days), not permanent delete
- **Windowed, resumable scan** with a live progress bar (SSE): pick a period,
  pause/resume/cancel, and watch partial results fill in — see
  [docs/scan-progress-sse.md](docs/scan-progress-sse.md)

## Categories

Promotions · Newsletters · Social · Finance & Receipts · Shipping & Orders ·
Travel · Notifications · **People** · Uncategorized

Categorization is header/rule based (uses `List-Unsubscribe` / `List-Id`, sender
domains, and subject keywords) — deterministic, fast, and fully offline.

## One-time setup: Google OAuth credentials

1. Go to the [Google Cloud Console](https://console.cloud.google.com/), create (or pick) a project.
2. **APIs & Services → Enabled APIs → enable the Gmail API.**
3. **OAuth consent screen:** choose *External*, add yourself as a **Test user**
   (this avoids Google's app-verification requirement while you're the only user).
4. **Credentials → Create credentials → OAuth client ID → Desktop app.**
5. Download the JSON and save it as `backend/credentials.json`.

The requested scope is `gmail.modify` (read + trash + relabel; **not** permanent delete).

## Run it

### Easiest: one command for both servers

From the repo root:

```bash
./start_app.sh     # starts backend + frontend, prints the app URL
./stop_app.sh      # stops both
```

`start_app.sh` auto-runs first-time setup if needed (creates `backend/.venv`,
runs `npm install`), launches both servers in the background, waits until the UI
is ready, and prints **http://localhost:5173**. Output is logged to
`.run/backend.log` and `.run/frontend.log`. `stop_app.sh` shuts both down.

### Or run each server manually (two terminals)

Useful if you want live reload and to watch each log directly.

**Backend** (creates an isolated virtualenv in `backend/.venv`, nothing installed globally):

```bash
cd backend
./setup.sh        # create .venv and install requirements
./run.sh          # start API on http://localhost:8000
```

**Frontend** (in a second terminal):

```bash
cd frontend
npm install
npm run dev       # http://localhost:5173
```

Open http://localhost:5173, click **Connect Gmail** (a browser window opens for
consent), then **Scan inbox**.

## Settings

| Setting | Env var | Default |
|---|---|---|
| Age threshold (months) | `INBOX_OLDER_THAN_MONTHS` | `3` |
| Scan window size (months) | `INBOX_SCAN_WINDOW_MONTHS` | `1` |
| Default go-back depth (months) | `INBOX_SCAN_DEFAULT_DEPTH_MONTHS` | `12` |
| Parallel metadata workers | `INBOX_METADATA_WORKERS` | `3` |
| Max retries on transient (5xx) errors | `INBOX_METADATA_MAX_RETRIES` | `5` |
| Rate-limit backoffs before stopping (exp ~1→32s) | `INBOX_RATE_LIMIT_MAX_RETRIES` | `6` |
| People archive label | `INBOX_PEOPLE_ARCHIVE_LABEL` | `people-archive` |
| Frontend origin (CORS) | `INBOX_FRONTEND_ORIGIN` | `http://localhost:5173` |

Set them in `backend/.env` or the environment, e.g. `INBOX_OLDER_THAN_MONTHS=6`.

## Adding Outlook / Yahoo later

The backend is built around a `MailProvider` interface (`backend/app/providers/base.py`).
Gmail is the first implementation. To add:

- **Outlook/Hotmail:** implement `MailProvider` against the Microsoft Graph API (OAuth, folders, `$batch`).
- **Yahoo:** implement via IMAP + app password (no modern REST API; slower, folder-based).

The categorizer and the entire frontend are provider-agnostic and won't need changes.

---

## Full setup on a fresh Mac (nothing pre-installed)

These are exact, copy-paste steps for a clean macOS machine with **no developer
tools, no Homebrew, no Python, and no Node**. Commands work on both Apple Silicon
(M-series) and Intel Macs.

### Dependencies you will install

| Dependency | Why it's needed | Installed via |
|---|---|---|
| **Xcode Command Line Tools** | Provides `git` and compilers | `xcode-select` (Apple) |
| **Homebrew** | Package manager for the rest | official install script |
| **Python 3.12** | Runs the backend API | Homebrew |
| **Node.js 20+ (includes npm)** | Runs/builds the React frontend | Homebrew |
| **Git** | Clone the repo | comes with Command Line Tools |

### 1. Install Xcode Command Line Tools (gives you `git`)

```bash
xcode-select --install
```

A dialog appears — click **Install** and wait for it to finish. If it says the
tools are already installed, you're good.

### 2. Install Homebrew

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

At the end, Homebrew may print two `eval` lines to add `brew` to your `PATH`. On
**Apple Silicon**, run:

```bash
echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile
eval "$(/opt/homebrew/bin/brew shellenv)"
```

On an **Intel Mac**, Homebrew lives in `/usr/local` and is already on your `PATH`,
so you can skip this. Verify with `brew --version`.

### 3. Install Python and Node

```bash
brew install python@3.12 node
```

Verify:

```bash
python3 --version   # expect 3.12.x
node --version      # expect v20 or newer
npm --version
git --version
```

### 4. Clone the repo

```bash
git clone https://github.com/<your-username>/inbox-cleaner.git
cd inbox-cleaner
```

### 5. Add your Google OAuth credentials

Follow **"One-time setup: Google OAuth credentials"** above and save the file to
`backend/credentials.json`. (This is per-user and is **not** included in the repo.)

### 6. Start the app

From the repo root:

```bash
./start_app.sh
```

The first run also installs dependencies (creates `backend/.venv` and runs
`npm install`), so it may take a minute. When it finishes it prints the app URL.
To stop everything later, run `./stop_app.sh`.

### 7. Use it

Open **http://localhost:5173**, click **Connect Gmail** (a browser window opens
for Google consent), then **Scan inbox**.

> **Nothing is installed globally by the app itself.** Python packages live in
> `backend/.venv/` and Node packages in `frontend/node_modules/`; deleting the
> repo folder removes them. The only system-level installs are Homebrew, Python,
> and Node from the steps above.

