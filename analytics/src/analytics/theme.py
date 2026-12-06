"""Theme Palette: one semantic color set for both Surfaces (HUD and Workbench).

Reads Omarchy's active `colors.toml`; falls back to Tokyo Night whenever the
file is missing or unusable, so callers never handle a theme error.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

import altair as alt


@dataclass(frozen=True, slots=True)
class ThemePalette:
    name: str
    background: str
    foreground: str
    accent: str
    muted: str
    alert: str
    ansi: tuple[str, ...]
    is_fallback: bool

    def apply_altair_theme(self) -> str:
        """Register this palette as an Altair theme, enable it, and return its name."""
        name = f"omarchy-{self.name}"
        axis = {
            "domainColor": self.muted,
            "gridColor": self.muted,
            "tickColor": self.muted,
            "labelColor": self.foreground,
            "titleColor": self.foreground,
        }
        config = {
            "background": self.background,
            "view": {"stroke": self.muted},
            "title": {"color": self.foreground},
            "axis": axis,
            "legend": {"labelColor": self.foreground, "titleColor": self.foreground},
            "mark": {"color": self.accent},
            "range": {"category": list(self.ansi)},
        }

        @alt.theme.register(name, enable=True)
        def _theme() -> alt.theme.ThemeConfig:
            return {"config": config}

        return name


TOKYO_NIGHT = ThemePalette(
    name="tokyo-night",
    background="#1a1b26",
    foreground="#c0caf5",
    accent="#7aa2f7",
    muted="#565f89",
    alert="#f7768e",
    ansi=("#15161e", "#f7768e", "#9ece6a", "#e0af68", "#7aa2f7", "#bb9af7", "#7dcfff", "#a9b1d6"),
    is_fallback=True,
)


HEX_COLOR = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})")
DEFAULT_THEME_PATH = Path.home() / ".config/omarchy/current/theme/colors.toml"


def load_theme_palette(theme_path: Path | None = None) -> ThemePalette:
    path = theme_path or DEFAULT_THEME_PATH
    try:
        tokens = tomllib.loads(path.read_text(encoding="utf-8"))
        return ThemePalette(
            # `current/theme` links to the active theme's folder, which carries its name.
            name=path.resolve().parent.name,
            background=_color(tokens, "background"),
            foreground=_color(tokens, "foreground"),
            accent=_color(tokens, "accent"),
            # Omarchy themes may omit muted/red; derive them from the ANSI slots.
            muted=_color(tokens, "muted" if "muted" in tokens else "color8"),
            alert=_color(tokens, "red" if "red" in tokens else "color1"),
            ansi=tuple(_color(tokens, f"color{i}") for i in range(8)),
            is_fallback=False,
        )
    except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError):  # TOMLDecodeError is a ValueError
        return TOKYO_NIGHT


def _color(tokens: dict[str, object], key: str) -> str:
    value = tokens[key]
    if not isinstance(value, str):
        raise TypeError(f"{key} must be a color string, got {type(value).__name__}")
    if not HEX_COLOR.fullmatch(value):
        raise ValueError(f"{key} must be a hex color like #1a1b26, got {value!r}")
    return value
