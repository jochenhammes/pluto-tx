"""With --json, stdout holds events only, also when a library writes to file descriptor 1."""
import json
import subprocess
import sys
import unittest
from pathlib import Path


class StdoutTests(unittest.TestCase):
    def test_library_marks_do_not_spoil_an_event_line(self):
        code = ("import os\nfrom pluto_cli import app, runtime\napp.keep_stdout_for_events()\n"
                "os.write(1, b'aUO')\nruntime.Emitter(True).emit('shutdown')\n")
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                                cwd=Path(__file__).resolve().parents[1], check=True)
        self.assertEqual(json.loads(result.stdout.splitlines()[-1]), {"event": "shutdown"})  # imports may warn before
        self.assertNotIn("aUO", result.stdout)
        self.assertIn("aUO", result.stderr)


if __name__ == "__main__":
    unittest.main()
