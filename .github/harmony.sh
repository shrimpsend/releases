#!/usr/bin/env bash
set -euo pipefail
cd "$RUNNER_TEMP"
sdk="$PWD/command-line-tools"
flutter="$PWD/flutter-ohos"
# Linux CLT mirror, pinned to the complete 26.0.0.851 archive.
base=https://github.com/zhongdaiqi/command-line-tools-for-hmos/releases/download/clt-26.0.0.851
for part in aa ab; do
  curl -fsSL --retry 3 "$base/commandline-tools-linux-x64-26.0.0.851.part_$part" -o "$part"
done
cat aa ab > cli.zip
echo 'ab604bd92721d5cbcafd154e6461d46b9f1b105e7b89eab04a9d046681198082  cli.zip' | sha256sum -c -
unlink aa
unlink ab
unzip -q cli.zip
unlink cli.zip
# Adapt the command-line distribution to the workspace's DevEco layout.
mkdir "$sdk/tools"
ln -s "$sdk/tool/node" "$sdk/tools/node"
ln -s "$sdk/hvigor" "$sdk/tools/hvigor"
ln -s "$sdk/ohpm" "$sdk/tools/ohpm"
git clone --quiet --depth 1 --branch 3.44.9+ohos-1.0.0 https://gitcode.com/CPF-Flutter/flutter_flutter.git "$flutter"
test "$(git -C "$flutter" rev-parse HEAD)" = fda3a43c32421c5cba9bcd5488b82903575e448d
echo "$sdk/bin" >> "$GITHUB_PATH"
echo "$flutter/bin" >> "$GITHUB_PATH"
{
  echo "FLUTTER_OHOS_ROOT=$flutter"
  echo "DEVECO_STUDIO_HOME=$sdk"
  echo "DEVECO_NODE_HOME=$sdk/tool/node"
  echo "DEVECO_SDK_HOME=$sdk/sdk"
  echo "JAVA_HOME=$JAVA_HOME_17_X64"
} >> "$GITHUB_ENV"
