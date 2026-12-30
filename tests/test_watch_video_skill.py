# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_watch_video_skill.py - Verify bundled watch skill discovery and local A/V extraction.

from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import sys

import pytest

from harness.core.runtime import Runtime


def _find_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    if os.name == "nt":
        winget_root = pathlib.Path.home() / "AppData/Local/Microsoft/WinGet/Packages"
        if winget_root.is_dir():
            for cand in winget_root.rglob("ffmpeg.exe"):
                return str(cand)
    return ""


def test_builtin_watch_skill_is_discovered_by_runtime(tmp_path: pathlib.Path) -> None:
    rt = Runtime(storage=tmp_path / "storage", workspace_root=tmp_path)
    reg = rt.get_skill_registry()
    meta = reg.get("watch")
    assert meta is not None
    assert meta.path.name == "SKILL.md"
    assert (meta.path.parent / "scripts" / "watch.py").is_file()
    assert (meta.path.parent / "scripts" / "setup.py").is_file()


def test_bundled_watch_script_local_mp4_with_srt(tmp_path: pathlib.Path) -> None:
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg not installed")

    watch_py = pathlib.Path(__file__).resolve().parents[1] / "src" / "harness" / "builtin_skills" / "watch" / "scripts" / "watch.py"
    assert watch_py.is_file()

    vid = tmp_path / "demo.mp4"
    srt = tmp_path / "demo.srt"
    srt.write_text(
        "1\n00:00:00,000 --> 00:00:02,500\nOpening the dashboard.\n\n"
        "2\n00:00:03,000 --> 00:00:05,800\nRunning the final tests.\n",
        encoding="utf-8",
    )

    gen_cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc=duration=6:size=640x360:rate=10",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=6",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(vid),
    ]
    gproc = subprocess.run(gen_cmd, capture_output=True, text=True, timeout=60)
    assert gproc.returncode == 0, gproc.stderr

    env = dict(os.environ)
    ffmpeg_dir = str(pathlib.Path(ffmpeg).parent)
    env["PATH"] = ffmpeg_dir + os.pathsep + env.get("PATH", "")

    out_dir = tmp_path / "out_watch"
    out_dir.mkdir(parents=True, exist_ok=True)
    rproc = subprocess.run(
        [
            sys.executable,
            str(watch_py),
            str(vid),
            "--engine",
            "local",
            "--detail",
            "efficient",
            "--no-whisper",
            "--out-dir",
            str(out_dir),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert rproc.returncode == 0, rproc.stderr
    assert "# watch: video report" in rproc.stdout
    assert "sheet_01.jpg" in rproc.stdout
    run_sub = next(out_dir.iterdir())
    assert (run_sub / "sheets" / "sheet_01.jpg").is_file()
    assert (run_sub / "frames" / "frame_0001.jpg").is_file()


def test_tinyasr_backend_config_and_transcription(tmp_path: pathlib.Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg not installed")

    scripts_dir = pathlib.Path(__file__).resolve().parents[1] / "src" / "harness" / "builtin_skills" / "watch" / "scripts"
    sys.path.insert(0, str(scripts_dir))
    try:
        import config as watch_cfg  # type: ignore[import-not-found]
        import local_tinyasr  # type: ignore[import-not-found]
        import whisper as watch_whisper  # type: ignore[import-not-found]

        cfg = watch_cfg.get_config(backend_override="tinyasr")
        assert cfg["whisper_backend"] == "tinyasr"
        assert cfg["tinyasr_model"] == "en-es-it-pt"

        # Generate tiny 2s wav/mp4
        vid = tmp_path / "tone.mp4"
        gproc = subprocess.run(
            [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-f", "lavfi", "-i", "color=c=black:s=160x120:d=2", "-shortest", str(vid)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert gproc.returncode == 0, gproc.stderr

        fake_bin = tmp_path / ("tinyasr-cli.exe" if os.name == "nt" else "tinyasr-cli")
        fake_bin.write_text("stub", encoding="utf-8")
        fake_asr = tmp_path / "en-es-it-pt.tzf"
        fake_vad = tmp_path / "silero_vad.onnx"
        fake_lid = tmp_path / "tinylid.bin"
        for f in (fake_asr, fake_vad, fake_lid):
            f.write_bytes(b"stub")

        monkeypatch.setenv("PATH", str(pathlib.Path(ffmpeg).parent) + os.pathsep + os.environ.get("PATH", ""))
        monkeypatch.setattr(local_tinyasr, "ensure_tinyasr_bin", lambda _cfg=None: fake_bin)
        monkeypatch.setattr(local_tinyasr, "ensure_models", lambda _pack="en-es-it-pt": (fake_asr, fake_vad, fake_lid))

        real_run = subprocess.run

        def _fake_run(cmd, *args, **kwargs):  # type: ignore[no-untyped-def]
            if str(cmd[0]) == str(fake_bin):
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=0,
                    stdout='{"start":0.10,"end":1.40,"lang":"en","text":"Hello from TinyASR."}\n',
                    stderr="",
                )
            return real_run(cmd, *args, **kwargs)

        monkeypatch.setattr(local_tinyasr.subprocess, "run", _fake_run)
        segs, used = watch_whisper.transcribe_video(str(vid), tmp_path / "audio.mp3", backend="tinyasr")
        assert used == "tinyasr"
        assert len(segs) == 1
        assert segs[0]["text"] == "Hello from TinyASR."
    finally:
        if str(scripts_dir) in sys.path:
            sys.path.remove(str(scripts_dir))
