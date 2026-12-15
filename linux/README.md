# BetterWispr for Linux

Local dictation for Linux. This directory is the Linux build added by this
fork.

**Fork credit.** BetterWispr was created by Kartik Labhshetwar and the
contributors of [opennookorg/betterwispr](https://github.com/opennookorg/betterwispr),
under the Apache-2.0 license retained in this repository. This fork adds a
from-scratch Linux implementation of the dictation loop: the deterministic
text core (cleanup, voice commands, spoken numbers, vocabulary) is ported
from upstream's `BetterWisprCore` and recorded in
[`docs/oss-reuse.md`](../docs/oss-reuse.md); the daemon, recorder, providers
and delivery are new Linux-native code. Full port map and limits:
[docs/linux-port.md](../docs/linux-port.md).

![How Linux dictation works: shortcut toggle, record, on-device whisper.cpp, text cleanup, then paste or clipboard](../docs/assets/linux-dictation.svg)

Status: **alpha.** What is verified today is the test suite (including the
upstream expectations for cleanup, voice commands and spoken numbers, ported
test for test) and CI on Ubuntu. What is not verified yet is recording from a
real microphone on real Linux hardware, and synthetic paste on GNOME/KDE
Wayland, which Wayland does not allow. Those are stated plainly below rather
than papered over.

## What you need

- Python 3.9 or newer.
- One recorder: `parecord` (pulseaudio-utils, also works through
  PipeWire-pulse), `pw-record` (PipeWire), `arecord` (alsa-utils) or
  `ffmpeg`. The first one found is used.
- One engine:
  - `whisper-cli` (whisper.cpp) plus a model file, downloaded only when you
    run `download-model`. This is the default.
  - or `pip install faster-whisper` (local, heavier).
  - or an OpenAI-compatible API endpoint you configure yourself. Audio then
    leaves your machine, only to that endpoint, only when you selected it.
    There is no fallback between engines, ever.
- A clipboard tool: `wl-copy` (Wayland) or `xclip`/`xsel` (X11).

Run `betterwispr-linux doctor` and it checks all of this and says what to
install.

## Install

From a checkout of this repository:

```sh
linux/scripts/install.sh
```

That copies the app into your data dir and puts `betterwispr-linux` in
`~/.local/bin`. No network needed. Or, with pip:

```sh
pip install --user ./linux
# or: pipx install ./linux
```

Either way, run `betterwispr-linux setup` afterwards for the systemd
service, desktop entry and app icon.

## Quick start

```sh
betterwispr-linux doctor                 # what's missing
betterwispr-linux download-model base    # ~142 MB, the one explicit download
betterwispr-linux setup                  # systemd user unit + .desktop entries
systemctl --user daemon-reload
systemctl --user enable --now betterwispr-linux.service
```

Then bind a desktop shortcut to **toggle** dictation. Press it once, speak,
press it again, and the text lands in the app you were typing in (or on your
clipboard, ready to paste).

- GNOME: Settings → Keyboard → Keyboard Shortcuts → Custom Shortcuts → Add.
  Command: `betterwispr-linux toggle`. Pick a shortcut you will not clash
  with, for example Ctrl+Alt+Space.
- KDE Plasma: System Settings → Shortcuts → Custom Shortcuts, same command.
- Sway/Hyprland: `bind = Ctrl+Alt+Space, exec, betterwispr-linux toggle`.
- No daemon yet? `toggle` starts one for you.

Terminal alternative: `betterwispr-linux dictate-once` records until you
press Enter. Files: `betterwispr-linux transcribe-file recording.wav`
(`--raw` for the untouched transcript, `--language es`, `--model small.en`).

## Settings

`betterwispr-linux config show` prints them; `config set KEY=VALUE` changes
them. File: `~/.config/betterwispr-linux/settings.json` (XDG). Defaults:
on-device `whisper-cpp`, multilingual `base` model, automatic language,
light cleanup, spoken numbers as digits, history on (retention:
`forever`, `latest100`, `threeDays`, `twoWeeks` or `threeMonths`), meeting
silence threshold `0.002`. Optional extras, all off/empty by default:
writing tones per context (`style_personal/work/email/other` =
`formal|casual|veryCasual|excited`), `chinese_script` (`simplified` or
`traditional`), `format_category` for Dictate-and-format shaping, and
the Medium/polish and meeting-notes endpoints (`polish_endpoint`,
`polish_model`, `notes_endpoint`, `notes_model`; keys come from the
env vars named by `polish_key_env`/`notes_key_env`, never stored).
Writing modes (spoken trigger words, app/website rules, cleanup/tone
overrides) are managed with `betterwispr-linux modes`. Vocabulary goes in
`~/.config/betterwispr-linux/vocabulary.json` as
`[{"phrase": "better whisper", "replacement": "BetterWispr"}]`.

Meetings: `betterwispr-linux meeting --title Standup` records until you
press Enter (Ctrl-C cancels and saves nothing), then chunks, transcribes
and saves the meeting. `--system-audio` also captures other apps' audio
through the PulseAudio/PipeWire monitor source (`parecord` only) as
"Them"; without it you get microphone-only meetings. Transcription is
post-hoc (no live chunks). Saved meetings can then be worked on with
`betterwispr-linux meetings` (rename/assign/merge/split speakers, notes
summaries and Ask through a configured endpoint, calendar naming from
an .ics file, speaker numbering from external diarizer turns) and
browsed read-only with `betterwispr-linux dashboard`. Saved meetings can be read by MCP clients (Claude, Cursor) with
`betterwispr-linux mcp`, only after `config set mcp_server=true`. It is
read-only and serves the meetings folder (recorded with the `meeting`
command above, or copied from an upstream-format folder).

API keys are never stored in settings. If you set `engine=api`, the key is
read from the environment variable named by `api_key_env`
(default `OPENAI_API_KEY`).

Files: models and history in `~/.local/share/betterwispr-linux/` (history is
`history.jsonl`, mode 0600; `history --clear` deletes it). The daemon socket
lives in `$XDG_RUNTIME_DIR/betterwispr-linux/`.

## Delivery, honestly

The text goes to your clipboard first. Synthetic Ctrl+V is sent only where
it can work: X11 (`xdotool`), wlroots compositors (`wtype`), or `ydotool`
with `/dev/uinput` access. On GNOME/KDE Wayland the compositor does not
allow synthetic keystrokes from apps, so delivery is clipboard-only there:
press Ctrl+V yourself. `paste_mode=auto` (default) does exactly that;
`paste_mode=clipboard` never types; `paste_mode=type` tries wherever a tool
exists. On X11 the active window is checked again before pasting, and a
changed window means clipboard-only. Focus is never stolen.

Hold-to-talk is not the default. Wayland does not let apps grab a key. If
you want it anyway, `serve --hotkey hold` reads one key from `/dev/input`,
which needs the `input` group. That group can read every keystroke on the
machine. Read the warning in [docs/linux-port.md](../docs/linux-port.md)
before enabling it.

## Privacy

- Default engine is on-device. Nothing is downloaded except by an explicit
  `download-model` command. Loading an installed model never touches the
  network.
- Recordings are temporary files (folder 0700) and are deleted after each
  dictation. If transcription fails, the recording is instead kept in a
  private folder (0700/0600, at most 20 files, 7 days and 1 GB, oldest
  first) while history is on, so `betterwispr-linux retry` can transcribe
  it later with the engine selected then. Cancelled dictations are not kept.
- After a dictation is delivered, BetterWispr watches your clipboard for
  about 25 seconds. If you copy an edited version of the dictation back
  while the delivered text is (or was just) on the clipboard, the fix is
  learned into `vocabulary.json` (setting `learn_corrections`, on by
  default; turn it off and nothing is watched).
- History is local JSONL on your disk. Turn it off with
  `config set save_history=false` (kept failed recordings are deleted at
  the same moment), or clear both with `history --clear`. Retention limits
  are also swept when the daemon starts and when you run `retry`.

## Develop

```sh
python3 -m unittest discover -s linux/tests -v
```

Standard library only. CI runs the same suite on Ubuntu
(`.github/workflows/linux.yml`).
