"""Theme Palette: one semantic color set for both Surfaces (HUD and Workbench).

Reads Omarchy's active `colors.toml` (semantic keys such as `background`, `accent`,
`red`, `blue`); falls back to Tokyo Night whenever the file is missing or unusable,
so callers never handle a theme error.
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
            # Skip ANSI black and white: they vanish against the background or foreground.
            "range": {"category": list(self.ansi[1:7])},
        }

        @alt.theme.register(name, enable=True)
        def _theme() -> alt.theme.ThemeConfig:
            return {"config": config}

        return name


# Omarchy's own tokyo-night colors.toml values, so the fallback matches the real theme.
TOKYO_NIGHT = ThemePalette(
    name="tokyo-night",
    background="#1a1b26",
    foreground="#a9b1d6",
    accent="#7aa2f7",
    muted="#414868",
    alert="#f7768e",
    ansi=("#13141c", "#f7768e", "#9ece6a", "#e0af68", "#7aa2f7", "#ad8ee6", "#449dab", "#a9b1d6"),
    is_fallback=True,
)


HEX_COLOR = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})")
# Omarchy keeps the active theme under ~/.local/state; older installs used ~/.config.
CURRENT_THEME = ".local/state/omarchy/current/theme/colors.toml"
LEGACY_CURRENT_THEME = ".config/omarchy/current/theme/colors.toml"
# Omarchy's semantic keys in ANSI order: black, red, green, yellow, blue, magenta, cyan, white.
ANSI_KEYS = ("dark_background", "red", "green", "yellow", "blue", "magenta", "cyan", "foreground")


def default_theme_path() -> Path:
    """Omarchy's active colors.toml, preferring the current location over the legacy one."""
    current = Path.home() / CURRENT_THEME
    legacy = Path.home() / LEGACY_CURRENT_THEME
    return current if current.exists() or not legacy.exists() else legacy


def load_theme_palette(theme_path: Path | None = None) -> ThemePalette:
    try:
        # Resolve inside the try: even probing the default path can raise PermissionError.
        path = theme_path or default_theme_path()
        tokens = tomllib.loads(path.read_text(encoding="utf-8"))
        return ThemePalette(
            name=_theme_name(path),
            background=_color(tokens, "background"),
            foreground=_color(tokens, "foreground"),
            accent=_color(tokens, "accent"),
            muted=_color(tokens, "muted"),
            alert=_color(tokens, "red"),
            ansi=tuple(_color(tokens, key) for key in ANSI_KEYS),
            is_fallback=False,
        )
    except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError):  # TOMLDecodeError is a ValueError
        return TOKYO_NIGHT


def _theme_name(path: Path) -> str:
    # The active theme folder is a copy; Omarchy writes its name to a sibling theme.name.
    name_file = path.parent.parent / "theme.name"
    if path.parent.name == "theme" and name_file.is_file():
        return name_file.read_text(encoding="utf-8").strip()
    return path.parent.name


def _color(tokens: dict[str, object], key: str) -> str:
    value = tokens[key]
    if not isinstance(value, str):
        raise TypeError(f"{key} must be a color string, got {type(value).__name__}")
    if not HEX_COLOR.fullmatch(value):
        raise ValueError(f"{key} must be a hex color like #1a1b26, got {value!r}")
    return value
