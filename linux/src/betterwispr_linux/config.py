"""Settings and XDG paths. Settings are one JSON file; no API key is ever
stored in it (the API engine reads the key from the environment variable
named by `api_key_env`, keeping secrets out of the settings file).
"""

from __future__ import annotations

import json
import math
import os
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .modes import WritingMode
from .styles import TONES
from .vocabulary import VocabularyEntry

ENGINES = ("whisper-cpp", "faster-whisper", "api")
CLEANUP_LEVELS = ("none", "light", "medium")
FORMAT_CATEGORIES = ("other", "email", "work", "personal", "aiPrompts", "documents")
CHINESE_SCRIPTS = ("", "simplified", "traditional")
PASTE_MODES = ("auto", "clipboard", "type")


def _xdg_dir(env_name: str, fallback: str, override_name: str) -> Path:
    override = os.environ.get("BETTERWISPR_LINUX_HOME")
    if override:
        return Path(override).expanduser() / override_name / "betterwispr-linux"
    base = os.environ.get(env_name)
    if base:
        return Path(base).expanduser() / "betterwispr-linux"
    return Path.home() / fallback / "betterwispr-linux"


def config_dir() -> Path:
    return _xdg_dir("XDG_CONFIG_HOME", ".config", "config")


def data_dir() -> Path:
    return _xdg_dir("XDG_DATA_HOME", ".local/share", "data")


def state_dir() -> Path:
    return _xdg_dir("XDG_STATE_HOME", ".local/state", "state")


def runtime_dir() -> Path:
    override = os.environ.get("BETTERWISPR_LINUX_HOME")
    if override:
        return Path(override).expanduser() / "run"
    base = os.environ.get("XDG_RUNTIME_DIR")
    if base:
        return Path(base) / "betterwispr-linux"
    return state_dir() / "run"


def settings_path() -> Path:
    return config_dir() / "settings.json"


def vocabulary_path() -> Path:
    return config_dir() / "vocabulary.json"


def models_dir() -> Path:
    return data_dir() / "models"


def history_path() -> Path:
    return data_dir() / "history.jsonl"


@dataclass
class Settings:
    # Built-in on-device transcription is the default and the only engine
    # that needs no explicit selection paperwork, matching the upstream rules.
    engine: str = "whisper-cpp"
    model: str = "ggml-base.bin"  # multilingual base; .en models are English-only
    whisper_cpp_bin: str = ""  # empty = find whisper-cli, then main, on PATH
    faster_whisper_model: str = "base"
    api_endpoint: str = ""
    api_model: str = "whisper-1"
    api_key_env: str = "OPENAI_API_KEY"
    language: str = "auto"  # "auto" or a language code such as "en"
    cleanup: str = "light"  # "none" (trim only), "light", or "medium" (LLM polish)
    style_personal: str = "formal"  # formal | casual | veryCasual | excited
    style_work: str = "formal"
    style_email: str = "formal"
    style_other: str = "formal"
    chinese_script: str = ""  # "" (off) | "simplified" | "traditional"
    format_category: str = "other"  # Dictate-and-format category; "other" has no format rules
    polish_endpoint: str = ""  # OpenAI-compatible endpoint for Medium cleanup; empty = Medium unavailable
    polish_model: str = ""
    polish_key_env: str = "OPENAI_API_KEY"
    notes_endpoint: str = ""  # Meeting-notes/Ask endpoint; empty falls back to the polish endpoint
    notes_model: str = ""
    notes_key_env: str = ""  # empty falls back to polish_key_env
    digits: bool = True  # write spoken numbers as digits
    email_layout: bool = True  # lay out spoken "write an email to …" requests
    paste_mode: str = "auto"  # auto | clipboard | type
    keeps_copy: bool = True  # leave the transcript on the clipboard after pasting
    save_history: bool = True
    mcp_server: bool = False  # connected apps may read saved meetings (off by default)
    learn_corrections: bool = True  # learn vocabulary from edited dictations
    history_retention: str = "forever"  # forever | latest100 | threeDays | twoWeeks | threeMonths
    record_device: str = "default"
    silence_threshold: float = 0.002  # meeting chunk speech gate (RMS)
    hotkey_key: str = "KEY_RIGHTALT"

    def validate(self) -> list[str]:
        errors = []
        if self.engine not in ENGINES:
            errors.append(f"engine must be one of {', '.join(ENGINES)}")
        if self.cleanup not in CLEANUP_LEVELS:
            errors.append(f"cleanup must be one of {', '.join(CLEANUP_LEVELS)}")
        for name in ("style_personal", "style_work", "style_email", "style_other"):
            if getattr(self, name) not in TONES:
                errors.append(f"{name} must be one of {', '.join(TONES)}")
        if self.chinese_script not in CHINESE_SCRIPTS:
            choices = ", ".join(c or "(empty)" for c in CHINESE_SCRIPTS)
            errors.append(f"chinese_script must be one of {choices}")
        if self.format_category not in FORMAT_CATEGORIES:
            errors.append(f"format_category must be one of {', '.join(FORMAT_CATEGORIES)}")
        if self.paste_mode not in PASTE_MODES:
            errors.append(f"paste_mode must be one of {', '.join(PASTE_MODES)}")
        if self.history_retention not in (
            "forever", "latest100", "threeDays", "twoWeeks", "threeMonths"
        ):
            errors.append(
                "history_retention must be one of forever, latest100, "
                "threeDays, twoWeeks, threeMonths"
            )
        if self.engine == "api" and not self.api_endpoint:
            errors.append("engine 'api' needs api_endpoint set (audio is sent there)")
        if not math.isfinite(self.silence_threshold) or not (0 < self.silence_threshold <= 1):
            errors.append("silence_threshold must be a number greater than 0 and at most 1")
        return errors

    def engine_language(self) -> str | None:
        """The language code an engine receives; automatic becomes None."""
        if not self.language or self.language.lower() == "auto":
            return None
        return self.language.split("-")[0].split("_")[0].lower() or None


def load_settings(path: Path | None = None) -> Settings:
    path = path or settings_path()
    settings = Settings()
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(f"betterwispr-linux: warning: {path} is unreadable; using "
                  "default settings (the file is left untouched).", file=sys.stderr)
            return settings
        if isinstance(raw, dict):
            field_types = {f.name: f.type for f in fields(Settings)}
            for key, value in raw.items():
                kind = field_types.get(key)
                if kind in (bool, "bool"):
                    if isinstance(value, bool):
                        setattr(settings, key, value)
                    # junk-typed bools (incl. the string "true") are ignored,
                    # keeping the safe default — a hand-edited setting must
                    # never open a gate it could not open through the CLI
                elif kind in (str, "str") and isinstance(value, str):
                    setattr(settings, key, value)
                elif kind in (float, "float") and isinstance(value, (int, float)) \
                        and not isinstance(value, bool):
                    setattr(settings, key, float(value))
    return settings


def save_settings(settings: Settings, path: Path | None = None) -> Path:
    path = path or settings_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(settings), indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)
    return path


def load_vocabulary(path: Path | None = None) -> list[VocabularyEntry]:
    path = path or vocabulary_path()
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print(f"betterwispr-linux: warning: {path} is unreadable; ignoring "
              "vocabulary (the file is left untouched).", file=sys.stderr)
        return []
    entries = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and isinstance(item.get("phrase"), str):
                entries.append(
                    VocabularyEntry(
                        item["phrase"],
                        str(item.get("replacement", "")),
                        learned=item.get("learned") is True,
                    )
                )
    return entries


def save_vocabulary(entries: list[VocabularyEntry], path: Path | None = None) -> Path:
    """Atomically writes the vocabulary file (0600)."""
    path = path or vocabulary_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    payload = [
        {"phrase": e.phrase, "replacement": e.replacement, "learned": e.learned}
        for e in entries
    ]
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)
    return path


def writing_modes_path() -> Path:
    return config_dir() / "writing_modes.json"


def load_writing_modes(path: Path | None = None) -> list[WritingMode]:
    path = path or writing_modes_path()
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print(f"betterwispr-linux: warning: {path} is unreadable; ignoring "
              "writing modes (the file is left untouched).", file=sys.stderr)
        return []
    if not isinstance(raw, list):
        return []
    return [WritingMode.from_dict(item) for item in raw if isinstance(item, dict)]


def save_writing_modes(modes: list[WritingMode], path: Path | None = None) -> Path:
    """Atomically writes the writing-modes file (0600), like vocabulary."""
    path = path or writing_modes_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    payload = json.dumps([m.to_dict() for m in modes], ensure_ascii=False, indent=2)
    tmp.write_text(payload + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)
    return path
