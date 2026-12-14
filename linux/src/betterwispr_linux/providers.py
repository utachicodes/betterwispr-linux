"""Speech providers. Same contract shape as the macOS SpeechProvider:
prepare(download=False) must never download; only an explicit download
action may use the network; selecting an API engine is the explicit act
that authorizes sending audio there. No engine ever falls back to another.

Local engines on Linux v1:
- whisper-cpp: the whisper.cpp command line (whisper-cli, or main on older
  builds), reading its .txt output.
- faster-whisper: optional Python package; imported lazily, with install
  instructions instead of a silent fallback when it is missing.
- api: any OpenAI-compatible /audio/transcriptions endpoint the user
  configured. The key comes from an environment variable, never the
  settings file.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Protocol

from .config import Settings, models_dir

MODEL_CATALOG: dict[str, str] = {
    # name -> size note shown by list-models (approximate; whisper.cpp README
    # memory table: tiny 75 MiB, base 142 MiB, small 466 MiB, medium 1.5 GiB)
    "tiny.en": "~75 MB",
    "base": "~142 MB",
    "base.en": "~142 MB",
    "small.en": "~466 MB",
    "medium.en": "~1.5 GB",
    "large-v3-turbo": "~1.6 GB",
}
_MODEL_URL = "https://huggingface.co/ggbml-org/whisper.cpp/resolve/main/ggml-{name}.bin"


class SpeechError(Exception):
    """User-actionable transcription failure."""


class ModelNotInstalled(SpeechError):
    def __init__(self, model: str):
        super().__init__(
            f"Model {model} is not installed. Run: betterwispr-linux download-model {model}"
        )
        self.model = model


class SpeechProvider(Protocol):
    def prepare(self, download: bool = False) -> None: ...
    def transcribe(
        self, audio_path: Path, language: str | None, vocabulary: list[str]
    ) -> str: ...


def _engine_language(language: str | None) -> str:
    return language or "auto"


class WhisperCppProvider:
    name = "whisper-cpp"

    def __init__(
        self,
        settings: Settings,
        runner=subprocess.run,
        which=shutil.which,
        models: Path | None = None,
    ):
        self.settings = settings
        self._run = runner
        self._which = which
        self._models = models or models_dir()

    def binary(self) -> str | None:
        configured = self.settings.whisper_cpp_bin
        if configured:
            return configured if Path(configured).is_absolute() or self._which(configured) else None
        return self._which("whisper-cli") or self._which("main")

    def model_path(self) -> Path:
        model = self.settings.model
        candidate = Path(model).expanduser()
        if candidate.is_absolute() or "/" in model:
            return candidate
        return self._models / model

    def model_name(self) -> str:
        path = self.model_path()
        name = path.name
        return name[5:-4] if name.startswith("ggml-") and name.endswith(".bin") else path.stem

    def prepare(self, download: bool = False) -> None:
        # download is accepted for contract parity and deliberately ignored:
        # loading an installed model must never touch the network.
        if self.binary() is None:
            raise SpeechError(
                "whisper.cpp was not found. Install whisper-cli (see linux/README.md) "
                "or set engine to faster-whisper."
            )
        if not self.model_path().is_file():
            raise ModelNotInstalled(self.model_path().name)

    def build_command(self, audio_path: Path, language: str | None, vocabulary: list[str],
                      output_prefix: Path) -> list[str]:
        command = [
            self.binary() or "whisper-cli",
            "-m", str(self.model_path()),
            "-f", str(audio_path),
            "-l", _engine_language(language),
            # Long forms: whisper.cpp issue #2926 reports short -otxt
            # sometimes producing no file. The output file is verified below.
            "--no-timestamps", "--output-txt", "-of", str(output_prefix),
        ]
        if vocabulary:
            command += ["-p", ", ".join(vocabulary)]
        return command

    def transcribe(
        self, audio_path: Path, language: str | None, vocabulary: list[str]
    ) -> str:
        self.prepare()
        with tempfile.TemporaryDirectory(prefix="betterwispr-") as tmp:
            prefix = Path(tmp) / "transcript"
            command = self.build_command(audio_path, language, vocabulary, prefix)
            result = self._run(command, capture_output=True, text=True)
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or "").strip().splitlines()
                raise SpeechError(
                    "whisper.cpp failed" + (f": {detail[-1]}" if detail else "")
                )
            output = prefix.with_suffix(".txt")
            if not output.is_file():
                raise SpeechError("whisper.cpp produced no transcript file.")
            return output.read_text(encoding="utf-8").strip()


class FasterWhisperProvider:
    name = "faster-whisper"

    def __init__(self, settings: Settings):
        self.settings = settings
        self._model = None

    def _load(self):
        if self._model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise SpeechError(
                    "faster-whisper is not installed. Run: pip install faster-whisper "
                    "(its first use downloads the model named in settings)."
                ) from exc
            self._model = WhisperModel(
                self.settings.faster_whisper_model, device="cpu", compute_type="int8"
            )
        return self._model

    def prepare(self, download: bool = False) -> None:
        if download:
            self._load()  # the one explicit-download path for this engine
        else:
            try:
                import faster_whisper  # noqa: F401
            except ImportError as exc:
                raise SpeechError(
                    "faster-whisper is not installed. Run: pip install faster-whisper"
                ) from exc

    def transcribe(
        self, audio_path: Path, language: str | None, vocabulary: list[str]
    ) -> str:
        model = self._load()
        segments, _info = model.transcribe(
            str(audio_path), language=language, beam_size=1, vad_filter=False
        )
        return " ".join(seg.text.strip() for seg in segments).strip()


class ApiSpeechProvider:
    """OpenAI-compatible transcription endpoint. Explicit selection only."""

    name = "api"

    def __init__(self, settings: Settings, opener=urllib.request.urlopen):
        self.settings = settings
        self._open = opener

    def prepare(self, download: bool = False) -> None:
        if not self.settings.api_endpoint:
            raise SpeechError("No API endpoint configured. Set api_endpoint in settings.")
        if not os.environ.get(self.settings.api_key_env):
            raise SpeechError(
                f"Environment variable {self.settings.api_key_env} is not set. "
                "The API key is read from the environment, never stored in settings."
            )

    def transcribe(
        self, audio_path: Path, language: str | None, vocabulary: list[str]
    ) -> str:
        self.prepare()
        boundary = "betterwispr-" + uuid.uuid4().hex
        file_bytes = audio_path.read_bytes()
        parts = []
        fields = {"model": self.settings.api_model}
        if language:
            fields["language"] = language
        for key, value in fields.items():
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; "
                f'name="{key}"\r\n\r\n{value}\r\n'.encode()
            )
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="file"; filename="{audio_path.name}"\r\n'
            "Content-Type: audio/wav\r\n\r\n".encode()
            + file_bytes + b"\r\n"
        )
        parts.append(f"--{boundary}--\r\n".encode())
        request = urllib.request.Request(
            self.settings.api_endpoint,
            data=b"".join(parts),
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Authorization": f"Bearer {os.environ[self.settings.api_key_env]}",
            },
            method="POST",
        )
        try:
            with self._open(request, timeout=300) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise SpeechError(f"API transcription failed: {exc.reason}") from exc
        text = payload.get("text") if isinstance(payload, dict) else None
        if not isinstance(text, str):
            raise SpeechError("API transcription returned no text.")
        return text.strip()


def make_provider(settings: Settings) -> SpeechProvider:
    if settings.engine == "whisper-cpp":
        return WhisperCppProvider(settings)
    if settings.engine == "faster-whisper":
        return FasterWhisperProvider(settings)
    if settings.engine == "api":
        return ApiSpeechProvider(settings)
    raise SpeechError(
        f"Unknown engine {settings.engine!r}. Choose whisper-cpp, faster-whisper or api."
    )


def download_model(name: str, destination: Path | None = None, opener=urllib.request.urlopen) -> Path:
    """The explicit model download. The only network action for local engines."""
    if name not in MODEL_CATALOG:
        raise SpeechError(
            f"Unknown model {name!r}. Run: betterwispr-linux list-models"
        )
    target_dir = destination or models_dir()
    target_dir.mkdir(parents=True, exist_ok=True, mode=0o755)
    target = target_dir / f"ggml-{name}.bin"
    url = _MODEL_URL.format(name=name)
    with opener(url, timeout=600) as response, open(target, "wb") as handle:
        shutil.copyfileobj(response, handle, length=1024 * 256)
    return target
