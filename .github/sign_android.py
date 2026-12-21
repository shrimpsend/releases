"""Sign the direct APK on a clean runner without a source checkout."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

from draft import filename, package_name, snapshot

# Mainland 1.6.4 build 74, independently verified before enabling cloud signing.
CERT = '40c5dfa25f6a78c67272eace0b3e106674022956689331ad275a6c5f037bdfa4'


def check_identity(badging, version, build):
    package = badging.splitlines()[0]
    if (build <= 74 or not package.startswith("package: name='dev.ultrasend.app' ")
            or f"versionCode='{build}'" not in package or f"versionName='{version}'" not in package
            or "native-code: 'arm64-v8a'" not in (line.strip() for line in badging.splitlines())):
        raise ValueError('Unexpected package, version or ABI')


def check_certificate(report, expected):
    if re.fullmatch(r'(?:[0-9a-fA-F]{2}:){31}[0-9a-fA-F]{2}', expected.strip()):
        expected = expected.replace(':', '')
    if expected.strip().lower() != CERT:
        raise ValueError('Unexpected configured certificate')
    certificates = re.findall(r'-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----', report, re.S)
    if len(certificates) != 1:
        raise ValueError('Expected one verified signing certificate')
    der = base64.b64decode(''.join(certificates[0].split()), validate=True)
    if hashlib.sha256(der).hexdigest() != CERT:
        raise ValueError('APK certificate differs from the installed release')
    print('Verified the original Android certificate')


def main():
    data = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())['client_payload']
    version, build = data['version'], data['build']
    snapshot_id = snapshot(data)
    version = version.split('+')[0]
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('Only stable releases may use this key')
    prefix = 'beta-' + snapshot_id + '-android-'
    run = os.environ['GITHUB_RUN_ID']
    artifacts = json.loads(subprocess.check_output([
        'gh', 'api', f'repos/shrimpsend/releases/actions/runs/{run}/artifacts?per_page=100']))
    name = package_name(artifacts['artifacts'], prefix, int(os.environ['GITHUB_RUN_ATTEMPT']))
    subprocess.run(['gh', 'run', 'download', run, '-R', 'shrimpsend/releases', '-n', name], check=True)
    sdk = Path(os.environ['ANDROID_HOME']) / 'build-tools'
    tools = max((p for p in sdk.iterdir() if re.fullmatch(r'\d+\.\d+\.\d+', p.name)),
                key=lambda p: tuple(map(int, p.name.split('.'))))
    apk = filename(version, 'android', build)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        key = root / 'transport.pem'
        key.write_text(os.environ.pop('ANDROID_TRANSPORT_KEY'))
        subprocess.run(['openssl', 'cms', '-decrypt', '-binary', '-inform', 'DER', '-inkey', key,
                        '-in', 'beta.cms', '-out', root / 'input.zip'], check=True)
        with zipfile.ZipFile(root / 'input.zip') as archive:
            if archive.namelist() != [apk]:
                raise ValueError('Unexpected input')
            archive.extract(apk, root)
        source = root / apk
        check_identity(subprocess.check_output([tools / 'aapt2', 'dump', 'badging', source], text=True),
                       version, build)
        subprocess.run([tools / 'zipalign', '-c', '-P', '16', '4', source], check=True)
        store = root / 'release.jks'
        store.write_bytes(base64.b64decode(''.join(os.environ.pop('ANDROID_KEYSTORE_B64').split()), validate=True))
        subprocess.run([tools / 'apksigner', 'sign', '--ks', store, '--ks-key-alias', os.environ['ANDROID_KEY_ALIAS'],
                        '--ks-pass', 'env:ANDROID_STORE_PASSWORD', '--key-pass', 'env:ANDROID_KEY_PASSWORD',
                        '--out', apk, source], check=True, stderr=subprocess.DEVNULL)
        report = subprocess.check_output([tools / 'apksigner', 'verify', '--print-certs-pem', apk], text=True)
        check_certificate(report, os.environ['ANDROID_CERT_SHA256'])
        subprocess.run([tools / 'zipalign', '-c', '-P', '16', '4', apk], check=True)
        with zipfile.ZipFile(root / 'signed.zip', 'x') as archive:
            archive.write(apk)
        subprocess.run(['openssl', 'cms', '-encrypt', '-binary', '-aes256', '-in', root / 'signed.zip',
                        '-outform', 'DER', '-out', 'beta.cms', '.github/draft.crt'], check=True)
    with open(os.environ['GITHUB_OUTPUT'], 'a') as out:
        print('prefix=' + prefix + 'signed-', file=out)


if __name__ == '__main__':
    main()
