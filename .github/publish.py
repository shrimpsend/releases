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


def validate(request, draft, head):
    tag = request['tag']
    match = re.fullmatch(r'v([0-9]+\.[0-9]+\.[0-9]+)(-(?:beta|rc)\.[1-9][0-9]*)?', tag)
    if not match or not draft['draft'] or draft['tag_name'] != tag:
        raise ValueError('Expected an unpublished versioned draft')
    preview = bool(match[2])
    if (draft['target_commitish'] != head or request['target'] != head
            or draft['prerelease'] != preview or draft['name'] != 'ShrimpSend ' + tag
            or draft['author']['login'] != 'St0ff3l'):
        raise ValueError('Draft identity or channel changed')
    files = {}
    for asset in draft['assets']:
        name = asset['name']
        if name in files or asset['state'] != 'uploaded' or not asset['size']:
            raise ValueError('Incomplete or duplicate asset')
        if name != 'SHA256SUMS' and not re.fullmatch(
                r'Shrimpsend(?:Setup-cn-|-android-cn-direct-arm64-v8a-|-macos-cn-(?:universal|arm64|x64)-|-linux-cn-(?:arm64|x64)-)'
                + re.escape(match[1]) + r'\.[0-9]+\.(?:apk|exe|pkg|deb)', name):
            raise ValueError('Unexpected asset')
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


def publish():
    request = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())['client_payload']
    head = os.environ['GITHUB_SHA']
    path = 'releases/' + str(int(request['id']))
    draft = api(path)
    preview = validate(request, draft, head)
    refs = api('git/matching-refs/tags/' + request['tag'])
    if api('commits/main')['sha'] != head or any(r['ref'] == 'refs/tags/' + request['tag'] for r in refs):
        raise ValueError('Public main moved or tag exists')
    result = api(path, {'draft': False, 'make_latest': 'false' if preview else 'true'})
    if result['draft'] or api('git/ref/tags/' + request['tag'])['object']['sha'] != head:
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
        publish()
