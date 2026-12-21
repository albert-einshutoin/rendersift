"""P0.5 Q5: only an empty viewport diff can use a new hit's own rect."""
import unittest
from unittest.mock import Mock, patch

import numpy as np

from p0_5.analyze import localization


class LocalizationTest(unittest.TestCase):
    pair = {"type": "misaligned", "target": "card"}
    hit = {"type": "misaligned", "selector": "#card", "ids": ["card"],
           "rect": {"x": 0, "y": 925, "w": 342, "h": 371}}

    def score(self, delta, findings, before=()):
        run = Mock()
        probes = {"#card": {"x": 0, "y": 0, "w": 1, "h": 1}}
        run.detector.side_effect = [{"findings": before, "probes": probes},
                                    {"findings": findings, "probes": {}}]
        image = np.zeros((1, 2, 3), dtype=np.uint8)
        after = image.copy()
        after[0, :, 0] = delta
        with patch("p0_5.analyze.load_rgb", side_effect=[image, after]):
            return localization(run, "servo", "case", self.pair)

    def test_empty_diff_uses_hit_below_fold_even_at_tolerance(self):
        self.assertEqual(self.score([0, 25], [self.hit]), (True, 0))

    def test_empty_diff_requires_new_hit_with_rect(self):
        self.assertEqual(self.score([0, 0], []), (False, 0))
        self.assertEqual(self.score([0, 0], [self.hit], [self.hit]), (False, 0))
        self.assertEqual(self.score([0, 0], [dict(self.hit, ids=["other"])]), (False, 0))
        self.assertEqual(self.score([0, 0], [dict(self.hit, rect=None)]), (False, 0))
        self.assertEqual(self.score([0, 0], [dict(self.hit, rect={"y": 925})]), (False, 0))

    def test_nonempty_diff_requires_target_contact_regardless_of_hit(self):
        self.assertEqual(self.score([0, 26], [self.hit]), (False, 1))
        self.assertEqual(self.score([26, 0], []), (True, 1))
