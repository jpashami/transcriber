"""Transcribe a recording on this computer. Nothing is uploaded.

Usage:
    transcribe.cmd "C:\\path\\recording.ogg"                    language detected
    transcribe.cmd "C:\\path\\recording.ogg" --lang fa          Persian
    transcribe.cmd "C:\\path\\recording.ogg" --lang fa --english  Persian text plus a rough English version

Writes <recording>.<language>.txt (and .en.txt) beside the recording, with a time on every line.
Works with ogg, mp3, m4a, wav, mp4 and most other audio or video files.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"  # the model is already here: never go online
MODEL = Path(__file__).parent / "model"


def clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"


def load_audio(src: Path):
    """Decode any audio or video file to 16 kHz mono samples with the bundled ffmpeg."""
    import imageio_ffmpeg
    import numpy as np

    r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-i", str(src), "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                       capture_output=True)
    if r.returncode or not r.stdout:
        raise SystemExit(f"Could not read the audio in {src}: {r.stderr.decode(errors='replace')[:300]}")
    return np.frombuffer(r.stdout, np.float32)


def load_model():
    """Load the speech model from this folder. Takes up to a minute."""
    if not (MODEL / "model.bin").is_file():
        raise SystemExit(f"Speech model not found in {MODEL}")
    from faster_whisper import WhisperModel

    return WhisperModel(str(MODEL), device="cpu", compute_type="int8", cpu_threads=max(4, (os.cpu_count() or 8) - 4))


def listen(model, audio, lang: str | None, task: str, words: str | None):
    """Return (language, iterator of {t, e, text, unsure}). Lines arrive one by one as they are recognised."""
    segments, info = model.transcribe(audio, language=lang, task=task, beam_size=5, vad_filter=True,
                                      condition_on_previous_text=False, initial_prompt=words)
    return info.language, ({"t": round(s.start, 2), "e": round(s.end, 2), "text": s.text.strip(), "unsure": s.avg_logprob < -0.8}
                           for s in segments)


def as_text(line: dict) -> str:
    return f"[{clock(line['t'])}] {line['text']}{'  [unclear]' if line['unsure'] else ''}"


def run(model, audio, lang: str | None, task: str, words: str | None) -> tuple[str, list[str]]:
    language, found = listen(model, audio, lang, task, words)
    lines = []
    for line in found:
        lines.append(as_text(line))
        print(lines[-1], flush=True)
    return language, lines


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Transcribe a recording on this computer.")
    ap.add_argument("file", type=Path)
    ap.add_argument("--lang", help="language code, e.g. fa, en, ar, fr (default: detect)")
    ap.add_argument("--english", action="store_true", help="also write a rough English version")
    ap.add_argument("--words", help="names and terms to expect, e.g. \"Trucision, Amir, calibration\"")
    a = ap.parse_args()
    if not a.file.is_file():
        raise SystemExit(f"File not found: {a.file}")
    audio = load_audio(a.file)
    print("Loading the model...", flush=True)
    model = load_model()
    lang, lines = run(model, audio, a.lang, "transcribe", a.words)
    out = a.file.with_name(f"{a.file.stem}.{lang}.txt")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nSaved: {out}")
    if a.english and lang != "en":
        _, lines = run(model, audio, lang, "translate", None)
        out = a.file.with_name(f"{a.file.stem}.en.txt")
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nSaved: {out}")


if __name__ == "__main__":
    main()
