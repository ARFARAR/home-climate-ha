"""Tests import the pure cores without importing the integration itself.

`home_climate` is registered here as an empty package that only knows where its sub-packages live, so
`home_climate.climate` and `home_climate.profile` load with their relative imports intact while
`home_climate/__init__.py` (Home Assistant code) is never executed.
"""
import pathlib
import sys
import types

INTEGRATION_NAME = "home_climate"
INTEGRATION_DIR = pathlib.Path(__file__).resolve().parent.parent / "custom_components" / INTEGRATION_NAME

if INTEGRATION_NAME not in sys.modules:
    package = types.ModuleType(INTEGRATION_NAME)
    package.__path__ = [str(INTEGRATION_DIR)]
    sys.modules[INTEGRATION_NAME] = package
