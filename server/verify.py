"""Run every backend test with UTF-8 and Python 3.8 source compatibility checks."""
import ast
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(str(ROOT))


def main():
    for path in (ROOT / 'server').rglob('*.py'):
        source = path.read_text(encoding='utf-8-sig')
        assert chr(63) * 3 not in source, str(path)
        ast.parse(source, filename=str(path), feature_version=(3, 8))
    tests = unittest.defaultTestLoader.discover(str(ROOT / 'server' / 'tests'))
    return 0 if unittest.TextTestRunner(verbosity=1).run(tests).wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
