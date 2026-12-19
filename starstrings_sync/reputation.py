"""Extracts live Reputation ladders from Data\\Game2.dcb and generates Delphi Rep Tab % & XP guides."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from starstrings_sync.datacore import DataCoreReader, extract_dcb_bytes_from_p4k
from starstrings_sync.p4k import GlobalIniBaseline, norm_key

PROTECTED_REP_KEYS = frozenset(
    {
        "loc_placeholder",
        "blank_space",
        "repstanding_noteligible",
        "repstanding_perk_blank",
        "mobiglas_reputation_stance_ally",
        "mobiglas_reputation_stance_hostile",
        "mobiglas_reputation_stance_neutral",
    }
)

PAY_BONUS_RE = re.compile(r"(\+\d+%)\s*Payment Bonus", re.IGNORECASE)
LICENSE_TAG_RE = re.compile(r"\((VLRT|LRT|MRT|HRT|VHRT|ERT)\)")


@dataclass(frozen=True)
class RepTabOverlay:
    """Generated localization overrides for the mobiGlas Rep (Delphi) tab."""

    standing_suffixes: dict[str, str] = field(default_factory=dict)
    dossier_headers: dict[str, str] = field(default_factory=dict)


def fmt_compact_rep(value: int) -> str:
    """Format a Reputation integer compactly (e.g., 250 -> '250', 5250 -> '5.25k', 1600000 -> '1.6M')."""
    sign = "-" if value < 0 else ""
    v = abs(int(value))
    if v < 1_000:
        return f"{sign}{v}"
    if v < 1_000_000:
        if v % 1_000 == 0:
            return f"{sign}{v // 1_000}k"
        s = f"{v / 1_000:.2f}".rstrip("0").rstrip(".")
        return f"{sign}{s}k"
    if v % 1_000_000 == 0:
        return f"{sign}{v // 1_000_000}M"
    s = f"{v / 1_000_000:.2f}".rstrip("0").rstrip(".")
    return f"{sign}{s}M"


def fmt_ten_pct_step(span: int) -> str:
    """Format 10% of a bar's Rep span for instant mental-math bar reading."""
    tenth = span / 10.0
    if tenth < 10 and not tenth.is_integer():
        return f"{tenth:.1f}"
    rounded = int(round(tenth))
    if rounded < 10_000:
        return f"{rounded:,}"
    return fmt_compact_rep(rounded)


def fmt_pct_of_max(target_rep: int, max_rep: int) -> str:
    """Format cumulative career completion percentage upon unlocking a tier."""
    if max_rep <= 0 or target_rep <= 0:
        return ""
    pct = (target_rep / max_rep) * 100.0
    if pct < 1.0:
        return "[<1% Max]"
    return f"[{int(round(pct))}% Max]"


def _short_perk_tag(perk_text: str, drift_rep: int, drift_hours: float) -> str:
    tags: list[str] = []
    if perk_text:
        pm = PAY_BONUS_RE.search(perk_text)
        if pm:
            tags.append(f"{pm.group(1)} Pay")
        else:
            lm = LICENSE_TAG_RE.search(perk_text)
            if lm:
                tags.append(lm.group(1))
            elif "Barter Contract" in perk_text:
                short_b = perk_text.replace("Special ", "").replace(" Barter Contract", "").strip()
                if short_b:
                    tags.append(short_b)
    if drift_rep < 0 and drift_hours > 0:
        hrs = int(drift_hours) if float(drift_hours).is_integer() else drift_hours
        tags.append(f"{fmt_compact_rep(drift_rep)}/{hrs}h")
    return ", ".join(tags)


def build_rep_tab_overlay_from_p4k(p4k_path: Path, baseline: GlobalIniBaseline) -> RepTabOverlay:
    """Extract `Data\\Game2.dcb` from `Data.p4k` and build Rep Tab standing + dossier annotations."""
    dcb_bytes = extract_dcb_bytes_from_p4k(p4k_path)
    db = DataCoreReader.from_bytes(dcb_bytes)
    return build_rep_tab_overlay(db, baseline)


def build_rep_tab_overlay(db: DataCoreReader, baseline: GlobalIniBaseline) -> RepTabOverlay:
    """Build Delphi Rep Tab standing bar tags (aligned to each card's UNLOCK bar) and dossier `%` guides.

    In Star Citizen's Delphi UI, the horizontal progress bar drawn on Card `k` (for `k >= 1`)
    fills from `minReputation[k-1] -> minReputation[k]` as you work to UNLOCK Card `k`
    (while Card `0` starts unlocked at `0` Rep with a full bar).
    """
    loc_map: dict[str, str] = {norm_key(k): v for k, v in baseline.entries}

    # norm_key -> set of (tier_idx, prev_min, cur_min)
    standing_usages: dict[str, set[tuple[int, int, int]]] = {}
    dossier_headers: dict[str, str] = {}

    # 1. Affinity scope for NPC Mission Givers
    affinity_named_tiers = _extract_affinity_named_tiers(db, loc_map)
    for idx, (t_nk, cur_min, next_min, _label) in enumerate(affinity_named_tiers):
        if t_nk in PROTECTED_REP_KEYS:
            continue
        if cur_min < 0 and next_min is not None:
            standing_usages.setdefault(t_nk, set()).add((-2, cur_min, next_min))
        elif cur_min == 0:
            standing_usages.setdefault(t_nk, set()).add((-3, 0, 0))
        else:
            prev_min = affinity_named_tiers[idx - 1][1] if idx > 0 else 0
            standing_usages.setdefault(t_nk, set()).add((-1, prev_min, cur_min))

    # 2. Active Delphi FactionReputation records (`hideInDelpihApp == False`)
    for r_idx, rec in enumerate(db.records):
        if db.struct_name(rec.struct_index) != "FactionReputation":
            continue
        inst = db.read_record(r_idx, max_depth=6, resolve_refs=True)
        if inst.get("hideInDelpihApp"):
            continue

        disp_key = str(inst.get("displayName", "")).lstrip("@")
        if not disp_key or norm_key(disp_key) in PROTECTED_REP_KEYS:
            continue

        desc_key = _find_entity_description_key(inst, disp_key, loc_map)
        ui_ctx = inst.get("reputationContextPropertiesUI") or {}
        scope_blocks: list[str] = []

        for s_ctx in ui_ctx.get("scopeContextList") or []:
            if not isinstance(s_ctx, dict) or not isinstance(s_ctx.get("scope"), dict):
                continue
            sc = s_ctx["scope"]
            scope_title = _resolve_scope_title(sc, loc_map)
            pos_tiers = _extract_positive_tiers(sc)
            if not pos_tiers:
                continue

            max_min = int(pos_tiers[-1].get("minReputation", 0))
            tier_lines: list[str] = [f"[{scope_title.upper()} UNLOCK BARS & % — Max: {max_min:,}]"]

            for t_idx, tier in enumerate(pos_tiers):
                t_key_raw = str(tier.get("displayName", "")).lstrip("@")
                t_nk = norm_key(t_key_raw)
                t_name = loc_map.get(t_nk, t_key_raw).strip()
                if not t_name or t_nk == "loc_placeholder":
                    continue

                cur_min = int(tier.get("minReputation", 0))
                prev_min = int(pos_tiers[t_idx - 1].get("minReputation", 0)) if t_idx > 0 else 0
                unlock_span = max(0, cur_min - prev_min)

                if t_nk not in PROTECTED_REP_KEYS and _is_modifiable_standing_key(t_nk):
                    standing_usages.setdefault(t_nk, set()).add((t_idx, prev_min, cur_min))

                perk_nk = norm_key(str(tier.get("perkDescription", "")).lstrip("@"))
                perk_txt = "" if perk_nk in PROTECTED_REP_KEYS else loc_map.get(perk_nk, "").strip()
                perk_short = _short_perk_tag(
                    perk_txt,
                    int(tier.get("driftReputation", 0) or 0),
                    float(tier.get("driftTimeHours", 0.0) or 0.0),
                )
                extra_tag = f" {{{perk_short}}}" if perk_short else ""

                if t_idx == 0 and cur_min == 0:
                    tier_lines.append(f"• T0 {t_name}: Base Rank (0 Rep){extra_tag}")
                elif unlock_span == 1 and prev_min == 0:
                    tier_lines.append(f"• T{t_idx} {t_name}: 0→1 (1 Intro Contract){extra_tag}")
                else:
                    pct_str = fmt_pct_of_max(cur_min, max_min)
                    pct_part = f" {pct_str}" if pct_str else ""
                    tier_lines.append(
                        f"• T{t_idx} {t_name}: {fmt_compact_rep(prev_min)}→{fmt_compact_rep(cur_min)} "
                        f"(Bar: {fmt_compact_rep(unlock_span)} | 10% = {fmt_ten_pct_step(unlock_span)}){pct_part}{extra_tag}"
                    )

            if len(tier_lines) > 1:
                scope_blocks.append("\\n".join(tier_lines))

        if not scope_blocks and affinity_named_tiers:
            p_ctx = ui_ctx.get("primaryScopeContext")
            if isinstance(p_ctx, dict) and isinstance(p_ctx.get("scope"), dict):
                aff_block = _format_affinity_dossier_block(affinity_named_tiers)
                if aff_block:
                    scope_blocks.append(aff_block)

        if desc_key and scope_blocks:
            desc_nk = norm_key(desc_key)
            if desc_nk not in dossier_headers and desc_nk in loc_map:
                dossier_headers[desc_nk] = "\\n\\n".join(scope_blocks)

    # 3. Materialize compact, card-accurate standing bar suffixes
    standing_suffixes: dict[str, str] = {}
    for t_nk, usages in standing_usages.items():
        if len(usages) == 1:
            t_idx, prev_min, cur_min = next(iter(usages))
            if t_idx == -2:
                standing_suffixes[t_nk] = f"[{fmt_compact_rep(prev_min)}→{fmt_compact_rep(cur_min)}]"
            elif t_idx == -3:
                standing_suffixes[t_nk] = "[0 Rep]"
            elif t_idx == -1:
                span = cur_min - prev_min
                standing_suffixes[t_nk] = f"[+{fmt_compact_rep(span)} • @{fmt_compact_rep(cur_min)}]"
            elif t_idx == 0 and cur_min == 0:
                standing_suffixes[t_nk] = "[T0]"
            else:
                span = cur_min - prev_min
                if prev_min == 0 and span == 1:
                    standing_suffixes[t_nk] = f"[T{t_idx} • Intro]"
                else:
                    standing_suffixes[t_nk] = f"[T{t_idx} • {fmt_compact_rep(span)}]"
        else:
            tier_indices = {u[0] for u in usages if u[0] >= 0}
            if len(tier_indices) == 1:
                only_tier = next(iter(tier_indices))
                standing_suffixes[t_nk] = f"[T{only_tier}]"

    return RepTabOverlay(standing_suffixes=standing_suffixes, dossier_headers=dossier_headers)


def _is_modifiable_standing_key(nk: str) -> bool:
    return nk.startswith(("repstanding_", "repscope_", "racingrep_", "mg_")) and "_perk" not in nk


def _extract_positive_tiers(scope_dict: dict) -> list[dict]:
    smap = scope_dict.get("standingMap") or {}
    tiers = [
        t
        for t in (smap.get("standings") or [])
        if isinstance(t, dict) and int(t.get("minReputation", 0)) >= 0
    ]
    tiers.sort(key=lambda t: int(t.get("minReputation", 0)))
    return tiers


def _resolve_scope_title(scope_dict: dict, loc_map: dict[str, str]) -> str:
    disp_k = str(scope_dict.get("displayName", "")).lstrip("@")
    nk = norm_key(disp_k)
    if nk and nk != "loc_placeholder" and nk in loc_map:
        return loc_map[nk].strip()
    raw_name = str(scope_dict.get("scopeName", "Career")).replace("_", " ").strip()
    return raw_name or "Career"


def _find_entity_description_key(inst: dict, disp_key: str, loc_map: dict[str, str]) -> str | None:
    for prop in inst.get("propertiesBB") or []:
        if isinstance(prop, dict) and prop.get("name") == "entityDescription":
            dp = prop.get("dynamicProperty") or {}
            cand = str(dp.get("value", "")).lstrip("@")
            if cand and norm_key(cand) not in PROTECTED_REP_KEYS and norm_key(cand) in loc_map:
                return cand

    if "_RepUI_" in disp_key:
        prefix = disp_key.split("_RepUI_")[0]
        for suffix in ("Description", "Biography"):
            cand = f"{prefix}_RepUI_{suffix}"
            if norm_key(cand) in loc_map:
                return cand
    return None


def _extract_affinity_named_tiers(
    db: DataCoreReader,
    loc_map: dict[str, str],
) -> list[tuple[str, int, int | None, str]]:
    for r_idx, rec in enumerate(db.records):
        if db.struct_name(rec.struct_index) != "SReputationScopeParams":
            continue
        if db.record_name(rec) != "SReputationScopeParams.ReputationScope_Affinity":
            continue
        inst = db.read_record(r_idx, max_depth=5, resolve_refs=True)
        smap = inst.get("standingMap") or {}
        all_tiers = [t for t in (smap.get("standings") or []) if isinstance(t, dict)]
        all_tiers.sort(key=lambda t: int(t.get("minReputation", 0)))

        named: list[tuple[str, int, str]] = []
        for t in all_tiers:
            tk = str(t.get("displayName", "")).lstrip("@")
            nk = norm_key(tk)
            if nk and nk not in PROTECTED_REP_KEYS and nk in loc_map:
                named.append((nk, int(t.get("minReputation", 0)), loc_map[nk].strip()))

        out: list[tuple[str, int, int | None, str]] = []
        for idx, (nk, cur_min, label) in enumerate(named):
            nxt_min = named[idx + 1][1] if idx + 1 < len(named) else None
            out.append((nk, cur_min, nxt_min, label))
        return out
    return []


def _format_affinity_dossier_block(
    affinity_tiers: list[tuple[str, int, int | None, str]],
) -> str:
    pos = [(nk, c, n, lbl) for (nk, c, n, lbl) in affinity_tiers if c >= 0]
    if not pos:
        return ""
    max_aff = pos[-1][1]
    lines = [f"[AFFINITY UNLOCK BARS & % — Max: {max_aff:,}]"]
    for idx, (_nk, cur_min, _next_min, label) in enumerate(pos):
        if idx == 0 and cur_min == 0:
            lines.append(f"• {label}: Base Rank (0 Rep)")
        else:
            prev_min = pos[idx - 1][1]
            span = cur_min - prev_min
            pct = fmt_pct_of_max(cur_min, max_aff)
            pct_part = f" {pct}" if pct else ""
            lines.append(
                f"• {label}: {fmt_compact_rep(prev_min)}→{fmt_compact_rep(cur_min)} "
                f"(Bar: {fmt_compact_rep(span)} | 10% = {fmt_ten_pct_step(span)}){pct_part}"
            )
    return "\\n".join(lines)
