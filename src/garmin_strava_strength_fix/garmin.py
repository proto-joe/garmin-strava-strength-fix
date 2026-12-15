"""Fetch the original FIT file and the edited exercise sets from Garmin Connect.

Uses the unofficial Garmin Connect endpoints through the `garminconnect`
library. Credentials are never written to disk by this tool: the email comes
from the GARMIN_EMAIL environment variable (or a prompt), the password is read
with a hidden prompt unless GARMIN_PASSWORD is set, and the login session is
cached by `garminconnect` in your home directory
(default `~/.garmin-strava-strength-fix/garmin_tokens`).
"""

from __future__ import annotations

import getpass
import io
import json
import os
import sys
import zipfile
from pathlib import Path

DEFAULT_TOKENSTORE = Path.home() / ".garmin-strava-strength-fix" / "garmin_tokens"


def tokenstore_path() -> Path:
    return Path(os.environ.get("GARMIN_TOKENSTORE", str(DEFAULT_TOKENSTORE))).expanduser()


def login():
    try:
        from garminconnect import Garmin
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("garminconnect is not installed. Run: pip install garminconnect") from exc

    store = tokenstore_path()
    store.parent.mkdir(parents=True, exist_ok=True)

    def prompt_mfa() -> str:
        return input("Garmin MFA / verification code: ").strip()

    # Try the cached session first so no password is needed after the first login.
    if store.exists():
        client = Garmin(prompt_mfa=prompt_mfa)
        try:
            client.login(str(store))
            return client
        except Exception:
            print("Cached Garmin session expired; logging in again.", file=sys.stderr)

    email = os.environ.get("GARMIN_EMAIL") or input("Garmin email: ").strip()
    password = os.environ.get("GARMIN_PASSWORD") or getpass.getpass("Garmin password: ")
    client = Garmin(email, password, prompt_mfa=prompt_mfa)
    client.login(str(store))
    try:
        os.chmod(store, 0o700)
    except OSError:
        pass
    return client


def extract_fit(data: bytes) -> bytes:
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".fit")]
            if not names:
                raise RuntimeError("Garmin download contained no .fit file")
            return zf.read(names[0])
    return data


def fetch(activity_id: str, out_dir: str | Path) -> dict[str, Path]:
    """Download original.fit, sets.json and activity.json for one activity."""
    from garminconnect import Garmin

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    client = login()

    raw = client.download_activity(str(activity_id), dl_fmt=Garmin.ActivityDownloadFormat.ORIGINAL)
    fit_path = out / "original.fit"
    fit_path.write_bytes(extract_fit(raw))

    sets = client.get_activity_exercise_sets(str(activity_id))
    sets_path = out / "sets.json"
    sets_path.write_text(json.dumps(sets, indent=2), encoding="utf-8")

    activity = client.get_activity(str(activity_id))
    info = {
        "activityName": activity.get("activityName"),
        "description": activity.get("description"),
        "startTimeLocal": (activity.get("summaryDTO") or {}).get("startTimeLocal"),
    }
    info_path = out / "activity.json"
    info_path.write_text(json.dumps(info, indent=2), encoding="utf-8")

    n_sets = len(sets.get("exerciseSets") or []) if isinstance(sets, dict) else 0
    print(f"original FIT : {fit_path}")
    print(f"edited sets  : {sets_path} ({n_sets} sets)")
    print(f"title        : {info['activityName']}")
    print(f"description  : saved in {info_path}")
    return {"fit": fit_path, "sets": sets_path, "activity": info_path}
