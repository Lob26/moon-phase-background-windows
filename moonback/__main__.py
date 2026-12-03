"""Entry point: resolve config, fetch the hour's frame, render, set, clean up."""

from __future__ import annotations

import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

import httpx

from . import __version__
from .config import Config, ConfigError, OnError, load_config
from .eclipse_views import EclipseViewError, parse_eclipse_views, view_at
from .eclipses import EclipseError, describe_at, parse_eclipses
from .events import describe_at as describe_events
from .layout import moon_scale
from .moondata import (
    MoonDataError,
    MoonHour,
    format_caption,
    frame_filename,
    label_filename,
    parse_mooninfo,
    select_hour,
)
from .nasa import DownloadError, download
from .phases import phase_name
from .visibility import altitude_degrees
from .visibility import describe as describe_visibility
from .wallpaper import RenderError, Target, apply_wallpaper, compose, resolve_targets

logger = logging.getLogger("moonback")


def _configure_logging(log_file: Path) -> None:
    logging.basicConfig(
        force=True,
        filename=log_file,
        level=logging.DEBUG,
        format="[%(levelname)s] %(asctime)s %(name)s - %(message)s",
    )
    # httpx/httpcore at DEBUG dump every response header, which on this host
    # means a 2 KB CSP blob per hourly run. Their warnings still get through.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def eclipse_note(config: Config, moment: datetime) -> str | None:
    """Describe an eclipse in progress, or None.

    Best effort by design: the catalogue is an adornment, and a wallpaper that
    refuses to update because an optional data file is unreadable would be a
    worse bug than a missing caption.
    """
    try:
        catalogue = parse_eclipses(config.eclipse_path.read_text(encoding="utf-8"))
    except (OSError, EclipseError) as exc:
        logger.warning("Eclipse catalogue unavailable (%s); captioning without it", exc)
        return None

    note = describe_at(catalogue, moment)
    if note:
        logger.info("Eclipse in progress: %s", note)
    return note


def visibility_headline(config: Config, hour: MoonHour, moment: datetime) -> str | None:
    """Say whether the eclipse is actually above the horizon from the configured place.

    "There is an eclipse" and "you can go outside and see it" are different
    claims, and only the second one is worth shouting about. Returns None when
    no location is configured -- an unanswered install question must not put
    words on the wallpaper.
    """
    if config.observer is None:
        return None

    altitude = altitude_degrees(
        config.observer,
        moment,
        right_ascension_hours=hour.right_ascension_hours,
        declination_degrees=hour.declination_degrees,
    )
    headline = describe_visibility(config.observer, altitude)
    logger.info(
        "Moon altitude from %s: %.1f degrees (%s)",
        config.observer.name,
        altitude,
        headline or "below the horizon",
    )
    return headline


#: The SVS publishes per-eclipse telescopic sequences at one size only.
ECLIPSE_FRAME_HEIGHT = 2160


def frame_height_of(frame_resolution: str) -> int:
    """Pixel height out of a profile's frame directory name, e.g. 3840x2160_16x9_30p."""
    try:
        return int(frame_resolution.split("_", 1)[0].split("x")[1])
    except (IndexError, ValueError) as exc:
        raise ConfigError(
            f"frame resolution {frame_resolution!r} is not in the expected WIDTHxHEIGHT_... form"
        ) from exc


@dataclass(frozen=True, slots=True)
class FrameSource:
    """Which NASA sequence this hour's frame comes from."""

    url: str
    filename: str
    hint: str

    frame_height: int
    """Pixel height of the frame behind ``url``.

    Genuinely varies: eclipse sequences are published only at 3840x2160, while
    the 'large' profile's ordinary frames are 5760x3240. The Moon's size on the
    canvas scales with it, so the framing maths needs the real number.
    """

    labels_url: str | None = None
    """NASA's crater-name overlay for this frame, or None for none.

    Only the standard sequence has one. The eclipse sequences are framed
    differently, so its names would land on the wrong craters.
    """

    labels_filename: str | None = None


def choose_frame(config: Config, moment: datetime, index: int) -> FrameSource:
    """Prefer NASA's telescopic eclipse render when one covers this hour.

    Falls back to Dial-A-Moon whenever the user opted out, the table is
    unreadable, or NASA never published a sequence for this eclipse -- which is
    most of them. Best effort throughout: better a grey Moon than no wallpaper.
    """
    if config.eclipse_imagery:
        try:
            views = parse_eclipse_views(config.eclipse_view_path.read_text(encoding="utf-8"))
            view = view_at(views, moment)
        except (OSError, EclipseViewError) as exc:
            logger.warning("Eclipse imagery table unavailable (%s); using the standard Moon", exc)
            view = None

        if view is not None:
            filename = view.frame_filename(moment)
            logger.info(
                "Using SVS %d telescopic frame %s (%.3f s cadence)",
                view.svs_id,
                filename,
                view.cadence_seconds,
            )
            return FrameSource(
                url=config.eclipse_frame_url(view.svs_id, filename),
                filename=filename,
                hint=f"the SVS id or frame range for the {view.date} eclipse view is wrong",
                frame_height=ECLIPSE_FRAME_HEIGHT,
            )

    filename = frame_filename(index)
    labels = label_filename(index) if config.crater_labels else None
    return FrameSource(
        url=config.frame_url(filename),
        filename=filename,
        hint="the frame number or this year's SVS collection id is wrong",
        frame_height=frame_height_of(config.profile.frame_resolution),
        labels_url=config.labels_url(labels) if labels else None,
        labels_filename=labels,
    )


def fetch_labels(client: httpx.Client, config: Config, source: FrameSource) -> Path | None:
    """Download the crater-name overlay, or return None and carry on without it.

    Best effort, like the eclipse catalogue: the names are an adornment, and a
    missing overlay must never cost the user their hourly wallpaper.
    """
    if source.labels_url is None or source.labels_filename is None:
        return None
    try:
        return download(
            client,
            source.labels_url,
            config.home / source.labels_filename,
            attempts=config.attempts,
            not_found_hint="NASA may not publish a labels layer for this year's collection",
        )
    except DownloadError as exc:
        logger.warning("Crater labels unavailable (%s); rendering without them", exc)
        return None


def ensure_ephemeris(client: httpx.Client, config: Config) -> Path:
    """Return the year's ephemeris, fetching and caching it on first miss.

    This is what makes the January rollover self-healing: once a year's SVS id
    is known, the first hourly run of that year downloads the table it needs.
    The existing Task Scheduler trigger is the only scheduler involved.
    """
    path = config.ephemeris_path
    if path.is_file():
        return path

    logger.info("No cached ephemeris for %d; fetching %s", config.year, config.mooninfo_url)
    path.parent.mkdir(parents=True, exist_ok=True)
    return download(
        client,
        config.mooninfo_url,
        path,
        attempts=config.attempts,
        not_found_hint=f"the SVS collection id mapped for {config.year} is probably wrong",
    )


def run(
    config: Config,
    now: datetime | None = None,
    *,
    destination: Path | None = None,
    apply: bool = True,
) -> str:
    """Do one wallpaper update and return the caption that was drawn.

    ``destination`` and ``apply`` exist for --at, which renders a chosen moment
    to a file without touching the desktop.
    """
    now = now or datetime.now(UTC)
    output = destination or config.output_path
    # A preview renders one image with the fallback's crop model: it is showing
    # you a moment, not impersonating a particular monitor.
    targets = resolve_targets(config, output, per_monitor=apply and destination is None)

    timeout = httpx.Timeout(
        connect=config.connect_timeout,
        read=config.read_timeout,
        write=config.connect_timeout,
        pool=config.connect_timeout,
    )

    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        ephemeris = ensure_ephemeris(client, config)
        rows = parse_mooninfo(ephemeris.read_text(encoding="utf-8"))
        hour, index = select_hour(rows, now)
        logger.info(
            "Hour %d of %d: %.2f%% illuminated, %.3f days into the cycle",
            index,
            config.year,
            hour.illumination_pct,
            hour.cycle_age_days,
        )

        note = eclipse_note(config, now)
        caption = format_caption(
            hour, note, *describe_events(rows, now), phase=phase_name(rows, index)
        )
        headline = visibility_headline(config, hour, now) if note else None

        source = choose_frame(config, now, index)
        frame = config.home / source.filename
        labels: Path | None = None
        try:
            download(
                client,
                source.url,
                frame,
                attempts=config.attempts,
                not_found_hint=source.hint,
            )
            labels = fetch_labels(client, config, source)
            # The frame is downloaded once and composed once per monitor: the
            # picture is the same everywhere, only the crop and caption differ.
            for target in targets:
                compose(
                    config.magick,
                    canvas=config.canvas_path,
                    moon=frame,
                    caption=caption,
                    destination=target.destination,
                    placement=target.placement,
                    render=target.render,
                    moon_scale=_moon_scale_for(config, target, source, hour),
                    headline=headline,
                    labels=labels,
                )
        finally:
            # The frames are ~4 MB each and one is downloaded every hour;
            # leaving them behind after a failure is how a checkout fills a disk.
            frame.unlink(missing_ok=True)
            if labels is not None:
                labels.unlink(missing_ok=True)

    if apply:
        apply_wallpaper(targets)
        _prune_stale_outputs(config, targets)
        logger.info("Wallpaper set: %s", caption)
    else:
        logger.info("Rendered %s: %s", output, caption)
    return caption


def _moon_scale_for(
    config: Config, target: Target, source: FrameSource, hour: MoonHour
) -> float:
    """Shrink factor keeping the Moon inside this target's screen.

    1.0 when the screen is unknown -- detection is best effort, and without it
    there is no way to tell whether anything would be cut off. That is the
    behaviour this tool always had.
    """
    if target.screen is None:
        return 1.0
    return moon_scale(
        canvas_width=config.profile.canvas_width,
        canvas_height=config.profile.canvas_height,
        screen=target.screen,
        frame_height_px=source.frame_height,
        diameter_arcsec=hour.diameter_arcsec,
    )


def _prune_stale_outputs(config: Config, targets: Sequence[Target]) -> None:
    """Delete per-monitor images left over from a run with more screens.

    Runs only after a successful apply, so a file currently on screen is never
    the one removed. Best effort: a locked leftover is not worth failing over.
    """
    keep = {target.destination for target in targets}
    for path in config.stale_monitor_outputs(keep):
        try:
            path.unlink()
            logger.info("Removed %s, left over from a previous monitor layout", path.name)
        except OSError as exc:
            logger.warning("Could not remove the stale %s (%s)", path.name, exc)


USAGE = """\
usage: moonback [--at "YYYY-MM-DD HH:MM"] [--out FILE] [--version]

With no arguments: render the current hour and set it as the wallpaper.

  --at MOMENT   Render a different moment instead. UTC unless the value
                carries an offset. Does NOT touch the desktop -- it writes to
                --out and prints the path, for previewing an eclipse or a
                supermoon without waiting for one.
  --out FILE    Where --at writes. Default: preview.tif beside back.tif.
"""


def _parse_moment(text: str) -> datetime:
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ConfigError(
            f"--at {text!r} is not a date/time I can read; try '2026-03-03 12:00'"
        ) from exc
    # Naive input means UTC: the ephemeris is UTC and guessing local here would
    # silently render a different hour than the one that was asked for.
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class Options:
    at: datetime | None = None
    out: Path | None = None


def parse_args(argv: list[str]) -> Options:
    """Parse the command line, raising ConfigError on misuse.

    Hand-rolled rather than argparse: there are two flags, and argparse would
    exit the process itself rather than let main() decide the exit code.
    """
    at: datetime | None = None
    out: Path | None = None

    remaining = list(argv)
    while remaining:
        flag = remaining.pop(0)
        if flag not in {"--at", "--out"}:
            raise ConfigError(f"unknown argument {flag!r}\n\n{USAGE}")
        if not remaining:
            raise ConfigError(f"{flag} needs a value\n\n{USAGE}")
        value = remaining.pop(0)
        if flag == "--at":
            at = _parse_moment(value)
        else:
            out = Path(value)

    if out is not None and at is None:
        raise ConfigError("--out only means something together with --at")
    return Options(at=at, out=out)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in {"-V", "--version"}:
        print(f"moonback {__version__}")
        return 0
    if argv and argv[0] in {"-h", "--help"}:
        print(USAGE)
        return 0

    try:
        options = parse_args(argv)
        config = load_config()
    except ConfigError as exc:
        # Logging is not configured yet -- the log path itself comes from config.
        print(f"moonback: {exc}", file=sys.stderr)
        return 2

    _configure_logging(config.log_file)
    logger.info(
        "Starting moonback %s (profile=%s, year=%d)",
        __version__,
        config.profile.name,
        config.year,
    )

    try:
        if options.at is None:
            print(run(config))
        else:
            # A preview must not disturb a working install: different file,
            # desktop untouched, and the year taken from the moment asked for.
            preview = options.out or config.home / "preview.tif"
            caption = run(
                replace(config, year=options.at.astimezone(UTC).year),
                options.at,
                destination=preview,
                apply=False,
            )
            print(f"{caption}\n{preview}")
    except (MoonDataError, DownloadError, RenderError) as exc:
        logger.error("%s: %s", type(exc).__name__, exc)
        print(f"moonback: {exc}", file=sys.stderr)
        if config.on_error == OnError.QUIET:
            # Chosen at install time: keep the previous wallpaper and report
            # success, so an offline laptop does not light up Task Scheduler.
            # The failure is in mbg.log either way.
            logger.info("on_error=quiet: reporting success and keeping the previous wallpaper")
            return 0
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
