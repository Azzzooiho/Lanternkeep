#!/usr/bin/env bash
# Builds one release: packaging/build.sh OUT_FOLDER. Everything it needs to install offline is inside.
# PYTHONS: the Python versions of the supported systems (Debian 12 has 3.11, Debian 13 has 3.13).
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="$(mkdir -p "$1" && cd "$1" && pwd)"
VERSION="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' app/config.py)"
WORK="$(mktemp -d)"
trap 'rm -rf -- "${WORK:?}"' EXIT
mkdir -p "$WORK/release/wheels" "$WORK/source"
cp -R app pyproject.toml README.md "$WORK/source"
find "$WORK/source" -name __pycache__ -prune -exec rm -rf {} +
cp CHANGELOG.md "$WORK/source/app/"
if [ -n "${WHEELS:-}" ] && [ -n "$(ls "$WHEELS" 2>/dev/null)" ]; then
  cp "$WHEELS"/*.whl "$WORK/release/wheels/"
else
  for python in ${PYTHONS:-3.11 3.13}; do
    pip download -q --disable-pip-version-check --require-hashes --only-binary=:all: --python-version "$python" --implementation cp \
      --platform manylinux2014_x86_64 --platform manylinux_2_17_x86_64 --platform manylinux_2_28_x86_64 --platform manylinux_2_34_x86_64 \
      -d "$WORK/release/wheels" -r requirements.txt
  done
  [ -z "${WHEELS:-}" ] || { mkdir -p "$WHEELS" && cp "$WORK"/release/wheels/*.whl "$WHEELS/"; }
fi
pip wheel -q --disable-pip-version-check --no-deps -w "$WORK/release/wheels" "$WORK/source"
cp -R packaging scripts kit requirements.txt CHANGELOG.md LICENSE .env.example "$WORK/release/"
printf '%s\n' "$VERSION" > "$WORK/release/VERSION"
tar -C "$WORK/release" --sort=name --owner=0 --group=0 --numeric-owner --mtime="@${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct)}" \
  -cf - . | gzip -9n > "$OUT/lanternkeep_$VERSION.tar.gz"
(cd "$OUT" && sha256sum "lanternkeep_$VERSION.tar.gz" > checksums.txt)
echo "$OUT/lanternkeep_$VERSION.tar.gz: $(du -h "$OUT/lanternkeep_$VERSION.tar.gz" | cut -f1)"
