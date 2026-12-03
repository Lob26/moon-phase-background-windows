# Installation

**[← Design notes](README.md) · [Installation](INSTALL.md)**

Windows 10/11. Two prerequisites, one command.

---

## 1. Prerequisites

```powershell
winget install --id=astral-sh.uv -e
winget install --id=ImageMagick.ImageMagick -e
```

Reopen your terminal afterwards so `PATH` picks both up, then check:

```powershell
uv --version
magick -version
```

If `magick` is not found but ImageMagick *is* installed, its installer skipped
the PATH entry. Either fix PATH or point the tool straight at it:

```powershell
[Environment]::SetEnvironmentVariable(
  'MOONBACK_MAGICK',
  'C:\Program Files\ImageMagick-7.1.2-Q16-HDRI\magick.exe',
  'User')
```

Set it at **User** scope, not just in your shell — the scheduled task runs in a
different environment than the terminal you tested in.

Python itself is not a prerequisite: `uv` fetches the interpreter it needs.

## 2. Install

```powershell
git clone https://github.com/Lob26/moon-phase-background-windows
cd moon-phase-background-windows
.\setup_environment.ps1
```

The installer detects ImageMagick, asks three questions, writes your answers to
`moonback.toml`, registers an hourly **MoonlightSonata** task starting at the
next whole hour, and runs it once so you see the result immediately.

The questions:

| Question | Why it is asked |
|---|---|
| What should happen when an hourly update fails? | `report` surfaces failures in Task Scheduler's *Last Run Result*; `quiet` keeps the previous wallpaper and stays silent. Either way it is logged. |
| Which wallpaper size? | `standard` (~4 MB/hour) or `large` (~9 MB/hour). |
| Which corner should the text sit in? | Taste. Whichever you pick, it is pushed clear of the detected taskbar automatically. |
| Show NASA's eclipse imagery during an eclipse? | The year-round picture stays grey through totality. NASA renders a separate telescopic sequence for major eclipses that shows the real red Moon. |
| Where are you? | Only used to decide whether a lunar eclipse is above your horizon. Skippable. |

Menus take **Up/Down and Enter**, or a typed number — some consoles (ISE, the
VS Code terminal) cannot read individual keypresses, so those get a plain
numbered list instead.

Re-run it any time to change your answers — your current ones become the
defaults. To start from the stock defaults instead:

```powershell
.\setup_environment.ps1 -ResetPreferences
```

If PowerShell blocks the script:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup_environment.ps1
```

### Unattended install

Every question has a flag, so reinstalls and CI need no human:

```powershell
.\setup_environment.ps1 -Unattended
.\setup_environment.ps1 -Unattended -SizeProfile large -OnError quiet `
    -LocationName "Bogota" -Latitude 4.71 -Longitude -74.07
.\setup_environment.ps1 -Unattended -CaptionCorner top-right
.\setup_environment.ps1 -Unattended -NoEclipseImagery -NoLocation
.\setup_environment.ps1 -Unattended -CraterLabels
.\setup_environment.ps1 -Unattended -ResetPreferences
```

### Run it by hand

```powershell
uv run moonback                                  # once, printing the caption
uv run moonback --version
uv run moonback --help
```

### Previewing another moment

`--at` renders any hour to a file **without touching your desktop** — handy for
seeing an eclipse or a supermoon without waiting for one:

```powershell
uv run moonback --at "2026-03-03 12:00"                        # totality
uv run moonback --at "2026-12-24 02:00" --out super.tif        # supermoon
uv run moonback --at "2026-05-31 07:00"                        # micromoon + blue moon
```

The moment is UTC unless it carries an offset, and the year is taken from the
date, so it fetches that year's ephemeris on its own. Writes `preview.tif`
beside `back.tif` unless `--out` says otherwise.

A preview always renders **one** image, even with several monitors attached: it
is showing you a moment, not impersonating a particular screen.

---

## Multiple monitors

Nothing to configure. With two or more screens attached, each one gets its own
wallpaper — rendered at its native resolution, cropped for its own aspect ratio,
and captioned clear of *its own* taskbar, which is often a different thickness
from the primary's.

```powershell
uv run moonback
magick identify back-1.tif back-2.tif    # 2880x1800 and 1920x1080, say
```

The files are `back-1.tif`, `back-2.tif`, … numbered with the primary first.
Leftovers from a run with more screens attached are deleted automatically after
a successful update.

It falls back to a single `back.tif` for the whole desktop when there is one
monitor, when the wallpaper is set to **Span**, or when Windows will not hand
over the per-monitor interface. The reason is written to `mbg.log` either way.

One consequence worth knowing: an **auto-hidden** taskbar reserves no space, so
the caption sits where it would with no taskbar at all. That is the honest
answer — a hidden bar covers nothing — but it differs from the single-monitor
path, which still asks `SHAppBarMessage` and gets the thickness even while
hidden.

---

## Configuration

Settings live in `moonback.toml`, written by the installer. Edit it by hand or
re-run setup. It is gitignored — the paths and coordinates in it are yours.

```toml
profile  = "standard"     # or "large"
on_error = "report"       # or "quiet"
caption_corner = "bottom-right"
eclipse_imagery = true    # NASA's telescopic render during an eclipse
crater_labels  = false    # NASA's crater-name overlay
magick   = "C:\\Program Files\\ImageMagick-7.1.2-Q16-HDRI\\magick.exe"

# Delete this section to turn eclipse visibility off.
[location]
name      = "Bogota"
latitude  = 4.71
longitude = -74.07
```

| Key | Env override | Default | Purpose |
|---|---|---|---|
| `magick` | `MOONBACK_MAGICK` | `magick` on PATH | Command name or full path to `magick.exe` |
| `profile` | `MOONBACK_PROFILE` | `standard` | `standard` (5461×3640) or `large` (8192×5461) |
| `caption_corner` | `MOONBACK_CAPTION_CORNER` | `bottom-right` | `bottom-right`, `bottom-left`, `top-right` or `top-left`; the taskbar allowance applies to whichever you pick |
| `eclipse_imagery` | `MOONBACK_ECLIPSE_IMAGERY` | `true` | Use NASA's telescopic eclipse sequence while an eclipse is under way, where one exists |
| `crater_labels` | `MOONBACK_CRATER_LABELS` | `false` | Overlay NASA's crater, maria and Apollo-site names; skipped during eclipse imagery |
| `on_error` | `MOONBACK_ON_ERROR` | `report` | `report` exits non-zero on failure; `quiet` keeps the last wallpaper and exits 0 |
| `year` | `MOONBACK_YEAR` | current UTC year | Override the ephemeris year; mostly for testing |
| `connect_timeout` | `MOONBACK_CONNECT_TIMEOUT` | `10` | Seconds to connect to NASA |
| `read_timeout` | `MOONBACK_READ_TIMEOUT` | `60` | Seconds to read the frame body |
| `attempts` | `MOONBACK_ATTEMPTS` | `4` | Total download attempts, including the first |
| `[location]` | — | none | Latitude/longitude for eclipse visibility |
| — | `MOONBACK_HOME` | the repo directory | Where `data/`, the canvases and `back.tif` live |
| — | `MOONBACK_LOG_FILE` | `<home>\mbg.log` | Log destination |

**Environment variables always win over the file**, so a one-off run needs no
edit:

```powershell
$env:MOONBACK_PROFILE = 'large'; uv run moonback
```

Anything invalid is rejected on startup with a message naming the setting, and
exits with code `2`.

### Using your own star field

`best_small.tif` (`standard`) and `best.tif` (`large`) are the canvases the Moon
is composited onto. Replace either with an image of the same dimensions and it
just works. A **different** size also needs new caption offsets in
`PROFILES` in [`moonback/config.py`](moonback/config.py) — `caption_offset` is
measured from the right edge and the vertical centre.

---

## Rolling over to a new year

NASA publishes a new visualisation every year under a new SVS id. Only that id
needs a human — the ephemeris table downloads itself on first use, so the first
hourly run after midnight on 1 January repairs itself once the id is known.

### Automatic (recommended)

The [year-rollover workflow](.github/workflows/year-rollover.yml) runs on
5 January, finds the new id, verifies it serves real frames, runs the tests and
opens a PR. **Merge the PR and you are done.** Trigger it early from the Actions
tab ("Run workflow") to test.

It needs one repo setting: *Settings → Actions → General → Workflow permissions*
→ enable **Allow GitHub Actions to create and approve pull requests**.

### Manual

If you would rather not use the workflow, or NASA has not published yet:

```powershell
uv run python scripts/rollover_year.py 2027
```

That does the same discovery and patching locally. To do it entirely by hand:

1. Find the year's "Moon Phase and Libration" page in the
   [SVS gallery](https://svs.gsfc.nasa.gov/gallery/moonphase/) and take the id
   from the URL — `https://svs.gsfc.nasa.gov/5587/` → **5587**. Take care not to
   grab the *South Up* variant, which is a different id.
2. Add it to `SVS_COLLECTIONS` in [`moonback/config.py`](moonback/config.py):

   ```python
   SVS_COLLECTIONS = {2025: 5415, 2026: 5587, 2027: <new id>}
   ```

3. Run `uv run moonback`. The ephemeris downloads and caches itself.

### Eclipses

[`data/lunar_eclipses.txt`](data/lunar_eclipses.txt) covers 2021–2040, so it
needs no annual attention. To extend it, add the next decade to `DECADES` in
`scripts/fetch_eclipses.py` and run:

```powershell
uv run python scripts/fetch_eclipses.py
```

If the file is missing or corrupt the wallpaper still updates — it just captions
without eclipse information and logs a warning.

### Adding eclipse imagery for a new eclipse

[`data/eclipse_views.txt`](data/eclipse_views.txt) is deliberately sparse: NASA
renders a telescopic sequence only for notable eclipses, usually a few months
ahead. Eclipses with no entry simply show the ordinary Moon and the caption.

To add one:

1. Find *"&lt;date&gt; Total Lunar Eclipse: Telescopic View"* in the
   [SVS lunar eclipse gallery](https://svs.gsfc.nasa.gov/gallery/lunar-eclipse/)
   and take the id from the URL.
2. Read the UTC range off the page — *"The animations run from X to Y UTC"*.
3. Take the frame count from the **plain** 3840×2160 frame set.
4. Add the row and run `uv run pytest tests/test_eclipse_views.py`.

The cadence is derived from those three numbers, never assumed — it is 10.000 s
for the 2026 sequence and 7.723 s for the 2025 one, and assuming a round number
puts the imagery a whole eclipse phase out. The tests check that each sequence
actually brackets its own eclipse.

---

## Managing the scheduled task

```powershell
schtasks /query /tn MoonlightSonata /v /fo list   # status and last result
schtasks /run   /tn MoonlightSonata               # run now
schtasks /end   /tn MoonlightSonata               # stop a run in progress
schtasks /delete /tn MoonlightSonata /f           # remove
```

The task runs hourly at `LeastPrivilege` with an `InteractiveToken`, so it needs
you logged in — which is fine, since there is no point changing a wallpaper
nobody is looking at. It has a 10-minute execution limit and does not wake the
machine.

---

## Troubleshooting

**Start with the log** — `mbg.log` in the repo directory. One run is five lines.

| What you see | What it means |
|---|---|
| `ImageMagick is required but 'magick' is not on PATH` | See [Prerequisites](#1-prerequisites); set `MOONBACK_MAGICK` at User scope |
| `No NASA visualisation is mapped for <year>` | [Roll over to the new year](#rolling-over-to-a-new-year) |
| `returned 404; the frame number or the SVS collection id ... is probably wrong` | Wrong SVS id for that year, or NASA moved the frames |
| `giving up on ... after 4 attempts` | NASA unreachable. It retried with backoff; the next hourly run will try again |
| `ephemeris row N is ... but ... was requested` | `data/mooninfo_<year>.txt` doesn't match its filename year — delete it and it will refetch |
| `Eclipse catalogue unavailable` | `data/lunar_eclipses.txt` is missing or corrupt; the wallpaper still updates, just without eclipse captions |
| `ImageMagick exited N ...` | ImageMagick's own stderr follows on the same line |
| Task runs, exit code 0, wallpaper unchanged | A wallpaper app (Wallpaper Engine, Lively) is overriding it |

Exit codes: `0` success, `1` runtime failure, `2` bad configuration.

## Uninstall

```powershell
.\uninstall.ps1
```

It removes the hourly task, then asks about everything else — the generated
wallpaper and log, `moonback.toml`, and `.venv` — and reports what it removed
and what it kept. It never deletes the repository folder itself.

```powershell
.\uninstall.ps1 -WhatIf                    # list what it would touch, change nothing
.\uninstall.ps1 -Unattended                # the task (and build caches) only
.\uninstall.ps1 -Unattended -All           # everything the installer created
```

**Unattended removes only what a flag asks for**, so `-Unattended` on its own
can never be a surprise.

Your desktop keeps showing the last Moon either way: Windows caches the image in
`%APPDATA%\Microsoft\Windows\Themes\TranscodedWallpaper` and points the registry
at that copy, so deleting `back.tif` does not blank the screen. Pick a new
wallpaper in **Settings → Personalisation → Background** when you want to change
it.

Then delete the folder.
