"""Command line interface: garmin-strava-fix <fetch|rebuild|show|upload> ..."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .rebuild import load_fit_bytes, read_sets, rebuild


def _cmd_fetch(a: argparse.Namespace) -> int:
    from .garmin import fetch

    paths = fetch(a.activity_id, a.out)
    if a.rebuild:
        out = paths["fit"].parent / "rebuilt.fit"
        return _rebuild(str(paths["fit"]), str(paths["sets"]), str(out))
    return 0


def _print_sets(sets: list[dict]) -> None:
    total = 0.0
    for s in sets:
        cat = s.get("category")
        sub = s.get("category_subtype")
        reps = s.get("repetitions")
        wt = s.get("weight")
        if reps and wt:
            total += reps * wt
        print(
            f"  {s.get('message_index', ''):>3}  {str(s.get('set_type', '')):<6} "
            f"{str(cat or ''):<18} {str(sub if sub is not None else ''):<28} "
            f"reps={reps if reps is not None else '-':<4} kg={wt if wt is not None else '-'}"
        )
    print(f"  sets: {len(sets)}; volume (sum reps x kg, as stored): {round(total, 1)} kg")


def _rebuild(original: str, sets_json: str, output: str) -> int:
    res = rebuild(original, sets_json, output)
    sets, errors = read_sets(output)
    print(f"wrote {output}")
    print(
        f"sets: {res.original_sets} in original -> {len(sets)} in rebuilt "
        f"(Garmin Connect lists {res.new_sets}); decode errors: {errors or 'none'}"
    )
    if res.unmapped:
        print("exercise names not in the FIT profile (left unnamed): " + ", ".join(res.unmapped))
    _print_sets(sets)
    return 0 if not errors and len(sets) == res.new_sets else 1


def _cmd_rebuild(a: argparse.Namespace) -> int:
    return _rebuild(a.original, a.sets, a.output)


def _cmd_show(a: argparse.Namespace) -> int:
    import tempfile
    from pathlib import Path

    data = load_fit_bytes(a.file)
    with tempfile.NamedTemporaryFile(suffix=".fit") as tmp:
        tmp.write(data)
        tmp.flush()
        sets, errors = read_sets(Path(tmp.name))
    print(f"{a.file}: decode errors: {errors or 'none'}")
    _print_sets(sets)
    return 0 if not errors else 1


def _cmd_upload(a: argparse.Namespace) -> int:
    from .strava import upload

    description = a.description
    if description and not a.include_description:
        print(
            "note: --description ignored; descriptions are not copied to Strava by default. "
            "Add --include-description to send it.",
            file=sys.stderr,
        )
        description = None
    if a.include_description and not description:
        print("error: --include-description needs --description TEXT", file=sys.stderr)
        return 2
    upload(a.file, a.name, description)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="garmin-strava-fix",
        description="Put the strength sets you edited in Garmin Connect into a FIT file Strava can read.",
    )
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fetch", help="download the original FIT and the edited sets for a Garmin activity id")
    f.add_argument("activity_id")
    f.add_argument("-o", "--out", default=".", help="output folder (default: current folder)")
    f.add_argument("--rebuild", action="store_true", help="also rebuild rebuilt.fit right away")
    f.set_defaults(func=_cmd_fetch)

    r = sub.add_parser("rebuild", help="rebuild a FIT file with the edited sets")
    r.add_argument("original", help="original .fit, or the .zip from Garmin's Export Original")
    r.add_argument("sets", help="sets JSON from Garmin Connect (see fetch)")
    r.add_argument("output", help="rebuilt .fit to write")
    r.set_defaults(func=_cmd_rebuild)

    s = sub.add_parser("show", help="list the sets stored in a FIT file")
    s.add_argument("file")
    s.set_defaults(func=_cmd_show)

    u = sub.add_parser("upload", help="optional: upload a rebuilt FIT via the Strava API (STRAVA_ACCESS_TOKEN)")
    u.add_argument("file")
    u.add_argument("--name")
    u.add_argument("--description", help="description text; only sent with --include-description")
    u.add_argument(
        "--include-description",
        action="store_true",
        help="also copy the description to Strava (off by default: title only)",
    )
    u.set_defaults(func=_cmd_upload)

    a = p.parse_args(argv)
    try:
        return a.func(a)
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
