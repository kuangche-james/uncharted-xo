"""Taipei Urban Pulse analytics package."""

from pathlib import Path

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures"

__all__ = ["FIXTURES_DIR"]
