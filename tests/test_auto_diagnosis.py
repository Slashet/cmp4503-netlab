import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from netlab import monitor
from netlab.live_ping import measure_ping


def fake_host(returncode, output, errors):
    process = MagicMock(returncode=returncode)
    process.__enter__.return_value = process
    process.communicate.return_value = (output, errors)
    return SimpleNamespace(name="h1", popen=lambda *args, **kwargs: process)


class UnreachablePingTests(unittest.TestCase):
    def test_closed_source_link_is_total_loss_and_opens_event(self):
        ping = measure_ping(fake_host(2, "", "ping: connect: Network is unreachable\n"), "h5", "10.0.0.5", 3)
        self.assertEqual((ping["sent"], ping["received"], ping["loss_percent"], ping["average_rtt_ms"]),
                         (3, 0, 100.0, None))
        watcher = monitor.Monitor()
        for _ in range(watcher.repeats):
            watcher.record(("h1", "h5"), ping)
        self.assertEqual(watcher.pairs[("h1", "h5")]["event"]["symptom"], "loss")

    def test_other_ping_errors_stay_errors(self):
        with self.assertRaises(ValueError):
            measure_ping(fake_host(2, "", "ping: unknown host\n"), "h5", "10.0.0.5", 3)
