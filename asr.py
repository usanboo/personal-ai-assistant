#!/usr/bin/env python3
"""Voice → text locally: NVIDIA Parakeet TDT 0.6B v3 (int8, ONNX, CPU).

  .venv-asr/bin/python asr.py FILE [FILE ...]

Prints JSON: {"text": "...", "audio_sec": 12.3, "asr_sec": 2.1}
(for several files — one JSON line per file). The audio is never sent anywhere.
Languages: 25 European ones (German, Russian, English, Ukrainian...), the language
is detected automatically. Long recordings are split at pauses (Silero VAD).
"""
import json
import os
import subprocess
import sys
import time

# the model is already in ~/.cache/huggingface — don't go online for every voice message
# (first download: HF_HUB_OFFLINE=0 .venv-asr/bin/python asr.py FILE)
os.environ.setdefault("HF_HUB_OFFLINE", "1")

import numpy as np  # noqa: E402
import onnx_asr  # noqa: E402
import onnxruntime as ort  # noqa: E402

MODEL = "nemo-parakeet-tdt-0.6b-v3"
SR = 16000
VAD_FROM_SEC = 25  # shorter — in one piece, longer — in chunks split at pauses
MAX_SEC = 30 * 60  # nothing longer than half an hour is transcribed


def decode(path):
    """Any format (ogg/opus, m4a, mp3, mp4...) → float32 mono 16 kHz."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-t", str(MAX_SEC),
         "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
        capture_output=True, check=True, timeout=300).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


_model = _vad_model = None


def transcribe(path):
    global _model, _vad_model
    wav = decode(path)
    sec = len(wav) / SR
    t0 = time.monotonic()
    if _model is None:
        # without the onnxruntime memory arena: ~1.1 GB instead of ~2.1 GB (on an 8 GB laptop), same speed
        so = ort.SessionOptions()
        so.enable_cpu_mem_arena = False
        _model = onnx_asr.load_model(MODEL, quantization="int8", sess_options=so)
    if sec <= VAD_FROM_SEC:
        text = _model.recognize(wav, sample_rate=SR)
    else:
        if _vad_model is None:
            _vad_model = _model.with_vad(onnx_asr.load_vad("silero"))
        text = " ".join(s.text.strip() for s in _vad_model.recognize(wav, sample_rate=SR)
                        if s.text.strip())
    return {"text": text.strip(), "audio_sec": round(sec, 1),
            "asr_sec": round(time.monotonic() - t0, 1)}


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    for p in sys.argv[1:]:
        try:
            out = transcribe(p)
        except Exception as e:  # noqa: BLE001
            out = {"error": f"{type(e).__name__}: {e}"}
        print(json.dumps(out, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
