"""Crater labels: an opt-in overlay that must never cost the user their wallpaper."""

from __future__ import annotations

import os
import subprocess
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from moonback import __main__ as entry
from moonback import wallpaper
from moonback.config import PROFILES, Config, ConfigError, load_config
from moonback.layout import Screen, place_native
from moonback.moondata import label_filename
from moonback.wallpaper import RenderError, compose

from .conftest import REPO_ROOT, build_mooninfo

COLLECTION_2026 = "https://svs.gsfc.nasa.gov/vis/a000000/a005500/a005587"
MOMENT = datetime(2026, 1, 1, 5, 30, tzinfo=UTC)  # hour index 5 -> frame 0006
ECLIPSE = datetime(2026, 3, 3, 11, 30, tzinfo=UTC)  # covered by eclipse_views.txt
ECLIPSE_INDEX = (31 + 28 + 2) * 24 + 11
REAL_CLIENT = httpx.Client
SPOT = place_native("bottom-right", screen=Screen(2880, 1800), point_size=26)


def config_for(home: Path, **overrides) -> Config:
    base = Config(
        home=home,
        magick="magick",
        profile=PROFILES["standard"],
        year=2026,
        connect_timeout=10.0,
        read_timeout=60.0,
        attempts=1,
        log_file=home / "mbg.log",
        crater_labels=True,
    )
    return replace(base, **overrides)


class TestSetting:
    @pytest.fixture
    def home(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        for name in list(os.environ):
            if name.startswith("MOONBACK_"):
                monkeypatch.delenv(name, raising=False)
        (tmp_path / PROFILES["standard"].canvas).write_bytes(b"")
        monkeypatch.setenv("MOONBACK_HOME", str(tmp_path))
        monkeypatch.setenv("MOONBACK_MAGICK", "python3")
        monkeypatch.delenv("MOONBACK_CRATER_LABELS", raising=False)
        return tmp_path

    def test_off_unless_asked_for(self, home: Path) -> None:
        # Existing installs must keep exactly the picture they had.
        assert load_config(datetime(2026, 6, 1, tzinfo=UTC)).crater_labels is False

    def test_read_from_the_settings_file(self, home: Path) -> None:
        (home / "moonback.toml").write_text("crater_labels = true\n", encoding="utf-8")
        assert load_config(datetime(2026, 6, 1, tzinfo=UTC)).crater_labels is True

    def test_the_environment_wins(self, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        (home / "moonback.toml").write_text("crater_labels = true\n", encoding="utf-8")
        monkeypatch.setenv("MOONBACK_CRATER_LABELS", "off")
        assert load_config(datetime(2026, 6, 1, tzinfo=UTC)).crater_labels is False

    def test_a_typo_is_refused_not_guessed(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("MOONBACK_CRATER_LABELS", "sometimes")
        with pytest.raises(ConfigError, match="crater_labels"):
            load_config(datetime(2026, 6, 1, tzinfo=UTC))


class TestUrls:
    @pytest.mark.parametrize(("index", "name"), [(0, "label.0001.png"), (8759, "label.8760.png")])
    def test_filenames_share_the_frame_numbering(self, index: int, name: str) -> None:
        assert label_filename(index) == name

    @pytest.mark.parametrize("profile", ["standard", "large"])
    def test_the_overlay_matches_the_frame_resolution(self, tmp_path: Path, profile: str) -> None:
        # Registered pixel-for-pixel only at the same size: a 3840 overlay on
        # a 5760 frame would put every name in the wrong place.
        config = config_for(tmp_path, profile=PROFILES[profile])
        frame = config.frame_url("moon.0001.tif")
        labels = config.labels_url("label.0001.png")

        assert labels.replace("/labels/label.", "/plain/moon.").replace(".png", ".tif") == frame
        assert labels.startswith(COLLECTION_2026)


class TestChooseFrame:
    def test_no_overlay_when_switched_off(self, tmp_path: Path) -> None:
        source = entry.choose_frame(config_for(tmp_path, crater_labels=False), MOMENT, 5)
        assert source.labels_url is None

    def test_the_overlay_is_for_the_same_hour_as_the_frame(self, tmp_path: Path) -> None:
        source = entry.choose_frame(config_for(tmp_path), MOMENT, 5)
        assert source.filename == "moon.0006.tif"
        assert source.labels_filename == "label.0006.png"
        assert source.labels_url == config_for(tmp_path).labels_url("label.0006.png")

    def test_never_over_the_telescopic_eclipse_frames(self, tmp_path: Path) -> None:
        (tmp_path / "data").mkdir()
        (tmp_path / "data" / "eclipse_views.txt").write_text(
            (REPO_ROOT / "data" / "eclipse_views.txt").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        source = entry.choose_frame(config_for(tmp_path), ECLIPSE, ECLIPSE_INDEX)

        assert "/plain/" in source.url and "a005587" not in source.url, "not the eclipse frame"
        assert source.labels_url is None

    def test_eclipse_hours_keep_labels_when_eclipse_imagery_is_off(self, tmp_path: Path) -> None:
        config = config_for(tmp_path, eclipse_imagery=False)
        source = entry.choose_frame(config, ECLIPSE, ECLIPSE_INDEX)
        assert source.labels_filename == "label.1476.png"


def serving(status: int, body: bytes = b"png") -> tuple[httpx.Client, list[str]]:
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        return httpx.Response(status, content=body)

    return httpx.Client(transport=httpx.MockTransport(handler)), urls


class TestFetchLabels:
    def test_a_missing_overlay_is_a_warning_not_a_failure(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        config = config_for(tmp_path)
        client, _ = serving(404)

        assert entry.fetch_labels(client, config, entry.choose_frame(config, MOMENT, 5)) is None
        assert "Crater labels unavailable" in caplog.text
        assert list(tmp_path.iterdir()) == [], "no partial download left behind"

    def test_a_network_failure_is_a_warning_not_a_failure(self, tmp_path: Path) -> None:
        config = config_for(tmp_path)

        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("offline", request=request)

        client = httpx.Client(transport=httpx.MockTransport(refuse))
        assert entry.fetch_labels(client, config, entry.choose_frame(config, MOMENT, 5)) is None

    def test_nothing_is_requested_when_switched_off(self, tmp_path: Path) -> None:
        config = config_for(tmp_path, crater_labels=False)
        client, urls = serving(200)

        assert entry.fetch_labels(client, config, entry.choose_frame(config, MOMENT, 5)) is None
        assert urls == []


@pytest.fixture
def recorded(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(list(command))
        return subprocess.CompletedProcess(command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(wallpaper.subprocess, "run", fake_run)
    return calls


def compose_with(recorded: list[list[str]], **kwargs) -> list[str]:
    compose(
        "magick",
        canvas=Path("best_small.tif"),
        moon=Path("moon.0001.tif"),
        caption="First Quarter - Phase: 49.75% Days: 7.339",
        destination=Path("back.tif"),
        placement=SPOT,
        **kwargs,
    )
    return recorded[-1]


class TestComposeCommand:
    def test_labels_go_onto_the_moon_not_the_canvas(self, recorded) -> None:
        command = compose_with(recorded, labels=Path("label.0001.png"))
        opened, closed = command.index("("), command.index(")")

        assert command[opened + 1 : closed] == ["moon.0001.tif", "label.0001.png", "-composite"]
        assert command.index("best_small.tif") < opened

    def test_labels_are_scaled_with_the_moon(self, recorded) -> None:
        # Overlay first, then resize: resizing the frame alone would leave the
        # names at full-size coordinates, off their craters.
        command = compose_with(recorded, labels=Path("label.0001.png"), moon_scale=0.5)
        inner = command[command.index("(") + 1 : command.index(")")]

        assert inner[:3] == ["moon.0001.tif", "label.0001.png", "-composite"]
        assert inner[3] == "-resize"

    def test_without_labels_the_command_is_untouched(self, recorded) -> None:
        assert compose_with(recorded, labels=None) == compose_with(recorded)
        assert "label.0001.png" not in recorded[-1]


class TestRunCleansUp:
    """The overlay is downloaded every hour; it must not pile up on disk."""

    @pytest.fixture
    def home(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        (tmp_path / "data").mkdir()
        (tmp_path / "data" / "mooninfo_2026.txt").write_text(
            build_mooninfo(datetime(2026, 1, 1, tzinfo=UTC), 24), encoding="utf-8"
        )
        monkeypatch.setattr(entry.httpx, "Client", lambda **_kw: serving_client())
        return tmp_path

    def run(self, home: Path, monkeypatch: pytest.MonkeyPatch, *, fail: bool = False) -> dict:
        seen: dict = {}

        def fake_compose(_magick, **kwargs):
            labels = kwargs["labels"]
            seen["labels"] = labels
            seen["labels_existed"] = labels is not None and labels.is_file()
            if fail:
                raise RenderError("boom")
            return kwargs["destination"]

        monkeypatch.setattr(entry, "compose", fake_compose)
        entry.run(config_for(home), MOMENT, destination=home / "out.tif", apply=False)
        return seen

    def test_the_overlay_reaches_compose_and_is_then_deleted(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = self.run(home, monkeypatch)

        assert seen["labels"] == home / "label.0006.png"
        assert seen["labels_existed"]
        assert not (home / "label.0006.png").exists()
        assert not (home / "moon.0006.tif").exists()

    def test_the_overlay_is_deleted_even_when_rendering_fails(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        with pytest.raises(RenderError):
            self.run(home, monkeypatch, fail=True)
        assert not (home / "label.0006.png").exists()


def serving_client() -> httpx.Client:
    # REAL_CLIENT, not httpx.Client: the fixture has replaced the latter.
    ok = httpx.MockTransport(lambda _request: httpx.Response(200, content=b"x"))
    return REAL_CLIENT(transport=ok)
