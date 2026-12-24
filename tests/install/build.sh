#!/usr/bin/env bash
# Builds signed test releases with a throwaway key: tests/install/build.sh OUT_FOLDER. Needs minisign and pip.
# Good: 0.9.0, 0.9.1. Bad: 0.9.2 deletes data and doesn't start, 0.9.3 changed, 0.9.4 unsigned, 0.9.5 other key,
# 0.9.6 is 0.9.1 under a newer name, 0.9.7 hangs in the middle of the update.
set -euo pipefail
cd "$(dirname "$0")/../.."
OUT="$(mkdir -p "$1" && cd "$1" && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf -- "${WORK:?}"' EXIT
export WHEELS="$WORK/wheels"
for key in good spare other; do minisign -G -W -f -p "$WORK/$key.pub" -s "$WORK/$key.key" >/dev/null; done
# The good key is the second one, so this also proves that two keys can be trusted at once.
keys="$(sed -n 2p "$WORK/spare.pub") $(sed -n 2p "$WORK/good.pub")"

make() { # make VERSION KEY [COMMAND]
  local tree="$WORK/tree" site="$OUT/download/v$1"
  rm -rf "$tree"
  mkdir -p "$tree" "$site"
  git ls-files -co --exclude-standard | tar -cf - -T - 2>/dev/null | tar -C "$tree" -xf -
  sed -i "s/^VERSION = .*/VERSION = \"$1\"/" "$tree/app/config.py"
  sed -i 's#^API = .*#API = "http://127.0.0.1:8099"#' "$tree/app/updates.py"
  sed -i "s#^SIGNING_KEYS=.*#SIGNING_KEYS=\"$keys\"#; s#^API=.*#API=http://127.0.0.1:8099#; s#^DOWNLOADS=.*#DOWNLOADS=http://127.0.0.1:8099/download#; s#^PROTOCOL=.*#PROTOCOL='=http'#" "$tree/packaging/install.sh"
  (cd "$tree" && eval "${3:-:}" && SOURCE_DATE_EPOCH=1 packaging/build.sh "$site")
  minisign -S -s "$WORK/$2.key" -m "$site/checksums.txt" -t "lanternkeep $1" </dev/null >/dev/null
  [ "$1" != 0.9.0 ] || cp "$tree/packaging/install.sh" "$OUT/install.sh"
}
make 0.9.0 good
make 0.9.1 good
make 0.9.2 good "echo 'DELETE FROM projects;' > app/db/migrations/9999_bad.sql; sed -i '1a raise SystemExit(\"broken on purpose\")' app/web/app.py"
make 0.9.3 good
printf x >> "$OUT/download/v0.9.3/lanternkeep_0.9.3.tar.gz"
make 0.9.4 good
rm "$OUT/download/v0.9.4/checksums.txt.minisig"
make 0.9.5 other
cp -R "$OUT/download/v0.9.1" "$OUT/download/v0.9.6"
mv "$OUT/download/v0.9.6/lanternkeep_0.9.1.tar.gz" "$OUT/download/v0.9.6/lanternkeep_0.9.6.tar.gz"
make 0.9.7 good "echo 'DELETE FROM projects;' > app/db/migrations/9999_bad.sql; sed -i 's/^def main() -> int:/def main() -> int:\n    if sys.argv[1:] == [\"migrate\"]:\n        db.migrate(db.connect(load_config().db_path)); __import__(\"time\").sleep(600)/' app/__main__.py"
