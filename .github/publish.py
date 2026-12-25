"""Publish only an unchanged, explicitly approved ShrimpSend draft."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def api(path, data=None):
    command = ['gh', 'api', 'repos/shrimpsend/releases/' + path]
    if data is not None:
        command += ['-X', 'PATCH', '--input', '-']
    return json.loads(subprocess.check_output(command, input=json.dumps(data).encode() if data else None))


def validate(request, draft, head, beta_assets=None):
    tag = request['tag']
    match = re.fullmatch(
        r'v([0-9]+\.[0-9]+\.[0-9]+)(?:(-(?:beta\.[1-9][0-9]*(?:\.patch\.(?:windows|linux|android)\.[1-9][0-9]*)?'
        r'|rc\.[1-9][0-9]*))|-patch\.(windows|macos|linux|android)\.([1-9][0-9]*))?', tag)
    if not match or not draft['draft'] or draft['tag_name'] != tag:
        raise ValueError('Expected an unpublished versioned draft')
    preview = bool(match[2])
    if (draft['target_commitish'] != head or request['target'] != head
            or draft['prerelease'] != preview or draft['name'] != 'ShrimpSend ' + tag
            or draft['author']['login'] not in ('St0ff3l', 'github-actions[bot]')):
        raise ValueError('Draft identity or channel changed')
    if beta_assets is not None:
        if '-beta.' not in tag or {a['name'] for a in draft['assets']} != beta_assets:
            raise ValueError('Unexpected Beta packages')
    elif '.patch.' in tag:
        raise ValueError('Beta patches require verified build assets')
    files = {}
    for asset in draft['assets']:
        name = asset['name']
        if name in files or asset['state'] != 'uploaded' or not asset['size']:
            raise ValueError('Incomplete or duplicate asset')
        if beta_assets is None and name != 'SHA256SUMS' and not re.fullmatch(
                r'Shrimpsend(?:Setup-cn-|-android-cn-direct-arm64-v8a-|-macos-cn-(?:universal|arm64|x64)-|-linux-cn-(?:arm64|x64)-)'
                + re.escape(match[1]) + r'\.[0-9]+\.(?:apk|exe|pkg|deb)', name):
            raise ValueError('Unexpected asset')
        if match[3] and name != 'SHA256SUMS':
            pattern = {
                'windows': r'ShrimpsendSetup-cn-{}\.exe',
                'android': r'Shrimpsend-android-cn-direct-arm64-v8a-{}\.apk',
                'macos': r'Shrimpsend-macos-cn-(?:universal|arm64|x64)-{}\.pkg',
                'linux': r'Shrimpsend-linux-cn-(?:arm64|x64)-{}\.deb',
            }[match[3]]
            if not re.fullmatch(pattern.format(re.escape(match[1] + '.' + match[4])), name):
                raise ValueError('Wrong patch platform or build')
        if not re.fullmatch(r'sha256:[0-9a-f]{64}', asset['digest'] or ''):
            raise ValueError('Missing GitHub checksum')
        files[name] = asset['digest'][7:]
    checksum = files.pop('SHA256SUMS')
    sums = ''.join(f'{files[n]}  {n}\n' for n in sorted(files))
    if not files or hashlib.sha256(sums.encode()).hexdigest() != checksum:
        raise ValueError('Download checksums do not match')
    approved = hashlib.sha256((draft['body'] + '\0' + sums).encode()).hexdigest()
    if approved != request['approval']:
        raise ValueError('Draft changed after approval')
    return preview


def publish(request, head, beta_assets=None):
    path = 'releases/' + str(int(request['id']))
    draft = api(path)
    preview = validate(request, draft, head, beta_assets)
    refs = api('git/matching-refs/tags/' + request['tag'])
    if api('commits/main')['sha'] != head or any(r['ref'] == 'refs/tags/' + request['tag'] for r in refs):
        raise ValueError('Public main moved or tag exists')
    patch = '-patch.' in request['tag']
    if patch:
        base = api('releases/tags/' + request['tag'].split('-patch.')[0])
        if base['draft'] or base['prerelease']:
            raise ValueError('Expected a published stable base')
    result = api(path, {'draft': False, 'make_latest': 'false' if preview or patch else 'true'})
    if (result['draft'] or result['prerelease'] != preview
            or api('git/ref/tags/' + request['tag'])['object']['sha'] != head):
        raise ValueError('Check published release and tag')
    print(result['html_url'])


def check():
    name = 'ShrimpsendSetup-cn-1.2.3.4.exe'
    sums = 'a' * 64 + '  ' + name + '\n'
    request = dict(tag='v1.2.3-rc.1', target='test',
                   approval=hashlib.sha256(('notes\0' + sums).encode()).hexdigest())
    draft = dict(draft=True, tag_name=request['tag'], target_commitish='test', prerelease=True,
                 name='ShrimpSend ' + request['tag'], author={'login': 'St0ff3l'}, body='notes',
                 assets=[dict(name=n, state='uploaded', size=1, digest='sha256:' + digest)
                         for n, digest in [(name, 'a' * 64), ('SHA256SUMS', hashlib.sha256(sums.encode()).hexdigest())]])
    assert validate(request, draft, 'test')
    for platform in ('windows', 'linux'):
        tag = 'v1.2.3-patch.' + platform + '.4'
        patch = dict(draft, tag_name=tag, name='ShrimpSend ' + tag, prerelease=False)
        try:
            preview = validate(dict(request, tag=tag), patch, 'test')
        except ValueError:
            assert platform == 'linux'
        else:
            assert platform == 'windows' and not preview
    for change in [dict(draft=False), dict(prerelease=False), dict(body='changed'), dict(target_commitish='other')]:
        try:
            validate(request, dict(draft, **change), 'test')
        except ValueError:
            continue
        raise AssertionError('Accepted modified draft')


if __name__ == '__main__':
    if sys.argv[1:] == ['--check']:
        check()
    else:
        request = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())['client_payload']
        publish(request, os.environ['GITHUB_SHA'])
