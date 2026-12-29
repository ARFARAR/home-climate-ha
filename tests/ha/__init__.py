"""Tests of the Home Assistant shell in a real Home Assistant with fake entities and actions.

    python -m pytest tests/ha        from the root of the repository, with homeassistant and
                                     pytest-homeassistant-custom-component installed

`python3 -m unittest` skips the whole package, with and without Home Assistant.
"""
import importlib.util
import sys
import unittest

if importlib.util.find_spec("homeassistant") is None:
    raise unittest.SkipTest("Home Assistant is not installed")
if "pytest" not in sys.modules:
    raise unittest.SkipTest("these tests run with pytest only")
