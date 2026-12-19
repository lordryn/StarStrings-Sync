"""Unit and optional live Data.p4k integration tests for starstrings-sync."""

from __future__ import annotations

import tempfile
import unittest
from collections import Counter
from pathlib import Path

from starstrings_sync.discover import discover_sc_root, has_any_channel_p4k
from starstrings_sync.installer import (
    ensure_user_cfg_language,
    remove_user_cfg_language,
)
from starstrings_sync.merger import (
    MergeConfig,
    extract_runtime_tokens,
    merge_global_ini,
)
from starstrings_sync.p4k import (
    GlobalIniBaseline,
    extract_global_ini_from_p4k,
    norm_key,
    parse_ini_entries,
    serialize_ini_entries,
)
from starstrings_sync.reputation import (
    RepTabOverlay,
    build_rep_tab_overlay_from_p4k,
    fmt_compact_rep,
    fmt_ten_pct_step,
)
from starstrings_sync.upstream import UpstreamStarStrings


def _make_baseline(entries: list[tuple[str, str]]) -> GlobalIniBaseline:
    raw = serialize_ini_entries(entries, has_utf8_bom=True, uses_crlf=True)
    return GlobalIniBaseline(
        p4k_path=Path("synthetic.p4k"),
        p4k_size=len(raw),
        p4k_mtime_ns=0,
        raw_bytes=raw,
        crc32=0,
        has_utf8_bom=True,
        uses_crlf=True,
        entries=entries,
    )


class MergerAndInstallerTests(unittest.TestCase):
    def test_dynamic_prefixing_preserves_exact_vanilla_item_names(self) -> None:
        baseline = _make_baseline(
            [
                ("item_NameCOOL_ACOM_S01_QuickCool", "QuickCool"),
                ("item_NameGMISL_S02_EM_TALN_Dominator", "Dominator II-G Missile"),
                ("item_Namegrin_multitool_01_tractorbeam", "TruHold Tractor Beam Attachment"),
                ("item_nameQDRV_WETK_S02_XL1_SCItem", "XL-1"),
                ("items_commodities_maze", "Maze"),
                ("vehicle_NameMISC_Raptor", "MISC RAPTOR"),
                ("Unchanged_Vanilla_Item", "Brand New 5.0 Name"),
            ]
        )
        upstream = UpstreamStarStrings(
            branch="master",
            commit_sha="deadbeef",
            from_cache=True,
            components={
                "item_NameCOOL_ACOM_S01_QuickCool": "Cmp/1/D QuikCool",
                "item_Namegrin_multitool_01_tractorbeam": "Tractorbeam",
            },
            ordnance={
                "item_NameGMISL_S02_EM_TALN_Dominator": "[EM2] Dominator-G Missile",
            },
            mining={},
            contracts={},
            full_global={
                "item_nameQDRV_WETK_S02_XL1_SCItem": "Mil/2/A XL-1",
                "items_commodities_maze": "<EM3>[!]</EM3> Maze",
                "Unchanged_Vanilla_Item": "Stale 4.9 Name",
            },
        )

        res = merge_global_ini(baseline, upstream, MergeConfig())
        out = dict(res.entries)

        self.assertEqual(len(res.entries), len(baseline.entries))
        self.assertEqual(out["item_NameCOOL_ACOM_S01_QuickCool"], "Cmp/1/D QuickCool")
        self.assertEqual(out["item_NameGMISL_S02_EM_TALN_Dominator"], "[EM2] Dominator II-G Missile")
        self.assertEqual(out["item_Namegrin_multitool_01_tractorbeam"], "TruHold Tractor Beam Attachment")
        self.assertEqual(out["item_nameQDRV_WETK_S02_XL1_SCItem"], "Mil/2/A XL-1")
        self.assertEqual(out["items_commodities_maze"], "<EM3>[!]</EM3> Maze")
        self.assertEqual(out["vehicle_NameMISC_Raptor"], "MISC RAPTOR")
        self.assertEqual(out["Unchanged_Vanilla_Item"], "Brand New 5.0 Name")
        self.assertEqual(res.stats.item_renames_blocked, 1)
        self.assertEqual(res.stats.missing_in_upstream_preserved, 4)
        self.assertTrue(res.output_bytes.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", res.output_bytes)

    def test_p_suffix_and_case_drift_preserves_original_key(self) -> None:
        baseline = _make_baseline(
            [
                ("Adagio_Salvage_Title_001,P", "Salvager Needed"),
                ("Frontend_play_star_citizen,P", "Play Star Citizen"),
                ("Frontend_PU_Version", "Alpha 4.10.2"),
            ]
        )
        upstream = UpstreamStarStrings(
            branch="master",
            commit_sha="deadbeef",
            from_cache=True,
            components={},
            ordnance={},
            mining={},
            contracts={
                "adagio_salvage_title_001": "Salvager Needed <EM4>[150 Rep] [BP]*</EM4>",
            },
            full_global={
                "Frontend_play_star_citizen,P": "Remember: Update StarStrings!!!",
            },
        )

        res = merge_global_ini(baseline, upstream, MergeConfig())
        keys = [k for k, _ in res.entries]
        out = dict(res.entries)

        self.assertEqual(keys, ["Adagio_Salvage_Title_001,P", "Frontend_play_star_citizen,P", "Frontend_PU_Version"])
        self.assertEqual(out["Adagio_Salvage_Title_001,P"], "Salvager Needed <EM4>[150 Rep] [BP]*</EM4>")
        self.assertEqual(out["Frontend_play_star_citizen,P"], "Play Star Citizen")
        self.assertEqual(out["Frontend_PU_Version"], "Alpha 4.10.2 | StarStrings Synced")

    def test_runtime_token_guard_protects_new_mission_placeholders_and_ignores_percent_prose(self) -> None:
        self.assertEqual(
            extract_runtime_tokens("Take a 50% cut at ~mission(Location|Address)"),
            {"~mission(Location|Address)"},
        )

        baseline = _make_baseline(
            [
                (
                    "Covalex_Haul_Title",
                    "Deliver ~mission(Cargo) from ~mission(Origin) to ~mission(NewDestToken)",
                )
            ]
        )
        upstream = UpstreamStarStrings(
            branch="master",
            commit_sha="deadbeef",
            from_cache=True,
            components={},
            ordnance={},
            mining={},
            contracts={
                "Covalex_Haul_Title": "Haul ~mission(Cargo) from ~mission(Origin) <EM4>[100 Rep] [BP]</EM4>",
            },
            full_global={},
        )

        res = merge_global_ini(baseline, upstream, MergeConfig())
        out = dict(res.entries)
        self.assertEqual(res.stats.token_drift_fallbacks, 1)
        self.assertEqual(
            out["Covalex_Haul_Title"],
            "Deliver ~mission(Cargo) from ~mission(Origin) to ~mission(NewDestToken) <EM4>[100 Rep] [BP]</EM4>",
        )

    def test_user_cfg_non_destructive_patch_and_clean_revert(self) -> None:
        sample_cfg = (
            "; Custom Vulkan & Display Settings\r\n"
            "r_DisplayInfo = 1\r\n"
            "r_TexturesStreamingPoolSize = 10240\r\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "user.cfg"
            cfg_path.write_bytes(sample_cfg.encode("utf-8"))

            act1 = ensure_user_cfg_language(cfg_path, "english")
            self.assertEqual(act1, "appended")
            self.assertTrue((Path(tmp) / "user.cfg.starstrings.bak").is_file())

            patched = cfg_path.read_text(encoding="utf-8")
            self.assertIn("r_TexturesStreamingPoolSize = 10240", patched)
            self.assertIn("g_language = english", patched)

            act2 = ensure_user_cfg_language(cfg_path, "english")
            self.assertEqual(act2, "already_set")
            self.assertEqual(cfg_path.read_text(encoding="utf-8"), patched)

            removed = remove_user_cfg_language(cfg_path)
            self.assertTrue(removed)
            self.assertEqual(cfg_path.read_bytes(), sample_cfg.encode("utf-8"))

    def test_sc_root_discovery_portable_and_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_sc = Path(tmp) / "StarCitizen"
            (fake_sc / "LIVE").mkdir(parents=True)
            (fake_sc / "LIVE" / "Data.p4k").write_bytes(b"PK")

            self.assertTrue(has_any_channel_p4k(fake_sc))
            # Pointing directly to LIVE resolves parent StarCitizen root
            self.assertEqual(discover_sc_root(str(fake_sc / "LIVE")), fake_sc)
            # Portable drop-in inside StarCitizen root resolves automatically
            self.assertEqual(discover_sc_root("auto", app_dir=fake_sc), fake_sc)

    def test_rep_overlay_merges_cleanly_and_idempotently(self) -> None:
        self.assertEqual(fmt_compact_rep(22500), "22.5k")
        self.assertEqual(fmt_ten_pct_step(22500), "2,250")

        baseline = _make_baseline(
            [
                ("RepStanding_TransportGuild_Rank3", "Member"),
                ("Covalex_RepUI_Description", "Covalex is one of the largest hauling companies."),
            ]
        )
        upstream = UpstreamStarStrings("master", "deadbeef", True, {}, {}, {}, {}, {})
        rep_ov = RepTabOverlay(
            standing_suffixes={"repstanding_transportguild_rank3": "[T3 • 5k]"},
            dossier_headers={"covalex_repui_description": "[HAULING UNLOCK BARS & %]\\n• T3 Member: 250→5.25k"},
        )
        res = merge_global_ini(baseline, upstream, MergeConfig(), rep_overlay=rep_ov)
        out = dict(res.entries)
        self.assertEqual(out["RepStanding_TransportGuild_Rank3"], "Member [T3 • 5k]")
        self.assertEqual(
            out["Covalex_RepUI_Description"],
            "[HAULING UNLOCK BARS & %]\\n• T3 Member: 250→5.25k\\n\\nCovalex is one of the largest hauling companies.",
        )
        self.assertEqual(res.stats.rep_standings_annotated, 1)
        self.assertEqual(res.stats.rep_dossiers_annotated, 1)

    def test_live_data_p4k_smoke_extraction_if_installed(self) -> None:
        sc_root = discover_sc_root("auto")
        live_p4k = sc_root / "LIVE" / "Data.p4k"
        if not live_p4k.is_file():
            self.skipTest("Star Citizen LIVE Data.p4k not installed on this machine")

        baseline = extract_global_ini_from_p4k(live_p4k)
        self.assertTrue(baseline.has_utf8_bom)
        self.assertTrue(baseline.uses_crlf)
        self.assertGreater(len(baseline.entries), 85_000)

        counts = Counter(norm_key(k) for k, _ in baseline.entries)
        collisions = [nk for nk, cnt in counts.items() if cnt > 1]
        self.assertEqual(collisions, [])

        rebuilt = serialize_ini_entries(
            baseline.entries,
            has_utf8_bom=baseline.has_utf8_bom,
            uses_crlf=baseline.uses_crlf,
        )
        _, _, reparsed = parse_ini_entries(rebuilt)
        self.assertEqual(len(reparsed), len(baseline.entries))

        overlay = build_rep_tab_overlay_from_p4k(live_p4k, baseline)
        self.assertGreater(len(overlay.standing_suffixes), 60)
        self.assertGreater(len(overlay.dossier_headers), 30)
        self.assertNotIn("mobiglas_reputation_stance_neutral", overlay.standing_suffixes)
        for hdr in overlay.dossier_headers.values():
            self.assertNotIn("\n", hdr)
            self.assertNotIn("\r", hdr)


if __name__ == "__main__":
    unittest.main()
