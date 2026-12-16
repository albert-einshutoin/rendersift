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
        ok = "T <!-- x:table --><!-- /x:table --><!-- x:count --><!-- /x:count -->"
        cases = {
            "unknown": ok + "<!-- x:other --><!-- /x:other -->",
            "missing": "T <!-- x:table --><!-- /x:table -->",
            "unclosed": ok + "<!-- x:count -->",
            "crossed": "T <!-- x:table --><!-- x:count --><!-- /x:table --><!-- /x:count -->",
        }
        for why, doc in cases.items():
            with self.subTest(why), self.assertRaisesRegex(ValueError, why if why != "crossed" else "not closed"):
                fill(doc, "x", BLOCKS, "doc")

    def test_inline_value_with_line_break_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "line break"):
            fill("T <!-- x:count --><!-- /x:count -->", "x", {"count": lambda: "a\nb"}, "doc")

    def test_marker_that_would_swallow_markdown_is_an_error(self):
        # GFM starts an HTML block at a line-leading `<!--`; the rest of that line is then not Markdown.
        table = "<!-- x:table -->\n<!-- /x:table -->\n"
        swallowing = {
            "paragraph": "<!-- x:count -->3<!-- /x:count --> cases, see [a](b).\n",
            "indented": "   <!-- x:count -->3<!-- /x:count --> cases\n",
            "list item": "- <!-- x:count -->3<!-- /x:count --> cases\n",
            "ordered item": "2. <!-- x:count -->3<!-- /x:count --> cases\n",
            "quote": "> <!-- x:count -->3<!-- /x:count --> cases\n",
            "after block": "T <!-- x:count --><!-- /x:count -->\n<!-- x:table -->\n<!-- /x:table --> **more**\n",
        }
        for why, doc in swallowing.items():
            doc = doc if "x:table" in doc else table + doc
            with self.subTest(why), self.assertRaisesRegex(ValueError, ":[0-9]+: x:.* raw HTML"):
                fill(doc, "x", BLOCKS, "doc")
        safe = table + "It found <!-- x:count --><!-- /x:count --> cases.\n- item <!-- x:count --><!-- /x:count -->\n"
        self.assertIn("It found <!-- x:count -->3 of 4", fill(safe, "x", BLOCKS, "doc"))


if __name__ == "__main__":
    unittest.main()
