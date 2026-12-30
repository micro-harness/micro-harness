#!/usr/bin/env python3
"""Zero-PyTorch local ASR adapter powered by TelegramMessenger/TinyASR."""
from __future__ import annotations

import gzip
import json
import os
import platform
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from config import ConfigError, get_config
from transcribe import Segments, normalize_segments

TINYASR_RELEASE_TAG = "tinyasr-v0.1.0"
TINYASR_RELEASE_BASE = f"https://github.com/zeroharness-ai/zeroharness/releases/download/{TINYASR_RELEASE_TAG}"
HF_MODEL_BASE = "https://huggingface.co/TelegramMessenger/TinyASR/resolve/main/models"

CACHE_ROOT = Path.home() / ".cache" / "watch" / "tinyasr"
BIN_DIR = CACHE_ROOT / "bin"
MODELS_DIR = CACHE_ROOT / "models"

_SUBPROC_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def _platform_asset() -> tuple[str, str]:
    sysname = platform.system().lower()
    mach = platform.machine().lower()
    is_arm = mach in ("arm64", "aarch64")
    if sysname == "windows":
        return "tinyasr-cli-windows-x86_64.exe", "tinyasr-cli.exe"
    if sysname == "darwin":
        return ("tinyasr-cli-macos-arm64" if is_arm else "tinyasr-cli-macos-x86_64"), "tinyasr-cli"
    return "tinyasr-cli-linux-x86_64", "tinyasr-cli"


def find_tinyasr_bin(cfg: dict | None = None) -> Path | None:
    cfg = get_config(backend_override="tinyasr") if cfg is None else cfg
    configured = str(cfg.get("tinyasr_bin") or "").strip()
    if configured and Path(configured).is_file():
        return Path(configured)
    on_path = shutil.which("tinyasr-cli")
    if on_path:
        return Path(on_path)
    _, local_name = _platform_asset()
    cached = BIN_DIR / local_name
    if cached.is_file():
        return cached
    # Also check dev build inside repository if running from source
    repo_bin = Path(__file__).resolve().parents[4] / "tools" / "tinyasr-cli" / "target" / "release" / local_name
    if repo_bin.is_file():
        return repo_bin
    return None


def _download_file(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_name = tempfile.mkstemp(prefix=".dl-", dir=dest.parent)
    os.close(tmp_fd)
    tmp = Path(tmp_name)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "zeroharness-watch/1.0"})
        with urllib.request.urlopen(req, timeout=180) as resp, tmp.open("wb") as out:
            shutil.copyfileobj(resp, out, length=1024 * 256)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def ensure_tinyasr_bin(cfg: dict | None = None) -> Path:
    existing = find_tinyasr_bin(cfg)
    if existing is not None:
        return existing

    asset_name, local_name = _platform_asset()
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    dest = BIN_DIR / local_name
    url = f"{TINYASR_RELEASE_BASE}/{asset_name}"
    try:
        _download_file(url, dest)
        if os.name != "nt":
            os.chmod(dest, 0o755)
        return dest
    except Exception as dl_err:
        # Fallback: build from local repo tools/tinyasr-cli if cargo is installed
        cargo = shutil.which("cargo")
        crate_dir = Path(__file__).resolve().parents[4] / "tools" / "tinyasr-cli"
        if cargo and (crate_dir / "Cargo.toml").is_file():
            proc = subprocess.run(
                [cargo, "build", "--release"],
                cwd=str(crate_dir),
                capture_output=True,
                text=True,
                timeout=300,
                creationflags=_SUBPROC_FLAGS,
            )
            built = crate_dir / "target" / "release" / local_name
            if proc.returncode == 0 and built.is_file():
                shutil.copy2(built, dest)
                if os.name != "nt":
                    os.chmod(dest, 0o755)
                return dest
        raise SystemExit(
            f"Could not download tinyasr-cli ({url}: {dl_err}) and local cargo build unavailable."
        )


def _ensure_hf_gunzip(gz_name: str, out_name: str) -> Path:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    dest = MODELS_DIR / out_name
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    gz_path = MODELS_DIR / gz_name
    _download_file(f"{HF_MODEL_BASE}/{gz_name}", gz_path)
    tmp_fd, tmp_name = tempfile.mkstemp(prefix=".gunzip-", dir=MODELS_DIR)
    os.close(tmp_fd)
    tmp = Path(tmp_name)
    try:
        with gzip.open(gz_path, "rb") as src, tmp.open("wb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 256)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
        gz_path.unlink(missing_ok=True)
    return dest


def ensure_models(model_pack: str = "en-es-it-pt") -> tuple[Path, Path, Path]:
    pack = (model_pack or "en-es-it-pt").strip().removesuffix(".tzf.gz").removesuffix(".tzf")
    asr = _ensure_hf_gunzip(f"{pack}.tzf.gz", f"{pack}.tzf")
    vad = _ensure_hf_gunzip("silero_vad.onnx.gz", "silero_vad.onnx")
    lid = _ensure_hf_gunzip("tinylid.bin.gz", "tinylid.bin")
    return asr, vad, lid


def transcribe_audio(
    video_path: str,
    work_dir: Path,
    cfg: dict | None = None,
) -> Segments:
    cfg = dict(get_config(backend_override="tinyasr") if cfg is None else cfg)
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("ffmpeg is required for TinyASR audio extraction.")

    exe = ensure_tinyasr_bin(cfg)
    model_pack = str(cfg.get("tinyasr_model") or "en-es-it-pt")
    lang = str(cfg.get("tinyasr_lang") or "auto")
    asr_path, vad_path, lid_path = ensure_models(model_pack)

    work_dir.mkdir(parents=True, exist_ok=True)
    pcm_path = work_dir / "tinyasr_16k.pcm"
    fproc = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(Path(video_path).resolve()),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "f32le",
            "-acodec",
            "pcm_f32le",
            str(pcm_path),
        ],
        capture_output=True,
        text=True,
        timeout=180,
        creationflags=_SUBPROC_FLAGS,
    )
    if fproc.returncode != 0 or not pcm_path.is_file():
        raise SystemExit(f"TinyASR audio extraction failed: {fproc.stderr.strip()}")

    cmd = [
        str(exe),
        "--model",
        str(asr_path),
        "--vad",
        str(vad_path),
        "--lid",
        str(lid_path),
        "--lang",
        lang,
        "--pcm",
        str(pcm_path),
    ]
    tproc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        creationflags=_SUBPROC_FLAGS,
    )
    if tproc.returncode != 0:
        raise SystemExit(f"tinyasr-cli failed: {tproc.stderr.strip() or tproc.stdout.strip()}")

    segs: list[dict] = []
    for ln in tproc.stdout.splitlines():
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            obj = json.loads(ln)
            txt = str(obj.get("text") or "").strip()
            if txt:
                segs.append({"start": float(obj.get("start", 0.0)), "end": float(obj.get("end", 0.0)), "text": txt})
        except Exception:
            pass
    return normalize_segments({"segments": segs})
