"""Expose the existing product suite to the canonical impact runner."""
import importlib.util
import unittest
from pathlib import Path


def load_tests(loader, tests, pattern):
    path = Path(__file__).resolve().parents[1] / 'products/MxMocketeer/tests/test_mocketeer_skills.py'
    spec = importlib.util.spec_from_file_location('mocketeer_product_tests', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return loader.loadTestsFromModule(module)


if __name__ == '__main__':
    unittest.main()
