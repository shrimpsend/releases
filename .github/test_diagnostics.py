import unittest

from report import summary


class DiagnosticTest(unittest.TestCase):
    def test_runtime_cause_and_source_are_private_pr_only(self):
        log = """runtime 1
FAILURE: Build failed with an exception.
* Where:
Build file '/home/runner/work/releases/releases/source/backend/build.gradle' line: 41
* What went wrong:
Execution failed for task ':auditRuntime'.
> Could not resolve all files for configuration ':runtimeClasspath'.
   > Could not resolve org.example:sample:1.0.
      > Could not GET 'https://example.invalid/x?auth=abc'. Received status code 503
BUILD FAILED in 12s"""
        private = summary('audit', log, private_pr=True)
        for expected in ('auditRuntime', 'backend/build.gradle', 'line: 41',
                         'runtimeClasspath', 'org.example:sample:1.0', '503'):
            self.assertIn(expected, private)
        self.assertNotIn('runner', private)
        self.assertNotIn('example.invalid', private)
        self.assertNotIn('runtimeClasspath', summary('audit', log))

    def test_locations_and_test_failure(self):
        log = """unit 1
Expected: true
  Actual: false
#0 main (file:///Users/person/project/source/app/test/selection_test.dart:42:8)
src/view.tsx(33,4): error TS2322: Type 'number' is not assignable
java.lang.IllegalStateException: invalid state
  at dev.example.Unit.test(Unit.java:57)"""
        text = summary('flutter-unit-1', log, private_pr=True)
        for expected in ('Expected: true', 'Actual: false', 'app/test/selection_test.dart:42:8',
                         'src/view.tsx(33,4)', 'TS2322', 'invalid state', 'Unit.java:57'):
            self.assertIn(expected, text)

    def test_no_credentials_mentions_or_markdown_escape(self):
        log = """types 1
error: Authorization: Bearer abc
error: password=abcdef
error: https://user:pass@example.invalid/thing
-----BEGIN PRIVATE KEY-----
error: keytext
-----END PRIVATE KEY-----
error: @someone <img src=x> """ + chr(96)*3
        text = summary('web', log, private_pr=True)
        for forbidden in ('abc', 'example.invalid', 'keytext', '@', '<img', chr(96)):
            self.assertNotIn(forbidden, text)
