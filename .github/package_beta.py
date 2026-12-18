"""Turn Flutter release output into platform-specific beta packages."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import zipfile


def package(platform, source, version, build, output, app):
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+-beta\.[0-9]+', version) or not str(build).isdigit():
        raise ValueError('Invalid beta')
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        if platform in ('macos-arm64', 'macos-x64'):
            arch = 'arm64' if platform.endswith('arm64') else 'x86_64'
            bundle = root / source.name
            subprocess.run(['ditto', '--arch', arch, source, bundle], check=True)
            subprocess.run(['codesign', '--force', '--sign', '-', '--entitlements',
                            app / 'macos/Runner/Release.entitlements', bundle], check=True)
            subprocess.run(['codesign', '--verify', '--deep', '--strict', bundle], check=True)
            for binary in bundle.rglob('*'):
                if not binary.is_file() or binary.is_symlink():
                    continue
                with binary.open('rb') as stream:
                    magic = stream.read(4).hex()
                if magic in ('cffaedfe', 'cafebabe', 'cafebabf', 'cefaedfe'):
                    if subprocess.check_output(['lipo', '-archs', binary], text=True).strip() != arch:
                        raise ValueError('Unexpected architecture in macOS bundle')
            (root / 'Applications').symlink_to('/Applications')
            subprocess.run(['hdiutil', 'create', '-volname', 'ShrimpSend Beta', '-srcfolder', root,
                            '-format', 'UDZO', output], check=True)
            subprocess.run(['codesign', '--sign', '-', output], check=True)
            subprocess.run(['hdiutil', 'verify', output], check=True)
        elif platform == 'windows':
            if not (source / '虾传.exe').is_file() or not (source / 'flutter_windows.dll').is_file():
                raise ValueError('Missing executable or Flutter runtime')
            prefix = '/D' if os.name == 'nt' else '-D'
            icon = app / 'windows/runner/resources/app_icon.ico'
            subprocess.run(['makensis', f'{prefix}BUNDLE={source}', f'{prefix}ICON={icon}',
                            f'{prefix}OUT={output}', Path(__file__).with_name('beta.nsi')], check=True, capture_output=True)
        elif platform == 'linux':
            root.chmod(0o755)
            dest = root / 'opt/shrimpsend-beta'
            shutil.copytree(source, dest, symlinks=True)
            (dest / 'Shrimpsend').chmod(0o755)
            desktop = root / 'usr/share/applications'
            desktop.mkdir(parents=True)
            (desktop / 'shrimpsend-beta.desktop').write_text(
                '[Desktop Entry]\nName=ShrimpSend Beta\nExec=/opt/shrimpsend-beta/Shrimpsend\n'
                'Icon=shrimpsend-beta\nType=Application\nCategories=Utility;Network;\n')
            icons = root / 'usr/share/pixmaps'
            icons.mkdir()
            shutil.copyfile(dest / 'data/flutter_assets/packages/shrimpsend_ui/assets/logo.png',
                            icons / 'shrimpsend-beta.png')
            (root / 'DEBIAN').mkdir()
            deb_version = version.replace('-beta.', '~beta.')
            (root / 'DEBIAN/control').write_text(
                f'Package: shrimpsend-beta\nVersion: {deb_version}-{build}\nArchitecture: amd64\n'
                'Maintainer: ShrimpSend\nDepends: libgtk-3-0, libstdc++6, libsecret-1-0, libayatana-appindicator3-1\n'
                'Description: ShrimpSend beta client\n')
            subprocess.run(['dpkg-deb', '--root-owner-group', '-Zxz', '--build', root, output], check=True)
        elif platform == 'ios':
            with zipfile.ZipFile(output, 'x', zipfile.ZIP_DEFLATED) as archive:
                for path in source.rglob('*'):
                    if path.is_file():
                        archive.write(path, 'Payload/' + path.relative_to(source.parent).as_posix())
        elif platform == 'android':
            shutil.copyfile(source, output)
        else:
            raise ValueError('Unsupported platform')
