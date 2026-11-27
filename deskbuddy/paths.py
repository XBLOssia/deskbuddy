"""Resolve bundled resources separately from the user's portable local data."""
from pathlib import Path
import sys


def asset_root():
    """Repository root in source mode; extracted resources in a frozen build."""
    return Path(__file__).resolve().parents[1]


def data_root():
    """Keep user data beside the executable, or in the source checkout."""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return asset_root()
