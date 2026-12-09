#!/usr/bin/env python3
"""Голосовое → текст локально: NVIDIA Parakeet TDT 0.6B v3 (int8, ONNX, CPU).

  .venv-asr/bin/python asr.py FILE [FILE ...]

Печатает JSON: {"text": "...", "audio_sec": 12.3, "asr_sec": 2.1}
(для нескольких файлов — по строке JSON на файл). Звук никуда не отправляется.
Языки: 25 европейских (немецкий, русский, английский, украинский...), язык
определяется сам. Длинные записи режутся по паузам (Silero VAD).
"""
import json
import os
import subprocess
import sys
import time

# модель уже в ~/.cache/huggingface — не ходим в сеть на каждом голосовом
# (первичная загрузка: HF_HUB_OFFLINE=0 .venv-asr/bin/python asr.py FILE)
os.environ.setdefault("HF_HUB_OFFLINE", "1")

import numpy as np  # noqa: E402
import onnx_asr  # noqa: E402
import onnxruntime as ort  # noqa: E402

MODEL = "nemo-parakeet-tdt-0.6b-v3"
SR = 16000
VAD_FROM_SEC = 25  # короче — целиком, длиннее — кусками по паузам
MAX_SEC = 30 * 60  # больше получаса не распознаём


def decode(path):
    """Любой формат (ogg/opus, m4a, mp3, mp4...) → float32 моно 16 кГц."""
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
        # без пула памяти onnxruntime: ~1.1 ГБ вместо ~2.1 ГБ (на ноуте 8 ГБ), скорость та же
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
