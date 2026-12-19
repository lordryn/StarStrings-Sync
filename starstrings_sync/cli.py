"""CLI interface for starstrings-sync (`sync`, `status`, `diff`, `uninstall`)."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import tomllib
from pathlib import Path

from starstrings_sync import __version__
from starstrings_sync.discover import discover_sc_root
from starstrings_sync.installer import (
    get_localization_paths,
    install_merged_localization,
    uninstall_localization,
)
from starstrings_sync.merger import MergeConfig, merge_global_ini
from starstrings_sync.p4k import extract_global_ini_from_p4k
from starstrings_sync.reputation import build_rep_tab_overlay_from_p4k
from starstrings_sync.upstream import _fetch_latest_commit_sha, fetch_upstream_starstrings

IS_FROZEN_EXE = bool(getattr(sys, "frozen", False))
APP_DIR = Path(sys.executable).resolve().parent if IS_FROZEN_EXE else Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = APP_DIR / "config.toml"


def resolve_cache_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA", "")
    if IS_FROZEN_EXE and local_app:
        return Path(local_app) / "StarStrings-Sync" / "cache"
    candidate = APP_DIR / ".cache"
    if os.access(APP_DIR, os.W_OK):
        return candidate
    if local_app:
        return Path(local_app) / "StarStrings-Sync" / "cache"
    return Path.home() / ".starstrings-sync" / "cache"


def load_config(config_path: Path) -> dict:
    if not config_path.is_file():
        return {}
    return tomllib.loads(config_path.read_text(encoding="utf-8"))


def build_merge_config(raw_cfg: dict, args: argparse.Namespace) -> MergeConfig:
    m = raw_cfg.get("modules", {})
    return MergeConfig(
        contracts=False if getattr(args, "no_contracts", False) else bool(m.get("contracts", True)),
        danger_ratings=bool(m.get("danger_ratings", True)),
        mining=False if getattr(args, "no_mining", False) else bool(m.get("mining", True)),
        rep_tab=False if getattr(args, "no_rep_tab", False) else bool(m.get("rep_tab", True)),
        components_prefix=False
        if getattr(args, "no_components", False)
        else bool(m.get("components_prefix", True)),
        component_brackets=bool(getattr(args, "component_brackets", False) or m.get("component_brackets", False)),
        ordnance_prefix=False if getattr(args, "no_ordnance", False) else bool(m.get("ordnance_prefix", True)),
        illegal_commodities_prefix=bool(m.get("illegal_commodities_prefix", True)),
        allow_full_item_renames=bool(
            getattr(args, "allow_item_renames", False) or m.get("allow_full_item_renames", False)
        ),
        replace_menu_play_button=bool(m.get("replace_menu_play_button", False)),
        stamp_pu_version=bool(m.get("stamp_pu_version", True)),
    )


def resolve_channels(raw_cfg: dict, args: argparse.Namespace) -> tuple[Path, list[str]]:
    explicit_root = getattr(args, "sc_root", None) or raw_cfg.get("sc_root")
    sc_root = discover_sc_root(str(explicit_root) if explicit_root is not None else None, app_dir=APP_DIR)

    channel_arg = getattr(args, "channel", None)
    if channel_arg:
        chosen = channel_arg.upper()
        if chosen == "ALL":
            if not sc_root.is_dir():
                raise FileNotFoundError(
                    f"Star Citizen directory not found at '{sc_root}'. "
                    f"Pass --sc-root \"D:\\Path\\To\\StarCitizen\" or set sc_root in config.toml."
                )
            channels = sorted(
                p.name for p in sc_root.iterdir() if p.is_dir() and (p / "Data.p4k").is_file()
            )
            return sc_root, channels
        return sc_root, [chosen]

    defaults = [str(c).upper() for c in raw_cfg.get("default_channels", ["LIVE"])]
    return sc_root, defaults


def branch_for_channel(raw_cfg: dict, channel: str) -> str:
    mapping = {k.upper(): v for k, v in raw_cfg.get("channel_branches", {}).items()}
    if channel.upper() in mapping:
        return mapping[channel.upper()]
    return "master" if channel.upper() in ("LIVE", "HOTFIX") else "sc-ptu"


def cmd_sync(raw_cfg: dict, args: argparse.Namespace) -> int:
    sc_root, channels = resolve_channels(raw_cfg, args)
    merge_cfg = build_merge_config(raw_cfg, args)
    cache_dir = resolve_cache_dir()

    print(f"StarStrings-Sync v{__version__}  |  Star Citizen Root: {sc_root}")
    synced_any = False

    for channel in channels:
        t0 = time.perf_counter()
        channel_dir = sc_root / channel
        p4k_path = channel_dir / "Data.p4k"
        branch = branch_for_channel(raw_cfg, channel)

        print(f"\n=== [{channel}] StarStrings Conflict-Free Sync (branch: {branch}) ===")
        if not p4k_path.is_file():
            print(f"  [SKIP] Data.p4k not found at {p4k_path}")
            print("         Tip: Pass --sc-root \"D:\\Path\\To\\StarCitizen\" or edit sc_root in config.toml.")
            continue

        synced_any = True
        print(f"  1. Extracting exact baseline global.ini from {p4k_path} ...")
        baseline = extract_global_ini_from_p4k(p4k_path)
        print(
            f"     Extracted {len(baseline.entries):,} keys "
            f"({len(baseline.raw_bytes):,} B, CRC32 0x{baseline.crc32:08x})"
        )

        print(f"  2. Fetching MrKraken/StarStrings ({branch}) ...")
        upstream = fetch_upstream_starstrings(branch, cache_dir, offline=args.offline)
        cache_tag = "cached" if upstream.from_cache else "downloaded"
        print(f"     Commit {upstream.commit_sha[:10]} ({cache_tag})")

        rep_overlay = None
        if merge_cfg.rep_tab:
            print("  3. Extracting live Reputation curves & bar % rulers from Data\\Game2.dcb ...")
            rep_overlay = build_rep_tab_overlay_from_p4k(p4k_path, baseline)
            print(
                f"     Built {len(rep_overlay.standing_suffixes):,} rank bar tags & "
                f"{len(rep_overlay.dossier_headers):,} faction % guides"
            )

        step_n = 4 if merge_cfg.rep_tab else 3
        print(f"  {step_n}. Merging overlays with Dynamic Item Prefixing & Token Guard ...")
        result = merge_global_ini(baseline, upstream, merge_cfg, rep_overlay=rep_overlay)
        st = result.stats

        print(f"     Vanilla Data.p4k keys      : {st.vanilla_total_keys:,}")
        print(f"     Output global.ini keys     : {st.output_total_keys:,} (100% key parity)")
        print(f"     New SC keys preserved      : {st.missing_in_upstream_preserved:,} (would break in raw StarStrings!)")
        print(f"     Contracts patched          : {st.contracts_patched:,}")
        print(f"     Danger ratings patched     : {st.danger_ratings_patched:,}")
        print(f"     Mining / Journal patched   : {st.mining_patched:,}")
        print(f"     Rep bar ranks annotated    : {st.rep_standings_annotated:,}")
        print(f"     Rep dossiers w/ % guide    : {st.rep_dossiers_annotated:,}")
        print(f"     Components prefixed (safe) : {st.components_prefixed:,}")
        print(f"     Ordnance prefixed (safe)   : {st.ordnance_prefixed:,}")
        print(f"     Illegal goods prefixed     : {st.illegal_commodities_prefixed:,}")
        print(f"     Item base-renames blocked  : {st.item_renames_blocked:,}")
        if st.token_drift_fallbacks:
            print(f"     Token-drift safe fallbacks : {st.token_drift_fallbacks:,}")

        if args.show_samples or args.dry_run:
            _print_samples(st.sample_diffs)

        if args.dry_run:
            dt = time.perf_counter() - t0
            print(f"  [DRY-RUN] Completed validation in {dt:.2f}s (no game files written).")
            continue

        out_path, cfg_action = install_merged_localization(channel, channel_dir, baseline, upstream, result)
        dt = time.perf_counter() - t0
        print(f"  {step_n + 1}. Installed -> {out_path}")
        print(f"     user.cfg g_language=english: {cfg_action} (existing settings preserved)")
        print(f"  [OK] {channel} synced cleanly in {dt:.2f}s!")

    return 0 if synced_any else 1


def cmd_status(raw_cfg: dict, args: argparse.Namespace) -> int:
    if not args.channel:
        args.channel = "ALL"
    sc_root, channels = resolve_channels(raw_cfg, args)
    print(f"StarStrings-Sync v{__version__}  |  Star Citizen Root: {sc_root}")

    for channel in channels:
        channel_dir = sc_root / channel
        p4k_path = channel_dir / "Data.p4k"
        global_ini_path, manifest_path, user_cfg_path = get_localization_paths(channel_dir)
        branch = branch_for_channel(raw_cfg, channel)

        print(f"\n=== [{channel}] Status ===")
        if not global_ini_path.is_file():
            print("  Installed : NO (running 100% stock Data.p4k strings)")
            continue

        print(f"  Installed : YES ({global_ini_path})")
        if not manifest_path.is_file():
            print("  Manifest  : MISSING (unmanaged global.ini present)")
            continue

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        print(f"  Synced at : {manifest.get('installed_at_utc')}")
        print(
            f"  Upstream  : {manifest.get('upstream_branch')} @ {str(manifest.get('upstream_commit_sha'))[:10]}"
        )
        print(f"  Patched   : {manifest.get('total_modified_keys'):,} / {manifest.get('p4k_key_count'):,} keys")

        if p4k_path.is_file():
            baseline = extract_global_ini_from_p4k(p4k_path)
            cur_crc = f"0x{baseline.crc32:08x}"
            if cur_crc != manifest.get("p4k_global_ini_crc32"):
                print(
                    f"  Game Sync : OUTDATED! Data.p4k global.ini changed "
                    f"({manifest.get('p4k_global_ini_crc32')} -> {cur_crc}). Run sync!"
                )
            else:
                print(f"  Game Sync : UP TO DATE with installed Data.p4k ({cur_crc})")

        if not args.offline:
            remote_sha = _fetch_latest_commit_sha(branch)
            if remote_sha and remote_sha != manifest.get("upstream_commit_sha"):
                print(
                    f"  Upstream  : NEW COMMIT AVAILABLE ({remote_sha[:10]}). Run sync to pull latest StarStrings."
                )
            elif remote_sha:
                print("  Upstream  : UP TO DATE with GitHub")

        if user_cfg_path.is_file():
            has_lang = "g_language" in user_cfg_path.read_text(encoding="utf-8-sig", errors="replace").lower()
            print(f"  user.cfg  : {'OK (g_language configured)' if has_lang else 'WARNING (g_language missing!)'}")

    return 0


def cmd_diff(raw_cfg: dict, args: argparse.Namespace) -> int:
    args.dry_run = True
    args.show_samples = True
    return cmd_sync(raw_cfg, args)


def cmd_uninstall(raw_cfg: dict, args: argparse.Namespace) -> int:
    sc_root, channels = resolve_channels(raw_cfg, args)
    for channel in channels:
        channel_dir = sc_root / channel
        res = uninstall_localization(channel_dir, strip_user_cfg=args.strip_user_cfg)
        print(
            f"[{channel}] Uninstalled custom localization: "
            f"global.ini_removed={res['removed_global_ini']}, "
            f"manifest_removed={res['removed_manifest']}, "
            f"user_cfg_language_removed={res['removed_user_cfg_language']}"
        )
    return 0


def _print_samples(samples: list[tuple[str, str, str, str]]) -> None:
    if not samples:
        return
    print("\n  --- Sample Merged Strings ---")
    for category, key, old_v, new_v in samples:
        old_preview = old_v.replace("\\n", " ")[:65]
        new_preview = new_v.replace("\\n", " ")[:85]
        print(f"    [{category:9s}] {key}")
        print(f"       Vanilla : {old_preview}")
        print(f"       Merged  : {new_preview}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="starstrings-sync",
        description="Conflict-free StarStrings sync & autofix pipeline for Star Citizen.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help="Path to config.toml",
    )

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--sc-root",
        type=str,
        default=None,
        help="Path to StarCitizen root directory (auto-detected by default)",
    )
    common.add_argument(
        "--channel",
        "-c",
        type=str,
        default=None,
        help="Target channel: LIVE, PTU, EPTU, HOTFIX, or ALL (defaults to config.toml default_channels)",
    )
    common.add_argument("--offline", action="store_true", help="Use cached StarStrings files only")

    sub = parser.add_subparsers(dest="command")

    p_sync = sub.add_parser("sync", parents=[common], help="Extract Data.p4k baseline, merge StarStrings, and install")
    _add_sync_flags(p_sync)

    sub.add_parser("status", parents=[common], help="Check if installed global.ini matches Data.p4k and GitHub")
    p_diff = sub.add_parser("diff", parents=[common], help="Dry-run and preview sample merged strings")
    _add_sync_flags(p_diff)

    p_un = sub.add_parser("uninstall", parents=[common], help="Remove custom global.ini and restore vanilla strings")
    p_un.add_argument(
        "--strip-user-cfg",
        action="store_true",
        help="Also remove g_language = english from user.cfg",
    )

    # Top-level flags so `Sync-StarStrings.exe --channel PTU` works without typing `sync`
    parser.add_argument("--sc-root", type=str, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--channel", "-c", type=str, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--offline", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--from-cmd-launcher", action="store_true", help=argparse.SUPPRESS)
    _add_sync_flags(parser, suppress_help=True)
    return parser


def _add_sync_flags(p: argparse.ArgumentParser, *, suppress_help: bool = False) -> None:
    h = lambda text: argparse.SUPPRESS if suppress_help else text
    p.add_argument("--dry-run", action="store_true", help=h("Validate and show stats without writing game files"))
    p.add_argument("--show-samples", action="store_true", help=h("Print sample merged strings"))
    p.add_argument("--no-components", action="store_true", help=h("Keep ship component names 100%% unprefixed"))
    p.add_argument("--no-ordnance", action="store_true", help=h("Keep missile/torpedo names 100%% unprefixed"))
    p.add_argument("--no-contracts", action="store_true", help=h("Skip contract overrides"))
    p.add_argument("--no-mining", action="store_true", help=h("Skip mining/journal overrides"))
    p.add_argument("--no-rep-tab", action="store_true", help=h("Skip Game2.dcb Delphi Rep Tab %% & XP annotations"))
    p.add_argument(
        "--component-brackets",
        action="store_true",
        help=h("Format component tags as '[Mil/1/D] Name' instead of 'Mil/1/D Name'"),
    )
    p.add_argument(
        "--allow-item-renames",
        action="store_true",
        help=h("Allow prefixless item rewrites such as MultiTool attachment shortening"),
    )


def _is_standalone_explorer_console() -> bool:
    """Return True only when double-clicked in a transient Windows Explorer console window."""
    if os.name != "nt":
        return False
    try:
        import ctypes

        pids = (ctypes.c_ulong * 4)()
        count = ctypes.windll.kernel32.GetConsoleProcessList(pids, 4)
        # Direct .exe double-click has 1 process attached; .cmd double-click has 2 (cmd.exe + python.exe)
        limit = 1 if IS_FROZEN_EXE else 2
        return 0 < count <= limit
    except Exception:
        return False


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    raw_cfg = load_config(args.config)

    cmd = args.command or "sync"
    rc = 1
    try:
        if cmd == "sync":
            rc = cmd_sync(raw_cfg, args)
        elif cmd == "status":
            rc = cmd_status(raw_cfg, args)
        elif cmd == "diff":
            rc = cmd_diff(raw_cfg, args)
        elif cmd == "uninstall":
            rc = cmd_uninstall(raw_cfg, args)
        else:
            parser.print_help()
            rc = 1
    except Exception as exc:
        print(f"\n[ERROR] {exc}", file=sys.stderr)
        rc = 1
    finally:
        if (IS_FROZEN_EXE or getattr(args, "from_cmd_launcher", False)) and _is_standalone_explorer_console():
            try:
                input("\nPress Enter to close...")
            except EOFError:
                pass
    return rc
