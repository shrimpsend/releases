"""Only retry completed maintainer runs that never acquired a hosted runner."""
import json
import os
import subprocess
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


if __name__ == '__main__':
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())['workflow_run']
    run = event['id']
    current = api(f'actions/runs/{run}')
    if (current['status'] == 'completed' and current['run_attempt'] == event['run_attempt'] < 3
            and current['head_sha'] == api('commits/main')['sha']
            and eligible(api(f'actions/runs/{run}/jobs?per_page=100')['jobs'])):
        subprocess.run(['gh', 'run', 'rerun', str(run), '-R', REPO, '--failed'], check=True)
