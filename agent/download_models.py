"""Downloads the models the observer runs on this machine (about 520 MB, only once)."""

from __future__ import annotations

import hashlib
import shutil
import tarfile
from pathlib import Path
from typing import IO
from urllib.request import urlopen

MODELS = Path(__file__).parent / "models"
SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
MEDIAPIPE = "https://storage.googleapis.com/mediapipe-models"
SPEECH = "sherpa-onnx-nemo-parakeet-tdt-0.6b-ultra-int8"

CHECKSUMS = {
    "silero_vad.onnx": "6b99cbfd39246b6706f98ec13c7c50c6b299181f2474fa05cbc8046acc274396",
    "voice_match.onnx": "00eddc01af58afef93d870df1138e41711619b4b7c1c505b48106ee003daa833",
    "face_landmarker.task": "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
    "speech/encoder.int8.onnx": "4a82f9c0025578504b7fc65f9bcc1946a7107a53606d80229bb9fd010c704e8a",
    "speech/encoder.int8.weights": "1538e6cb15012adfff8f2f3cebfd810cc4c7d78800d1112cbfb01be6d27c76ea",
    "speech/decoder.int8.onnx": "1fab98fe6c12aded87d2da66272cc9e148d0a0044ce3850a12fe56302ec4a922",
    "speech/joiner.int8.onnx": "8a71aaccfdba3d451775507a889afd2257d2e754463fd81095a8c8f290f924c2",
    "speech/tokens.txt": "d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d",
    "speech/bpe.vocab": "41d5e71b3591642eff088151efd7acd4e750124cc0054c8ba9fa3245187a4804",
}
SINGLE_FILES = {
    "silero_vad.onnx": f"{SHERPA}/asr-models/silero_vad_v5.onnx",
    "voice_match.onnx": f"{SHERPA}/speaker-recongition-models/wespeaker_en_voxceleb_CAM++.onnx",
    "face_landmarker.task": f"{MEDIAPIPE}/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
}
ROOM_NEEDED = 1_000_000_000


def download(url: str) -> IO[bytes]:
    print(f"Downloading {url.rsplit('/', 1)[1]}", flush=True)
    return urlopen(url, timeout=60)


def save(name: str, source: IO[bytes]) -> None:
    """Keeps a file only if it is exactly the one these checks were tested with."""
    target = MODELS / name
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    with part.open("wb") as file:
        shutil.copyfileobj(source, file, 1 << 20)
    with part.open("rb") as file:
        found = hashlib.file_digest(file, "sha256").hexdigest()
    if found != CHECKSUMS[name]:
        part.unlink()
        raise SystemExit(f"{name} is not the expected file. Run this again, or check the download link.")
    part.replace(target)


def main() -> None:
    missing = [name for name in CHECKSUMS if not (MODELS / name).exists()]
    if not missing:
        return
    MODELS.mkdir(exist_ok=True)
    if shutil.disk_usage(MODELS).free < ROOM_NEEDED:
        raise SystemExit("Free up at least 1 GB of disk space first. The models need about 700 MB.")
    for name, url in SINGLE_FILES.items():
        if name in missing:
            with download(url) as response:
                save(name, response)
    packed = {f"{SPEECH}/{Path(name).name}": name for name in missing if name.startswith("speech/")}
    if packed:
        # Unpacked while it downloads, so the archive itself never takes up disk space.
        with download(f"{SHERPA}/asr-models/{SPEECH}.tar.bz2") as response:
            with tarfile.open(fileobj=response, mode="r|bz2") as archive:
                for member in archive:
                    if member.name.removeprefix("./") in packed:
                        save(packed[member.name.removeprefix("./")], archive.extractfile(member))


if __name__ == "__main__":
    main()
