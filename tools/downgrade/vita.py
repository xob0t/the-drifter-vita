"""Drive the PS Vita build remotely (vitakit.downgrade.vita), plus The Drifter's probe screenshot
command (diag builds) and `-diag` default build.

    uv run tools/downgrade/vita.py --help
    uv run tools/downgrade/vita.py screenshot [out.png]   # probe framebuffer capture (diag builds)
"""

import argparse
import contextlib
import ftplib
import io
import re
import struct
import sys
import time
from pathlib import Path

from vitakit.downgrade import vita as _kit
from vitakit.downgrade.vita import *  # noqa: F403

SCREENSHOT_SECONDS = 20  # how long the probe gets to write a requested screenshot
# Subcommands of vitakit.downgrade.vita that use --build.
BUILD_COMMANDS = frozenset({'sync', 'seed', 'install', 'run', 'crashes'})
# Options of vitakit.downgrade.vita that always consume the next argument.
_VALUE_OPTIONS = frozenset({'--build', '--tail', '--thread', '--dump', '--build-wait'})
_SCREENSHOT_HELP = "  screenshot [out.png]  ask the probe for a screenshot of the game's frame (diag builds only)\n"
_SHOT_LINE = '  shot [out.png]        system screenshot of whatever is displayed (any build)\n'


def __getattr__(name):
    return getattr(_kit, name)


def diag_build() -> Path:
    """The Drifter's diag PS Vita build folder (builds/drifter-<version>-vita-diag)."""
    plain = _kit.build_folder('vita')
    return plain.with_name(plain.name + '-diag')


def _command_in(argv):
    """First positional command name in argv (matching vitakit.downgrade.vita's options), or None."""
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == '--':
            return argv[i + 1] if i + 1 < len(argv) else None
        if arg in _VALUE_OPTIONS:
            i += 2
            continue
        if arg == '--prev':
            i += 2 if i + 1 < len(argv) and re.fullmatch(r'[+-]?\d+', argv[i + 1]) else 1
            continue
        if arg.startswith('-'):
            i += 1
            continue
        return arg
    return None


def with_diag_default(argv):
    """Inject `--build <diag>` when none is given and the diag build exists, for subcommands that take --build."""
    argv = list(argv)
    if '--help' in argv or any(arg == '--build' or arg.startswith('--build=') for arg in argv):
        return argv
    if _command_in(argv) not in BUILD_COMMANDS:
        return argv
    diag = diag_build()
    if not diag.exists():
        return argv
    return ['--build', str(diag), *argv]


def screenshot_parser():
    parser = argparse.ArgumentParser(
        prog=f'{Path(sys.argv[0]).name} screenshot',
        description="Ask the parity probe for a screenshot of the game's frame (diag builds only).",
    )
    parser.add_argument('out', nargs='?', type=Path, help='output PNG path (default: artifacts/vita/screenshot.png)')
    return parser


class _Parser(argparse.ArgumentParser):
    def __init__(self, *args, description=None, **kwargs):
        if description == _kit.__doc__:
            if _SHOT_LINE in description:
                description = description.replace(_SHOT_LINE, _SHOT_LINE + _SCREENSHOT_HELP, 1)
            else:
                description = description.rstrip('\n') + '\n' + _SCREENSHOT_HELP
        super().__init__(*args, description=description, **kwargs)

    def add_argument(self, *args, **kwargs):
        if args == ('command',) and 'choices' in kwargs:
            kwargs = {**kwargs, 'choices': [*kwargs['choices'], 'screenshot']}
        elif args == ('--build',):
            kwargs = {
                **kwargs,
                'help': 'Vita build folder (default: builds/drifter-<version>-vita-diag if present, else -vita)',
            }
        return super().add_argument(*args, **kwargs)


class _ArgparseProxy:
    ArgumentParser = _Parser

    def __getattr__(self, name):
        return getattr(argparse, name)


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


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ['screenshot'] or ('--help' not in argv and _command_in(argv) == 'screenshot'):
        rest = argv[1:] if argv[:1] == ['screenshot'] else [a for a in argv if a != 'screenshot']
        args = screenshot_parser().parse_args(rest)
        out = args.out or _kit.OUT / 'screenshot.png'
        try:
            screenshot(out)
        except (_kit.Unreachable, _kit.Incomplete) as error:
            sys.exit(str(error))
        return
    argv = with_diag_default(argv)
    prev_argv, prev_argparse = sys.argv, _kit.argparse
    sys.argv = [sys.argv[0], *argv]
    _kit.argparse = _ArgparseProxy()
    try:
        _kit.main()
    finally:
        sys.argv, _kit.argparse = prev_argv, prev_argparse


if __name__ == '__main__':
    main()
