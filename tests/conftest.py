"""Import the plugin under a host-style package name, regardless of checkout name."""

import sys
import types
from pathlib import Path

PACKAGE_NAME = "planet_assistant_test_plugin"
package = types.ModuleType(PACKAGE_NAME)
package.__path__ = [str(Path(__file__).resolve().parents[1])]
sys.modules[PACKAGE_NAME] = package
