"""The locks (vitakit.downgrade.lock): `uv run tools/downgrade/lock.py --help` lists the commands. The port's tools
import vitakit.downgrade.lock itself."""

import sys

from vitakit.downgrade.lock import main

if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
