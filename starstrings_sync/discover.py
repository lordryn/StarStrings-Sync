"""Automatic Star Citizen installation directory discovery across drives and RSI Launcher logs."""

from __future__ import annotations

import os
import re
import string
from pathlib import Path

KNOWN_CHANNELS = ("LIVE", "PTU", "EPTU", "HOTFIX", "TECH-PREVIEW")
RSI_LOG_PATH_RE = re.compile(
    r"([A-Za-z]:\\(?:\\\\|[^\"'\r\n<>|?*])+?\\StarCitizen)(?:\\+(?:LIVE|PTU|EPTU|HOTFIX|TECH-PREVIEW))?\b",
    re.IGNORECASE,
)

COMMON_REL_PATHS = (
    r"Program Files\Roberts Space Industries\StarCitizen",
    r"Roberts Space Industries\StarCitizen",
    r"Games\Roberts Space Industries\StarCitizen",
    r"Games\StarCitizen",
    r"StarCitizen",
    r"RSI\StarCitizen",
)


def has_any_channel_p4k(candidate_root: Path) -> bool:
    """Return True if `candidate_root` contains at least one `<CHANNEL>/Data.p4k` archive."""
    try:
        if not candidate_root.is_dir():
            return False
        for ch in KNOWN_CHANNELS:
            if (candidate_root / ch / "Data.p4k").is_file():
                return True
        return any(p.is_dir() and (p / "Data.p4k").is_file() for p in candidate_root.iterdir())
    except OSError:
        return False


def discover_sc_root(
    configured_path: str | None = None,
    *,
    app_dir: Path | None = None,
) -> Path:
    """Locate the user's `StarCitizen` root directory automatically across drives and RSI Launcher metadata."""
    # 1. Explicit CLI or config.toml path (if not "auto" / empty)
    if configured_path and configured_path.strip().lower() not in ("", "auto"):
        explicit = Path(os.path.expandvars(configured_path.strip())).expanduser()
        # Handle case where user pointed directly to StarCitizen\LIVE instead of StarCitizen
        if (explicit / "Data.p4k").is_file():
            return explicit.parent
        if explicit.exists():
            return explicit

    # 2. Portable drop-in mode: exe/script placed inside `StarCitizen\` or `StarCitizen\LIVE\`
    if app_dir is not None:
        if (app_dir / "Data.p4k").is_file():
            return app_dir.parent
        if has_any_channel_p4k(app_dir):
            return app_dir
        if has_any_channel_p4k(app_dir.parent):
            return app_dir.parent

    # 3. RSI Launcher log (`%APPDATA%\rsilauncher\logs\log.log`)
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        rsi_log = Path(appdata) / "rsilauncher" / "logs" / "log.log"
        if rsi_log.is_file():
            try:
                raw_tail = rsi_log.read_bytes()[-512_000:].decode("utf-8", errors="ignore")
                seen: list[Path] = []
                for m in RSI_LOG_PATH_RE.finditer(raw_tail):
                    norm_str = m.group(1).replace("\\\\", "\\")
                    p = Path(norm_str)
                    if p not in seen:
                        seen.append(p)
                for candidate in reversed(seen):
                    if has_any_channel_p4k(candidate):
                        return candidate
            except OSError:
                pass

    # 4. Scan all mounted Windows drives for standard RSI / Star Citizen folders
    for letter in string.ascii_uppercase:
        drive = Path(f"{letter}:\\")
        try:
            if not drive.exists():
                continue
        except OSError:
            continue
        for rel in COMMON_REL_PATHS:
            candidate = drive / rel
            if has_any_channel_p4k(candidate):
                return candidate

    # Fallback default path for clear error reporting downstream
    return Path(r"C:\Program Files\Roberts Space Industries\StarCitizen")
