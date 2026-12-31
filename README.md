# petnotif 1.0.0

A Windows desktop mascot that slides in with your messages, controlled from Telegram.
Source: JayMin/petnotif

## Recipients
Extract the whole ZIP and run `install.bat`.

## Senders
1. Create a dedicated bot with @BotFather and send it a message.
2. `pip install -r requirements.txt "pyinstaller>=6.0"`
3. `pyinstaller --clean --noconfirm petnotif.spec`
4. Run `python main.py --builder`, add your own GIFs and sprites, create profiles and compile.

## Commands
Replace `alice` with a recipient's name, or use `all`.

| Message | Effect |
|---|---|
| `/say alice kiss Hi!` | Show now |
| `@alice love uuuu` | Plain message or phrase |
| `/add alice kiss Drink water` | Add a random message |
| `/list alice`, `/delete alice 2` | Manage random messages |
| `/phrase alice love uuuu = kiss` | Add a phrase |
| `/unphrase alice love uuuu`, `/phrases alice` | Manage phrases |
| `/actions all`, `/files alice kiss` | List actions and files (also a "who's online" check) |
| `/remove alice kiss 1` | Remove a GIF |
| `/default alice kiss`, `/interval alice 30m 1h` | Defaults and timing |
| GIF or ZIP file, caption `alice flying_kiss` | Add GIFs |

## Limits and security
- Telegram keeps updates for 24 hours. With a shared bot, only the newest 100 are visible.
- Every recipient of a shared bot holds its token and can read messages sent to the others.
  Bundle credentials are obfuscated, not secret. Share bundles only with people you trust.
- If a bundle leaks, revoke the token in @BotFather and rebuild.

## License
GPL-3.0-only. See `LICENSE` and `THIRD_PARTY_NOTICES.md`.
