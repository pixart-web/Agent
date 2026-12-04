"""Kiko decodes audio itself (faster-whisper's decoder breaks with PyAV 19)."""

import math
import struct
import wave

import pytest

from app.autonomy.common import AutopilotConflict
from app.ecosystem.speech import decode_audio


def test_decode_audio_resamples_to_mono_16k(tmp_path) -> None:
    pytest.importorskip("av")
    path = tmp_path / "tone.wav"
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(44100)
        frames = b"".join(
            struct.pack("<hh", value, value)
            for value in (int(8000 * math.sin(i / 10)) for i in range(44100))
        )
        out.writeframes(frames)
    samples = decode_audio(path)
    assert samples.dtype.name == "float32"
    assert abs(len(samples) - 16000) < 400
    assert 0.1 < float(abs(samples).max()) <= 1.0


def test_decode_audio_rejects_garbage(tmp_path) -> None:
    pytest.importorskip("av")
    path = tmp_path / "bad.m4a"
    path.write_bytes(b"not audio at all")
    with pytest.raises(AutopilotConflict):
        decode_audio(path)
