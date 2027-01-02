import gc
import os
import sys
import unittest

# Several window tests have limits in pixels; a desktop's larger fonts break them. Takes effect because this
# package is imported before the first QApplication is made.
os.environ["QT_FONT_DPI"] = "96"

# The window tests close their windows and drop them. Their reference cycles are then freed whenever Python's
# collector happens to run -- also in the middle of building the next window, where Qt trips over the half
# destroyed waterfall of an earlier one and the process dies with a segmentation fault. Collect them right away,
# between two tests. (The applications keep their one waterfall until they exit.)
_do_cleanups = unittest.TestCase.doCleanups


def _do_cleanups_then_collect(self):
    try:
        return _do_cleanups(self)
    finally:
        if "PyQt5.QtWidgets" in sys.modules:
            gc.collect()


unittest.TestCase.doCleanups = _do_cleanups_then_collect
