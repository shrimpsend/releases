import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import draft


class DraftTest(unittest.TestCase):
    @patch('draft.api')
    @patch('draft.gh')
    def test_resume(self, gh, api):
        version = '1.2.3-beta.1'
        body = draft.render(version, 1, '{{downloads_zh}}\n{{downloads_en}}')
        release = dict(id=1, tag_name='v'+version, draft=True, prerelease=True,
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
            def upload(*args):
                if args[0] == 'api':
                    return json.dumps([[release]])
                for file in args[5:]:
                    path = Path(file)
                    release['assets'].append(dict(name=path.name, state='uploaded',
                                                  digest='sha256:'+draft.digest(path)))
            gh.side_effect = upload
            draft.stage(version, 1, body, folder, 'main')
            self.assertEqual(len(release['assets']), 6)
            draft.stage(version, 1, body, folder, 'main')
            release['draft'] = False
            with self.assertRaises(ValueError):
                draft.stage(version, 1, body, folder, 'main')
