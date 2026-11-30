import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from netlab.__main__ import main
from netlab.ai_view import HISTORY, user_settings


class AIViewTests(unittest.TestCase):
    def command(self, *args):
        output = io.StringIO()
        with patch.object(sys, "argv", ["netlab", "ai", *args]), redirect_stdout(output):
            main()
        return output.getvalue()

    def test_last_result_can_be_read_without_another_model_call(self):
        result = {"model": "demo", "error": None, "diagnosis": {
            "status": "fault_found", "fault_type": "packet_loss",
            "suspected_location": ["h1-eth0 <-> s1-eth1"], "explanation": "Üç paket kayboldu.",
        }}
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, {"XDG_STATE_HOME": directory, "XDG_CONFIG_HOME": directory}),
            patch.object(sys, "platform", "linux"),
            patch("netlab.__main__.STATUS_PATH", Path(directory) / "monitor"),
            patch("netlab.__main__.diagnose_with_foundry", return_value=result) as model,
        ):
            self.command("h1", "h5")
            saved = self.command()
        model.assert_called_once_with("h1", "h5", settings=None)
        for value in ("h1 → h5", "Paket kaybı", "h1-eth0 <-> s1-eth1", "Üç paket kayboldu."):
            self.assertIn(value, saved)

    def test_monitor_diagnosis_is_visible_without_credentials(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_STATE_HOME": directory}):
            path = Path(directory) / "status.json"
            (path.parent / HISTORY).write_text(json.dumps({
                "source": "h2", "destination": "h3", "at": 10, "origin": "Monitör olayı",
                "result": {"error": "Foundry HTTP 401."},
            }) + "\n", encoding="utf-8")
            with patch("netlab.__main__.STATUS_PATH", path), patch.object(sys, "platform", "linux"):
                saved = self.command()
            self.assertIn("h2 → h3", saved)
            self.assertIn("Foundry HTTP 401.", saved)

    def test_logs_list_every_old_diagnosis_oldest_first(self):
        def record(source, at):
            return json.dumps({"source": source, "destination": "h9", "at": at, "origin": "test",
                               "result": {"error": "demo"}})

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_STATE_HOME": directory}):
            user = Path(directory) / "cmp4503-netlab"
            user.mkdir()
            (user / "latest-ai.json").write_text(record("old", 1), encoding="utf-8")
            (user / HISTORY).write_text(record("manual", 3) + "\n", encoding="utf-8")
            (Path(directory) / HISTORY).write_text(
                record("auto1", 2) + "\n{torn line\n" + record("auto2", 4) + "\n", encoding="utf-8")
            with (patch("netlab.__main__.STATUS_PATH", Path(directory) / "status.json"),
                  redirect_stderr(io.StringIO())):
                output = self.command("logs")
        positions = [output.index(f"{name} → h9") for name in ("old", "auto1", "manual", "auto2")]
        self.assertEqual(positions, sorted(positions))

    def test_user_config_reads_only_foundry_values_and_respects_existing_environment(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_CONFIG_HOME": directory}, clear=True):
            path = Path(directory) / "cmp4503-netlab" / "foundry.env"
            path.parent.mkdir()
            path.write_bytes(b"\xef\xbb\xbfexport NETLAB_FOUNDRY_DEPLOYMENT='model' # comment\r\n"
                             b"OTHER_OPTION=ignored\r\nNETLAB_FOUNDRY_TOKEN=\"\"\r\n")
            self.assertEqual(user_settings(), {"NETLAB_FOUNDRY_DEPLOYMENT": "model", "NETLAB_FOUNDRY_TOKEN": ""})
            os.environ["NETLAB_FOUNDRY_DEPLOYMENT"] = "other"
            self.assertIsNone(user_settings())
