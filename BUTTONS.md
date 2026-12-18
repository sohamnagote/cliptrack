# ClipTrack Interactive Controls Inventory (`BUTTONS.md`)

| ID | Screen / Component | Control / Label | Expected Result | Test / Verification | Status |
|---|---|---|---|---|---|
| `nav-dashboard` | TitleBar | Dashboard tab | Switches view to Dashboard | `verify_layout_matrix.py`, E2E | Working |
| `nav-reels` | TitleBar | Reels tab | Switches view to Reels | `verify_layout_matrix.py`, E2E | Working |
| `nav-clippers` | TitleBar | Clippers tab | Switches view to Clippers | `verify_layout_matrix.py`, E2E | Working |
| `nav-campaigns` | TitleBar | Campaigns tab | Switches view to Campaigns | `verify_layout_matrix.py`, E2E | Working |
| `nav-settings` | TitleBar | Settings tab | Switches view to Settings | `verify_layout_matrix.py`, E2E | Working |
| `tb-pause` | TitleBar | Pause / Resume | Toggles background tracking (`POST /api/sync/pause`) | `test_api.py`, E2E | Working |
| `tb-refresh` | TitleBar | Refresh (`Ctrl+R`) | Triggers immediate due refresh (`POST /api/sync/refresh-all`) | `test_api.py`, E2E | Working |
| `dash-export` | Dashboard | Export CSV / XLSX | Opens Save dialog, calls `POST /api/export` (`scope=dashboard`), shows toast with Open / Show in folder | `test_export.py` | Working |
| `dash-cumulative` | Dashboard | Daily / Cumulative toggle | Toggles area chart series mode | E2E | Working |
| `dash-view-payouts` | Dashboard | View Payouts | Navigates to Campaigns | E2E | Working |
| `reels-submit` | Reels | Add & Track Reels | Submits normalized links (`POST /api/reels/submit`), shows queued/deduped summary | `test_api.py` | Working |
| `reels-bulk-toggle` | Reels | Bulk Manual / CSV Import | Toggles bulk manual import form | E2E | Working |
| `reels-density` | ReelsTable | Compact / Comfortable | Switches fixed row height (`52px` / `68px`), persists in `localStorage` | `verify_layout_matrix.py` | Working |
| `reels-columns` | ReelsTable | Columns picker | Opens column visibility menu, persists in `localStorage` | `verify_layout_matrix.py` | Working |
| `reels-export` | Reels | Export CSV / XLSX / Selected / All | Calls `POST /api/export` (`scope=reels`) via native Save dialog | `test_export.py` | Working |
| `reels-row-refresh` | ReelsTable | Row Refresh (`RefreshCw`) | Refreshes single reel (`POST /api/reels/{id}/refresh`) | `test_api.py` | Working |
| `reels-bulk-delete` | Reels | Delete (`Delete` key / bar) | Opens confirm modal, soft-deletes, shows 10s Undo toast | `test_api.py` | Working |
| `reels-undo` | Reels | Undo (`Ctrl+Z` / toast) | Restores soft-deleted reels (`POST /api/reels/bulk-restore`) | `test_api.py` | Working |
| `drawer-open-ig` | ReelDrawer | Open on Instagram | Calls `desktopBridge.openExternal(url)` (instagram.com only) | `buttonsLint.test.ts` | Working |
| `drawer-copy-link` | ReelDrawer | Copy link | Copies canonical URL via clipboard chain, morphs to checkmark for 1.5s, shows toast | `clipboard.test.ts`, E2E | Working |
| `reels-row-copy` | ReelsTable | Row Copy icon & Context menu | Copies canonical URL (or selected links), morphs to checkmark, shows toast | `clipboard.test.ts`, E2E | Working |
| `reels-bulk-copy` | Reels | Copy links (N) + Format menu | Calls `POST /api/reels/copy-links` in table sort order, copies & persists format | `test_copy_links.py`, E2E | Working |
| `clippers-export` | Clippers | Export CSV / XLSX | Calls `POST /api/export` (`scope=clippers`) | `test_export.py` | Working |
| `clippers-open-ig` | Clippers | Open Instagram | Calls `desktopBridge.openExternal(url)` | `buttonsLint.test.ts` | Working |
| `camp-export` | Campaigns | Export CSV / XLSX | Calls `POST /api/export` (`scope=campaigns` / `campaign_payouts`) | `test_export.py` | Working |
| `settings-theme` | Settings | Dark / Light toggle | Switches theme + syncs Win32 titlebar + persists (`PATCH /api/settings`) | `test_api.py` | Working |
| `settings-backup-export` | Settings | Export DB | Calls Save dialog + `POST /api/backups/export` + shows Saved toast | E2E | Working |
| `tray-menu` | System Tray | Open / Refresh / Pause / Quit | Focuses window, refreshes, pauses, or exits cleanly (`os._exit(0)`) | `desktop/app.py` | Working |
