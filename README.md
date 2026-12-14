<div align="center">

![BetterWispr: hold to talk, release to type](docs/assets/hero.png)

# BetterWispr

**Free, open-source voice dictation. Hold ⌥ Space (macOS), speak, release, and the text lands in the app you're typing in.**

Transcription runs on your machine with Whisper or Parakeet. Your voice leaves your machine only if you select an API connection or Codex subscription transcription.

Upstream: [opennookorg/betterwispr](https://github.com/opennookorg/betterwispr) · [Website](https://betterwispr.com) · [Changelog](CHANGELOG.md)

[![Buy me a coffee](https://shieldcn.dev/badge/Buy%20me%20a%20coffee-Support-FFDD00.svg?logo=buymeacoffee&variant=branded)](https://buymeacoffee.com/code_kartik)

</div>

## This fork: Linux

**This repository is a fork of the macOS [BetterWispr](https://github.com/opennookorg/betterwispr) app, extended with a Linux build.** All credit for the original app, its design and its macOS implementation goes to its author Kartik Labhshetwar and the upstream contributors at [opennookorg](https://github.com/opennookorg). The macOS app in `Sources/` is unchanged from upstream. The Linux work lives in [`linux/`](linux/README.md) and is new code written for this fork.

| Build | Where | Status |
|---|---|---|
| macOS 14+ (upstream app) | `Sources/`, `Makefile`, `scripts/` | Unchanged. Download from [upstream releases](https://github.com/opennookorg/betterwispr/releases/latest). |
| Linux (this fork) | [`linux/`](linux/README.md) | Alpha. Local dictation daemon + CLI: whisper.cpp by default, clipboard-first delivery, desktop-shortcut toggle. |

Linux quick start:

```sh
linux/scripts/install.sh
betterwispr-linux doctor
betterwispr-linux download-model base
betterwispr-linux setup   # systemd user service + .desktop entries
```

Then bind a desktop shortcut to `betterwispr-linux toggle`: press once,
speak, press again, and the cleaned text is pasted or copied for you. The
deterministic text core (light cleanup, voice commands, spoken numbers as
digits, vocabulary fixes) is ported from the upstream Swift core, test for
test. What is not ported yet, and what is not verified on real Linux
hardware, is stated plainly in [`docs/linux-port.md`](docs/linux-port.md).

## Features (macOS app)

- **Dictate anywhere** with hold-to-talk or toggle, on a shortcut you choose.
- **Dictate and format** (**fn ⌃**) shapes English text for the app: an email, a Slack message, a plain AI prompt. Uses Claude Code, Codex, an API connection or Ollama.
- **Clean up selected text** in any app with your cleanup provider.
- **On-device models**: Parakeet (English, Japanese, 25 European languages), Whisper (about 100 languages), Cohere Transcribe (14 languages, macOS 15+) and Apple speech.
- **Vocabulary and corrections**: fix a word once and it's spelled right next time.
- **Voice commands** such as "comma", "new line" and "scratch that".
- **Meeting notes** without a bot: live transcript, on-device speaker labels, summaries, and Ask with cited answers.
- **Calendar**: see your Mac's calendars, join calls and take notes in one click. Read-only.
- **Transcribe files and links** to timestamped text or Markdown.
- **Send to Claude** and **Send keys** press Return (or your key) after pasting. Off by default.
- **Connected apps** let MCP apps like Claude and Cursor read your meetings. Off by default, read-only.
- **Bring your own model**: Sarvam AI, Smallest AI or any OpenAI-compatible endpoint.

The Linux build covers the core dictation loop from this list (dictate,
voice commands, spoken numbers, vocabulary, file transcription, bring your
own endpoint). Meetings, calendar, formatting modes and the GUI are macOS
only for now; see `docs/linux-port.md`.

## Getting started (macOS)

Requires macOS 14 or later. Apple Silicon recommended.

1. Download the DMG from [upstream Releases](https://github.com/opennookorg/betterwispr/releases/latest) and drag BetterWispr to Applications.
2. Open it, follow the welcome guide and pick a model in **Models**.
3. Grant **Microphone** and **Accessibility** access.
4. Click into any text field, hold **⌥ Space**, speak and release.

If paste can't safely reach the app, the text is copied to your clipboard instead.

## Privacy

- Settings, vocabulary and history are stored locally in `~/Library/Application Support/BetterWispr/` (not encrypted). History can be turned off.
- Built-in models use the network only when you download one. BetterWispr never falls back to a cloud provider on its own.
- API keys are stored in the macOS Keychain. With an API connection, your audio goes to that provider.
- Codex subscription transcription uses an unofficial ChatGPT endpoint. See [setup](docs/codex-subscription.md).
- Audio is deleted after each recording. A failed dictation is kept for up to 7 days so you can retry it from History.
- On Linux, settings and history live under your XDG data/config dirs, API keys are read from an environment variable (never stored), and models download only on an explicit `download-model` command. See [`linux/README.md`](linux/README.md).

## Troubleshooting

- **Paste stopped working after an update (macOS)**: remove and re-add BetterWispr in System Settings → Privacy & Security → Accessibility.
- **Apple on-device model unavailable**: install Parakeet or Whisper instead.
- **First transcription is slow**: large models take time to load the first time.
- **Linux clipboard-only delivery**: on GNOME/KDE Wayland, apps cannot send synthetic keystrokes, so text lands on the clipboard ready for Ctrl+V. This is a Wayland limit, not a bug. `betterwispr-linux doctor` reports what your session supports.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the macOS app, and
[`linux/README.md`](linux/README.md) for the Linux build
(`python3 -m unittest discover -s linux/tests`).

## Star history

<p align="center">
  <a href="https://www.star-history.com/#opennookorg/betterwispr&Date"><picture><source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=opennookorg/betterwispr&type=Date&theme=dark" /><img alt="Star history of opennookorg/betterwispr" src="https://api.star-history.com/svg?repos=opennookorg/betterwispr&type=Date" /></picture></a>
</p>

## License and credits

[Apache-2.0](LICENSE), as upstream. BetterWispr was created by Kartik
Labhshetwar and the contributors of
[opennookorg/betterwispr](https://github.com/opennookorg/betterwispr).
This fork's Linux implementation (everything under `linux/`, plus
`docs/linux-port.md`) is new work built on that codebase by the fork
maintainers; the parts ported from the Swift core retain their upstream
notices, and are recorded in [`docs/oss-reuse.md`](docs/oss-reuse.md).
Third-party code and model weights keep their own terms.
