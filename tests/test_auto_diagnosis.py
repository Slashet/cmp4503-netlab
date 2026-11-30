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


class AutoDiagnosisTests(unittest.TestCase):
    def run_monitor(self, directory, diagnose):
        """Drive the real main loop with a permanently lossy pair until one diagnosis is saved."""
        snapshot = {"lab_id": "lab", "addresses": {"h1": "10.0.0.1", "h2": "10.0.0.2"}}
        loss = {"sent": 3, "received": 0, "loss_percent": 100.0, "average_rtt_ms": None}
        run = Path(directory) / "run"
        run.mkdir(exist_ok=True)
        history = run / "ai-history.jsonl"

        class Stop:
            rounds = 0

            def is_set(self):
                self.rounds += 1
                return self.rounds > 200 or (history.exists() and self.rounds > 5 and diagnose.called)

            def wait(self, seconds):
                monitor.time.sleep(0.01)

        with (
            patch.dict(os.environ, {"STATE_DIRECTORY": str(Path(directory) / "state"),
                                    "NETLAB_FOUNDRY_ENDPOINT": "https://lab.openai.azure.com",
                                    "NETLAB_FOUNDRY_DEPLOYMENT": "demo", "NETLAB_FOUNDRY_API_KEY": "x"}),
            patch.object(monitor, "STATUS_PATH", run / "status.json"),
            patch.object(monitor, "Event", Stop),
            patch.object(monitor.signal, "signal"),
            patch.object(monitor, "diagnose_with_foundry", diagnose),
            patch.object(monitor, "request_measure",
                         side_effect=lambda request: snapshot if request["action"] == "inspect" else loss),
        ):
            monitor.main()
        return history

    def test_loss_triggers_ai_and_result_survives_monitor_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "state").mkdir()
            diagnose = MagicMock(return_value={"error": None, "model": "demo", "diagnosis": {
                "status": "fault_found", "fault_type": "packet_loss", "suspected_location": [],
                "explanation": "Kayıp var.", "next_check": None}})
            history = self.run_monitor(directory, diagnose)
            self.assertEqual(diagnose.call_args.args[:2], ("h1", "h2"))
            records = [json.loads(line) for line in history.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(records[0]["result"]["diagnosis"]["explanation"], "Kayıp var.")

            history.unlink()  # systemd clears the runtime directory on stop
            with patch.dict(os.environ, {"STATE_DIRECTORY": str(Path(directory) / "state")}), \
                    patch.object(monitor, "STATUS_PATH", history.with_name("status.json")):
                monitor.history_paths()
            self.assertEqual(json.loads(history.read_text(encoding="utf-8")), records[0])
