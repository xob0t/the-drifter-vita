"""The Drifter's builder hooks (port.toml [builder] hooks): make.py --vpk packages the build as the pipeline's package
stage does. The pipeline adds the native plugins after make.make itself."""

from vitakit.builder import hooks


def package(out):
    from vitakit.downgrade.pipeline import package_vita

    package_vita(out)


hooks.register('package', package)
