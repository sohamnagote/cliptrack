# Releasing ClipTrack

ClipTrack uses mandatory, Ed25519-signed auto-updates hosted on GitHub Releases + GitHub Pages.

## One-time setup

1. Create a **public** repository named `cliptrack-releases` under your GitHub account (`sohamnagote/cliptrack-releases`).
2. Enable **GitHub Pages** on `cliptrack-releases` serving from branch `gh-pages`, root `/`.
3. Generate the Ed25519 signing keypair once:
   ```powershell
   python scripts/gen_keys.py --slot key-1
   ```
   This writes the public key into `backend/cliptrack/updater/keys.py` and prints the private key **once**.
4. In the source repo (`sohamnagote/cliptrack`) → **Settings → Secrets and variables → Actions**, add:
   - `UPDATE_SIGNING_KEY`: the base64 private key printed by `gen_keys.py`.
   - `RELEASES_REPO_TOKEN`: a fine-grained Personal Access Token with **Contents: Read & Write** scoped **only** to `cliptrack-releases`.
5. Keep an **offline encrypted backup** of `UPDATE_SIGNING_KEY`. Losing it means existing installs cannot verify future updates without a manual reinstall.

## Bootstrap note

Copies installed **before** this auto-update feature have no updater built in. Distribute the first updater-enabled installer (`ClipTrack-Setup-1.0.4.exe`) manually to everyone once.

## Shipping a release

```powershell
python scripts/release.py 1.0.5
```

Flags:
- `--notes-file notes.md` — supply custom release notes.
- `--dry-run` — preview version and notes without writing files or pushing.

Pushing to `main` does **not** trigger a release; only pushing a `v*.*.*` tag triggers `.github/workflows/release.yml`.

## Yanking a bad release

```powershell
$env:UPDATE_SIGNING_KEY = "<your-private-key>"
python scripts/yank.py 1.0.5 --manifest path/to/update.json
```

Commit and push the updated `update.json` and `update.json.sig` to the `gh-pages` branch of `cliptrack-releases`.

## Key rotation (two-slot design)

1. Run `python scripts/gen_keys.py --slot key-2`.
2. Ship a release signed with `key-1` so all users receive `key-2` in their embedded key registry.
3. Update `release.yml` to use `key_id: "key-2"` and swap `UPDATE_SIGNING_KEY` to the `key-2` private key.

## What users see

- **Update available**: full-window lock screen with version badge, release notes, size, progress bar, `Update now`, and `Export backup`. If discovered while running, a 15-second countdown installs automatically.
- **Offline < 7 days**: amber banner (`Can't check for updates, N day(s) left.`).
- **Offline ≥ 7 days or clock moved backwards**: lock screen requiring internet verification, with `Retry` and `Export backup`.
- **Settings → About**: shows version, last successful check time, and `Check now` (no option to disable or skip updates).
