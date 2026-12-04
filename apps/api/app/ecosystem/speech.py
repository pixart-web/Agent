"""Local speech-to-text (faster-whisper) for meeting minutes and voice commands. Audio never
leaves the computer. The model is downloaded once into SPEECH_MODEL_DIR."""

import logging
import threading
from pathlib import Path

from app.autonomy.common import AutopilotConflict
from app.core.config import get_settings

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_model = None
MAX_AUDIO_BYTES = 200 * 1024 * 1024


class SpeechUnavailable(AutopilotConflict):
    pass


def _load():
    global _model
    with _lock:
        if _model is None:
            settings = get_settings()
            if not settings.speech_enabled:
                raise SpeechUnavailable("Local transcription is disabled on this installation")
            try:
                from faster_whisper import WhisperModel  # noqa: PLC0415
            except ImportError as error:
                raise SpeechUnavailable(
                    "Local transcription is not installed (pip install 'agent-api[speech]')"
                ) from error
            folder = Path(settings.speech_model_dir).expanduser()
            folder.mkdir(parents=True, exist_ok=True)
            _model = WhisperModel(
                settings.speech_model, device="cpu", compute_type="int8", download_root=str(folder)
            )
    return _model


def decode_audio(path: Path, rate: int = 16000):
    """Decode any audio file to mono float32 samples at `rate`.

    faster-whisper's own decoder passes an option that PyAV 19 removed, so Kiko decodes the
    audio itself and gives Whisper the samples."""
    import av  # noqa: PLC0415
    import numpy as np  # noqa: PLC0415

    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=rate)
    chunks = []
    try:
        with av.open(str(path), mode="r") as container:
            for frame in container.decode(audio=0):
                for out in resampler.resample(frame):
                    chunks.append(out.to_ndarray().reshape(-1))
            for out in resampler.resample(None):
                chunks.append(out.to_ndarray().reshape(-1))
    except (av.error.FFmpegError, ValueError) as error:
        raise AutopilotConflict("The audio file could not be read") from error
    if not chunks:
        raise AutopilotConflict("The audio file could not be read")
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def transcribe(path: Path, language: str = "pt") -> tuple[str, int]:
    """Return (text, duration in seconds)."""
    model = _load()
    segments, info = model.transcribe(
        decode_audio(path), language=language or None, vad_filter=True, beam_size=1
    )
    text = " ".join(segment.text.strip() for segment in segments).strip()
    return text, int(getattr(info, "duration", 0) or 0)


# Tests replace this with a fake.
TRANSCRIBER = transcribe
