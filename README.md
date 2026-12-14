<div align="center">

![BetterWispr for Linux: press a shortcut, speak, press again](docs/assets/fork-banner.svg)

# BetterWispr for Linux

**Free, open-source voice dictation for Linux.** Press your shortcut, speak, press again, and clean text lands where you were typing.

Transcription runs on your machine with whisper.cpp. Your voice leaves your machine only if you select an API endpoint yourself.

[Linux README](linux/README.md) · [Port notes](docs/linux-port.md) · [Changelog](CHANGELOG.md)

</div>

This repository is a fork of the upstream BetterWispr project, extended with a Linux build. The Linux implementation lives in [`linux/`](linux/README.md); upstream credit is in [License and credits](#license-and-credits) below.

![How Linux dictation works: shortcut toggle, record, on-device whisper.cpp, text cleanup, then paste or clipboard](docs/assets/linux-dictation.svg)

## Features

- **Dictate anywhere** with a toggle shortcut you bind yourself (`betterwispr-linux toggle`): press once, speak, press again.
- **On-device models** with whisper.cpp (multilingual ggml models), or the optional faster-whisper engine. Models download only when you run `download-model`.
- **Cleanup you choose**: Light drops English fillers, repeats and false starts; None keeps every word.
- **Voice commands** such as "comma", "new line" and "scratch that", and spoken numbers written as digits — in English and in Portuguese, Spanish, French, German, Italian, Russian and Polish.
- **Vocabulary fixes**: teach a misheard word once, including entries heard as commands, and it is spelled your way next time. Corrections are also learned automatically: edit a dictation, copy the edited text back within about 25 seconds, and the fix joins your vocabulary (setting `learn_corrections`, on by default).
- **Email layout**: say "write an email to Sam saying …" and get a greeting, body and sign-off laid out for you.
- **Clipboard-first delivery**: text reaches your clipboard first, with synthetic Ctrl+V only where your session allows it. Focus is never stolen.
- **History you control**: raw and final text saved locally with strict file permissions, one command to clear.
- **Bring your own endpoint**: any OpenAI-compatible transcription endpoint you configure, with the key read from an environment variable. Never a fallback.
- **Meeting notes (capture)**: `betterwispr-linux meeting [--system-audio]` records your microphone (and, with a PulseAudio/PipeWire monitor source, other apps' audio), chunks it with the upstream silence policy, transcribes on-device, and saves a meeting you can read back or serve over MCP. Transcription happens when you stop (no live preview yet), and there is no speaker diarization or summary yet.
- **Connected apps (MCP)**: MCP clients such as Claude and Cursor can read saved meetings (list/get/search, read-only) over stdio with `betterwispr-linux mcp`. Off by default until `config set mcp_server=true`. Meeting files are upstream-format compatible.

## Getting started

You need Python 3.9+, one recorder (`parecord`, `pw-record`, `arecord` or `ffmpeg`) and a clipboard tool (`wl-copy`, `xclip` or `xsel`). From a checkout:

```sh
linux/scripts/install.sh
betterwispr-linux download-model base     # the one explicit model download (~142 MB)
betterwispr-linux doctor                  # checks tools, engine and permissions
betterwispr-linux setup                   # systemd user service + .desktop entries
systemctl --user daemon-reload
systemctl --user enable --now betterwispr-linux.service
```

Then bind a desktop shortcut to `betterwispr-linux toggle` (GNOME/KDE settings, or `bind = Ctrl+Alt+Space, exec, betterwispr-linux toggle` on sway/Hyprland), click into a text field, press it, speak, and press it again. Full setup, settings and limits: [`linux/README.md`](linux/README.md).

Status: **alpha.** The text core is ported from upstream and covered by tests and Ubuntu CI; recording from a real microphone on Linux hardware is not verified yet. See [`docs/linux-port.md`](docs/linux-port.md).

## Privacy

- Default transcription is on-device. Nothing is downloaded except by the explicit `download-model` command, and loading an installed model never touches the network.
- Settings and vocabulary live in `~/.config/betterwispr-linux/`; history and models in `~/.local/share/betterwispr-linux/` (history file mode 0600, not encrypted). History can be turned off, cleared, or bounded with the `history_retention` setting (forever, latest 100, 3 days, 2 weeks or 3 months); age-based pruning refuses to act while the system clock looks untrusted.
- API keys are never stored in settings. The API engine reads the key from the environment variable named in settings, and sends audio only to your configured endpoint, only when you selected that engine.
- Recordings are temporary and deleted after each dictation. If transcription fails, the recording is kept privately (bounded: 20 files, 7 days, 1 GB) while history is on, so `betterwispr-linux retry` can transcribe it later with the currently selected engine. Cancelled sessions are never delivered.

## Troubleshooting

- **Text lands on the clipboard instead of pasting**: on most Wayland sessions (GNOME/KDE) apps cannot send synthetic keystrokes, so delivery is clipboard-only there by design. Press Ctrl+V yourself. `betterwispr-linux doctor` reports what your session supports.
- **No recording / empty transcript**: run `betterwispr-linux doctor`, check your default microphone (`pactl list short sources`), and try `betterwispr-linux dictate-once` in a terminal.
- **Model not found**: run `betterwispr-linux download-model base`, or point `model` in settings at an existing ggml file.
- **Shortcut does nothing**: bind the shortcut to `betterwispr-linux toggle` exactly, and check `betterwispr-linux status` after pressing it once.

## Contributing

Linux build: `python3 -m unittest discover -s linux/tests` (standard library only, no network needed). Website: see [`betterwispr-frontend/README.md`](betterwispr-frontend/README.md). Port map, limits and roadmap: [`docs/linux-port.md`](docs/linux-port.md).

## License and credits

[Apache-2.0](LICENSE). BetterWispr was created by Kartik Labhshetwar and the contributors of [opennookorg/betterwispr](https://github.com/opennookorg/betterwispr); this fork adds the Linux implementation under `linux/` and `betterwispr-frontend/` updates. Parts ported from upstream retain their notices and are recorded in [`docs/oss-reuse.md`](docs/oss-reuse.md). Third-party code and model weights keep their own terms.
