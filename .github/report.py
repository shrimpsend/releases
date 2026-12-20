"""Send only structured diagnostics to the private repository. Never execute fetched code."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from diagnostics import SENSITIVE, excerpt
from verify import CHECKS, event_inputs, failure_context
from watch_pr import title as pr_title

PRIVATE = 'shrimpsend/shrimpsend'


def summary(area, raw):
    first, _, log = raw.partition('\n')
    stage, _, code = first.rpartition(' ')
    stages = dict(CHECKS[area]) if area in CHECKS else ('Dependency resolution', 'Flutter build', 'Package')
    if stage not in stages or not re.fullmatch(r'-?[0-9]{1,3}', code):
        raise ValueError('Unexpected check')
    lines = [f'{area} / {stage} (exit {code})']
    if stage == 'runtime':
        lines.append('backend / Gradle auditRuntime (.github/audit.gradle)')
    details = excerpt(log)
    if details:
        return '\n'.join([*lines, details])
    # Even filtered lines can contain a useful location or diagnostic identifier.
    for line in log.splitlines():
        loc = re.search(r'\b([a-zA-Z0-9_.-]{1,80}\.(?:dart|java|tsx?|mjs|js)):(\d{1,6}):(\d{1,6})', line)
        if loc:
            lines.append(':'.join(loc.groups()))
        for diagnostic in ('AssertionError', 'TimeoutException', 'SyntaxError', 'FAILED',
                           'Expected:', 'Verification of Gradle distribution failed', 'Compilation failed', 'version solving failed', 'Some tests failed'):
            if diagnostic in line:
                lines.append(diagnostic)
        lines.extend(re.findall(r'\b(?:TS[0-9]{4,5}|CVE-[0-9]{4}-[0-9]{4,8}|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4})\b', line))
    return '\n'.join(list(dict.fromkeys(lines)))


def job_failure(job):
    steps = [s['name'] for s in job.get('steps', []) if s['conclusion'] == 'failure'
             and not SENSITIVE.search(s['name'])]
    label = ' / '.join([job['name'], *steps]).replace(chr(96), '′').replace('@', '＠')[:500]
    url = f"https://github.com/shrimpsend/releases/actions/runs/{os.environ['GITHUB_RUN_ID']}/job/{job['id']}"
    # Setup actions and isolated signing jobs have no encrypted compiler output.
    with tempfile.TemporaryFile() as log:
        result = subprocess.run(['gh', 'api', f"repos/shrimpsend/releases/actions/jobs/{job['id']}/logs",
                                 '--allow-escape-sequences'], stdout=log, stderr=subprocess.DEVNULL)
        details = ''
        if not result.returncode:
            raw = failure_context(log).decode(errors='replace')
            raw = re.sub(r'(?m)^\d{4}-\d\d-\d\dT[\d:.]+Z ', '', raw)
            details = excerpt(raw)
    return '\n'.join([label, details or 'No safe log excerpt available', url])


def diagnose(job, run, attempt, identity):
    name = job['name']
    check = re.fullmatch(r'(?:verify / )?checks \(([a-z0-9-]+)\)', name)
    build = re.fullmatch(r'build \((android|linux|windows|macos|ios|harmonyos)\)', name)
    if check and check[1] in CHECKS:
        area, prefix, target = check[1], 'verify', check[1]
    elif build:
        area, prefix, target = name, 'failure', build[1]
    else:
        return job_failure(job)
    dest = identity.parent / f'{prefix}-{target}'
    result = subprocess.run(['gh', 'run', 'download', run, '-n', f'{prefix}-{target}-{attempt}',
                             '-D', dest], capture_output=True)
    if not result.returncode:
        decrypted = subprocess.run(['openssl', 'cms', '-decrypt', '-binary', '-inform', 'DER',
                                    '-inkey', identity, '-in', dest / f'{prefix}.cms'], capture_output=True)
        if not decrypted.returncode:
            try:
                return summary(area, decrypted.stdout.decode(errors='replace'))
            except ValueError:
                pass
    return job_failure(job)


def main():
    data = event_inputs()
    number = data.get('pr', '')
    sha = data.get('revision') or data.get('sha', '')
    if (number and not re.fullmatch('[1-9][0-9]*', number)) or not re.fullmatch('[a-f0-9]{40}', sha):
        raise ValueError('Invalid snapshot')
    if os.environ['GITHUB_ACTOR'] == 'github-actions[bot]' and (
            not number or data.get('identity') != pr_title(number, sha)):
        raise ValueError('Invalid automatic PR report')
    token = os.environ.pop('PRIVATE_PR_TOKEN' if number else 'PRIVATE_ISSUE_TOKEN', '')
    key = os.environ.pop('REPORT_KEY')
    if not token:
        raise ValueError('Missing private comment permission')
    run, attempt = os.environ['GITHUB_RUN_ID'], os.environ['GITHUB_RUN_ATTEMPT']
    jobs = json.loads(subprocess.check_output(['gh', 'api', f'repos/shrimpsend/releases/actions/runs/{run}/jobs']))['jobs']
    reports = []
    with tempfile.TemporaryDirectory() as tmp:
        identity = Path(tmp)/'key'
        identity.write_text(key)
        for job in jobs:
            if job['conclusion'] in ('failure', 'timed_out'):
                reports.append(diagnose(job, run, attempt, identity))
    if not reports:
        raise ValueError('No failed jobs found')

    def private(path, data=None):
        return json.loads(subprocess.check_output(
            ['gh', 'api', f'repos/{PRIVATE}' + ('/' + path if path else '')] + (['--input', '-'] if data else []),
            input=json.dumps(data).encode() if data else None,
            env=dict(os.environ, GH_TOKEN=token), stderr=subprocess.DEVNULL))

    deliver(private, number, sha, run, attempt, reports)


def pages(private, path):
    page = 1
    while True:
        batch = private(f'{path}&per_page=100&page={page}')
        yield from batch
        if len(batch) < 100:
            return
        page += 1


def deliver(private, number, sha, run, attempt, reports):
    if not private('')['private']:
        raise ValueError('Expected private repository')
    url = f'https://github.com/shrimpsend/releases/actions/runs/{run}'
    if number:
        pr = private(f'pulls/{number}')
        if (pr['state'] != 'open' or pr['head']['sha'] != sha
                or (pr['head']['repo'] or {}).get('full_name') != PRIVATE):
            raise ValueError('Stale or external pull request')
    else:
        title = f'[CI] Failed · {sha[:12]} · run {run}'
        issues = pages(private, 'issues?state=all&labels=ci-failed')
        issue = next((i for i in issues if 'pull_request' not in i and i['title'] == title), None)
        if not issue:
            issue = private('issues', dict(title=title, body=url, labels=['ci-failed']))
        number = issue['number']
    path = f'issues/{number}/comments'
    existing = [c['body'] for c in pages(private, path + '?direction=asc')]
    text = '\n\n'.join(reports)
    for index, start in enumerate(range(0, len(text), 50000)):
        marker = f'<!-- verify-{run}-{attempt}-{index} -->'
        if any(marker in c for c in existing):
            continue
        body = (f'{marker}\n**CI failed** · `{sha[:12]}` · [Actions]({url})'
                f'\n\nRedacted diagnostics ({index + 1})\n\n```text\n{text[start:start+50000]}\n```')
        if private(path, dict(body=body))['body'] != body:
            raise ValueError('Comment verification failed')


if __name__ == '__main__':
    main()
