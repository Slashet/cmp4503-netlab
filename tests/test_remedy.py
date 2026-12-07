import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from netlab import faults, monitor
from netlab.ai_view import save_result, show_result
from netlab.remedy import apply_remedy, target_link


def found(fault_type, *sites):
    return {"status": "fault_found", "fault_type": fault_type, "suspected_location": list(sites),
            "evidence": [], "explanation": "x", "next_check": None}


class TargetLinkTests(unittest.TestCase):
    def test_only_a_single_named_link_is_fixable(self):
        self.assertEqual(target_link(found("link_failure", "s1-eth3 <-> s2-eth3")), ("s1-eth3", "s2-eth3"))
        self.assertEqual(target_link(found("packet_loss", "s1-eth3", "s2-eth3")), ("s1-eth3", "s2-eth3"))
        self.assertIsNone(target_link(found("packet_loss", "s1-eth3")))
        self.assertIsNone(target_link(found("high_delay", "a <-> b", "c <-> d")))
        self.assertIsNone(target_link({"status": "inconclusive", "fault_type": "unknown",
                                       "suspected_location": ["a <-> b"]}))


class ApplyRemedyTests(unittest.TestCase):
    def test_fix_is_verified_and_shown(self):
        requests = []

        def measure(request):
            requests.append(request)
            if request["action"] == "remedy":
                return {"action": "link_up", "left": "s1-eth3", "right": "s2-eth3"}
            return {"sent": 5, "received": 5, "average_rtt_ms": 0.1}

        result = {"diagnosis": found("link_failure", "s1-eth3 <-> s2-eth3")}
        result["remedy"] = apply_remedy("h1", "h3", result, measure)
        self.assertEqual(requests[0], {"action": "remedy", "fault_type": "link_failure",
                                       "left": "s1-eth3", "right": "s2-eth3"})
        self.assertTrue(result["remedy"]["resolved"])
        output = io.StringIO()
        with redirect_stdout(output):
            show_result(save_result("h1", "h3", "Monitör olayı", result))
        self.assertIn("linkinin iki ucu açıldı. Doğrulama: 5/5 ping yanıtlandı, sorun giderildi.",
                      output.getvalue())

    def test_refused_fix_is_reported_not_raised(self):
        def measure(request):
            raise ValueError("Otomatik çözüm kapalı.")

        remedy = apply_remedy("h1", "h3", {"diagnosis": found("high_delay", "a <-> b")}, measure)
        self.assertEqual((remedy["applied"], remedy["reason"]), (False, "Otomatik çözüm kapalı."))


class FaultsRemedyTests(unittest.TestCase):
    def setUp(self):
        left = SimpleNamespace(name="s1-eth3", node="s1")
        right = SimpleNamespace(name="s2-eth3", node="s2")
        self.faults = faults.Faults(SimpleNamespace(links=[SimpleNamespace(intf1=left, intf2=right)]))
        self.removed = []
        self.patches = [patch.object(faults, "remove_effect",
                                     lambda interface, kind: self.removed.append((interface.name, kind))),
                        patch.object(faults, "log_fault", lambda event, record: None)]
        for item in self.patches:
            item.start()
        self.addCleanup(lambda: [item.stop() for item in self.patches])

    def register(self, kind):
        self.faults.active[("s1-eth3", "s2-eth3")] = {
            "record": {"kind": kind}, "endpoints": [self.faults.network.links[0].intf1], "deadline": None}

    def test_matching_fix_closes_registered_fault(self):
        self.register("loss")
        result = self.faults.remedy({"fault_type": "high_delay", "left": "s1-eth3", "right": "s2-eth3"})
        self.assertEqual(result["action"], "netem_removed")
        self.assertEqual(self.faults.active, {})

    def test_wrong_fix_leaves_registered_fault_in_place(self):
        self.register("down")
        self.faults.remedy({"fault_type": "packet_loss", "left": "s2-eth3", "right": "s1-eth3"})
        self.assertIn(("s1-eth3", "s2-eth3"), self.faults.active)
        self.assertEqual(self.removed, [("s2-eth3", "netem"), ("s1-eth3", "netem")])

    def test_unknown_fault_type_is_rejected(self):
        with self.assertRaises(ValueError):
            self.faults.remedy({"fault_type": "unknown", "left": "s1-eth3", "right": "s2-eth3"})


class MonitorAutofixTests(unittest.TestCase):
    def test_monitor_fixes_only_when_enabled(self):
        diagnosis = {"diagnosis": found("link_failure", "a <-> b")}
        for enabled in (False, True):
            with (patch.object(monitor, "diagnose_with_foundry", lambda *args: dict(diagnosis)),
                  patch.object(monitor, "autofix_enabled", lambda: enabled),
                  patch.object(monitor, "apply_remedy", lambda *args: {"applied": False, "reason": "r"}),
                  redirect_stdout(io.StringIO())):
                result = monitor.diagnose_and_fix("h1", "h3", None)
            self.assertEqual("remedy" in result, enabled)
