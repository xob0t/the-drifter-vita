"""Build The Drifter for the PS Vita: set up, then run the pipeline's stages (vitakit.build).

    uv run build.py

`uv run build.py --help` lists the options; docs/build.md describes the tools.
"""

from vitakit.build import entry

if __name__ == '__main__':
    entry()
