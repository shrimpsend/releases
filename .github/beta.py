"""Client-only beta CI. Keep checkout, compiler output and plaintext packages on the runner."""
import base64
import hashlib
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile
from draft import filename, snapshot, targets
from package_beta import package as make_package
import tempfile

ROOT = Path.cwd()
SRC = ROOT / 'source'
APP = SRC / 'app'
CN_DEFINES = (
    '--dart-define=OVERSEAS_BUILD=false',
    '--dart-define=API_URL_PROD_CN=https://api.xiachuan.net',
    '--dart-define=WUKONGIM_WS_PROD_CN=wss://api.xiachuan.net/wkws',
    '--dart-define=WEB_URL=https://xiachuan.net',
)


def run(stage, *args, cwd=APP, env=None):
    capture = stage in ('Dependency resolution', 'Flutter build', 'Package')
    result = subprocess.run(args, cwd=cwd, env=env, stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                            stderr=subprocess.STDOUT)
    if capture and result.returncode:
        # Keep only the encrypted failure excerpt. Never capture checkout or credentials.
        errors = b'\n'.join(line for line in result.stdout.splitlines() if b'error:' in line.lower())
        subprocess.run(['openssl', 'cms', '-encrypt', '-binary', '-aes256', '-outform', 'DER',
                        '-out', 'failure.cms', '.github/beta.crt'], cwd=ROOT, input=errors[:12000] + b"\n" + result.stdout[-24000:],
                       check=True)
    if result.returncode:
        sys.exit(f'{stage} failed ({result.returncode})')


@contextmanager
def source_access():
    key = os.environ.pop('SOURCE_DEPLOY_KEY', '')
    token = os.environ.pop('SOURCE_READ_TOKEN', '')
    with tempfile.TemporaryDirectory() as tmp:
        env = os.environ.copy()
        env['GIT_TERMINAL_PROMPT'] = '0'
        if key:
            identity = Path(tmp) / 'identity'
            identity.write_bytes(key.strip().encode() + b'\n')
            identity.chmod(0o600)
            hosts = Path(tmp) / 'hosts'
            hosts.write_text('github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl\n')
            env['GIT_SSH_COMMAND'] = f'ssh -i "{identity.as_posix()}" -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile="{hosts.as_posix()}"'
            remote = 'git@github.com:shrimpsend/shrimpsend.git'
        elif token:
            auth = base64.b64encode(('x-access-token:' + token).encode()).decode()
            env.update(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='http.https://github.com/.extraheader',
                       GIT_CONFIG_VALUE_0='Authorization: Basic ' + auth)
            remote = 'https://github.com/shrimpsend/shrimpsend.git'
        else:
            sys.exit('Missing source-access credential')
        yield remote, env


def checkout(data, *, verify=False):
    version = data.get('version', '')
    sha = data['sha']
    if not re.fullmatch('[a-f0-9]{40}', sha):
        sys.exit('Invalid revision')
    if not verify:
        try:
            allowed = targets(version, data.get('build'))
        except ValueError:
            sys.exit('Expected beta with a matching build')
        if len(allowed) == 1 and data.get('platforms') != list(allowed):
            sys.exit('Patch requires exactly its selected platform')
    pr = data.get('pr', '')
    if verify and not version:
        if pr and not re.fullmatch('[1-9][0-9]*', pr):
            sys.exit('Invalid PR')
        refs = ['refs/pull/' + pr + '/head' if pr else 'refs/heads/main']
    else:
        if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-(?:beta|rc)\.[1-9][0-9]*)?(?:[.-]patch\.(?:macos|ios|windows|linux|android|harmonyos)\.[1-9][0-9]*)?', version):
            sys.exit('Invalid version')
        refs = ['refs/heads/release/' + version, 'refs/tags/v' + version]
    with source_access() as (remote, env):
        if verify and pr:
            from watch_pr import discover
            if discover(remote, env).get(pr) != sha:
                sys.exit('Not a current internal PR head')
        SRC.mkdir()
        run('Initialize', 'git', 'init', '-q', '-b', 'empty', cwd=SRC)
        if not verify:
            run('Sparse setup', 'git', 'sparse-checkout', 'set', 'app', 'app_ohos', 'packages', 'shared', 'tools', 'scripts', cwd=SRC)
        run('Fetch snapshot', 'git', 'fetch', '--no-tags', '--depth=1', remote,
            *(ref + ':' + ref for ref in refs), cwd=SRC, env=env)
        for ref in refs:
            if subprocess.check_output(['git', 'rev-parse', ref + '^{commit}'], cwd=SRC, text=True).strip() != sha:
                sys.exit('Release branch and tag must match approved revision')
        run('Checkout', 'git', 'checkout', '--detach', sha, cwd=SRC, env=env)
        # Beta 2 predates the regression test for immediate ICE preparation.
        # Only Verify reads this reviewed test blob. Build jobs use the unmodified tag.
        if verify and version == '1.6.12-beta.2':
            test = 'app/test/ice_negotiation_test.dart'
            revision = data.get('test_revision', '')
            if not re.fullmatch('[0-9a-f]{40}', revision):
                sys.exit('Missing approved test revision')
            run('Fetch test correction', 'git', 'fetch', '--no-tags', '--depth=1', remote,
                revision, cwd=SRC, env=env)
            for ref, expected in [('HEAD', '376f1e8b5854b8a5634630faa9aff8637c7df00c'),
                                  ('FETCH_HEAD', '213fee0fa0a8ee99e583b917d7ee757d21a3ced2')]:
                if subprocess.check_output(['git', 'rev-parse', ref + ':' + test], cwd=SRC,
                                           text=True).strip() != expected:
                    sys.exit('Unexpected test revision')
            run('Apply reviewed test only', 'git', 'restore', '--source=FETCH_HEAD', '--', test, cwd=SRC)
            print('Using reviewed Beta 2 ICE test correction for verification only')
    if verify:
        return
    expected = 'version: ' + version.split('-')[0] + '+' + str(data['build'])
    if expected not in (APP / 'pubspec.yaml').read_text(encoding='utf-8').splitlines():
        sys.exit('Incorrect build version')


def offline_key():
    # Earlier release snapshots have no verifier and must remain rebuildable.
    if not (SRC / 'packages/shrimpsend/shrimpsend_core/lib/services/offline_grant.dart').is_file():
        return ''
    mode = os.getenv('OFFLINE_LICENSE_MODE_CN') or 'offline'
    if mode == 'online-only':
        print('Explicit online-only build')
        return ''
    if mode != 'offline':
        sys.exit('Invalid OFFLINE_LICENSE_MODE_CN')
    key = os.getenv('OFFLINE_LICENSE_PUBLIC_KEY_CN', '')
    try:
        raw = base64.b64decode(key, validate=True)
        if len(raw) != 32 or base64.b64encode(raw).decode() != key:
            raise ValueError
    except ValueError:
        sys.exit('Expected OFFLINE_LICENSE_PUBLIC_KEY_CN (32 bytes, standard Base64)')
    if hashlib.sha256(raw).hexdigest() != os.getenv('OFFLINE_LICENSE_PUBLIC_KEY_SHA256_CN'):
        sys.exit('Check OFFLINE_LICENSE_PUBLIC_KEY_SHA256_CN against the official server')
    return key


def build_defines(key):
    return (*CN_DEFINES, f'--dart-define=OFFLINE_LICENSE_PUBLIC_KEY={key}') if key else CN_DEFINES


def check_offline_key(binary, key):
    if key and key.encode() not in binary:
        sys.exit('Offline license public key missing from AOT output')


def harmony():
    key = offline_key()
    app = SRC / 'app_ohos'
    # Older release tags predate the scripts directory split.
    launcher = 'scripts/client/flutter-ohos.sh'
    if not (SRC / launcher).is_file():
        launcher = 'scripts/flutter-ohos.sh'
    run('Flutter build', 'bash', launcher, 'build', '--release', '--no-codesign',
        *build_defines(key), cwd=SRC)
    run('HarmonyOS lockfiles', 'git', 'diff', '--exit-code', 'pubspec.lock',
        'ohos/oh-package-lock.json5', cwd=app)
    package, = (app / 'ohos/entry/build/default/outputs/default').glob('*-unsigned.hap')
    with zipfile.ZipFile(package) as hap:
        binary = hap.read('libs/arm64-v8a/libapp.so')
        check_offline_key(binary, key)
        if (hap.testzip() or b'https://api.xiachuan.net' not in binary
                or b'wss://api.xiachuan.net/wkws' not in binary):
            sys.exit('Invalid HarmonyOS package')
    return package


def build(platform):
    if platform == 'harmonyos':
        return archive_package(platform, harmony())
    public_key = offline_key()
    config = SRC / 'packages/shrimpsend/shrimpsend_core/lib/config'
    for name in ('env', 'openpanel_env', 'feedmatter_env'):
        shutil.copyfile(config / f'{name}.secrets.example.dart', config / f'{name}.secrets.dart')
    flutter = shutil.which('flutter')
    run('Dependency resolution', flutter, 'pub', 'get', '--enforce-lockfile')
    args = [platform]
    paths = dict(macos='macos/Build/Products/Release/Shrimpsend.app', ios='ios/iphoneos/*.app',
                 windows='windows/x64/runner/Release', linux='linux/x64/release/bundle',
                 android='app/outputs/flutter-apk/app-direct-release.apk')
    if platform == 'ios':
        args += ['--flavor', 'cn', '--no-codesign']
    if platform == 'android':
        # Beta 1's wrapper checksum has one extra trailing character. Keep verification enabled.
        wrapper = APP / 'android/gradle/wrapper/gradle-wrapper.properties'
        official = 'acd53f1edaf02f1a8ff99879f8a34b302661a057d9b063ae9e35b552f804d20a'
        settings = wrapper.read_text(encoding='utf-8')
        if ('gradle-9.7.1-bin.zip' in settings and
                'distributionSha256Sum=' + official + 'd' in settings.splitlines()):
            wrapper.write_text(settings.replace(official + 'd', official), encoding='utf-8')
            print('Corrected Gradle 9.7.1 SHA-256 typo for beta build')
        args = ['apk', '--flavor', 'direct', '--target-platform', 'android-arm64']
        key = SRC / 'test.jks'
        run('Temporary Android test key', 'keytool', '-genkeypair', '-keystore', key, '-alias', 'beta',
            '-storepass', 'testing', '-keypass', 'testing', '-keyalg', 'RSA', '-dname', 'CN=Test', '-validity', '7')
        (APP / 'android/key.properties').write_text(f'storeFile={key}\nstorePassword=testing\nkeyPassword=testing\nkeyAlias=beta\n')
    # Android must regenerate the release registrant without test-only plugins.
    if platform != 'android':
        args.append('--no-pub')
    run('Flutter build', flutter, 'build', *args, '--release',
        *build_defines(public_key))
    package, = (APP / 'build').glob(paths[platform])
    if platform == 'android':
        with zipfile.ZipFile(package) as apk:
            binary = apk.read('lib/arm64-v8a/libapp.so')
    else:
        binary = (package / dict(macos='Contents/Frameworks/App.framework/App',
                                 ios='Frameworks/App.framework/App', windows='data/app.so',
                                 linux='lib/libapp.so')[platform]).read_bytes()
    check_offline_key(binary, public_key)
    if b'https://api.xiachuan.net' not in binary:
        sys.exit('Official login endpoint missing from AOT output')
    print('Official API verified in release binary')
    archive_package(platform, package)


def archive_package(platform, package):
    data = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text(encoding='utf-8'))['client_payload']
    version = data['version']
    with zipfile.ZipFile('packages.zip', 'x') as archive:
        output = ROOT / filename(version, platform)
        if platform == 'harmonyos':
            shutil.copyfile(package, output)
        else:
            make_package(platform, package, version, data['build'], output, APP)
        archive.write(output, output.name)
    run('Encrypt', 'openssl', 'cms', '-encrypt', '-binary', '-aes256', '-in', 'packages.zip', '-outform', 'DER',
        '-out', 'beta.cms', '.github/draft.crt', cwd=ROOT)
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as out:
        print('snapshot=' + snapshot(data), file=out)



if __name__ == '__main__':
    if len(sys.argv) == 1:
        checkout(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text(encoding='utf-8'))['client_payload'])
    else:
        build(sys.argv[1])
