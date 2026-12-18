import unittest
from report import summary


class VerifyTest(unittest.TestCase):
    def test_private_diagnostics(self):
        log = 'types 2\n/private/Folder/widget.test.ts:42:8 TS2322 Bearer secret @someone https://secret'
        self.assertEqual(summary('web', log), 'web / types (exit 2)\nwidget.test.ts:42:8\nTS2322')
        with self.assertRaises(ValueError):
            summary('web', 'injected 1\nsecret')
