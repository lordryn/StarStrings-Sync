"""Cached upstream fetcher for MrKraken/StarStrings modular and full localization files."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from starstrings_sync.p4k import parse_ini_entries

REPO_OWNER = "MrKraken"
REPO_NAME = "StarStrings"
USER_AGENT = "starstrings-sync/1.0"

UPSTREAM_FILES = {
    "components": "src/For_Tool_Creators/components.ini",
    "ordnance": "src/For_Tool_Creators/ordnance.ini",
    "mining": "src/For_Tool_Creators/mining.ini",
    "contracts": "src/For_Tool_Creators/contracts.ini",
    "full_global": "src/For_Players/Data/Localization/english/global.ini",
}


@dataclass(frozen=True)
class UpstreamStarStrings:
    """Holds parsed StarStrings modular overlays and full global.ini for a given GitHub branch."""

    branch: str
    commit_sha: str
    from_cache: bool
    components: dict[str, str]
    ordnance: dict[str, str]
    mining: dict[str, str]
    contracts: dict[str, str]
    full_global: dict[str, str]


def _http_get_bytes(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _fetch_latest_commit_sha(branch: str, timeout: float = 10.0) -> str | None:
    api_url = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/commits/{branch}"
    try:
        data = json.loads(_http_get_bytes(api_url, timeout=timeout).decode("utf-8"))
        sha = data.get("sha")
        return str(sha) if sha else None
    except Exception:
        return None


def _parse_dict(raw_bytes: bytes) -> dict[str, str]:
    _, _, entries = parse_ini_entries(raw_bytes)
    return dict(entries)


def fetch_upstream_starstrings(
    branch: str,
    cache_root: Path,
    *,
    offline: bool = False,
) -> UpstreamStarStrings:
    """Fetch StarStrings files for `branch`, caching by commit SHA and falling back to local cache."""
    branch_cache_dir = cache_root / branch
    latest_meta_path = branch_cache_dir / "latest.json"

    cached_sha: str | None = None
    if latest_meta_path.is_file():
        try:
            cached_sha = json.loads(latest_meta_path.read_text(encoding="utf-8")).get("commit_sha")
        except Exception:
            cached_sha = None

    if offline:
        if not cached_sha:
            raise RuntimeError(f"Offline mode requested, but no cached StarStrings found for branch '{branch}'")
        return _load_from_sha_cache(branch, cached_sha, branch_cache_dir / cached_sha, from_cache=True)

    remote_sha = _fetch_latest_commit_sha(branch)
    target_sha = remote_sha or cached_sha or "head"
    sha_dir = branch_cache_dir / target_sha

    # If we already have all 5 files cached for this exact commit SHA, reuse instantly!
    if remote_sha and all((sha_dir / f"{key}.ini").is_file() for key in UPSTREAM_FILES):
        return _load_from_sha_cache(branch, remote_sha, sha_dir, from_cache=True)

    # Download fresh copies from raw.githubusercontent.com
    ref = remote_sha or branch
    sha_dir.mkdir(parents=True, exist_ok=True)
    try:
        for key, rel_path in UPSTREAM_FILES.items():
            raw_url = f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/{ref}/{rel_path}"
            data = _http_get_bytes(raw_url, timeout=45.0)
            (sha_dir / f"{key}.ini").write_bytes(data)

        latest_meta_path.parent.mkdir(parents=True, exist_ok=True)
        latest_meta_path.write_text(
            json.dumps({"branch": branch, "commit_sha": target_sha}, indent=2),
            encoding="utf-8",
        )
        return _load_from_sha_cache(branch, target_sha, sha_dir, from_cache=False)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        if cached_sha and all((branch_cache_dir / cached_sha / f"{k}.ini").is_file() for k in UPSTREAM_FILES):
            return _load_from_sha_cache(branch, cached_sha, branch_cache_dir / cached_sha, from_cache=True)
        raise RuntimeError(f"Failed to download StarStrings ({branch}) and no local cache available: {exc}") from exc


def _load_from_sha_cache(
    branch: str,
    commit_sha: str,
    sha_dir: Path,
    *,
    from_cache: bool,
) -> UpstreamStarStrings:
    parsed = {key: _parse_dict((sha_dir / f"{key}.ini").read_bytes()) for key in UPSTREAM_FILES}
    return UpstreamStarStrings(
        branch=branch,
        commit_sha=commit_sha,
        from_cache=from_cache,
        components=parsed["components"],
        ordnance=parsed["ordnance"],
        mining=parsed["mining"],
        contracts=parsed["contracts"],
        full_global=parsed["full_global"],
    )
