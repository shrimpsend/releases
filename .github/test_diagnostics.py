import unittest

from report import summary


class DiagnosticTest(unittest.TestCase):
    def test_runtime_cause_and_source_for_private_reports(self):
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
        private = summary('audit', log)
        for expected in ('auditRuntime', 'backend/build.gradle', 'line: 41',
                         'runtimeClasspath', 'org.example:sample:1.0', '503'):
            self.assertIn(expected, private)
        self.assertNotIn('runner', private)
        self.assertNotIn('example.invalid', private)

    def test_locations_and_test_failure(self):
        log = """unit 1
Expected: true
  Actual: false
#0 main (file:///Users/person/project/source/app/test/selection_test.dart:42:8)
src/view.tsx(33,4): error TS2322: Type 'number' is not assignable
java.lang.IllegalStateException: invalid state
  at dev.example.Unit.test(Unit.java:57)"""
        text = summary('flutter-unit-1', log)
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
        text = summary('web', log)
        for forbidden in ('abc', 'example.invalid', 'keytext', '@', '<img', chr(96)):
            self.assertNotIn(forbidden, text)

    def test_setup_fallback(self):
        from pathlib import Path
        import subprocess
        from unittest.mock import patch
        import report

        job = dict(id=12, name='checks (ohos)', steps=[dict(name='Setup SDK', conclusion='failure')])

        def run(args, **kwargs):
            if args[1] == 'run':
                return subprocess.CompletedProcess(args, 1)
            kwargs['stdout'].write(b'2026-12-20T13:09:06.100Z fatal: early EOF\n'
                                   b'error: token=abc\n| Inno Setup 6 required\n')
            return subprocess.CompletedProcess(args, 0)

        with patch.dict('os.environ', GITHUB_RUN_ID='123'), patch('subprocess.run', run):
            result = report.diagnose(job, '123', '1', Path('key'))
            self.assertIn('Setup SDK', result)
            self.assertIn('fatal: early EOF', result)
            self.assertIn('Inno Setup 6 required', result)
            self.assertNotIn('abc', result)
            for name in ('sign-android', 'draft'):
                self.assertIn(name, report.diagnose(dict(job, name=name), '123', '1', Path('key')))

    def test_build_artifact(self):
        from pathlib import Path
        import subprocess
        from unittest.mock import patch
        import report

        results = [subprocess.CompletedProcess([], 0),
                   subprocess.CompletedProcess([], 0, b'Flutter build 1\nerror: missing plugin\nerror: password=abc')]
        with patch('subprocess.run', side_effect=results) as run:
            result = report.diagnose(dict(name='build (linux)'), '123', '2', Path('key'))
        self.assertIn('failure-linux-2', run.call_args_list[0].args[0])
        self.assertIn('build (linux) / Flutter build (exit 1)', result)
        self.assertIn('missing plugin', result)
        self.assertNotIn('abc', result)

    def test_automatic_report_requires_matching_identity(self):
        from unittest.mock import patch
        import report

        data = dict(pr='17', revision='a'*40, identity='wrong')
        with patch.dict('os.environ', GITHUB_ACTOR='github-actions[bot]'), patch('report.event_inputs', return_value=data):
            with self.assertRaisesRegex(ValueError, 'Invalid automatic PR report'):
                report.main()

    def test_bot_and_release_route_to_private_destinations(self):
        from unittest.mock import patch
        import report

        sha = 'a'*40
        for pr, actor, token in [('17', 'github-actions[bot]', 'PRIVATE_PR_TOKEN'),
                                 ('', 'St0ff3l', 'PRIVATE_ISSUE_TOKEN')]:
            data = dict(pr=pr, revision=sha, identity=report.pr_title(pr, sha)) if pr else dict(sha=sha)
            env = dict(GITHUB_ACTOR=actor, GITHUB_RUN_ID='99', GITHUB_RUN_ATTEMPT='1',
                       REPORT_KEY='test', **{token: 'test'})
            jobs = b'{"jobs":[{"name":"checks (audit)","conclusion":"failure"}]}'
            with patch.dict('os.environ', env), patch('report.event_inputs', return_value=data), \
                    patch('subprocess.check_output', return_value=jobs), \
                    patch('report.diagnose', return_value='filtered'), patch('report.deliver') as deliver:
                report.main()
                self.assertEqual(deliver.call_args.args[1:], (pr, sha, '99', '1', ['filtered']))
