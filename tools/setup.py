r"""Install what the pipeline needs into the shared tools folder (%LOCALAPPDATA%\vita-port-kit), then check it:
vitakit.setup, with The Drifter's names from port.toml. `uv run tools/setup.py --help` lists the options."""

from vitakit.setup import main

if __name__ == '__main__':
    main()
