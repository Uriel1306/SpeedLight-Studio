"""CI smoke test: faster-whisper fed numpy float32 must work while smartcut's av==16.0.1 is installed, without ever
touching faster-whisper's own PyAV decoder (the reason ASR input is decoded by ffmpeg)."""
import subprocess

import numpy as np
import pytest


def test_av_pin_and_numpy_float32_transcription(short_clip, tiny_model, monkeypatch):
    import av
    import faster_whisper
    import faster_whisper.audio as fw_audio

    assert av.__version__ == "16.0.1", "smartcut pins av==16.0.1; the ASR path must not need another"

    def boom(*a, **k):
        raise AssertionError("faster-whisper tried to decode with PyAV")

    monkeypatch.setattr(av, "open", boom)
    monkeypatch.setattr(fw_audio, "decode_audio", boom)
    pcm = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", "30", "-i", str(short_clip), "-t", "20", "-ac", "1", "-ar", "16000",
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    audio = np.frombuffer(pcm, dtype=np.float32)
    assert audio.dtype == np.float32 and len(audio) > 16000 * 15
    model = faster_whisper.WhisperModel(str(tiny_model), device="cpu", compute_type="int8", cpu_threads=2)
    segments, info = model.transcribe(audio, language="he", word_timestamps=True, vad_filter=False)
    words = [w for s in segments for w in (s.words or [])]
    assert info.language == "he" and len(words) > 0
    assert all(0 <= w.start <= w.end <= 21 for w in words)
