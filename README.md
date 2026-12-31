# petnotif 1.0.0

A Windows desktop mascot that slides in with your messages, controlled from Telegram.  
Source: [JayMin-Code/petnotif](https://github.com/JayMin-Code/petnotif)

## Senders

**1. Launch the Setup Wizard:** 
- Extract the downloaded ZIP folder from release and double-click `setup.bat`. <br>
&nbsp;<sub><i>First launch automatically sets up `Python` dependencies, builds `petnotif.exe`, and opens the `Visual Setup & Builder GUI` (no terminal needed).</i></sub>

**2. Bot Setup:** 
- Create a dedicated bot with `@BotFather` on Telegram by typing `/newbot` in the `@BotFather` chat. 
- Follow the instructions for naming the bot, then copy the `bot token` you receive, paste it into the GUI under `Bot token from @Botfather:`, and hit `Verify`.
- After that, search up your bot on Telegram **(make sure you search for the `username` ending in `bot` rather than the `display name`)** and send it any message.
- Go back to the GUI, click the `Detect` button under the `User ID` field, and select the name corresponding to your Telegram account.
- Afterwards, hit `Save Credentials` beside the `Detect` button.

**3. Global Defaults *(Optional)*:**
- Switch to the **Global defaults** tab if you want to set shared actions (folders with 1 or more `.gif` files), custom mascot sprites, automated messages, intervals, or shortcut phrases across multiple recipients.
- Click `Apply Global` to **Merge**, **Override**, or **Ignore** existing profiles without duplicating entries.

**4. Profiles & Bundling Setup:**
- Go to the **Profiles & compile** tab and add a recipient using a `target_username` (only the username is required—everything else can also be updated live via Telegram later). <br>
&nbsp;<sub><i>When creating a profile, you can choose whether to copy your Global defaults or start blank, and toggle `Ignore Global` per profile.</i></sub>
- Customize any profile-specific GIFs, sprites, phrases, or automated messages if needed.
- Click **`Compile Selected`** (for checked profiles) or **`Compile All`** (for every profile).
- Once finished, click **`Open Output Folder`** to find your ready-to-send recipient archives under `bundles/<target_username>/<target_username>.zip`.

---

## Recipients
1. Extract the entire `<target_username>.zip` sent to you.
2. Double-click **`install.bat`**.

---

## Telegram Commands
Replace `alice` with a recipient's `target_username`, or use `all` to broadcast to everyone.

<sub>**Note:** the actions used in the examples below, such as `wave`, `mug`, and `laugh`, are **NOT** included in the source code, you must create those actions yourself via the GUI setup or Telegram Commands(if already installed on target user)</sub>

| Message | Effect |
| :--- | :--- |
| `/say alice wave Hi!` | Slide in immediately with action and message |
| `@alice Hawooo!!` | Sends a message on default or trigger a phrased message |
| `/add alice mug Drink water` | Add a random automated message |
| `/list alice`, `/delete alice 2` | List or delete random automated messages |
| `/phrase alice hallooo = wave` | Bind a shortcut phrase to an action |
| `/unphrase alice hallooo`, `/phrases alice` | Remove or list saved phrases |
| `/actions all`, `/files alice wave` | List actions and files (also acts as a "who's online" check) |
| `/remove alice mug 1` | Remove a GIF from an action folder with the number as the chronological addition of gif |
| `/default alice wave`, `/interval alice 30m 1h` | Set default action and random timer interval for automated messages |
| *Send GIF or ZIP with caption* `alice wave`, `alice slap` | Add GIFs directly to a recipient's existing action folder (or non-existing to create a new action folder) |

---

## To-Do List
- setup.bat apparently isn't working, probably because of user having python but not py. (Top Priority)
- code cleanup (mostly upstream features that lost their usage after modification that I haven't deleted yet due to fear of possibly breaking a call from another file)
- ai that reviewed this repo some issues listed issues

[ For big ones, a fresh install on a shared bot replays old commands. With no bot_state.json, the app processes every matching update Telegram still holds (up to the last 100), including old /say, /add and GIF uploads. One fix is to skip messages dated before the first launch, if you don't want queued ones delivered. main.py carries a lot of unreachable code. The menu only offers Builder and Exit, so nothing calls toggle_play_mode, toggle_quiet_mode, open_settings or animate_tail. RemindersDialog also still uses the old interval format and would break if opened. Play Mode only turns on if someone hand-edits config.json, yet its 60 Hz timer always runs. Either add the menu items back or delete the leftovers. This is the biggest cleanup, and AI-assisted edits often leave this kind of debris. save_config can lose data. It writes config.json directly and swallows errors, and load_config silently falls back to defaults on a corrupt file. A crash mid-write could wipe queued messages and reminders. Use the temp file plus os.replace pattern you already have in _save_seen.

For small ones, apply_global calls _copy_global_sprites twice in a row. Pillow is in requirements.txt but never imported. The main.py docstring says MIT, while the project is GPL-3.0. Keep the upstream MIT notice, but make the header clear about which is which.

For features, I'd add /pause and /resume for automated messages, so they can be silenced during a presentation or call. /interval tops out at 24h and has no off switch. ]

so yeah, v1.0.5 coming soon which actually makes the setup bat usable so users can actually use this cause rn they have to fix the setup bat themselves to make it run (it's new years i don't feel like fixing it yet) and probably fix the save_config too.

---

## Limits & Security
* **Telegram retention:** Telegram keeps updates for 24 hours; on a shared bot, only the newest 100 updates are visible.
* **Shared bot trust model:** Every recipient bundle generated from the same bot holds its token and can read messages sent to the others. Bundle credentials are obfuscated, not secret—share bundles only with people you trust.
* **Revoking access:** If a bundle leaks, revoke/regenerate the token in `@BotFather` and rebuild your bundles.

---

## License
**GPL-3.0-only.** See `LICENSE` and `THIRD_PARTY_NOTICES.md`.
