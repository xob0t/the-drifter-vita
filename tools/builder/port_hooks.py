"""The Drifter's builder hooks (port.toml [builder] hooks): finish adds the native plugins
(DrifterClock.suprx and DrifterTrophy.suprx) as pipeline.py build does, and package makes the VPK
for make.py --vpk."""

import sys
from pathlib import Path

from vitakit.builder import hooks

DOWNGRADE = Path(__file__).resolve().parents[1] / 'downgrade'


def port_pipeline():
    if str(DOWNGRADE) not in sys.path:
        sys.path.insert(0, str(DOWNGRADE))
    import pipeline

    return pipeline.PIPELINE


def finish(out):
    port_pipeline().native_plugins(out)


def package(out):
    from vitakit.downgrade.pipeline import package_vita

    package_vita(out)


hooks.register('finish', finish)
hooks.register('package', package)
