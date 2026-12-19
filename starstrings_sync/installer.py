"""Atomic global.ini installer, non-destructive user.cfg patcher, manifest tracker, and uninstaller."""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from starstrings_sync.merger import MergeResult
from starstrings_sync.p4k import GlobalIniBaseline
from starstrings_sync.upstream import UpstreamStarStrings

G_LANGUAGE_RE = re.compile(r"^\s*g_language\s*=\s*([^\r\n;#]*)", re.IGNORECASE)


@dataclass(frozen=True)
class InstallManifest:
    """Metadata saved alongside global.ini so `status` can detect game updates immediately."""

    installed_at_utc: str
    channel: str
    p4k_size: int
    p4k_mtime_ns: int
    p4k_global_ini_crc32: str
    p4k_key_count: int
    upstream_branch: str
    upstream_commit_sha: str
    total_modified_keys: int
    stats: dict


def get_localization_paths(channel_dir: Path) -> tuple[Path, Path, Path]:
    """Return (global_ini_path, manifest_path, user_cfg_path) for a Star Citizen channel directory."""
    loc_dir = channel_dir / "data" / "Localization"
    global_ini_path = loc_dir / "english" / "global.ini"
    manifest_path = loc_dir / "starstrings_manifest.json"
    user_cfg_path = channel_dir / "user.cfg"
    return global_ini_path, manifest_path, user_cfg_path


def ensure_user_cfg_language(user_cfg_path: Path, language: str = "english") -> str:
    """Non-destructively ensure `g_language = english` exists in user.cfg while preserving all existing lines.

    Returns one of: 'already_set', 'updated', 'appended', 'created'.
    """
    target_line = f"g_language = {language}"

    if not user_cfg_path.is_file():
        user_cfg_path.write_bytes((target_line + "\r\n").encode("utf-8"))
        return "created"

    raw = user_cfg_path.read_bytes()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    nl = "\r\n" if b"\r\n" in raw else ("\n" if b"\n" in raw else "\r\n")
    text = raw.decode("utf-8-sig")
    lines = text.splitlines()

    found_idx: int | None = None
    for idx, line in enumerate(lines):
        stripped = line.lstrip()
        if stripped.startswith((";", "#")):
            continue
        m = G_LANGUAGE_RE.match(line)
        if m:
            found_idx = idx
            current_val = m.group(1).strip().lower()
            if current_val == language.lower():
                return "already_set"
            break

    # Create a one-time backup before modifying an existing user.cfg
    bak_path = user_cfg_path.with_name("user.cfg.starstrings.bak")
    if not bak_path.exists():
        shutil.copy2(user_cfg_path, bak_path)

    if found_idx is not None:
        lines[found_idx] = target_line
        action = "updated"
    else:
        if lines and lines[-1].strip() != "":
            lines.append("")
        lines.append("; Added by starstrings-sync for custom localization loading")
        lines.append(target_line)
        action = "appended"

    out_text = nl.join(lines) + nl
    out_bytes = (b"\xef\xbb\xbf" if has_bom else b"") + out_text.encode("utf-8")
    _atomic_write_bytes(user_cfg_path, out_bytes)
    return action


def remove_user_cfg_language(user_cfg_path: Path) -> bool:
    """Remove starstrings-sync's `g_language` line from user.cfg without touching any other settings."""
    if not user_cfg_path.is_file():
        return False
    raw = user_cfg_path.read_bytes()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    nl = "\r\n" if b"\r\n" in raw else "\n"
    lines = raw.decode("utf-8-sig").splitlines()

    new_lines: list[str] = []
    removed = False
    for line in lines:
        if line.strip() == "; Added by starstrings-sync for custom localization loading":
            removed = True
            continue
        if not line.lstrip().startswith((";", "#")) and G_LANGUAGE_RE.match(line):
            removed = True
            continue
        new_lines.append(line)

    if not removed:
        return False

    while new_lines and new_lines[-1].strip() == "":
        new_lines.pop()

    out_text = (nl.join(new_lines) + nl) if new_lines else ""
    out_bytes = (b"\xef\xbb\xbf" if has_bom else b"") + out_text.encode("utf-8")
    _atomic_write_bytes(user_cfg_path, out_bytes)
    return True


def install_merged_localization(
    channel: str,
    channel_dir: Path,
    baseline: GlobalIniBaseline,
    upstream: UpstreamStarStrings,
    result: MergeResult,
) -> tuple[Path, str]:
    """Atomically write merged global.ini, manifest, and non-destructively patch user.cfg."""
    global_ini_path, manifest_path, user_cfg_path = get_localization_paths(channel_dir)
    global_ini_path.parent.mkdir(parents=True, exist_ok=True)

    _atomic_write_bytes(global_ini_path, result.output_bytes)
    cfg_action = ensure_user_cfg_language(user_cfg_path, "english")

    stats_dict = asdict(result.stats)
    stats_dict.pop("sample_diffs", None)
    manifest = InstallManifest(
        installed_at_utc=datetime.now(timezone.utc).isoformat(),
        channel=channel,
        p4k_size=baseline.p4k_size,
        p4k_mtime_ns=baseline.p4k_mtime_ns,
        p4k_global_ini_crc32=f"0x{baseline.crc32:08x}",
        p4k_key_count=len(baseline.entries),
        upstream_branch=upstream.branch,
        upstream_commit_sha=upstream.commit_sha,
        total_modified_keys=result.stats.total_modified,
        stats=stats_dict,
    )
    _atomic_write_bytes(manifest_path, (json.dumps(asdict(manifest), indent=2) + "\r\n").encode("utf-8"))
    return global_ini_path, cfg_action


def uninstall_localization(channel_dir: Path, *, strip_user_cfg: bool = False) -> dict[str, bool]:
    """Cleanly remove custom global.ini and manifest, restoring 100% vanilla strings."""
    global_ini_path, manifest_path, user_cfg_path = get_localization_paths(channel_dir)
    removed_ini = False
    removed_manifest = False

    if global_ini_path.is_file():
        global_ini_path.unlink()
        removed_ini = True

    if manifest_path.is_file():
        manifest_path.unlink()
        removed_manifest = True

    # Prune empty directories up to channel_dir / "data"
    for d in [global_ini_path.parent, manifest_path.parent, channel_dir / "data"]:
        try:
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        except OSError:
            pass

    removed_cfg = remove_user_cfg_language(user_cfg_path) if strip_user_cfg else False
    return {
        "removed_global_ini": removed_ini,
        "removed_manifest": removed_manifest,
        "removed_user_cfg_language": removed_cfg,
    }


def _atomic_write_bytes(target_path: Path, data: bytes) -> None:
    tmp_path = target_path.with_name(f"{target_path.name}.tmp.{os.getpid()}")
    try:
        tmp_path.write_bytes(data)
        os.replace(tmp_path, target_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
