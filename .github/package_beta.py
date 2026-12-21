"""Turn Flutter release output into platform-specific beta packages."""
from pathlib import Path
from draft import targets
import shutil
import subprocess
import tempfile


def package(platform, source, version, build, output, app):
    if platform not in targets(version, build):
        raise ValueError('Invalid beta')
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        version = version.split('+')[0]
        preview = '-beta.' in version
        if platform == 'windows':
            if not (source / '虾传.exe').is_file() or not (source / 'flutter_windows.dll').is_file():
                raise ValueError('Missing executable or Flutter runtime')
            subprocess.run(['pwsh', '-NoProfile', '-File', app / 'scripts/package_windows.ps1',
                            '-SkipBuild', '-SkipMsix', '-AllowUnsignedForTesting' if preview else '-UnsignedDirect'], check=True, capture_output=True)
            number = f"{version.split('-')[0]}.{build}"
            suffix = '-test' if preview else ''
            installer = app / 'dist' / number / f'ShrimpsendSetup-cn-{number}{suffix}.exe'
            shutil.copyfile(installer, output)
        elif platform == 'linux':
            root.chmod(0o755)
            name = 'shrimpsend-beta' if preview else 'shrimpsend'
            title = 'ShrimpSend Beta' if preview else '虾传'
            dest = root / 'opt' / name
            shutil.copytree(source, dest, symlinks=True)
            (dest / 'Shrimpsend').chmod(0o755)
            desktop = root / 'usr/share/applications'
            desktop.mkdir(parents=True)
            (desktop / f'{name}.desktop').write_text(
                f'[Desktop Entry]\nName={title}\nExec=/opt/{name}/Shrimpsend\n'
                f'Icon={name}\nType=Application\nCategories=Utility;Network;\n')
            icons = root / 'usr/share/pixmaps'
            icons.mkdir()
            shutil.copyfile(dest / 'data/flutter_assets/packages/shrimpsend_ui/assets/logo.png',
                            icons / f'{name}.png')
            (root / 'DEBIAN').mkdir()
            deb_version = version.replace('-beta.', '~beta.')
            (root / 'DEBIAN/control').write_text(
                f'Package: {name}\nVersion: {deb_version}-{build}\nArchitecture: amd64\n'
                'Maintainer: ShrimpSend\nDepends: libgtk-3-0, libstdc++6, libsecret-1-0, libayatana-appindicator3-1\n'
                'Description: ShrimpSend client\n')
            subprocess.run(['dpkg-deb', '--root-owner-group', '-Zxz', '--build', root, output], check=True)
        elif platform == 'android':
            shutil.copyfile(source, output)
        else:
            raise ValueError('Unsupported platform')
