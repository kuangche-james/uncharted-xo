"""Theme Palette loading: Omarchy colors.toml with Tokyo Night fallback."""

from __future__ import annotations

from pathlib import Path

import altair as alt
import pytest

from analytics.theme import load_theme_palette

CATPPUCCIN_TOML = """
accent = "#89b4fa"
foreground = "#cdd6f4"
background = "#1e1e2e"
muted = "#6c7086"
red = "#f38ba8"
color0 = "#45475a"
color1 = "#f38ba8"
color2 = "#a6e3a1"
color3 = "#f9e2af"
color4 = "#89b4fa"
color5 = "#f5c2e7"
color6 = "#94e2d5"
color7 = "#bac2de"
"""


def write_theme(root: Path, name: str, body: str) -> Path:
    theme_dir = root / "themes" / name
    theme_dir.mkdir(parents=True)
    path = theme_dir / "colors.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_valid_colors_toml_becomes_the_theme_palette(tmp_path: Path) -> None:
    palette = load_theme_palette(write_theme(tmp_path, "catppuccin", CATPPUCCIN_TOML))

    assert palette.is_fallback is False
    assert palette.name == "catppuccin"
    assert (palette.background, palette.foreground, palette.accent) == (
        "#1e1e2e",
        "#cdd6f4",
        "#89b4fa",
    )
    assert (palette.muted, palette.alert) == ("#6c7086", "#f38ba8")
    assert palette.ansi == (
        "#45475a",
        "#f38ba8",
        "#a6e3a1",
        "#f9e2af",
        "#89b4fa",
        "#f5c2e7",
        "#94e2d5",
        "#bac2de",
    )


def test_missing_colors_toml_falls_back_to_tokyo_night(tmp_path: Path) -> None:
    palette = load_theme_palette(tmp_path / "absent" / "colors.toml")

    assert palette.is_fallback is True
    assert palette.name == "tokyo-night"
    assert palette.background == "#1a1b26"
    assert palette.accent == "#7aa2f7"


@pytest.mark.parametrize(
    "body",
    [
        CATPPUCCIN_TOML.replace('accent = "#89b4fa"', "accent = #89b4fa"),
        CATPPUCCIN_TOML.replace('accent = "#89b4fa"', ""),
        CATPPUCCIN_TOML.replace('accent = "#89b4fa"', "accent = 7"),
        CATPPUCCIN_TOML.replace('accent = "#89b4fa"', 'accent = "not-a-color"'),
    ],
    ids=["invalid-toml", "missing-accent", "non-string-token", "not-a-hex-color"],
)
def test_malformed_colors_toml_falls_back_to_tokyo_night(tmp_path: Path, body: str) -> None:
    palette = load_theme_palette(write_theme(tmp_path, "broken", body))

    assert palette.is_fallback is True
    assert palette.name == "tokyo-night"


def test_applying_a_palette_makes_it_the_active_altair_theme(tmp_path: Path) -> None:
    palette = load_theme_palette(write_theme(tmp_path, "catppuccin", CATPPUCCIN_TOML))

    name = palette.apply_altair_theme()

    assert alt.theme.active == name
    config = alt.theme.get()()["config"]
    assert config["background"] == "#1e1e2e"
    assert config["range"]["category"] == list(palette.ansi)


def test_muted_and_red_derive_from_ansi_slots_when_absent(tmp_path: Path) -> None:
    body = (
        CATPPUCCIN_TOML.replace('muted = "#6c7086"', "").replace('red = "#f38ba8"', "")
        + 'color8 = "#585b70"\n'
    )

    palette = load_theme_palette(write_theme(tmp_path, "catppuccin", body))

    assert palette.is_fallback is False
    assert (palette.muted, palette.alert) == ("#585b70", "#f38ba8")
