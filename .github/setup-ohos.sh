#!/usr/bin/env bash
set -euo pipefail
cd "$RUNNER_TEMP"

# Pin the public download index, then independently verify Huawei's Linux x64 archive.
index=https://raw.githubusercontent.com/hhtczengjing/ohos_command_line_tools/4de6fc442e2d1368799a0a5c46c8faebf2ad2d11/versions/26.0.0.865.json
url=$(curl -fsS --retry 3 "$index" | jq -er '.platforms["linux-x64"].downloadUrl')
[[ "$url" == https://contentcenter-vali-drcn.dbankcdn.cn/*/commandline-tools-linux-x64-26.0.0.865.zip\?* ]]
curl -fsS --retry 3 -o tools.zip "$url"
echo 'e5fda7d37eef11263588203d724d1b72380273d3c07535bb7d361a1d0e95cf34  tools.zip' | sha256sum -c -
unzip -q tools.zip
rm tools.zip

# Present the Studio layout expected by flutter-ohos.sh without moving CLI tools.
cli="$PWD/command-line-tools"
home="$PWD/deveco"
mkdir -p "$home/tools"
ln -s "$cli/sdk" "$home/sdk"
ln -s "$cli/tool/node" "$home/tools/node"
ln -s "$cli/ohpm" "$cli/hvigor" "$home/tools/"
for tool in node/bin/node ohpm/bin/ohpm hvigor/bin/hvigorw; do
  test -x "$home/tools/$tool"
done
test -x "$home/sdk/default/openharmony/toolchains/hdc"

revision=fda3a43c32421c5cba9bcd5488b82903575e448d
git init -q cpf
for host in gitcode.com atomgit.com; do
  if timeout 480 git -C cpf -c http.version=HTTP/1.1 fetch --depth=1 --no-tags \
      "https://$host/CPF-Flutter/flutter_flutter.git" refs/tags/3.44.9+ohos-1.0.0; then
    break
  fi
done
test "$(git -C cpf rev-parse 'FETCH_HEAD^{commit}')" = "$revision"
git -C cpf tag 3.44.9+ohos-1.0.0 "$revision"
git -C cpf remote add origin https://gitcode.com/CPF-Flutter/flutter_flutter.git
git -C cpf checkout --detach "$revision"
{
  echo "DEVECO_STUDIO_HOME=$home"
  echo "FLUTTER_OHOS_ROOT=$PWD/cpf"
  echo "OHOS_NDK_HOME=$home/sdk/default/openharmony"
} >> "$GITHUB_ENV"
