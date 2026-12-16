"""report_sync.committed: line ends from a core.autocrlf checkout are not a difference; anything else is."""
import unittest

import report_sync


class CommittedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        files, errors = report_sync.generated()
        assert not errors, errors
        # what the check compares: (path, committed bytes as in an LF checkout, expected text)
        cls.files = [(path, path.read_bytes().replace(b"\r\n", b"\n") if path.suffix != ".csv" else path.read_bytes(),
                      want) for path, want in files]

    def crlf(self, data: bytes) -> bytes:
        return data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")

    def test_crlf_checkout_of_unchanged_files_matches(self):
        texts = [(p, d, w) for p, d, w in self.files if p.suffix != ".csv"]
        self.assertGreater(len(texts), 0)
        for path, data, want in texts:
            with self.subTest(path.name):
                self.assertEqual(report_sync.committed(path, data), want)
                self.assertEqual(report_sync.committed(path, self.crlf(data)), want)

    def test_value_change_in_a_crlf_copy_still_differs(self):
        path, data, want = next((p, d, w) for p, d, w in self.files if p.name == "p0_6-teardown.md")
        changed = self.crlf(data).replace(b"6 processes per 600 jobs", b"7 processes per 600 jobs", 1)
        self.assertNotEqual(changed, self.crlf(data))
        self.assertNotEqual(report_sync.committed(path, changed), want)
        lone_cr = self.crlf(data).replace(b"\r\n", b"\r", 1)
        self.assertNotEqual(report_sync.committed(path, lone_cr), want)

    def test_csv_line_ends_are_compared_exactly(self):
        csvs = [(p, d, w) for p, d, w in self.files if p.suffix == ".csv"]
        self.assertGreater(len(csvs), 0)
        for path, data, want in csvs:
            with self.subTest(path.name):
                self.assertEqual(report_sync.committed(path, data), want)
                self.assertNotEqual(report_sync.committed(path, data.replace(b"\r\n", b"\n", 1)), want)


if __name__ == "__main__":
    unittest.main()
