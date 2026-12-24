"""Download the open voice model (Kokoro-82M v1.0, Apache-2.0, ~340 MB) with checksum verification."""
import hashlib
import os
import sys
import tarfile
import urllib.request
from pathlib import Path

URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-multi-lang-v1_0.tar.bz2"
SHA256 = "60703707bc05ccd48d60e1eb723f38b07d6e474795a0b6a588d7220400e0f7a4"
dest = Path(os.environ.get("STUDIOVOICE_MODEL_DIR", Path(__file__).resolve().parents[1] / "models")); dest.mkdir(parents=True, exist_ok=True)
if (dest / "kokoro-multi-lang-v1_0/model.onnx").exists():
    sys.exit(print("Kokoro is already installed."))
tmp = dest / "kokoro.tar.bz2"
print("Downloading", URL); urllib.request.urlretrieve(URL, tmp)
h = hashlib.sha256()
with open(tmp, "rb") as fh:
    while b := fh.read(1 << 20):
        h.update(b)
if h.hexdigest() != SHA256:
    tmp.unlink(); sys.exit("Checksum mismatch: refusing to install the download.")
with tarfile.open(tmp) as t:
    t.extractall(dest, members=[m for m in t if any(m.name.endswith(x) for x in ("model.onnx", "voices.bin", "tokens.txt", "LICENSE"))], filter="data")
tmp.unlink(); print("Installed to", dest)
