# Changelog

All notable changes to **Lionia** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html) (`MAJOR.MINOR.PATCH`).

## [1.1.4] - 2026-12-28

### Fixed
- **100% Sync Field Parity & Streak Updates:** Added `completed_at`/`created_at` (with string `task_id`) to `subtask` and `next_reset_at`/`created_at` to `store_item` payloads, and updated `pull_remote_data` to sync `streak_count`, `last_completed_at`, `deadline_at`, and `late_penalty_pending` for both new and existing tasks.

## [1.1.3] - 2026-12-28

### Fixed
- **Points Balance Sync:** `SupabaseSyncClient` now includes `points_balance` inside the encrypted `settings` (`main`) payload and restores it via `Database.set_points_balance()` on pull, keeping points synchronized across Desktop and Mobile (including after point deductions).

## [1.1.2] - 2026-12-28

### Added
- **Auto-Sync on Remembered Startup & Close/Minimize/Exit:**
  - When "Remember my login" is checked, the sync password is stored encrypted with `DataCipher` (DPAPI-protected master key) in `app_session.remembered_sync_enc` and cleared on logout, enabling automatic cloud sync on remembered startup.
  - Minimizing to tray (window X button) or logging out triggers an asynchronous background `SyncWorker`, and quitting/restarting runs a bounded (`timeout=4.0s`) silent push before exit.

## [1.1.1] - 2026-12-28

### Fixed
- **Full 8-Entity Cloud Sync:** `SupabaseSyncClient` now pushes and pulls all 8 entity types (`settings`, `task`, `subtask`, `store_item`, `completion`, `expiration`, `focus_session`, `purchase`) with 1:1 JSON schema parity with `lionia-mobile`, preserving completed/expired task states, Pomodoro focus sessions, and store purchases across devices.

## [1.1.0] - 2026-12-28

### Changed
- **Unified Cloud Sync Auth:** Cloud sync now uses the exact same **username + password** from `AuthDialog` via deterministic `username_to_cloud_email()` mapping instead of requiring a separate email and E2E password in Settings.
- **Automatic Login Sync:** Logging in or registering when Supabase is configured now triggers an automatic background bidirectional sync (`SyncWorker` pull + push) using the in-memory session password (never persisted to disk).
- **Simplified Settings UI:** Replaced separate cloud email/password fields in `SettingsView` with the connected `@username` label and a single **Sync Now** button (prompting once via masked `QInputDialog` when logged in via "Remember me").

## [1.0.0] - 2026-12-28

### Added
- **Tasks & Subtasks:** Daily, weekly (with specific weekdays), monthly, and annual tasks with mandatory subtasks (each with deadlines), categories, search bar, priorities, icons, late/expiration penalties, and consecutive 24h/period streaks (`🔥`).
- **Productivity Dashboard:** KPIs for active/completed/expired tasks, completion rate, points economy, focus time, frequency breakdown, and categories.
- **Pomodoro Focus Timer:** Focus, Short Break, and Long Break modes with persistent custom durations and focus points, auto-cycle, subtle system alarm sound, and compact always-on-top mini-window.
- **Integrated Schedule:** Calendar with historical completion/expiration status per selected date.
- **Custom Store:** User-defined rewards with stock limits and timed resets.
- **Security & Privacy:** PBKDF2-HMAC-SHA256 (600k iterations), HMAC-SHA256 lookup digests, AES-256-GCM field encryption with Windows DPAPI master key wrapping, encrypted portable backups, and SQLite `secure_delete` / `trusted_schema` hardening.
- **Cloud Sync & Updates:** Bidirectional E2E encrypted Supabase sync (`prod` and `homolog` environments with RLS) and HTTPS + SHA-256 verified GitHub online update checker.
- **Desktop UX:** Keyboard shortcuts + Settings glossary tab, PT-BR/ENG i18n, Dark/Light themes, Windows startup toggle, system tray notifications, and source hot-reload notice.
