"""Theme Palette loading: Omarchy colors.toml with Tokyo Night fallback."""

from __future__ import annotations

from pathlib import Path

import altair as alt
import pytest

from analytics.theme import load_theme_palette

# Omarchy's catppuccin theme, verbatim (github.com/basecamp/omarchy@55c7264,
# themes/catppuccin/colors.toml, MIT licence).
CATPPUCCIN_TOML = """
mode = "dark"

accent = "#89b4fa"
selection = "#45475a"
muted = "#585b70"

background = "#1e1e2e"
dark_background = "#161622"
darker_background = "#101019"
lighter_background = "#313244"

foreground = "#cdd6f4"
dark_foreground = "#6c7086"
light_foreground = "#bac2de"
bright_foreground = "#cdd6f4"

red = "#f38ba8"
yellow = "#f9e2af"
orange = "#f6b6ab"
green = "#a6e3a1"
cyan = "#94e2d5"
blue = "#89b4fa"
magenta = "#f5c2e7"
brown = "#7b5b55"

bright_red = "#f38ba8"
bright_yellow = "#f9e2af"
bright_green = "#a6e3a1"
bright_cyan = "#94e2d5"
bright_blue = "#89b4fa"
bright_magenta = "#f5c2e7"

# Catppuccin's mauve, which the palette above has no key for, for the app icons.
icon_mark = "#cba6f7"
"""


def write_theme(root: Path, name: str, body: str) -> Path:
    theme_dir = root / "themes" / name
    theme_dir.mkdir(parents=True)
    path = theme_dir / "colors.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_omarchy_colors_toml_becomes_the_theme_palette(tmp_path: Path) -> None:
    palette = load_theme_palette(write_theme(tmp_path, "catppuccin", CATPPUCCIN_TOML))

    assert palette.is_fallback is False
    assert palette.name == "catppuccin"
    assert (palette.background, palette.foreground, palette.accent) == (
        "#1e1e2e",
        "#cdd6f4",
        "#89b4fa",
    )
    assert (palette.muted, palette.alert) == ("#585b70", "#f38ba8")
    # ANSI order: black, red, green, yellow, blue, magenta, cyan, white.
    assert palette.ansi == (
        "#161622",
        "#f38ba8",
        "#a6e3a1",
        "#f9e2af",
        "#89b4fa",
        "#f5c2e7",
        "#94e2d5",
        "#cdd6f4",
    )


def test_the_active_theme_is_named_by_omarchys_theme_name_file(tmp_path: Path) -> None:
    current = tmp_path / ".local/state/omarchy/current"
    (current / "theme").mkdir(parents=True)
    (current / "theme" / "colors.toml").write_text(CATPPUCCIN_TOML, encoding="utf-8")
    (current / "theme.name").write_text("catppuccin\n", encoding="utf-8")

    palette = load_theme_palette(current / "theme" / "colors.toml")

    assert palette.name == "catppuccin"


def test_default_path_is_omarchys_current_theme_with_legacy_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    legacy = tmp_path / ".config/omarchy/current/theme"
    legacy.mkdir(parents=True)
    (legacy / "colors.toml").write_text(CATPPUCCIN_TOML, encoding="utf-8")
    assert load_theme_palette().background == "#1e1e2e"  # pre-2026 Omarchy layout

    current = tmp_path / ".local/state/omarchy/current/theme"
    current.mkdir(parents=True)
    (current / "colors.toml").write_text(
        CATPPUCCIN_TOML.replace('background = "#1e1e2e"', 'background = "#000000"'),
        encoding="utf-8",
    )
    assert load_theme_palette().background == "#000000"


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
    assert config["range"]["category"] == list(palette.ansi[1:7])  # no black/white
