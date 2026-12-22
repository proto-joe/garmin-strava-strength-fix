# garmin-strava-strength-fix

Put the strength workout you **edited in Garmin Connect** into the copy that ends up on **Strava**.

Garmin watches often guess the wrong exercise, the wrong rep count, or lump a whole circuit into one long set. You can fix all of that afterwards in Garmin Connect, but Strava keeps showing the original, unedited version. This tool rebuilds the activity's FIT file with your edited sets, so after you replace the Strava copy, Strava shows the exercise names, sets, reps, weights and total volume you corrected.

## The problem

- Garmin pushes a strength activity to Strava **once**, right after the watch syncs, and it sends the **original FIT file the watch recorded**.
- Edits you make later in Garmin Connect (renaming exercises, splitting a block into sets, fixing reps or weights) are stored by Garmin Connect as a separate, edited set list. Garmin does **not** rewrite the FIT file and does **not** re-send anything to Strava.
- So "Export Original" from Garmin Connect, and any re-sync, still gives you the watch's unedited sets. There's no manual "resend to Strava" and no delay-sync option that would help, because the corrected data never goes into the file in the first place.

## How this works

1. Download the activity's **original FIT** file (the watch recording, with heart rate, calories, timers, etc.).
2. Fetch the **edited exercise sets** that Garmin Connect shows for that activity.
3. **Rebuild** the FIT: every non-set record is copied byte for byte, and the whole list of `set` messages is replaced with the edited sets from Garmin Connect.
4. **Delete** the old copy of the workout on Strava and **upload** the rebuilt FIT with the same title. The description is not copied by default, so Strava shows just the title, the exercises and the muscle map.

### How this differs from gianwski/garmin-strava-strength-fix

[gianwski/garmin-strava-strength-fix](https://github.com/gianwski/garmin-strava-strength-fix) is a handy browser app that edits the sets **already in** the FIT file: it renames exercises and can change the reps and weight of existing sets. It keeps the watch's set structure, so if the watch recorded one long block where you actually did several sets, or split sets differently, it can't add or remove sets. Its CSV import matches Connect's sets to the file's sets one by one and ignores extra ones.

This tool takes a different approach: it **replaces the entire set list** with the edited list from Garmin Connect. Added sets, removed sets, split blocks, changed rest periods, renamed exercises, reps and weights all carry over exactly as Garmin Connect shows them. It's a command-line Python tool rather than a web app.

## Install

Requires Python 3.10 or newer.

```bash
git clone https://github.com/proto-joe/garmin-strava-strength-fix.git
cd garmin-strava-strength-fix
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install .
```

This installs the `garmin-strava-fix` command. (`python -m garmin_strava_strength_fix ...` works too.)

## Usage

### 1. Edit the workout in Garmin Connect

Fix exercise names, sets, reps and weights in the Garmin Connect app or website as you normally would, and save.

### 2. Get the original FIT and the edited sets

Find the activity id in the Garmin Connect URL of the activity:
`https://connect.garmin.com/modern/activity/<activity-id>`

```bash
garmin-strava-fix fetch <activity-id> -o workout/
```

This writes into `workout/`:

| File | What it is |
| --- | --- |
| `original.fit` | The original FIT file recorded by the watch |
| `sets.json` | The edited exercise sets as Garmin Connect stores them |
| `activity.json` | The activity title (to reuse on Strava) and its description (only if you choose to copy it) |

**Login:** the first time, you'll be asked for your Garmin email and password (or set `GARMIN_EMAIL` / `GARMIN_PASSWORD`), plus a verification code if your account uses two-factor login. The session is cached in `~/.garmin-strava-strength-fix/garmin_tokens` (override with `GARMIN_TOKENSTORE`), so later runs don't ask again. Nothing is stored in the repo.

**Without logging in:** you can download the original file yourself in Garmin Connect on the web: open the activity, click the gear icon, then **Export Original** (a `.zip`). The rebuild step accepts that `.zip` directly. The edited sets, however, are only available from Garmin Connect's exercise-sets data, which `fetch` downloads, so the login is the easy route.

### 3. Rebuild the FIT

```bash
garmin-strava-fix rebuild workout/original.fit workout/sets.json workout/rebuilt.fit
```

or do steps 2 and 3 together:

```bash
garmin-strava-fix fetch <activity-id> -o workout/ --rebuild
```

The command decodes the rebuilt file and prints its sets so you can check them against Garmin Connect:

```
wrote workout/rebuilt.fit
sets: 9 in original -> 30 in rebuilt (Garmin Connect lists 30); decode errors: none
    0  active warm_up                                   reps=-    kg=-
    ...
```

You can also inspect any FIT file:

```bash
garmin-strava-fix show workout/rebuilt.fit
```

### 4. Replace the Strava copy

1. In Strava, open the copy of this workout (same start time) and **delete** it. If you skip this, Strava rejects the upload as a duplicate.
2. Go to <https://www.strava.com/upload/select> and upload `rebuilt.fit`.
3. Set the sport type to **Weight Training** if it isn't picked automatically, and paste the **title** from Garmin Connect (saved in `activity.json`). Leave the description empty by default. If you want the Garmin description on Strava too, you can optionally paste it in.
4. Save. Strava should now show the named exercises, reps and volume from your edited workout.

#### Optional: upload through the Strava API

If you have your own Strava API application (<https://www.strava.com/settings/api>), you can upload from the command line with an access token that has the `activity:write` scope:

```bash
export STRAVA_ACCESS_TOKEN=...      # your token; don't commit it
garmin-strava-fix upload workout/rebuilt.fit --name "Strength – ..."
```

By default the upload sends the title only and no description. To also copy a description, opt in:

```bash
garmin-strava-fix upload workout/rebuilt.fit --name "Strength – ..." --include-description --description "..."
```

See [Strava's upload documentation](https://developers.strava.com/docs/uploads/). You still need to delete the old Strava copy first. The manual web upload above is the simplest path and needs no API app.

### Caveat: deleting and re-uploading

Strava can't replace the file of an existing activity, so the old copy has to be deleted. **Kudos and comments on the old Strava copy are lost.** Strava keeps deleted activities restorable for about 30 days, so if something goes wrong you can restore the old copy from Strava's deleted-activities list. The activity in Garmin Connect is not affected.

## Tip: get cleaner sets on the watch

If you press the **Lap** button at the end of each set (or use the watch's **Auto Set** / rep-counting features where available), the watch records one set per lap. That gives both Garmin Connect and this tool cleaner set boundaries to work with, and means fewer edits afterwards.

## Sets JSON format

`sets.json` is the JSON Garmin Connect returns for an activity's exercise sets: an object with an `exerciseSets` list (a bare list also works). Each entry has `setType` (`ACTIVE` or `REST`), `startTime` (GMT), `duration` (seconds), `repetitionCount`, `weight` (grams) and `exercises` with Garmin's `category` and `name`. See [`examples/sets.example.json`](examples/sets.example.json) for a made-up example.

Exercise names that aren't in the FIT profile (for example some custom exercises) are reported by the rebuild command and left unnamed.

## Disclaimer

This is an unofficial, independent open-source project, not affiliated with or endorsed by Garmin or Strava. Fetching from Garmin Connect uses unofficial Garmin endpoints (via the [`garminconnect`](https://github.com/cyberjunky/python-garminconnect) library), which Garmin can change at any time. Use at your own risk; the software is provided "as is" under the MIT license. Keep backups of your original files.

## Credits

Built with help from Grok 4.7.
