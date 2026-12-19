import io
import unittest
from verify import CHECKS, RESOLVE, failure_context, flutter_files
from report import summary


class VerifyTest(unittest.TestCase):
    def test_parallel_flutter(self):
        import json
        import re
        from pathlib import Path

        workflow = Path(__file__).with_name('workflows').joinpath('verify.yml').read_text()
        matrix = next(line for line in workflow.splitlines() if 'area: ${{' in line)
        full, audit, client = [json.loads(value) for value in re.findall(r"'(\[.*?\])'", matrix)]
        self.assertCountEqual(full, CHECKS.keys())
        self.assertEqual(audit, ['audit'])
        self.assertCountEqual(client, ['contracts', 'flutter', 'flutter-debug',
                                       'flutter-unit-1', 'flutter-unit-2', 'flutter-unit-3'])
        for area in set(client) - {'contracts'}:
            self.assertEqual(CHECKS[area][0], RESOLVE)
        for index in range(3):
            area = f'flutter-unit-{index + 1}'
            self.assertIn('"$@"', dict(CHECKS[area])['unit'])
            self.assertEqual(summary(area, 'unit 1\nprivate'), f'{area} / unit (exit 1)')

    def test_flutter_files_partition(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            with self.assertRaises(ValueError):
                flutter_files(app, 'flutter-unit-1')
            folder = app / 'test' / 'nested tests'
            folder.mkdir(parents=True)
            expected = [Path('test/nested tests') / f'{i}_test.dart' for i in range(7)]
            for path in reversed(expected):
                (app / path).touch()
            (folder / 'helper.dart').touch()
            for i in range(3):
                self.assertEqual(flutter_files(app, f'flutter-unit-{i+1}'), expected[i::3])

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

    def test_issue_retry_and_pagination(self):
        from report import deliver
        issues, comments = [], []

        def api(path, data=None):
            if not path:
                return dict(private=True)
            if path == 'issues':
                issues.append(dict(number=2, **data))
                return issues[-1]
            if path.startswith('issues?'):
                return issues
            if path == 'issues/2/comments':
                comments.append(data)
                return data
            self.assertTrue(path.startswith('issues/2/comments?'))
            return comments

        for attempt in ('1', '1', '2'):
            deliver(api, '', 'a'*40, '123', attempt, ['x'*55000])
        self.assertEqual((len(issues), len(comments)), (1, 4))
        with self.assertRaises(ValueError):
            deliver(lambda _: dict(private=False), '', 'a'*40, '123', '1', ['failed'])

    def test_stale_pr_not_written(self):
        from report import deliver
        def api(path):
            return dict(private=True, state='closed')
        with self.assertRaises(ValueError):
            deliver(api, '3', 'a'*40, '123', '1', ['failed'])

    def test_only_retry_unallocated_jobs(self):
        from retry_capacity import eligible
        from unittest.mock import patch
        job = dict(id=1, runner_id=None, conclusion='cancelled')
        with patch('retry_capacity.api', return_value=[dict(message='not acquired by Runner of type hosted')]):
            self.assertTrue(eligible([job, dict(conclusion='success')]))
            self.assertFalse(eligible([job, dict(conclusion='failure')]))
            self.assertFalse(eligible([dict(job, runner_id=1)]))
        with patch('retry_capacity.api', return_value=[]):
            self.assertFalse(eligible([job]))

    def test_offline_key_is_pinned_for_all_beta_builds(self):
        import base64
        import hashlib
        import os
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        import beta

        raw = bytes(range(32))
        key = base64.b64encode(raw).decode()
        with tempfile.TemporaryDirectory() as tmp, patch.object(beta, 'SRC', Path(tmp)), patch.dict(os.environ, clear=True):
            self.assertEqual(beta.offline_key(), '')
            verifier = beta.SRC / 'packages/shrimpsend/shrimpsend_core/lib/services/offline_grant.dart'
            verifier.parent.mkdir(parents=True)
            verifier.touch()
            for invalid in ('', 'bad!', 'YQ==', key):
                os.environ['OFFLINE_LICENSE_PUBLIC_KEY_CN'] = invalid
                with self.assertRaises(SystemExit):
                    beta.offline_key()
            os.environ['OFFLINE_LICENSE_PUBLIC_KEY_SHA256_CN'] = hashlib.sha256(raw).hexdigest()
            self.assertIn('--dart-define=OFFLINE_LICENSE_PUBLIC_KEY=' + key, beta.build_defines(beta.offline_key()))
            with patch.object(beta, 'run') as run, patch.object(beta.shutil, 'copyfile'):
                with self.assertRaises(ValueError):
                    beta.harmony()
                self.assertIn('--dart-define=OFFLINE_LICENSE_PUBLIC_KEY=' + key, run.call_args_list[0].args)
                run.reset_mock()
                with patch.object(beta, 'APP', beta.SRC), self.assertRaises(ValueError):
                    beta.build('linux')
                self.assertIn('--dart-define=OFFLINE_LICENSE_PUBLIC_KEY=' + key, run.call_args_list[-1].args)
            beta.check_offline_key(b'prefix' + key.encode(), key)
            with self.assertRaises(SystemExit):
                beta.check_offline_key(b'wrong', key)
            os.environ['OFFLINE_LICENSE_MODE_CN'] = 'online-only'
            self.assertEqual(beta.build_defines(beta.offline_key()), beta.CN_DEFINES)
            os.environ['OFFLINE_LICENSE_MODE_CN'] = 'typo'
            with self.assertRaises(SystemExit):
                beta.offline_key()

    def test_harmony_rejects_root_websocket(self):
        import tempfile
        import zipfile
        from pathlib import Path
        from unittest.mock import patch
        import beta
        url = b'wss://api.xiachuan.net'
        with tempfile.TemporaryDirectory() as tmp, patch.object(beta, 'SRC', Path(tmp)), patch.object(beta, 'run') as run:
            folder = Path(tmp) / 'app_ohos/ohos/entry/build/default/outputs/default'
            folder.mkdir(parents=True)
            hap = folder / 'entry-default-unsigned.hap'
            for suffix in (b'', b'/wkws'):
                with zipfile.ZipFile(hap, 'w') as archive:
                    archive.writestr('libs/arm64-v8a/libapp.so', b'https://api.xiachuan.net ' + url + suffix)
                if not suffix:
                    with self.assertRaises(SystemExit):
                        beta.harmony()
                else:
                    self.assertEqual(beta.harmony(), hap)
                    self.assertIn('scripts/flutter-ohos.sh', run.call_args_list[0].args)
                    launcher = Path(tmp) / 'scripts/client/flutter-ohos.sh'
                    launcher.parent.mkdir(parents=True)
                    launcher.touch()
                    run.reset_mock()
                    self.assertEqual(beta.harmony(), hap)
                    self.assertIn('scripts/client/flutter-ohos.sh', run.call_args_list[0].args)
            self.assertIn('--dart-define=WUKONGIM_WS_PROD_CN=wss://api.xiachuan.net/wkws',
                          run.call_args_list[0].args)


class WatchTest(unittest.TestCase):
    def test_only_branch_backed_heads_with_merge_ref(self):
        from watch_pr import candidates, title
        rows = ['a refs/heads/feature', 'a refs/pull/1/head', 'b refs/pull/1/merge',
                'c refs/pull/2/head', 'd refs/pull/2/merge', 'a refs/pull/3/head']
        self.assertEqual(candidates('\n'.join(rows)), {'1': 'a'})
        self.assertNotEqual(title(1, 'a'), title(1, 'b'))

    def test_dispatch_only_unseen_heads(self):
        import json
        from unittest.mock import patch
        import watch_pr
        old = dict(display_title=watch_pr.title(1, 'a'), event='workflow_dispatch',
                   head_branch='main', actor=dict(login='github-actions[bot]'))
        with patch.dict('os.environ', GITHUB_REPOSITORY='example/releases'), \
                patch('beta.source_access') as access, \
                patch('watch_pr.discover', return_value={'1': 'a', '2': 'b'}), \
                patch('subprocess.check_output', return_value=json.dumps([{'workflow_runs': [old]}])), \
                patch('subprocess.run') as dispatch:
            access.return_value.__enter__.return_value = ('remote', {})
            watch_pr.main()
            dispatch.assert_called_once()
            self.assertEqual(json.loads(dispatch.call_args.kwargs['input']),
                             dict(pr='2', revision='b', scope='all', identity=watch_pr.title(2, 'b')))
