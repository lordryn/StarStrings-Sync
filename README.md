# StarStrings-Sync

**One-click installer and updater for [MrKraken's StarStrings](https://github.com/MrKraken/StarStrings) in Star Citizen — without broken `@item_Name` text or overwritten `user.cfg` settings.**

Normally, installing a custom `global.ini` pack after a Star Citizen patch or hotfix can cause newly added ships, items, or missions to show up with broken names—and extracting a `.zip` directly into your game folder can overwrite your custom `user.cfg`.

**StarStrings-Sync** fixes this automatically: it reads your **currently installed game files** first, applies StarStrings cleanly on top, and keeps every item's real in-game name intact.

---

## How to Install & Update (No Python Required)

1. Go to [**Latest Release**](https://github.com/lordryn/StarStrings-Sync/releases/latest) and download **`StarStrings-Sync-Windows-x64.zip`**.
2. Extract the `.zip` anywhere (your Desktop, Downloads, or a Star Citizen tools folder).
3. Open the **`StarStrings-Sync`** folder and double-click **`Sync-StarStrings.cmd`**.

That's it! It automatically finds your Star Citizen folder, updates **`LIVE`** in about 5 seconds, and safely enables custom text in `user.cfg` without touching your existing settings.

> **After any Star Citizen patch or hotfix:** just double-click **`Sync-StarStrings.cmd`** again.

---

## What It Adds In-Game

- **Better Contracts**: Shows `[BP]` blueprint indicators, potential blueprint reward pools, reputation payouts, expected enemy ships, and cleaner `From → To` hauling titles.
- **Clean Item & Missile Tags (No Broken Names)**: Adds size/grade tags to ship components (`Mil/1/D Tundra`), tracking types to missiles (`[EM2] Dominator II-G Missile`), and `[!]` warnings on illegal cargo—**without** deleting new patch items, stripping missile numerals, or cutting off MultiTool attachment names.
- **Mining Helpers**: Shows ore RS scan signatures, cleaner mining HUD labels, and quick mining/refueling tips in your Journal.
- **Numbers in the Rep Tab**: Adds the actual Rep points needed for each rank card (`Contractor [T2 • 1.4k]`, `Sr. Contractor [T3 • 3.6k]`) plus a `10% = ...` bar guide and pay bonus `%` breakdown in each faction's description.

---

## Optional Settings (`config.toml`)

Want to turn off component prefixes, Rep tab numbers, or contract edits? Open **`config.toml`** (in the same folder as `Sync-StarStrings.cmd`) in Notepad and change any option between `true` and `false`, then run `Sync-StarStrings.cmd` again:

```toml
default_channels = ["LIVE"]       # Change to ["LIVE", "PTU"] to update both automatically

[modules]
contracts = true                  # Contract [BP] tags, rep payouts, enemy ships, hauling titles
danger_ratings = true             # Ship breakdown on VLRT..ERT bounty labels
mining = true                     # Ore RS values & shortened mining scan labels
rep_tab = true                    # Rank point requirements & % breakdown in the Rep tab
components_prefix = true          # "Mil/1/D" prefix on ship components
component_brackets = false        # Set true if you prefer "[Mil/1/D]" in brackets
ordnance_prefix = true            # "[EM2]" / "[IR1]" / "[CS3]" prefix on missiles
illegal_commodities_prefix = true # "[!]" warning tag on illegal cargo
```

*(If Star Citizen is installed in an unusual folder and isn't found automatically, change `sc_root = "auto"` at the top of `config.toml` to your folder path, e.g. `sc_root = 'D:\Games\StarCitizen'`.)*

---

## How to Uninstall

Double-click **`Uninstall-StarStrings.cmd`** (or delete `StarCitizen\LIVE\data\Localization\english\global.ini`) to immediately return to 100% stock Star Citizen text.

---

<details>
<summary><b>Advanced: Command-Line Options & Running from Python</b></summary>

<br>

You can pass flags to `Sync-StarStrings.cmd` from PowerShell or Command Prompt:

```powershell
# Update PTU or all installed channels (LIVE, PTU, EPTU, HOTFIX)
.\Sync-StarStrings.cmd --channel PTU
.\Sync-StarStrings.cmd --channel ALL

# Point to a specific Star Citizen folder
.\Sync-StarStrings.cmd --sc-root "D:\Games\Roberts Space Industries\StarCitizen"

# Check if Star Citizen updated or if a new StarStrings update is available
.\Sync-StarStrings.cmd status

# Preview changes without modifying any game files
.\Sync-StarStrings.cmd diff

# Remove custom global.ini and return to vanilla text
.\Sync-StarStrings.cmd uninstall --channel LIVE
```

**Running from Python source** (Python 3.11+):

```powershell
git clone https://github.com/lordryn/StarStrings-Sync.git
cd StarStrings-Sync
pip install .
starstrings-sync
```

</details>

---

## Credits & Disclaimer

- **StarStrings Pack**: Created and maintained by [**MrKraken (`MrKraken/StarStrings`)**](https://github.com/MrKraken/StarStrings) (inspired by [ExoAE's ScCompLangPack](https://github.com/ExoAE/ScCompLangPack) and [BeltaKoda's StarMeld](https://beltakoda.github.io/StarMeld/)).
- **Safe & Transparent**: Bundles the official Microsoft-signed Python 3.14 embeddable runtime and plain-text scripts—no unsigned `.exe` wrappers. Uses CIG's [supported community localization override](https://robertsspaceindustries.com/spectrum/community/SC/forum/1/thread/star-citizen-community-localization-update) (`data\Localization\english\global.ini` + `g_language = english`) and never modifies `Data.p4k` or hooks into the game.
- **Unofficial Fan Tool**: Not affiliated with or endorsed by Cloud Imperium Games. Use at your own discretion.
