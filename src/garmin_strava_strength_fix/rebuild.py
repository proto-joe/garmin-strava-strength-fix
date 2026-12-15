"""Rebuild a Garmin strength FIT file with the exercise sets edited in Garmin Connect.

Garmin Connect edits (exercise names, set splits, reps, weights) are stored by
Garmin separately from the FIT file the watch recorded. The file Garmin exports,
and the file Garmin pushes to Strava, still contains only the watch's original
sets. This module copies every non-set record of the original file byte for byte
(heart rate, calories, timers, device info, ...) and replaces the whole list of
`set` messages with the edited `exerciseSets` from Garmin Connect.

Usage as a script::

    python -m garmin_strava_strength_fix.rebuild original.fit sets.json rebuilt.fit
"""

from __future__ import annotations

import datetime as _dt
import json
import struct
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from garmin_fit_sdk import Decoder, Encoder, Profile, Stream
from garmin_fit_sdk.util import convert_datetime_to_timestamp

SET_MESG = 225
TIME_IN_ZONE_MESG = 216

_CRC_TABLE = [
    0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
    0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400,
]


def crc16(data: bytes, crc: int = 0) -> int:
    for x in data:
        t = _CRC_TABLE[crc & 0xF]
        crc = (crc >> 4) & 0x0FFF
        crc = crc ^ t ^ _CRC_TABLE[x & 0xF]
        t = _CRC_TABLE[crc & 0xF]
        crc = (crc >> 4) & 0x0FFF
        crc = crc ^ t ^ _CRC_TABLE[(x >> 4) & 0xF]
    return crc


@dataclass
class _Record:
    start: int
    end: int
    is_def: bool
    global_num: int
    fields: list = field(default_factory=list)
    little_endian: bool = True


def _walk(buf: bytes) -> list[_Record]:
    """List every record in a single-file FIT buffer (header, definitions, data)."""
    header_size = buf[0]
    if len(buf) < header_size + 2 or buf[8:12] != b".FIT":
        raise ValueError("not a FIT file")
    data_size = struct.unpack_from("<I", buf, 4)[0]
    pos = header_size
    end = header_size + data_size
    if end + 2 > len(buf):
        raise ValueError("truncated FIT file")
    if end + 2 < len(buf):
        raise ValueError("chained FIT files are not supported")
    defs: dict[int, dict] = {}
    out: list[_Record] = []
    while pos < end:
        start = pos
        hdr = buf[pos]
        pos += 1
        if hdr & 0x80:  # compressed timestamp header
            local = (hdr >> 5) & 0x3
            d = defs[local]
            pos += d["size"]
            out.append(_Record(start, pos, False, d["g"], d["fields"], d["le"]))
            continue
        local = hdr & 0xF
        if hdr & 0x40:  # definition message
            le = buf[pos + 1] == 0
            g = struct.unpack_from("<H" if le else ">H", buf, pos + 2)[0]
            nfields = buf[pos + 4]
            q = pos + 5
            fields = []
            size = 0
            for i in range(nfields):
                fields.append((buf[q + i * 3], buf[q + i * 3 + 1]))
                size += buf[q + i * 3 + 1]
            q += nfields * 3
            if hdr & 0x20:  # developer fields
                ndev = buf[q]
                q += 1
                for i in range(ndev):
                    size += buf[q + i * 3 + 1]
                q += ndev * 3
            defs[local] = {"g": g, "size": size, "fields": fields, "le": le}
            pos = q
            out.append(_Record(start, pos, True, g))
            continue
        d = defs[local]
        pos += d["size"]
        out.append(_Record(start, pos, False, d["g"], d["fields"], d["le"]))
    if pos != end:
        raise ValueError("malformed FIT file")
    return out


def _field_value(buf: bytes, rec: _Record, field_num: int, size: int) -> int | None:
    off = rec.start + 1
    for fn, sz in rec.fields:
        if fn == field_num:
            return int.from_bytes(buf[off : off + size], "little" if rec.little_endian else "big")
        off += sz
    return None


def load_fit_bytes(path: str | Path) -> bytes:
    """Read a .fit file, or the first .fit inside a Garmin "Export Original" .zip."""
    path = Path(path)
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".fit")]
            if not names:
                raise ValueError(f"{path} contains no .fit file")
            return zf.read(names[0])
    return path.read_bytes()


def load_sets(path: str | Path) -> list[dict]:
    """Load Garmin Connect exercise sets from JSON.

    Accepts the JSON returned by Garmin Connect's
    `/activity-service/activity/<id>/exerciseSets` endpoint
    (an object with an `exerciseSets` list) or a bare list of sets.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("exerciseSets")
    if not isinstance(data, list):
        raise ValueError("sets JSON must be a list or an object with an 'exerciseSets' list")
    return data


_TYPES = Profile["types"]
_CATEGORY_BY_NAME = {v.upper(): k for k, v in _TYPES["exercise_category"].items()}


def _subtype(category: str, exercise: str | None) -> int | None:
    if not exercise:
        return None
    table = _TYPES.get(category.lower() + "_exercise_name") or {}
    return {v.upper(): k for k, v in table.items()}.get(exercise.upper())


def _parse_time(value: str) -> _dt.datetime:
    v = value.strip()
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    dt = _dt.datetime.fromisoformat(v)
    if dt.tzinfo is not None:
        dt = dt.astimezone(_dt.timezone.utc).replace(tzinfo=None)
    return dt  # Garmin Connect startTime values are GMT


def build_set_messages(sets: list[dict]) -> tuple[bytes, list[str]]:
    """Encode Garmin Connect exerciseSets as FIT `set` messages."""
    enc = Encoder()
    unmapped: list[str] = []
    for idx, s in enumerate(sets):
        ts = convert_datetime_to_timestamp(_parse_time(s["startTime"]).replace(tzinfo=_dt.timezone.utc))
        active = str(s.get("setType", "ACTIVE")).upper() == "ACTIVE"
        msg: dict = {
            "mesg_num": SET_MESG,
            "timestamp": ts,
            "start_time": ts,
            "duration": float(s.get("duration") or 0),
            "message_index": idx,
            "set_type": 1 if active else 0,
        }
        if active:
            ex = (s.get("exercises") or [{}])[0] or {}
            cat = ex.get("category")
            name = ex.get("name")
            if cat and cat != "UNKNOWN":
                if cat.upper() in _CATEGORY_BY_NAME:
                    msg["category"] = [_CATEGORY_BY_NAME[cat.upper()]]
                else:
                    unmapped.append(cat)
                sub = _subtype(cat, name)
                if name and sub is None:
                    unmapped.append(f"{cat}/{name}")
                if sub is not None:
                    msg["category_subtype"] = [sub]
            if s.get("repetitionCount") is not None:
                msg["repetitions"] = int(s["repetitionCount"])
            if s.get("weight"):
                msg["weight"] = round(float(s["weight"]) / 1000.0, 3)  # grams -> kg
        enc.write_mesg(msg)
    encoded = enc.close()
    return encoded[encoded[0] : -2], unmapped


@dataclass
class RebuildResult:
    output: Path
    original_sets: int
    new_sets: int
    dropped_records: int
    unmapped: list[str]


def rebuild(original: str | Path, sets_json: str | Path, output: str | Path) -> RebuildResult:
    buf = load_fit_bytes(original)
    sets = load_sets(sets_json)
    records = _walk(buf)

    kept: list[bytes] = []
    insert_at: int | None = None
    dropped = 0
    original_sets = 0
    for r in records:
        drop = False
        if r.global_num == SET_MESG:
            drop = True
            if not r.is_def:
                original_sets += 1
        elif r.global_num == TIME_IN_ZONE_MESG and not r.is_def:
            # per-set time-in-zone records refer to the old set list
            if _field_value(buf, r, 0, 2) == SET_MESG:
                drop = True
        if drop:
            dropped += 1
            if insert_at is None:
                insert_at = len(kept)
            continue
        kept.append(buf[r.start : r.end])
    if insert_at is None:
        insert_at = len(kept)

    body, unmapped = build_set_messages(sets)
    kept.insert(insert_at, body)

    header_size = buf[0]
    out = bytearray(buf[:header_size] + b"".join(kept))
    struct.pack_into("<I", out, 4, len(out) - header_size)
    if header_size >= 14:
        struct.pack_into("<H", out, 12, crc16(out[:12]))
    out += struct.pack("<H", crc16(out))

    output = Path(output)
    output.write_bytes(out)
    return RebuildResult(output, original_sets, len(sets), dropped, sorted(set(unmapped)))


def read_sets(path: str | Path) -> tuple[list[dict], list[str]]:
    """Decode a FIT file and return its set messages and any decode errors."""
    messages, errors = Decoder(Stream.from_file(str(path))).read()
    return messages.get("set_mesgs", []), [str(e) for e in errors]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 3:
        print("usage: rebuild <original.fit|.zip> <sets.json> <rebuilt.fit>", file=sys.stderr)
        return 2
    res = rebuild(*argv)
    sets, errors = read_sets(res.output)
    print(
        f"sets: {res.original_sets} in original -> {len(sets)} in rebuilt "
        f"(Garmin Connect lists {res.new_sets}); decode errors: {errors or 'none'}"
    )
    if res.unmapped:
        print("exercise names not in the FIT profile (left unnamed):", ", ".join(res.unmapped))
    return 0 if not errors and len(sets) == res.new_sets else 1


if __name__ == "__main__":
    raise SystemExit(main())
