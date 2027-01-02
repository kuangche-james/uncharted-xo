#!/usr/bin/env bash
# rerun-changes.sh BEFORE AFTER: fails, printing the differences, if setup.sh's
# second run in container.sh changed anything. Each folder is a snapshot: the
# files setup.sh owns in `state`, `pacman -Q` in `packages`. Only the package
# names count: Arch may publish a new version between the two runs (#191), so a
# changed version is printed and passes.
set -euo pipefail

for file in "$1/state" "$2/state" "$1/packages" "$2/packages"; do
  [ -s "$file" ] || { echo "no snapshot in $file" >&2; exit 1; }
done

names() { cut -d' ' -f1 "$1/packages" | LC_ALL=C sort; }
packages() { LC_ALL=C sort "$1/packages"; }

LC_ALL=C join <(packages "$1") <(packages "$2") |
  awk '$2 != $3 {print "Newer from Arch between the runs, not a failure: " $1, $2, "->", $3}'
failed=0
diff "$1/state" "$2/state" || failed=1
diff <(names "$1") <(names "$2") || failed=1
exit "$failed"
