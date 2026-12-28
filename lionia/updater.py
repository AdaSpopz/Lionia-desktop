"""Online update checker and SHA-256 verified downloader for Lionia."""

from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from PySide6.QtCore import QThread, Signal

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    download_url: str
    sha256: str
    notes: str = ""


def parse_version(version_str: str) -> tuple[int, ...]:
    """Parse a semantic version string like '1.2.3' or 'v1.2.3' into an integer tuple."""
    clean = version_str.strip().lstrip("vV")
    parts: list[int] = []
    for token in clean.split("."):
        digits = re.match(r"^(\d+)", token.strip())
        parts.append(int(digits.group(1)) if digits else 0)
    return tuple(parts) if parts else (0,)


def is_newer_version(remote_version: str, local_version: str) -> bool:
    """Return True if remote_version is strictly newer than local_version."""
    r = parse_version(remote_version)
    l = parse_version(local_version)
    max_len = max(len(r), len(l))
    r_pad = r + (0,) * (max_len - len(r))
    l_pad = l + (0,) * (max_len - len(l))
    return r_pad > l_pad


def _require_https(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("Only HTTPS URLs are permitted for updates.")


def fetch_update_manifest(
    manifest_url: str,
    current_version: str,
    timeout: float = 5.0,
) -> Optional[UpdateInfo]:
    """Fetch and validate an update manifest; return UpdateInfo if a newer version exists."""
    if not manifest_url:
        return None
    _require_https(manifest_url)
    req = urllib.request.Request(
        manifest_url,
        headers={"User-Agent": f"Lionia/{current_version}", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status != 200:
            return None
        raw = resp.read(256 * 1024)
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        return None

    remote_ver = str(data.get("version", "")).strip()
    dl_url = str(data.get("download_url", "")).strip()
    sha256_hex = str(data.get("sha256", "")).strip().lower()
    notes = str(data.get("notes", "")).strip()

    if not remote_ver or not dl_url or not _SHA256_RE.fullmatch(sha256_hex):
        return None
    _require_https(dl_url)
    if not is_newer_version(remote_ver, current_version):
        return None

    return UpdateInfo(
        version=remote_ver,
        download_url=dl_url,
        sha256=sha256_hex,
        notes=notes,
    )


def download_and_verify_update(
    info: UpdateInfo,
    dest_path: Path,
    timeout: float = 30.0,
) -> Path:
    """Download an update over HTTPS and verify its SHA-256 digest before keeping it."""
    _require_https(info.download_url)
    if not _SHA256_RE.fullmatch(info.sha256):
        raise ValueError("Invalid SHA-256 checksum in manifest.")

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
    hasher = hashlib.sha256()

    req = urllib.request.Request(
        info.download_url,
        headers={"User-Agent": f"Lionia/{info.version}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, tmp_path.open("wb") as out:
            while True:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                hasher.update(chunk)
                out.write(chunk)
        actual_hex = hasher.hexdigest().lower()
        if actual_hex != info.sha256.lower():
            raise ValueError("Downloaded update failed SHA-256 integrity check.")
        tmp_path.replace(dest_path)
        return dest_path
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


class UpdateCheckWorker(QThread):
    """Background worker that checks for online updates without blocking UI startup."""

    update_available = Signal(object)
    check_finished = Signal(bool, str)

    def __init__(self, manifest_url: str, current_version: str) -> None:
        super().__init__()
        self.manifest_url = manifest_url
        self.current_version = current_version

    def run(self) -> None:
        try:
            info = fetch_update_manifest(self.manifest_url, self.current_version)
            if info is not None:
                self.update_available.emit(info)
                self.check_finished.emit(True, info.version)
            else:
                self.check_finished.emit(False, "")
        except Exception as exc:
            self.check_finished.emit(False, str(exc))
