"""Conflict-free localization merger: preserves 100% of Data.p4k keys and base item names."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from starstrings_sync.p4k import GlobalIniBaseline, norm_key, serialize_ini_entries
from starstrings_sync.reputation import RepTabOverlay
from starstrings_sync.upstream import UpstreamStarStrings

COMP_PREFIX_RE = re.compile(r"^([A-Za-z]{3}/\d/[A-D])\s+(.+)$")
ORDN_PREFIX_RE = re.compile(r"^(\[[A-Za-z0-9]+\])\s+(.+)$")
ILLEGAL_PREFIX_RE = re.compile(r"^(<EM3>\[!\]</EM3>)\s+(.+)$")
TRAILING_BADGE_RE = re.compile(r"(<EM4>\[[^\r\n]+?</EM4>)\s*$")
RUNTIME_TOKEN_RE = re.compile(
    r"~[A-Za-z_]+\([^)]*\)|%(?:\d+\$)?[-+0#]*(?:\d+)?(?:\.\d+)?(?:ll|l|h)?[diuoxXfFeEgGs]"
)

DANGER_RATING_KEYS = frozenset(f"hurston_danger_00{i}" for i in range(4, 10))
CONTRACT_MARKERS = (
    "[BP]",
    "Rep]</EM4>",
    "BLUEPRINT REWARD POOL",
    "Potential Hostiles",
    "Cooldown:",
    "Ace Pilot",
)


@dataclass(frozen=True)
class MergeConfig:
    """Configuration controlling which StarStrings enhancements are applied and how items are protected."""

    contracts: bool = True
    danger_ratings: bool = True
    mining: bool = True
    rep_tab: bool = True
    components_prefix: bool = True
    component_brackets: bool = False
    ordnance_prefix: bool = True
    illegal_commodities_prefix: bool = True
    allow_full_item_renames: bool = False
    replace_menu_play_button: bool = False
    stamp_pu_version: bool = True
    guard_contract_tokens: bool = True


@dataclass
class MergeStats:
    """Detailed accounting of every decision made during a global.ini merge."""

    vanilla_total_keys: int = 0
    output_total_keys: int = 0
    missing_in_upstream_preserved: int = 0
    contracts_patched: int = 0
    danger_ratings_patched: int = 0
    mining_patched: int = 0
    rep_standings_annotated: int = 0
    rep_dossiers_annotated: int = 0
    components_prefixed: int = 0
    ordnance_prefixed: int = 0
    illegal_commodities_prefixed: int = 0
    ui_stamped: int = 0
    item_renames_blocked: int = 0
    token_drift_fallbacks: int = 0
    sample_diffs: list[tuple[str, str, str, str]] = field(default_factory=list)

    @property
    def total_modified(self) -> int:
        return (
            self.contracts_patched
            + self.danger_ratings_patched
            + self.mining_patched
            + self.rep_standings_annotated
            + self.rep_dossiers_annotated
            + self.components_prefixed
            + self.ordnance_prefixed
            + self.illegal_commodities_prefixed
            + self.ui_stamped
        )


@dataclass(frozen=True)
class MergeResult:
    """Merged global.ini output bytes, ordered entries, and diagnostic statistics."""

    output_bytes: bytes
    entries: list[tuple[str, str]]
    stats: MergeStats


def extract_runtime_tokens(text: str) -> set[str]:
    """Return the set of dynamic game tokens (~mission(...) and printf specifiers) in a string."""
    return {m.group(0) for m in RUNTIME_TOKEN_RE.finditer(text)}


def _prepend_idempotent(tag: str, vanilla_value: str) -> str:
    stripped = vanilla_value.lstrip()
    if stripped.startswith(tag + " ") or stripped == tag:
        return vanilla_value
    return f"{tag} {vanilla_value}"


def merge_global_ini(
    baseline: GlobalIniBaseline,
    upstream: UpstreamStarStrings,
    config: MergeConfig,
    *,
    rep_overlay: RepTabOverlay | None = None,
) -> MergeResult:
    """Merge StarStrings rules onto an exact Data.p4k baseline without losing keys or borking items."""
    comp_rules = {norm_key(k): v for k, v in upstream.components.items()}
    ordn_rules = {norm_key(k): v for k, v in upstream.ordnance.items()}
    mining_rules = {norm_key(k): v for k, v in upstream.mining.items()}
    contract_rules = {norm_key(k): v for k, v in upstream.contracts.items()}
    full_norm = {norm_key(k): v for k, v in upstream.full_global.items()}

    illegal_rules: dict[str, str] = {}
    danger_rules: dict[str, str] = {}

    # Harvest positive-signature supplemental rules from upstream full_global.ini
    # (never copies unmarked strings, preventing stale vanilla regressions when SC patches ahead of StarStrings)
    already_indexed = set(comp_rules) | set(ordn_rules) | set(mining_rules) | set(contract_rules)
    for nk, val in full_norm.items():
        if nk in already_indexed:
            continue
        if nk.startswith("item_name") and COMP_PREFIX_RE.match(val.strip()):
            comp_rules[nk] = val
        elif nk.startswith("item_name") and ORDN_PREFIX_RE.match(val.strip()):
            ordn_rules[nk] = val
        elif nk.startswith("items_commodities_") and ILLEGAL_PREFIX_RE.match(val.strip()):
            illegal_rules[nk] = val
        elif nk in DANGER_RATING_KEYS:
            danger_rules[nk] = val
        elif nk.startswith("hud_mining_scanning_") or nk == "items_commodities_hephaestanite_raw":
            mining_rules[nk] = val
        elif not nk.startswith(("item_", "items_", "vehicle_", "frontend_", "ui_pregame_")) and any(
            marker in val for marker in CONTRACT_MARKERS
        ):
            contract_rules[nk] = val

    stats = MergeStats(vanilla_total_keys=len(baseline.entries))
    merged_entries: list[tuple[str, str]] = []

    def record_sample(category: str, key: str, old_v: str, new_v: str) -> None:
        if sum(1 for c, _, _, _ in stats.sample_diffs if c == category) < 4:
            stats.sample_diffs.append((category, key, old_v, new_v))

    for orig_key, vanilla_val in baseline.entries:
        nk = norm_key(orig_key)
        if full_norm and nk not in full_norm:
            stats.missing_in_upstream_preserved += 1

        new_val = vanilla_val

        # 1. Special Main Menu / Version Keys
        if nk == "frontend_pu_version":
            if config.stamp_pu_version and "StarStrings" not in vanilla_val:
                new_val = f"{vanilla_val} | StarStrings Synced"
                if new_val != vanilla_val:
                    stats.ui_stamped += 1
                    record_sample("ui", orig_key, vanilla_val, new_val)
            merged_entries.append((orig_key, new_val))
            continue

        if nk in ("frontend_play_star_citizen", "ui_pregame_persistentuniverse_desc"):
            if config.replace_menu_play_button and nk in full_norm and full_norm[nk] != vanilla_val:
                new_val = full_norm[nk]
                stats.ui_stamped += 1
                record_sample("ui", orig_key, vanilla_val, new_val)
            merged_entries.append((orig_key, new_val))
            continue

        # 2. Ship Components (Dynamic Prefix Only by default)
        if nk in comp_rules:
            rule_val = comp_rules[nk].strip()
            m = COMP_PREFIX_RE.match(rule_val)
            if m:
                if config.components_prefix:
                    raw_tag = m.group(1)
                    tag = f"[{raw_tag}]" if config.component_brackets else raw_tag
                    new_val = _prepend_idempotent(tag, vanilla_val)
                    if new_val != vanilla_val:
                        stats.components_prefixed += 1
                        record_sample("component", orig_key, vanilla_val, new_val)
            else:
                if config.allow_full_item_renames:
                    if rule_val != vanilla_val:
                        new_val = rule_val
                        stats.components_prefixed += 1
                        record_sample("component", orig_key, vanilla_val, new_val)
                else:
                    if rule_val != vanilla_val:
                        stats.item_renames_blocked += 1
            merged_entries.append((orig_key, new_val))
            continue

        # 3. Ordnance / Missiles / Torpedoes (Dynamic Prefix Only by default)
        if nk in ordn_rules:
            rule_val = ordn_rules[nk].strip()
            m = ORDN_PREFIX_RE.match(rule_val)
            if m:
                if config.ordnance_prefix:
                    tag = m.group(1)
                    new_val = _prepend_idempotent(tag, vanilla_val)
                    if new_val != vanilla_val:
                        stats.ordnance_prefixed += 1
                        record_sample("ordnance", orig_key, vanilla_val, new_val)
            else:
                if config.allow_full_item_renames and rule_val != vanilla_val:
                    new_val = rule_val
                    stats.ordnance_prefixed += 1
                elif rule_val != vanilla_val:
                    stats.item_renames_blocked += 1
            merged_entries.append((orig_key, new_val))
            continue

        # 4. Illegal Commodities (<EM3>[!]</EM3> Dynamic Prefix Only)
        if nk in illegal_rules:
            if config.illegal_commodities_prefix:
                m = ILLEGAL_PREFIX_RE.match(illegal_rules[nk].strip())
                if m:
                    new_val = _prepend_idempotent(m.group(1), vanilla_val)
                    if new_val != vanilla_val:
                        stats.illegal_commodities_prefixed += 1
                        record_sample("illegal", orig_key, vanilla_val, new_val)
            merged_entries.append((orig_key, new_val))
            continue

        # 5. Bounty Danger Ratings (VLRT .. ERT)
        if nk in danger_rules:
            if config.danger_ratings:
                candidate = danger_rules[nk]
                if candidate != vanilla_val:
                    new_val = candidate
                    stats.danger_ratings_patched += 1
                    record_sample("danger", orig_key, vanilla_val, new_val)
            merged_entries.append((orig_key, new_val))
            continue

        # 6. Mining & Journal Guides
        if nk in mining_rules:
            if config.mining:
                candidate = mining_rules[nk]
                if nk.startswith(("item_name", "vehicle_name")) and not config.allow_full_item_renames:
                    stats.item_renames_blocked += 1
                elif candidate != vanilla_val:
                    new_val = _apply_with_token_guard(
                        vanilla_val, candidate, guard=config.guard_contract_tokens, stats=stats
                    )
                    if new_val != vanilla_val:
                        stats.mining_patched += 1
                        record_sample("mining", orig_key, vanilla_val, new_val)
            merged_entries.append((orig_key, new_val))
            continue

        # 7. Contracts ([BP], reputation amounts, hostile ships, hauling To->From, cooldowns)
        if nk in contract_rules:
            if config.contracts:
                candidate = contract_rules[nk]
                if nk.startswith(("item_name", "item_desc", "vehicle_name", "vehicle_desc")) and not config.allow_full_item_renames:
                    stats.item_renames_blocked += 1
                elif candidate != vanilla_val:
                    new_val = _apply_with_token_guard(
                        vanilla_val, candidate, guard=config.guard_contract_tokens, stats=stats
                    )
                    if new_val != vanilla_val:
                        stats.contracts_patched += 1
                        record_sample("contract", orig_key, vanilla_val, new_val)
            merged_entries.append((orig_key, new_val))
            continue

        # 8. Delphi Rep Tab Standing Bar Spans & Dossier % Rulers (from Data\Game2.dcb)
        if config.rep_tab and rep_overlay is not None:
            if nk in rep_overlay.standing_suffixes:
                suffix = rep_overlay.standing_suffixes[nk]
                if suffix not in vanilla_val:
                    new_val = f"{vanilla_val} {suffix}"
                    stats.rep_standings_annotated += 1
                    record_sample("rep_bar", orig_key, vanilla_val, new_val)
                merged_entries.append((orig_key, new_val))
                continue

            if nk in rep_overlay.dossier_headers:
                header = rep_overlay.dossier_headers[nk]
                if header not in vanilla_val:
                    new_val = f"{header}\\n\\n{vanilla_val}" if vanilla_val.strip() else header
                    stats.rep_dossiers_annotated += 1
                    record_sample("rep_guide", orig_key, vanilla_val, new_val)
                merged_entries.append((orig_key, new_val))
                continue

        # Default: 100% untouched live Data.p4k entry
        merged_entries.append((orig_key, vanilla_val))

    stats.output_total_keys = len(merged_entries)
    out_bytes = serialize_ini_entries(
        merged_entries,
        has_utf8_bom=baseline.has_utf8_bom,
        uses_crlf=baseline.uses_crlf,
    )
    return MergeResult(output_bytes=out_bytes, entries=merged_entries, stats=stats)


def _apply_with_token_guard(
    vanilla_val: str,
    candidate_val: str,
    *,
    guard: bool,
    stats: MergeStats,
) -> str:
    """Ensure candidate contract/mining string does not drop dynamic ~mission(...) or % tokens."""
    if not guard:
        return candidate_val

    vanilla_tokens = extract_runtime_tokens(vanilla_val)
    if not vanilla_tokens:
        return candidate_val

    candidate_tokens = extract_runtime_tokens(candidate_val)
    missing = vanilla_tokens - candidate_tokens
    if not missing:
        return candidate_val

    # Token drift detected (e.g. CIG added/renamed a ~mission(...) token in a newer patch):
    # Preserve the live vanilla text and safely append any trailing <EM4>[... Rep] [BP]</EM4> badge.
    stats.token_drift_fallbacks += 1
    badge_match = TRAILING_BADGE_RE.search(candidate_val)
    if badge_match and badge_match.group(1) not in vanilla_val:
        return f"{vanilla_val} {badge_match.group(1)}"
    return vanilla_val
