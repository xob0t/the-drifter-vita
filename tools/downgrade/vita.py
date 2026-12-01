"""Drive the PS Vita build remotely (vitakit.downgrade.vita), plus The Drifter's probe screenshot
and background keep-awake helper used by vita_run.py, vita_sweep.py, profile_room.py and keep_awake.py.

    uv run tools/downgrade/vita.py --help
    uv run tools/downgrade/vita.py screenshot [out.png]   # probe framebuffer capture (diag builds)
"""

import contextlib
import ftplib
import io
import struct
import sys
import threading
import time
from pathlib import Path

from vitakit.downgrade import vita as _kit
from vitakit.downgrade.vita import *  # noqa: F403

KEEP_AWAKE_SECONDS = 10
SCREENSHOT_SECONDS = 20  # how long the probe gets to write a requested screenshot
_awake = None


def __getattr__(name):
    return getattr(_kit, name)


def keep_awake():
    """Keeps the console from sleeping while a console test script runs."""
    global _awake
    if _awake:
        return

    def tick():
        while True:
            _kit.nudge()
            time.sleep(KEEP_AWAKE_SECONDS)

    _awake = threading.Thread(target=tick, daemon=True)
    _awake.start()


def screenshot(out: Path):
    """Asks the parity probe for a screenshot of the game's frame and saves it."""
    remote = _kit.REMOTE
    with _kit.ftp() as connection:
        with contextlib.suppress(ftplib.error_perm):
            connection.delete(f'{remote}/screenshot.raw')
        connection.storbinary(f'STOR {remote}/screenshot.req', io.BytesIO(b'1'))
        deadline = time.time() + SCREENSHOT_SECONDS
        while time.time() < deadline:
            time.sleep(0.5)
            if any(n.rsplit('/', 1)[-1] == 'screenshot.raw' for n in connection.nlst(remote)):
                buffer = io.BytesIO()
                connection.retrbinary(f'RETR {remote}/screenshot.raw', buffer.write)
                break
        else:
            sys.exit('No screenshot: is a diag build running? See the log command.')
    from PIL import Image

    data = buffer.getvalue()
    width, height = struct.unpack('<ii', data[:8])
    image = Image.frombuffer('RGBA', (width, height), data[8 : 8 + width * height * 4], 'raw', 'RGBA', 0, -1)
    out.parent.mkdir(parents=True, exist_ok=True)
    image.convert('RGB').save(out)
    print(f'saved {out} ({width}x{height})')


def main():
    if sys.argv[1:2] == ['screenshot'] and '--help' not in sys.argv[2:]:
        out = Path(sys.argv[2]) if len(sys.argv) > 2 else _kit.OUT / 'screenshot.png'
        try:
            screenshot(out)
        except (_kit.Unreachable, _kit.Incomplete) as error:
            sys.exit(str(error))
        return
    _kit.main()


if __name__ == '__main__':
    main()
