"""Only send structured diagnostics to the matching open PR. Never execute fetched code."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from verify import CHECKS, event_inputs

PRIVATE = 'shrimpsend/shrimpsend'


def summary(area, raw):
    # Reconstruct from known diagnostic formats. No arbitrary lines, paths, URLs or mentions.
    first, _, log = raw.partition('\n')
    stage, code = first.split()
    if stage not in dict(CHECKS[area]) or not re.fullmatch(r'-?[0-9]{1,3}', code):
        raise ValueError('Unexpected check')
    lines = [f'{area} / {stage} (exit {code})']
    for line in log.splitlines():
        loc = re.search(r'\b([a-zA-Z0-9_.-]{1,80}\.(?:dart|java|tsx?|mjs|js)):(\d{1,6}):(\d{1,6})', line)
        if loc:
            lines.append(':'.join(loc.groups()))
        for diagnostic in ('AssertionError', 'TimeoutException', 'SyntaxError', 'FAILED',
                           'Expected:', 'Verification of Gradle distribution failed', 'Compilation failed', 'version solving failed', 'Some tests failed'):
            if diagnostic in line:
                lines.append(diagnostic)
        lines.extend(re.findall(r'\b(?:TS[0-9]{4,5}|CVE-[0-9]{4}-[0-9]{4,8}|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4})\b', line))
    return '\n'.join(list(dict.fromkeys(lines))[:30])


def main():
    data = event_inputs()
    number, sha = data['pr'], data['revision']
    if not re.fullmatch('[1-9][0-9]*', number) or not re.fullmatch('[a-f0-9]{40}', sha):
        raise ValueError('Invalid snapshot')
    token = os.environ.pop('PRIVATE_PR_TOKEN')
    key = os.environ.pop('REPORT_KEY')
    if not token:
        raise ValueError('Missing private comment permission')
    run, attempt = os.environ['GITHUB_RUN_ID'], os.environ['GITHUB_RUN_ATTEMPT']
    jobs = json.loads(subprocess.check_output(['gh', 'api', f'repos/shrimpsend/releases/actions/runs/{run}/jobs']))['jobs']
    reports = []
    with tempfile.TemporaryDirectory() as tmp:
        identity = Path(tmp)/'key'
        identity.write_text(key)
        for area in CHECKS:
            if not any(j['name'] == f'checks ({area})' and j['conclusion'] == 'failure' for j in jobs):
                continue
            dest = Path(tmp)/area
            result = subprocess.run(['gh', 'run', 'download', run, '-n', f'verify-{area}-{attempt}',
                                     '-D', dest], capture_output=True)
            if result.returncode:
                reports.append(f'{area}: no encrypted diagnostic available')
                continue
            raw = subprocess.check_output(['openssl', 'cms', '-decrypt', '-binary', '-inform', 'DER',
                                           '-inkey', identity, '-in', dest/'verify.cms'])
            reports.append(summary(area, raw.decode(errors='replace')))
    if not reports:
        raise ValueError('No failed jobs found')

    def private(path, data=None):
        return json.loads(subprocess.check_output(
            ['gh', 'api', f'repos/{PRIVATE}/' + path] + (['--input', '-'] if data else []),
            input=json.dumps(data).encode() if data else None,
            env=dict(os.environ, GH_TOKEN=token), stderr=subprocess.DEVNULL))

    pr = private(f'pulls/{number}')
    if pr['state'] != 'open' or pr['head']['sha'] != sha or pr['head']['repo']['full_name'] != PRIVATE:
        raise ValueError('Stale or external pull request')
    marker = f'<!-- verify-{run}-{attempt} -->'
    if any(marker in c['body'] for c in private(f'issues/{number}/comments?per_page=100')):
        return
    body = (f'{marker}\n**Verify failed** · `{sha[:12]}` · [Actions](https://github.com/shrimpsend/releases/actions/runs/{run})'
            '\n\nRedacted diagnostics\n\n```text\n' + '\n\n'.join(reports) + '\n```')
    if private(f'issues/{number}/comments', dict(body=body))['body'] != body:
        raise ValueError('Comment verification failed')


if __name__ == '__main__':
    main()
