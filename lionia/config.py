"""Environment and cloud configuration for Lionia (prod vs homolog)."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

APP_VERSION = "1.1.3"
VALID_ENVS = ("prod", "homolog")


@dataclass(frozen=True)
class AppConfig:
    env: str
    app_version: str
    data_dir: Path
    single_instance_name: str
    supabase_url: str
    supabase_anon_key: str
    github_repo: str
    update_manifest_url: str

    @property
    def is_homolog(self) -> bool:
        return self.env == "homolog"

    @property
    def cloud_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_anon_key)


def _resolve_root_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _load_env_file(root: Path) -> dict:
    cfg_path = root / "config" / "lionia_env.json"
    if not cfg_path.is_file():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def load_app_config(
    env_override: Optional[str] = None,
    root_dir: Optional[Path] = None,
) -> AppConfig:
    """Load environment-specific paths, IPC name, Supabase, and GitHub update settings."""
    root = root_dir or _resolve_root_dir()
    file_cfg = _load_env_file(root)

    raw_env = (
        env_override
        or os.environ.get("LIONIA_ENV")
        or str(file_cfg.get("env", "prod"))
    ).strip().lower()
    env = raw_env if raw_env in VALID_ENVS else "prod"

    env_block = file_cfg.get(env, {}) if isinstance(file_cfg.get(env), dict) else {}

    data_folder = "data_homolog" if env == "homolog" else "data"
    ipc_name = (
        "LioniaDesktopSingleInstance_homolog"
        if env == "homolog"
        else "LioniaDesktopSingleInstance"
    )

    supabase_url = (
        os.environ.get("LIONIA_SUPABASE_URL")
        or str(env_block.get("supabase_url", ""))
    ).strip().rstrip("/")
    supabase_anon_key = (
        os.environ.get("LIONIA_SUPABASE_ANON_KEY")
        or str(env_block.get("supabase_anon_key", ""))
    ).strip()
    github_repo = (
        os.environ.get("LIONIA_GITHUB_REPO")
        or str(file_cfg.get("github_repo", ""))
    ).strip()

    manifest_override = str(env_block.get("update_manifest_url", "")).strip()
    if manifest_override:
        manifest_url = manifest_override
    elif github_repo:
        manifest_url = (
            f"https://raw.githubusercontent.com/{github_repo}/main/updates/{env}/version.json"
        )
    else:
        manifest_url = ""

    return AppConfig(
        env=env,
        app_version=APP_VERSION,
        data_dir=root / data_folder,
        single_instance_name=ipc_name,
        supabase_url=supabase_url,
        supabase_anon_key=supabase_anon_key,
        github_repo=github_repo,
        update_manifest_url=manifest_url,
    )
