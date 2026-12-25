"""Only wheel placement/tagging customization; no native compilation."""
from setuptools import Distribution, setup
from wheel.bdist_wheel import bdist_wheel
from _sigma_build import PLATFORM_TAG, validate_native


class NativeWheel(bdist_wheel):
    def finalize_options(self):
        super().finalize_options()
        self.root_is_pure = False

    def get_tag(self):
        return "py3", "none", PLATFORM_TAG

    def run(self):
        validate_native()
        super().run()


class NativeDistribution(Distribution):
    def has_ext_modules(self):
        # Select platlib for the ctypes payload. There are no extension modules
        # or compiler commands in this distribution.
        return True


setup(distclass=NativeDistribution, cmdclass={"bdist_wheel": NativeWheel})
