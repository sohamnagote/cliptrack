# ClipTrack

Standalone Windows desktop application for managing Instagram clipping campaigns — 100% free, local-first, zero paid APIs, and zero telemetry.

## Download

- **[Download ClipTrack Setup for Windows (v1.0.4)](https://github.com/sohamnagote/cliptrack/releases/download/v1.0.4/ClipTrack-Setup-1.0.4.exe)** — direct installer download, no terminal or extra tools required.

---

## 1. Architecture & Data Location

- **Desktop Window**: `pywebview` on Windows WebView2 (frameless Liquid Glass UI, system tray via `pystray`, Windows toast notifications via `winotify`, single-instance focus handoff).
- **Local Backend**: FastAPI bound to `127.0.0.1` on a random free port, protected on every `/api/*` endpoint by a random per-launch `X-ClipTrack-Token` secret.
- **Database**: SQLite in WAL mode via SQLAlchemy 2.0 + Alembic migrations at:
  ```
  %APPDATA%\ClipTrack\cliptrack.db
  ```
- **Secrets**: Stored encrypted via Windows Credential Locker / DPAPI (`keyring`), never in plain text or SQLite.
- **Automatic Daily Backups**: Saved to `%APPDATA%\ClipTrack\backups\` (last 7 daily backups retained).

---

## 2. Development & Packaging Scripts

Run from PowerShell inside `d:\GLINT\ClipTrack`:

- **Run unit & integration tests + typechecks + lint**:
  ```powershell
  .\scripts\test.ps1
  ```
- **Run in dev mode** (FastAPI + Vite HMR inside the native `pywebview` window):
  ```powershell
  .\scripts\dev.ps1
  ```
- **Build frontend + icons**:
  ```powershell
  .\scripts\build.ps1
  ```
- **Package Windows installer & portable folder**:
  ```powershell
  .\scripts\package.ps1
  ```
  Outputs:
  - Installer: `dist\installer\ClipTrack-Setup.exe`
  - Portable folder: `dist\ClipTrack-Portable\ClipTrack.exe`

---

## 3. Data Providers Setup

ClipTrack tries eligible providers per reel in priority order (`Graph API` automatically first for connected clippers, then `SessionProvider` → `YtDlpProvider`), with `ManualProvider` always available.

### A. SessionProvider (Primary Scraping — Burner Account)
> **Important:** Use a dedicated **burner** Instagram account. Never log in with your main account.

1. Open **Settings** in ClipTrack.
2. Click **Log in with Burner Account**.
3. Sign in inside the popup window. Once `sessionid` is detected, ClipTrack stores only the cookies in Windows Credential Locker and closes the browser. ClipTrack never asks for or stores your password.
4. Day-to-day fetches use `httpx` against Instagram's web endpoints (`api/v1/media/{media_id}/info/`, reading `play_count` / `video_view_count` / `view_count`) with 6–18s jitter, sequential queue, 40/hr and 400/day caps, and automatic 60-minute pause on any `429` or checkpoint.

### B. YtDlpProvider (Automatic Backup)
- Uses the bundled `yt-dlp` Python package.
- Passes the burner session cookies via a temporary Netscape `cookies.txt` file that is immediately deleted after each call.
- Checks PyPI for updates on launch.

### C. GraphApiProvider (Official Free API for Trusted Clippers)

ClipTrack uses **Instagram API with Instagram Login** in **Development Mode** so you can pull official verified analytics (`views`, `reach`, `likes`, `comments`, `saved`, `shares`) for your clippers without going through Meta App Review.

#### Step 1: Create the Meta Developer App (You — Once)
1. Go to [Meta for Developers](https://developers.facebook.com/) → **My Apps** → **Create App**.
2. Choose **Other** → **Business** (or select the **Instagram** use case directly).
3. In the left sidebar, add/open **Instagram** → **API setup with Instagram login**.
4. Under **Instagram App ID** and **Instagram App Secret**, copy both values.
   - In ClipTrack **Settings → Meta Developer App**, paste the **App ID** and **App Secret** and click **Save Meta Credentials**.
5. Under **OAuth Redirect URIs**, add the callback URL shown in ClipTrack when connecting a clipper (note: since ClipTrack binds to a random local port on `127.0.0.1`, register `http://127.0.0.1:<port>/oauth/instagram/callback` if required, or use Development Mode tester tokens).
   - Required permissions/scopes:
     - `instagram_business_basic`
     - `instagram_business_manage_insights`

#### Step 2: Add Clippers as Instagram Testers (You)
1. In the Meta App Dashboard, go to **App roles → Roles → Instagram Testers**.
2. Click **Add People**, enter the clipper's exact Instagram username, and submit.
3. Keep the app in **Development Mode** (no App Review required).

#### Step 3: Clipper Accepts the Tester Invite (Clipper — 1 Minute)
> Note: Meta does **not** reliably send mobile push notifications for Instagram Tester invites. Clippers must accept in a web browser:
1. Ensure the clipper's Instagram account is switched to a **Professional account** (**Business** or **Creator** — personal accounts cannot expose Insights).
2. Log into **https://www.instagram.com/** in a desktop or mobile web browser.
3. Open **Profile → Settings → Apps and Websites → Tester Invites**.
4. Find the app invite and click **Accept**.

#### Step 4: Connect in ClipTrack
1. Open **Clippers → [Clipper Profile]** in ClipTrack.
2. Click **Connect Instagram (Graph API)**.
3. Your default browser opens Meta's consent screen; once the clipper logs in and grants `instagram_business_basic` and `instagram_business_manage_insights`, ClipTrack exchanges the code for a **60-day long-lived token**, stores it in Windows Credential Locker, and refreshes it automatically before expiry.

#### Metrics, Limits & Caveats
- **Metrics fetched**: `views` (Meta unified `plays`/`impressions` into `views`), `reach`, `likes`, `comments`, `saved` (stored as `saves`), and `shares`.
- **Rate limits**: `200 calls × active users` per rolling 60-minute window.
- **Data lag & retention**: Official Instagram Insights can lag by up to **48 hours** on Meta's side; media-level insights are retained for up to 2 years.
- **Account requirement**: Business or Creator Instagram accounts only; organic metrics only.

### D. ManualProvider (Always Available)
- Open any reel drawer and click **Enter Views Manually** (with an editable timestamp), or use **Bulk Manual / CSV Import** (`link, views[, likes, comments, ISO timestamp]`).

---

## 4. Backup & Restore

- **Automatic daily backups**: Every 24 hours ClipTrack creates a consistent SQLite hot backup via `sqlite3.Connection.backup()` in `%APPDATA%\ClipTrack\backups\`, keeping the last 7 daily files.
- **Manual Export**: Go to **Settings → Export DB...** to save a `.db` snapshot anywhere via the native Windows Save dialog.
- **Restore**: Go to **Settings → Restore DB...**, pick any `.db` backup file. ClipTrack validates the schema, automatically creates a safety backup of your current database first, and restores cleanly.
