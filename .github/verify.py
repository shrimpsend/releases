"""Run fixed checks without streaming private build output into public Actions."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from beta import checkout, flutter_env, SRC

OSV = '''curl -fsSL --retry 3 https://github.com/google/osv-scanner/releases/download/v2.8.0/osv-scanner_linux_amd64 -o ../osv
echo "8ef2f8645e489d8801cfa658c6e7baca2a51e8972170a09e80bedd4ccb768494  ../osv" | sha256sum -c -
chmod +x ../osv
../osv scan source --offline-vulnerabilities --download-offline-databases'''

RESOLVE = ('resolve', '''for name in env openpanel_env feedmatter_env; do
 d=packages/shrimpsend/shrimpsend_core/lib/config
 cp "$d/$name.secrets.example.dart" "$d/$name.secrets.dart"
done
cd app && flutter pub get --enforce-lockfile''')

CHECKS = {
    'audit': [
        ('runtime', 'cd backend && ./gradlew --no-daemon -I ../../.github/audit.gradle auditRuntime'),
        ('advisories', OSV + ' -L package-lock.json -L web/package-lock.json -L backend/gradle.lockfile')],
    'tools': [
        ('markdown', 'npm ci --ignore-scripts && npm run lint:md'),
        ('scripts', '''python3 -B -m unittest discover -s scripts/tests -v 2>&1 | tee ../python-tests.log
grep -Eq '^Ran [1-9][0-9]* tests?' ../python-tests.log
node --test --test-reporter=tap scripts/tests/*.test.mjs | tee ../node-tests.log
grep -Eq '^# pass [1-9]' ../node-tests.log''')],

    'contracts': [
        ('icons', '''icons=scripts/assets/sync-icons.py
if [ ! -f "$icons" ]; then icons=scripts/sync-icons.py; fi
python3 "$icons" --check'''),
        ('workspace-ui', 'node --test scripts/tests/ohos-workspace.test.mjs scripts/tests/ui-contract.test.mjs'),
        ('pdfium', 'python3 -m unittest scripts.tests.test_pdfium_recovery'),
        ('advisories', OSV + ' --lockfile=pubspec.lock --lockfile=app_ohos/pubspec.lock --lockfile=tools/color_check/pubspec.lock --lockfile=packages/vendor/webdav_client/pubspec.lock --lockfile=packages/vendor/flutter_desktop_updater/pubspec.lock')],
    'flutter': [
        RESOLVE,
        ('colors', '''(cd tools/color_check && dart pub get --enforce-lockfile && dart analyze)
dart --packages=tools/color_check/.dart_tool/package_config.json tools/color_check/bin/check.dart'''),
        ('shared', '''for p in platform core ui test_support plugins; do
 (cd "packages/shrimpsend/shrimpsend_$p" && dart analyze)
done'''),
        ('analyze', 'cd app && flutter analyze --no-pub --no-fatal-infos --no-fatal-warnings'),
        ('webdav', 'cd packages/vendor/webdav_client && dart pub get --enforce-lockfile && dart test'),
        ('sharing', 'cd packages/vendor/flutter_sharing_intent && flutter test'),
    ],
    **{
        area: [RESOLVE, ('debug', f'cd app && flutter build {target} --debug --no-pub')]
        for area, target in {
            'flutter-debug': 'macos',
            'flutter-ios': 'ios --flavor cn --no-codesign',
            'flutter-windows': 'windows',
            'flutter-linux': 'linux',
            'flutter-android': 'apk --flavor direct --target-platform android-arm64',
        }.items()
    },
    'ohos': [('hap', 'bash scripts/client/flutter-ohos.sh build --debug --no-codesign && '
                     'git diff --exit-code -- app_ohos/pubspec.lock app_ohos/ohos/oh-package-lock.json5')],
    **{
        f'flutter-unit-{index + 1}': [
            RESOLVE,
            ('unit', 'cd app && flutter test --no-pub --reporter expanded "$@"'),
        ]
        for index in range(3)
    },
    'web': [('dependencies', 'cd web && npm ci'), ('web-tests', 'cd web && npm test'),
            ('types', 'cd web && npx tsc --noEmit'), ('web-build', 'cd web && npm run build')],
    'backend': [('gradle', 'cd backend && ./gradlew test bootJar --no-daemon')],
}


def failure_context(log):
    # Expanded Flutter output can have thousands of passing lines after the error.
    log.seek(0)
    first = log.read(2 * 1024 * 1024)
    end = log.seek(0, 2)
    log.seek(max(len(first), end - 120000))
    return first + log.read()


def flutter_files(app, area):
    # Native sharding loads every suite before splitting its cases in Flutter 3.41.
    files = sorted(path.relative_to(app) for path in (app / 'test').rglob('*_test.dart') if path.is_file())
    index = int(area.rsplit('-', 1)[1]) - 1
    shard = files[index::3]
    if not shard:
        raise ValueError('Empty Flutter shard')
    return shard


APPROVED_ADVISORY = '7b236564bbec009366202980089b75855b64b5a21ab3028e19300ceeb150d3c1'


def release_exception(data):
    # Keep the advisory identifier out of public logs and pin the single approved exception.
    advisory = data.get('advisory', '')
    if (data.get('version') == '1.7.3' and data.get('build') == 88
            and hashlib.sha256(advisory.encode()).hexdigest() == APPROVED_ADVISORY):
        return advisory


def verify(area):
    # GitHub file commands and credentials must not reach task subprocesses.
    env = {k: v for k, v in os.environ.items() if not k.startswith(('GITHUB_', 'ACTIONS_', 'RUNNER_', 'GH_'))}
    if RESOLVE in CHECKS[area]:
        env = flutter_env(env, SRC)
    for name, command in CHECKS[area]:
        if area == 'audit' and name == 'advisories' and os.getenv('GITHUB_EVENT_NAME') == 'repository_dispatch':
            advisory = release_exception(event_inputs())
            if advisory:
                Path('release-audit.toml').write_text(f'[[IgnoredVulns]]\nid = "{advisory}"\n')
                command += ' --config=../release-audit.toml'
                print('Applying approved 1.7.3 build 88 exception', flush=True)
        print('Checking', name, flush=True)
        with tempfile.TemporaryFile() as log:
            bash = r'C:\Program Files\Git\bin\bash.exe' if os.name == 'nt' else 'bash'
            args = [bash, '-eo', 'pipefail', '-c', command]
            if name == 'unit':
                files = flutter_files(SRC / 'app', area)
                print(f'Testing {len(files)} files', flush=True)
                args.extend(['flutter-test', *files])
            result = subprocess.run(args, cwd=SRC, env=env,
                                    stdout=log, stderr=subprocess.STDOUT)
            if result.returncode:
                certs = ['.github/beta.crt', '.github/report.crt']
                subprocess.run(['openssl', 'cms', '-encrypt', '-binary', '-aes256', '-outform', 'DER',
                                '-out', 'verify.cms', *certs], check=True,
                               input=f'{name} {result.returncode}\n'.encode() + failure_context(log))
                sys.exit('Failed: ' + name)


def event_inputs():
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text(encoding='utf-8'))
    return event.get('inputs') or event['client_payload']


if __name__ == '__main__':
    if sys.argv[1] == 'checkout':
        data = event_inputs()
        if data.get('identity'):
            from watch_pr import title
            if (not data.get('pr') or data.get('version') or data['scope'] != 'all'
                    or data['identity'] != title(data['pr'], data['revision'])):
                sys.exit('Invalid PR identity')
        checkout(dict(test_revision=data.get('test_revision', ''),
                      sha=data.get('revision') or data.get('sha'), pr=data.get('pr', ''),
                      version=data.get('version', '')), verify=True)
    else:
        verify(sys.argv[1])
