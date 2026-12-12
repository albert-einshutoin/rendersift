"""Owner decision Q3: the headline recall is A (lenient), with B and C shown beside it."""
import unittest

from p0_5 import report


class HeadlineRecallTest(unittest.TestCase):
    def test_recall_cell_leads_with_a_and_shows_b_and_c(self):
        s = {"n_bug_cases": 40,
             "recall_levels": {"servo": {"lenient": 40, "element": 36, "strict": 28}}}
        self.assertEqual(report._recall(s, "servo"), "**A 40/40** (B 36/40, C 28/40)")


if __name__ == "__main__":
    unittest.main()
