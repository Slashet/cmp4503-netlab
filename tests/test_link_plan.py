import unittest

from netlab.link_plan import plan_switch_link


class SwitchLinkTests(unittest.TestCase):
    def test_link_cannot_close_an_unprotected_layer_two_loop(self):
        topology = {"hosts": [], "switches": ["s1", "s2", "s3"], "links": [
            {"left": "s1", "left_port": 1, "right": "s2", "right_port": 1},
            {"left": "s2", "left_port": 2, "right": "s3", "right_port": 1},
        ]}
        with self.assertRaises(ValueError):
            plan_switch_link(topology, "s1", "s3")
