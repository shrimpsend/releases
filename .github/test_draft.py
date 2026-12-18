import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import draft


class DraftTest(unittest.TestCase):
    def test_partial_rerun(self):
        artifacts = [dict(name=name, expired=False) for name in
                     ('s-ios-2', 's-ios-10', 's-linux-1', 'other-linux-2')]
        self.assertEqual(draft.package_name(artifacts, 's-linux-', 2), 's-linux-1')
        self.assertEqual(draft.package_name(artifacts, 's-ios-', 10), 's-ios-10')
        artifacts[2]['expired'] = True
        with self.assertRaises(ValueError):
            draft.package_name(artifacts, 's-linux-', 2)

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

    @patch('draft.api')
    @patch('draft.gh')
    def test_resume(self, gh, api):
        version = '1.2.3-beta.1'
        body = draft.render(version, 1, '{{downloads_zh}}\n{{downloads_en}}')
        release = dict(id=1, body=body, tag_name='v'+version, draft=True, prerelease=True,
                       author=dict(login='github-actions[bot]'), assets=[], html_url='draft')
        gh.return_value = json.dumps([[release]])
        api.return_value = release
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for platform in draft.PLATFORMS:
                name = draft.filename(version, platform)
                self.assertEqual(body.count('/'+name), 2)
                (folder/name).write_bytes(b'test')
            self.assertIn('macos-universal.pkg', body)
            self.assertNotIn('.dmg', body)
            def upload(*args, data=None):
                if data:
                    payload = json.loads(data)
                    self.assertEqual(payload, dict(body=body, tag_name='v'+version, draft=True, prerelease=True))
                    release.update(payload)
                    return
                if args[0] == 'api':
                    return json.dumps([[release]])
                if '--clobber' in args:
                    release['assets'] = [a for a in release['assets'] if a['name'] != 'SHA256SUMS']
                for file in args[5:]:
                    if file == '--clobber':
                        continue
                    path = Path(file)
                    release['assets'].append(dict(name=path.name, state='uploaded',
                                                  digest='sha256:'+draft.digest(path)))
            gh.side_effect = upload
            draft.stage(version, 1, body, folder, 'main')
            self.assertEqual(len(release['assets']), 7)
            self.assertIn('harmonyos-unsigned.hap', body)
            self.assertIn('HAP · Unsigned', body)
            draft.stage(version, 1, body, folder, 'main')
            release['assets'] = [a for a in release['assets'] if not a['name'].endswith('.hap')]
            sums = ''.join(line for line in (folder/'SHA256SUMS').read_text().splitlines(True)
                           if not line.endswith('.hap\n'))
            release['body'] = '\n'.join(line for line in body.splitlines() if not line.startswith('| HarmonyOS |'))
            import hashlib
            release['assets'][-1]['digest'] = 'sha256:' + hashlib.sha256(sums.encode()).hexdigest()
            draft.stage(version, 1, body, folder, 'main')
            self.assertEqual(len(release['assets']), 7)
            self.assertEqual(release['body'], body)
            release['draft'] = False
            with self.assertRaises(ValueError):
                draft.stage(version, 1, body, folder, 'main')
