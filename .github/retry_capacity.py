"""Only retry completed maintainer runs that never acquired a hosted runner."""
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = 'shrimpsend/releases'


def api(path):
    return json.loads(subprocess.check_output(['gh', 'api', f'repos/{REPO}/{path}']))


def eligible(jobs):
    pending = [j for j in jobs if j['conclusion'] not in ('success', 'skipped')]
    return bool(pending) and all(
        j['conclusion'] == 'cancelled' and not j['runner_id']
        and any('not acquired by Runner of type hosted' in a['message']
                for a in api(f"check-runs/{j['id']}/annotations"))
        for j in pending)


def check_signing_retry(run, attempt, sha):
    if attempt not in (2, 3):
        raise ValueError('Outside the automatic retry limit')
    previous = f'actions/runs/{run}/attempts/{attempt - 1}'
    record = api(previous)
    if (record['head_sha'] != sha or record['event'] != 'repository_dispatch'
            or record['actor']['login'] != 'St0ff3l' or record['conclusion'] != 'failure'
            or record['triggering_actor']['login'] not in ('St0ff3l', 'github-actions[bot]')):
        raise ValueError('Unexpected previous run')
    jobs = api(previous + '/jobs?per_page=100')
    if jobs['total_count'] != len(jobs['jobs']) or not eligible(jobs['jobs']):
        raise ValueError('Previous attempt was not a hosted runner capacity failure')


if __name__ == '__main__' and sys.argv[1:] == ['--check-signing-retry']:
    check_signing_retry(os.environ['GITHUB_RUN_ID'], int(os.environ['GITHUB_RUN_ATTEMPT']),
                        os.environ['GITHUB_SHA'])
elif __name__ == '__main__':
    if sys.argv[1:]:
        raise SystemExit('Unknown retry mode')
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())['workflow_run']
    run = event['id']
    current = api(f'actions/runs/{run}')
    if (current['status'] == 'completed' and current['run_attempt'] == event['run_attempt'] < 3
            and current['head_sha'] == api('commits/main')['sha']
            and eligible(api(f'actions/runs/{run}/jobs?per_page=100')['jobs'])):
        subprocess.run(['gh', 'run', 'rerun', str(run), '-R', REPO, '--failed'], check=True)
