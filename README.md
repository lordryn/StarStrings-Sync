# StarStrings-Sync — One-Click Conflict-Free Updater for Star Citizen

**StarStrings-Sync** is a fast (~4–7 second), conflict-free installer and patch updater for [MrKraken's StarStrings](https://github.com/MrKraken/StarStrings) community localization pack—plus live **mobiGlas Rep (Delphi) Unlock Bar & `%` Rulers** extracted directly from your installed `Data.p4k`.

Instead of overwriting your entire ~95,000-line `global.ini` with a static `.zip` download (which breaks new items, ships, and contracts whenever CIG drops a patch or hotfix), **StarStrings-Sync extracts your exact installed `global.ini` straight out of `Data.p4k`** and selectively merges StarStrings onto your live game baseline.

---

## Why Use StarStrings-Sync?

Installing static `global.ini` packs manually causes four common issues every patch cycle:

1. **Zero Missing `@item_Name...` Placeholders on New Patches / PTU**: Static `global.ini` downloads delete any string keys CIG added since the pack was built. StarStrings-Sync starts from *your* installed `Data.p4k` and guarantees **100% key parity** (`0` missing keys, `0` stale regressed strings).
2. **Dynamic Item Prefixing (Never Borks Base Item Names)**: Instead of replacing entire item names (which strips missile tier numerals like `Dominator II-G` → `Dominator-G`, introduces typos like `QuickCool` → `QuikCool`, or truncates MultiTool attachments to `Tractorbeam`), StarStrings-Sync extracts **only the prefix tag** (`Mil/1/D`, `[EM2]`, `[!]`) and prepends it onto your live `Data.p4k` item name:
   - `Tundra` → `Mil/1/D Tundra`
   - `Dominator II-G Missile` → `[EM2] Dominator II-G Missile`
   - `TruHold Tractor Beam Attachment` → `TruHold Tractor Beam Attachment` *(untouched)*
3. **`,P` Flag, Casing & `~mission(...)` Token Drift Protection**: Automatically matches keys across `,P` suffix and capitalization changes while keeping your live `Data.p4k` key intact, and guards dynamic `~mission(...)` contract placeholders from breaking when CIG updates mission variables.
4. **Live mobiGlas Rep (Delphi) Unlock Bar XP & `%` Rulers**: Reads `Data\Game2.dcb` directly from `Data.p4k` to annotate every Delphi rank card with its exact unlock bar XP (`Contractor [T2 • 1.4k]`, `Sr. Contractor [T3 • 3.6k]`) and adds a full `10% = ...` visual bar ruler, `% of Max` career completion, and hidden `{+5%..+20% Pay}` bonuses to the top of each faction dossier.
5. **Non-Destructive `user.cfg` Patching**: Never overwrites your custom graphics/Vulkan `user.cfg`—only appends `g_language = english` if missing (and saves a one-time `user.cfg.starstrings.bak`).

---

## Quick Start (No Python Required)

1. Download **`StarStrings-Sync-Windows-x64.zip`** from the [**Latest Release**](../../releases/latest) and extract it anywhere (e.g., Desktop or a tools folder).
2. Double-click **`Sync-StarStrings.exe`**.
   - Auto-detects your `StarCitizen` installation across all drives (`C:`–`Z:`) and RSI Launcher logs.
   - Syncs `LIVE` in ~5–7 seconds and shows a complete summary of patched keys.
3. **After any Star Citizen patch or hotfix**: just double-click **`Sync-StarStrings.exe`** again!

---

## CLI & Power-User Options

You can also run `Sync-StarStrings.exe` (or `Sync-StarStrings.cmd` / `python -m starstrings_sync`) from PowerShell or Command Prompt:

```powershell
# Sync LIVE (default)
.\Sync-StarStrings.exe

# Sync PTU, EPTU, or every installed channel at once
.\Sync-StarStrings.exe --channel PTU
.\Sync-StarStrings.exe --channel ALL

# Specify a custom Star Citizen directory manually
.\Sync-StarStrings.exe --sc-root "D:\Games\Roberts Space Industries\StarCitizen"

# Check if a new Star Citizen patch or new MrKraken/StarStrings commit is available
.\Sync-StarStrings.exe status

# Preview merged strings without touching any game files
.\Sync-StarStrings.exe diff --channel LIVE

# Cleanly uninstall custom global.ini and return to 100% stock strings
.\Sync-StarStrings.exe uninstall --channel LIVE
```

---

## Customization (`config.toml`)

Edit `config.toml` next to `Sync-StarStrings.exe` to toggle any module on or off:

```toml
sc_root = "auto"
default_channels = ["LIVE"]

[modules]
contracts = true                  # [BP] tags, blueprint pools, rep payouts, hostile ships, hauling To->From
danger_ratings = true             # VLRT..ERT target ship breakdown
mining = true                     # Ore RS values, shortened mining HUD labels, mining/refueling journal tips
rep_tab = true                    # Live Game2.dcb Delphi Rep Tab unlock bar spans & 10% bar rulers
components_prefix = true          # "Mil/1/D <Live Vanilla Name>"
component_brackets = false        # Set true for "[Mil/1/D] <Live Vanilla Name>"
ordnance_prefix = true            # "[EM2] <Live Vanilla Name>"
illegal_commodities_prefix = true # "<EM3>[!]</EM3> <Live Vanilla Name>"
allow_full_item_renames = false   # Keep false so base item names are never overwritten/truncated
replace_menu_play_button = false  # Keep "Play Star Citizen" button clean
stamp_pu_version = true           # Appends " | StarStrings Synced" to bottom-left main menu version
```

---

## Running From Python Source

Requires **Python 3.11+** (zero external packages needed on **Python 3.14+**; installs `zstandard` automatically on Python 3.11–3.13):

```powershell
git clone https://github.com/lordryn/StarStrings-Sync.git
cd StarStrings-Sync
pip install .
starstrings-sync
```

---

## Credits & Disclaimer

- **String Pack Upstream**: All credit for the StarStrings contract, component, ordnance, and mining string research goes to [**MrKraken (`MrKraken/StarStrings`)**](https://github.com/MrKraken/StarStrings) (inspired by [ExoAE's ScCompLangPack](https://github.com/ExoAE/ScCompLangPack) and [BeltaKoda's StarMeld](https://beltakoda.github.io/StarMeld/)).
- **Read-Only & EAC-Safe**: StarStrings-Sync only reads `Data.p4k` and writes standard community localization files (`data\Localization\english\global.ini` and `g_language = english` in `user.cfg`) via CIG's [supported community localization mechanism](https://robertsspaceindustries.com/spectrum/community/SC/forum/1/thread/star-citizen-community-localization-update). It never modifies `Data.p4k` or interacts with the running game process.
- **Unofficial Fan Project**: This is an unofficial Star Citizen fan tool, not affiliated with or endorsed by the Cloud Imperium group of companies. Use at your own discretion.
