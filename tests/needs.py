"""Skips for tests that need a component which only ./install.sh brings."""
import unittest

from pluto_tx import js8_message

jsc = unittest.skipUnless(js8_message.jsc_available(),
                          "JS8 word lists missing (js8call/jsc.json) -- ./install.sh js8")
