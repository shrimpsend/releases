import io
import unittest
from verify import failure_context
from report import summary


class VerifyTest(unittest.TestCase):
    def test_private_diagnostics(self):
        log = 'types 2\n/private/Folder/widget.test.ts:42:8 TS2322 Bearer secret @someone https://secret'
        self.assertEqual(summary('web', log), 'web / types (exit 2)\nwidget.test.ts:42:8\nTS2322')
        with self.assertRaises(ValueError):
            summary('web', 'injected 1\nsecret')

    def test_early_error_and_tail_survive(self):
        data = b'failed [E]' + b'x' * 3000000 + b'end'
        excerpt = failure_context(io.BytesIO(data))
        self.assertTrue(excerpt.startswith(b'failed [E]') and excerpt.endswith(b'end'))
        self.assertEqual(failure_context(io.BytesIO(b'short')), b'short')

    def test_beta_build_rejects_non_beta(self):
        from beta import checkout
        with self.assertRaisesRegex(SystemExit, 'Expected beta'):
            checkout(dict(version='1.6.12', sha='a'*40))

    def test_verification_checkout_requires_valid_pr(self):
        from beta import checkout
        with self.assertRaisesRegex(SystemExit, 'Invalid PR'):
            checkout(dict(sha='a'*40, pr='refs/heads/other'), verify=True)
