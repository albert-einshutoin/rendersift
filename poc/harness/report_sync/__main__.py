import argparse
import sys

import report_sync

if __name__ == "__main__":  # the harness CI job imports every module, this one included
    ap = argparse.ArgumentParser(prog="python -m report_sync", description=report_sync.__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="rewrite the generated parts instead of checking them")
    sys.exit(report_sync.check(ap.parse_args().write))
