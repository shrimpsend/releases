"""Discover candidate PR heads without running any code from the source repository."""
import hashlib
import json
import os
import re
import subprocess


def title(pr, sha):
    return 'Verify ' + hashlib.sha256(f'{pr}:{sha}'.encode()).hexdigest()[:32]


def candidates(lines):
    branches = set()
    heads = {}
    merged = set()
    for line in lines.splitlines():
        sha, ref = line.split()
        if ref.startswith('refs/heads/'):
            branches.add(sha)
        match = re.fullmatch(r'refs/pull/([1-9][0-9]*)/(head|merge)', ref)
        if match:
            if match[2] == 'head':
                heads[match[1]] = sha
            else:
                merged.add(match[1])
    # Git cannot tell whether a PR is open. Only run code present on an internal branch.
    return {pr: sha for pr, sha in heads.items() if pr in merged and sha in branches}


def discover(remote, env):
    result = subprocess.run(['git', 'ls-remote', remote, 'refs/heads/*', 'refs/pull/*/head',
                             'refs/pull/*/merge'], env=env, text=True, capture_output=True, check=True)
    return candidates(result.stdout)


def main():
    from beta import source_access
    with source_access() as (remote, env):
        heads = discover(remote, env)
    if not heads:
        return
    repo = os.environ['GITHUB_REPOSITORY']
    pages = json.loads(subprocess.check_output(['gh', 'api', '--paginate', '--slurp',
        f'repos/{repo}/actions/workflows/verify.yml/runs?per_page=100']))
    seen = {run['display_title'] for page in pages for run in page['workflow_runs']
            if run['head_branch'] == 'main' and run['event'] == 'workflow_dispatch'
            and run['actor']['login'] in ('St0ff3l', 'github-actions[bot]')}
    for pr, sha in heads.items():
        name = title(pr, sha)
        if name not in seen:
            inputs = dict(revision=sha, pr=pr, scope='all', identity=name)
            subprocess.run(['gh', 'workflow', 'run', 'verify.yml', '-R', repo, '--ref', 'main', '--json'],
                           input=json.dumps(inputs), text=True, capture_output=True, check=True)


if __name__ == '__main__':
    main()
