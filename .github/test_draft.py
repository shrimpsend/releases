import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import draft


class DraftTest(unittest.TestCase):
    def test_run_titles(self):
        titles = draft.run_titles('v1.6.12-beta.2', 84)
        self.assertEqual(titles[0], 'ShrimpSend v1.6.12-beta.2')
        self.assertIn('Official client beta v1.6.12-beta.2 build 84', titles)
        self.assertNotIn('Official client beta v1.6.12-beta.2 build 83', titles)

    def test_partial_rerun(self):
        artifacts = [dict(name=name, expired=False) for name in
                     ('s-ios-2', 's-ios-10', 's-linux-1', 'other-linux-2')]
        self.assertEqual(draft.package_name(artifacts, 's-linux-', 2), 's-linux-1')
        self.assertEqual(draft.package_name(artifacts, 's-ios-', 10), 's-ios-10')
        artifacts[2]['expired'] = True
        with self.assertRaises(ValueError):
            draft.package_name(artifacts, 's-linux-', 2)

    @patch('package_beta.subprocess.run')
    def test_windows_inno(self, run):
        from package_beta import package
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            for name in ('虾传.exe', 'flutter_windows.dll'):
                (app / name).touch()
            dist = app / 'dist/1.6.12.85'
            dist.mkdir(parents=True)
            (dist / 'ShrimpsendSetup-cn-1.6.12.85-test.exe').write_bytes(b'installer')
            output = app / 'windows.exe'
            package('windows', app, '1.6.12-beta.2.patch.windows.85', 85, output, app)
            run.assert_called_once_with(['pwsh', '-NoProfile', '-File', app / 'scripts/package_windows.ps1',
                                         '-SkipBuild', '-SkipMsix', '-AllowUnsignedForTesting'],
                                        check=True, capture_output=True)
            self.assertEqual(output.read_bytes(), b'installer')
            with self.assertRaises(FileNotFoundError):
                package('windows', app, '1.6.12-beta.3', 86, output, app)

    def test_inline_download_labels(self):
        body = draft.render('1.7.0', 85, '{{downloads_zh}}\n{{downloads_en}}')
        self.assertTrue(body.startswith('**下载地址** · <a href="'))
        self.assertIn('\n**Downloads** · <a href="', body)

    def test_patch(self):
        version = '1.6.12-beta.2.patch.windows.85'
        self.assertEqual(list(draft.targets(version, 85)), ['windows'])
        body = draft.render(version, 85, '{{downloads_zh}}\n{{downloads_en}}')
        self.assertEqual(body.count('.exe]'), 2)
        self.assertNotIn('.apk', body)
        with self.assertRaises(ValueError):
            draft.targets(version, 84)
        with self.assertRaises(ValueError):
            draft.targets(version.replace('windows', 'web'), 85)

    def test_resume(self):
        self.check_beta('1.2.3-beta.1')

    def test_publish_beta_patch(self):
        self.check_beta('1.2.3-beta.1.patch.windows.1')

    @patch('draft.api')
    @patch('draft.gh')
    @patch('publish.api')
    def check_beta(self, version, remote, gh, api):
        platforms = draft.targets(version, 1)
        body = draft.render(version, 1, '{{downloads_zh}}\n{{downloads_en}}')
        release = dict(id=1, body=body, tag_name='v'+version, draft=True, prerelease=True,
                       target_commitish='main', name='ShrimpSend v' + version,
                       author=dict(login='github-actions[bot]'), assets=[], html_url='draft')
        gh.return_value = json.dumps([[release]])
        api.side_effect = lambda path: {'id': 2} if path == 'releases/latest' else release
        remote.side_effect = [release, [], dict(sha='main'), dict(draft=False, prerelease=True, html_url='live'),
                              dict(object=dict(sha='main'))]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for platform in platforms:
                name = draft.filename(version, platform)
                self.assertEqual(body.count('/'+name), 2)
                (folder/name).write_bytes(b'test')
            self.assertEqual(set(draft.PLATFORMS), {'windows', 'linux', 'android'})
            for manual in ('macos', 'ios', 'harmonyos'):
                with self.assertRaises(ValueError):
                    draft.targets(f'{version}.patch.{manual}.1', 1)
            def upload(*args, data=None):
                self.assertNotIn('--clobber', args)
                if args[0] == 'api':
                    return json.dumps([[release]])
                for file in args[5:]:
                    path = Path(file)
                    release['assets'].append(dict(name=path.name, state='uploaded', size=path.stat().st_size,
                                                  digest='sha256:'+draft.digest(path)))
            gh.side_effect = upload
            draft.stage(version, 1, body, folder, 'main')
            remote.assert_any_call('releases/1', {'draft': False, 'make_latest': 'false'})
            api.assert_called_with('releases/latest')
            self.assertEqual(len(release['assets']), len(platforms) + 1)
            (folder / draft.filename(version, 'windows')).write_bytes(b'changed')
            with self.assertRaises(ValueError):
                draft.stage(version, 1, body, folder, 'main')
            release['draft'] = False
            with self.assertRaises(ValueError):
                draft.stage(version, 1, body, folder, 'main')

    @patch('publish.api')
    @patch('draft.api')
    @patch('draft.gh')
    def test_publish_stable(self, gh, api, remote):
        version, build = '1.7.4', 89
        tag = 'v' + version
        body = draft.render(version, build, '{{downloads_zh}}\n{{downloads_en}}')
        release = dict(id=1, body=body, tag_name=tag, draft=True, prerelease=False,
                       author=dict(login='github-actions[bot]'), assets=[], html_url='release',
                       target_commitish='main', name='ShrimpSend ' + tag)
        gh.return_value = json.dumps([[release]])
        api.return_value = release
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for platform in draft.PLATFORMS:
                (folder / draft.filename(version, platform, build)).write_bytes(b'test')
            with self.assertRaisesRegex(ValueError, 'Incomplete packages'):
                draft.stage(version, build, body, folder, 'main')
            remote.assert_not_called()
            release['assets'] = [dict(name=p.name, size=p.stat().st_size, state='uploaded',
                                      digest='sha256:' + draft.digest(p)) for p in folder.iterdir()]
            remote.side_effect = [release, [], dict(sha='main'), dict(draft=False, prerelease=False, html_url='live'),
                                  dict(object=dict(sha='main'))]
            draft.stage(version, build, body, folder, 'main')
            remote.assert_any_call('releases/1', {'draft': False, 'make_latest': 'true'})
            api.assert_called_with('releases/latest')
            gh.return_value = json.dumps([[dict(tag_name='v1.7.10', draft=False, prerelease=False)]])
            with self.assertRaisesRegex(ValueError, 'must increase'):
                draft.stage(version, build, body, folder, 'main')

    def test_stable(self):
        from sign_android import CERT, check_identity, check_certificate
        badging = "package: name='dev.ultrasend.app' versionCode='85' versionName='1.7.0'\nnative-code: 'arm64-v8a'"
        check_identity(badging, '1.7.0', 85)
        for bad in (badging + " 'x86'", badging.replace('85', '84'), badging.replace('app', 'app.local')):
            with self.assertRaises(ValueError):
                check_identity(bad, '1.7.0', 85)
        import hashlib
        report = 'Signer (minSdkVersion=28, maxSdkVersion=2147483647)\n-----BEGIN CERTIFICATE-----\nYQ==\n-----END CERTIFICATE-----'
        fingerprint = hashlib.sha256(b'a').hexdigest()
        with patch('sign_android.CERT', fingerprint):
            check_certificate(report, fingerprint)
            check_certificate(report, bytes.fromhex(fingerprint).hex(':').upper())
            for wrong in ('', report + '\n' + report, report.replace('YQ==', 'Yg==')):
                with self.assertRaises(ValueError):
                    check_certificate(wrong, fingerprint)
            with self.assertRaises(ValueError):
                check_certificate(report, CERT)
        body = draft.render('1.7.0', 85, '{{downloads_zh}}\n{{downloads_en}}')
        self.assertIn('ShrimpsendSetup-cn-1.7.0.85.exe', body)
        self.assertIn('Shrimpsend-android-cn-direct-arm64-v8a-1.7.0.85.apk', body)
        self.assertIn('Shrimpsend-linux-cn-x64-1.7.0.85.deb', body)
