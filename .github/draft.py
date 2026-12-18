"""Collect successful encrypted client builds and stage an unpublished GitHub release."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import zipfile
import tempfile

REPO = 'shrimpsend/releases'
URL = 'https://github.com/' + REPO
PLATFORMS = {'macos': 'macOS', 'windows': 'Windows', 'linux': 'Linux', 'android': 'Android', 'ios': 'iOS', 'harmonyos': 'HarmonyOS'}


def run_titles(tag, build):
    return f'ShrimpSend {tag}', f'Official client beta {tag} build {build}'


def gh(*args, data=None):
    return subprocess.check_output(['gh', *args], input=data)


def api(path, payload=None):
    args = ['api', f'repos/{REPO}/{path}']
    if payload is not None:
        args += ['--input', '-']
    return json.loads(gh(*args, data=json.dumps(payload).encode() if payload else None))


def targets(version, build):
    match = re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+-beta\.[1-9][0-9]*(?:\.patch\.([a-z]+)\.([1-9][0-9]*))?', version)
    if not match or type(build) is not int or build <= 0:
        raise ValueError('Invalid beta')
    if not match[1]:
        return PLATFORMS
    if match[1] not in PLATFORMS or int(match[2]) != build:
        raise ValueError('Wrong patch platform or build')
    return {match[1]: PLATFORMS[match[1]]}


def filename(version, platform):
    ext = dict(windows='exe', macos='pkg', linux='deb', android='apk', ios='ipa', harmonyos='hap')[platform]
    if platform == 'harmonyos':
        platform = 'harmonyos-unsigned'
    if platform == 'macos':
        platform = 'macos-universal'
    return f'ShrimpSend-{version}-{platform}.{ext}'


def render(version, build, notes):
    base = f'{URL}/releases/download/v{version}'
    for lang in ('zh', 'en'):
        marker = '{{downloads_' + lang + '}}'
        if notes.count(marker) != 1:
            raise ValueError('Missing bilingual download section')
        zh = lang == 'zh'
        label, badge, guide, width = (
            ('下载地址', '%E4%B8%AD%E6%96%87-%E4%BD%BF%E7%94%A8%E6%8C%87%E5%8D%97', '/blob/main/README.zh-CN.md', 93)
            if zh else ('Downloads', 'English-Getting_Started', '#send-your-first-file', 145))
        rows = [f'### {label} · <a href="{URL}{guide}"><img align="texttop" width="{width}" height="19" alt="{label}" src="https://img.shields.io/badge/{badge}-0969DA?style=plastic&labelColor=555" /></a>', '',
                '| 平台 | 类型 | 下载 |' if zh else '| Platform | Type | Download |', '| --- | --- | --- |']
        for key, name in targets(version, build).items():
            kind = {'harmonyos': 'HAP · ' + ('未签名' if zh else 'Unsigned'), 'android': 'APK · ARM64', 'ios': 'IPA · ' + ('未签名' if zh else 'Unsigned'),
                    'macos': 'PKG · ARM64 + x64', 'windows': 'EXE · x64', 'linux': 'DEB · amd64'}[key]
            file = filename(version, key)
            rows.append(f'| {name} | {kind} | [{file}]({base}/{file}) |')
        rows += ['', f'Build {build} · [SHA-256]({base}/SHA256SUMS)']
        notes = notes.replace(marker, '\n'.join(rows))
    return notes.strip()


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def stage(version, build, body, folder, target, *, replace_hap=None):
    tag = 'v' + version
    files = sorted(folder / filename(version, p) for p in targets(version, build))
    if any(not p.is_file() or p.stat().st_size == 0 for p in files):
        raise ValueError('Missing platform')
    checks = folder / 'SHA256SUMS'
    checks.write_bytes(''.join(f'{digest(p)}  {p.name}\n' for p in files).encode())
    files.append(checks)
    expected = {p.name: 'sha256:' + digest(p) for p in files}
    existing = json.loads(gh('api', '--paginate', '--slurp', f'repos/{REPO}/releases?per_page=100'))
    matches = [r for page in existing for r in page if r['tag_name'] == tag]
    if matches:
        draft, = matches
        if not draft['draft'] or not draft['prerelease'] or draft['author']['login'] not in ('github-actions[bot]', 'St0ff3l'):
            raise ValueError('Release is not a managed beta draft')
    elif replace_hap:
        raise ValueError('Replacement requires an existing draft')
    else:
        refs = api('git/matching-refs/tags/' + tag)
        if any(r['ref'] == 'refs/tags/' + tag for r in refs):
            raise ValueError('Existing tag')
        draft = api('releases', dict(tag_name=tag, target_commitish=target, draft=True,
                                    prerelease=True, name='ShrimpSend ' + version.replace('-beta.', ' Beta ') + f' ({build})',
                                    body=body))
    path = 'releases/' + str(draft['id'])
    def assets():
        current = api(path)
        if not current['draft'] or current['tag_name'] != tag:
            raise ValueError('Draft changed')
        return {a['name']: a['digest'] for a in current['assets'] if a['state'] == 'uploaded'}
    uploaded = assets()
    # Ordinary retries must never replace binaries.
    hap = filename(version, 'harmonyos')
    previous = {n: d for n, d in expected.items() if n not in (hap, 'SHA256SUMS')}
    if replace_hap and uploaded != expected:
        # Compare the complete old manifest before replacing only the unsigned HAP.
        if not re.fullmatch(r'sha256:[0-9a-f]{64}', replace_hap) or draft['body'].strip() != body.strip():
            raise ValueError('Invalid HAP replacement request')
        before = {**previous, hap: replace_hap}
        manifest = ''.join(f'{before[n][7:]}  {n}\n' for n in sorted(before))
        before['SHA256SUMS'] = 'sha256:' + hashlib.sha256(manifest.encode()).hexdigest()
        if uploaded != before or assets() != before:
            raise ValueError('Draft no longer matches the reviewed HAP and manifest')
        gh('release', 'upload', tag, '-R', REPO, str(folder / hap), str(checks), '--clobber')
        uploaded = assets()
    old_sums = ''.join(f'{previous[n][7:]}  {n}\n' for n in sorted(previous))
    old_digest = 'sha256:' + hashlib.sha256(old_sums.encode()).hexdigest()
    extend = len(files) == 7 and uploaded.get('SHA256SUMS') == old_digest
    if extend:
        if any(uploaded.get(n) != d for n, d in previous.items()):
            raise ValueError('Unverified previous packages')
        del uploaded['SHA256SUMS']
    if any(expected.get(n) != value for n, value in uploaded.items()):
        raise ValueError('Existing assets differ. Review draft manually.')
    missing = [str(p) for p in files if p.name not in uploaded and p != checks]
    if missing:
        gh('release', 'upload', tag, '-R', REPO, *missing)
    if 'SHA256SUMS' not in uploaded:
        current = assets()
        if extend and current.pop('SHA256SUMS') != old_digest:
            raise ValueError('Checksum changed')
        if current != {n: d for n, d in expected.items() if n != 'SHA256SUMS'}:
            raise ValueError('Incomplete packages')
        gh('release', 'upload', tag, '-R', REPO, str(checks), *(['--clobber'] if extend else []))
    if assets() != expected:
        raise ValueError('Asset verification failed')
    if draft['body'].strip() != body.strip():
        old_body = '\n'.join(row for row in body.splitlines() if not row.startswith('| HarmonyOS |'))
        if draft['body'].strip() != old_body.strip() or api(path)['body'] != draft['body']:
            raise ValueError('Review edited release notes')
        assets()
        gh('api', '-X', 'PATCH', 'repos/' + REPO + '/' + path, '--input', '-',
           data=json.dumps(dict(body=body, tag_name=tag, draft=True, prerelease=True)).encode())
    current = api(path)
    if (not current['draft'] or not current['prerelease'] or current['tag_name'] != tag
            or current['body'].strip() != body.strip()):
        raise ValueError('Draft metadata changed')
    print(current['html_url'])


def snapshot(data):
    targets(data['version'], data['build'])
    if not re.fullmatch('[0-9a-f]{40}', data['sha']):
        raise ValueError('Invalid snapshot')
    return hashlib.sha256(f"{data['version']}:{data['build']}:{data['sha']}".encode()).hexdigest()


def package_name(artifacts, prefix, attempt):
    # GitHub copies successful jobs into a rerun without re-uploading their artifacts.
    names = {a['name']: a for a in artifacts}
    for number in range(attempt, 0, -1):
        name = prefix + str(number)
        if name in names:
            if names[name]['expired']:
                break
            return name
    raise ValueError('Missing package artifact')


def collect(data, folder, key):
    prefix = 'beta-' + snapshot(data) + '-'
    titles = run_titles('v' + data['version'], data['build'])
    runs = json.loads(gh('api', '--paginate', '--slurp', f'repos/{REPO}/actions/workflows/beta.yml/runs?per_page=100'))
    needed = set(targets(data['version'], data['build']))
    for record in (r for page in runs for r in page['workflow_runs']):
        if not needed:
            break
        if (record['display_title'] not in titles or record['head_branch'] != 'main'
                or record['event'] != 'repository_dispatch' or record['actor']['login'] != 'St0ff3l'):
            continue
        run = record['id']
        artifacts = None
        for job in api(f'actions/runs/{run}/jobs?per_page=100')['jobs']:
            match = re.fullmatch(r'build \(([a-z]+)\)', job['name'])
            if not match or match[1] not in needed:
                continue
            platform = match[1]
            if job['conclusion'] != 'success':
                raise ValueError('Incomplete platform: ' + platform)
            if artifacts is None:
                artifacts = api(f'actions/runs/{run}/artifacts?per_page=100')['artifacts']
            name = package_name(artifacts, prefix + platform + '-', record['run_attempt'])
            dest = folder / platform
            gh('run', 'download', str(run), '-R', REPO, '-n', name, '-D', str(dest))
            archive = dest / 'packages.zip'
            subprocess.run(['openssl', 'cms', '-decrypt', '-binary', '-inform', 'DER', '-inkey', key,
                            '-in', dest / 'beta.cms', '-out', archive], check=True)
            with zipfile.ZipFile(archive) as z:
                expected = [filename(data['version'], platform)]
                if sorted(z.namelist()) != sorted(expected):
                    raise ValueError('Unexpected package list')
                for file in expected:
                    z.extract(file, folder)
            needed.remove(platform)
    if needed:
        raise ValueError('Missing successful builds: ' + ', '.join(sorted(needed)))


def main():
    data = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())['client_payload']
    snapshot(data)
    version, build = data['version'], data['build']
    body = render(version, build, data['notes'])
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        key = folder / 'key'
        key.write_text(os.environ.pop('DRAFT_KEY'))
        key.chmod(0o600)
        collect(data, folder, key)
        key.unlink()
        replacement = data.get('replace_hap')
        if replacement and data['platforms'] != ['harmonyos']:
            raise ValueError('HAP replacement requires an isolated HarmonyOS build')
        stage(version, build, body, folder, os.environ['GITHUB_SHA'], replace_hap=replacement)


if __name__ == '__main__':
    main()
