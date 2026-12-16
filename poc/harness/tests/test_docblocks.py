"""p0.docblocks.fill: the marker contract that report_sync relies on."""
import unittest

from p0.docblocks import fill

BLOCKS = {"table": lambda: ["| a |", "|---|", "| 1 |"], "count": lambda: "3 of 4"}


class FillTest(unittest.TestCase):
    def test_regenerates_block_and_inline_regions_and_keeps_prose(self):
        doc = ("Intro `<!-- x:NAME -->` stays.\n<!-- x:table -->\nstale\n<!-- /x:table -->\n"
               "It found <!-- x:count -->2 of 4<!-- /x:count --> cases, and again <!-- x:count --><!-- /x:count -->.\n")
        self.assertEqual(fill(doc, "x", BLOCKS, "doc"),
                         "Intro `<!-- x:NAME -->` stays.\n<!-- x:table -->\n| a |\n|---|\n| 1 |\n<!-- /x:table -->\n"
                         "It found <!-- x:count -->3 of 4<!-- /x:count --> cases, and again "
                         "<!-- x:count -->3 of 4<!-- /x:count -->.\n")

    def test_marker_errors(self):
        ok = "<!-- x:table --><!-- /x:table --><!-- x:count --><!-- /x:count -->"
        cases = {
            "unknown": ok + "<!-- x:other --><!-- /x:other -->",
            "missing": "<!-- x:table --><!-- /x:table -->",
            "unclosed": ok + "<!-- x:count -->",
            "crossed": "<!-- x:table --><!-- x:count --><!-- /x:table --><!-- /x:count -->",
        }
        for why, doc in cases.items():
            with self.subTest(why), self.assertRaisesRegex(ValueError, why if why != "crossed" else "not closed"):
                fill(doc, "x", BLOCKS, "doc")

    def test_inline_value_with_line_break_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "line break"):
            fill("<!-- x:count --><!-- /x:count -->", "x", {"count": lambda: "a\nb"}, "doc")


if __name__ == "__main__":
    unittest.main()
