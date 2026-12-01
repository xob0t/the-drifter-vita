"""Paths, constants and small helpers shared by pipeline.py, its rule modules and the other tools
(vitakit.common, configured by port.toml)."""

from vitakit import common as _common
from vitakit.common import *  # noqa: F403


def __getattr__(name):
    return getattr(_common, name)
