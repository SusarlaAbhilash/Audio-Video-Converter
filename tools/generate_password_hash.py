"""Interactively create the owner password hash. Pipe straight into Secret Manager:
python tools/generate_password_hash.py | gcloud secrets versions add studiovoice-admin-password-hash --data-file=-"""
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studiovoice.api.auth import hash_password  # noqa: E402

a = getpass.getpass("New owner password (12+ characters): ", stream=sys.stderr)
if len(a) < 12:
    sys.exit("Use at least 12 characters.")
if a != getpass.getpass("Repeat it: ", stream=sys.stderr):
    sys.exit("The passwords do not match.")
sys.stdout.write(hash_password(a))
