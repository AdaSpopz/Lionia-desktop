# Changelog

All notable changes to **Lionia** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html) (`MAJOR.MINOR.PATCH`).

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
