"""Build the PS Vita player from the translated project without Unity, in one go (vitakit.builder.make).

uv run tools/builder/make.py [--out dir] [--vpk] [--serial]
"""

import sys

from vitakit.builder.make import main, make  # noqa: F401  (pipeline.py calls make.make)

if __name__ == '__main__':
    sys.exit(main())
