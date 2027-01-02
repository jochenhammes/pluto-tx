import gc
import sys
import unittest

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
