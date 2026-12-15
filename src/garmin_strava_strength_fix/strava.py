"""Optional upload of a rebuilt FIT file through Strava's official upload API.

Needs an access token with the `activity:write` scope from your own Strava API
application (https://www.strava.com/settings/api), passed in the
STRAVA_ACCESS_TOKEN environment variable. The manual web upload at
https://www.strava.com/upload/select works just as well and needs no API app.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

UPLOAD_URL = "https://www.strava.com/api/v3/uploads"


def _request(url: str, token: str, data: bytes | None = None, content_type: str | None = None) -> dict:
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET")
    req.add_header("Authorization", f"Bearer {token}")
    if content_type:
        req.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise SystemExit(f"Strava API error {e.code}: {body}") from e


def _multipart(fields: dict[str, str], file_field: str, filename: str, content: bytes) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8")
        )
    parts.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; '
            f'filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'
        ).encode("utf-8")
        + content
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def upload(fit: str | Path, name: str | None, description: str | None, wait: bool = True) -> dict:
    token = os.environ.get("STRAVA_ACCESS_TOKEN")
    if not token:
        raise SystemExit("Set STRAVA_ACCESS_TOKEN (scope activity:write) to use the Strava upload API.")
    fit = Path(fit)
    fields = {"data_type": "fit", "sport_type": "WeightTraining", "external_id": f"{fit.stem}-{uuid.uuid4().hex[:8]}.fit"}
    if name:
        fields["name"] = name
    if description:
        fields["description"] = description
    body, ctype = _multipart(fields, "file", fit.name, fit.read_bytes())
    result = _request(UPLOAD_URL, token, body, ctype)
    upload_id = result.get("id_str") or result.get("id")
    print(f"upload id {upload_id}: {result.get('status')}")
    if wait and upload_id and not result.get("activity_id"):
        for _ in range(20):
            time.sleep(3)
            result = _request(f"{UPLOAD_URL}/{upload_id}", token)
            if result.get("error"):
                raise SystemExit(f"Strava rejected the upload: {result['error']}")
            if result.get("activity_id"):
                break
    if result.get("activity_id"):
        print(f"Strava activity: https://www.strava.com/activities/{result['activity_id']}")
    else:
        print(f"Still processing: {result.get('status')}")
    return result
