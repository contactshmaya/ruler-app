#!/usr/bin/env bash
# Copy a commit of this repo into a NEW dated update folder in the owner's Dropbox update folder for Yuval (D-76).
# Usage: scripts/send-update.sh <topic> [commit=main]   e.g. scripts/send-update.sh map-editor_WIP
# Rules (D-76): only new folders in /ModularVisEng; never overwrite; code + docs only (git-tracked files, which never
# hold customer photos, maps or edit logs – CLAUDE.md §1); privacy check first; every file verified after the copy.
set -euo pipefail
topic="${1:?topic, e.g. map-editor_WIP}"
rev="${2:-main}"
root="$(cd "$(dirname "$0")/.." && pwd)"
base="${RULER_UPDATE_DIR:-$HOME/Dropbox/ModularVisEng}"
[ -d "$base" ] || { echo "No Dropbox update folder at $base (Dropbox app not synced?)"; exit 1; }
dest="$base/$(date +%F)_ruler-app_${topic}"
[ -e "$dest" ] && { echo "Exists already, not touching it: $dest"; exit 1; }

cd "$root"
node scripts/privacy-check.mjs
sha="$(git rev-parse --short "$rev")"
mkdir -p "$dest/code"
git archive "$rev" | tar -x -C "$dest/code"

bad=0; n=0
while IFS= read -r f; do
  n=$((n + 1))
  a="$(git cat-file -p "$rev:$f" | tr -d '\r' | sha1sum)"
  b="$(tr -d '\r' < "$dest/code/$f" | sha1sum)"
  [ "$a" = "$b" ] || { bad=$((bad + 1)); echo "DIFFERS: $f"; }
done < <(git ls-tree -r --name-only "$rev")
[ "$bad" -eq 0 ] || { echo "$bad of $n files differ – stop, check $dest"; exit 1; }
echo "OK: $n files of $rev ($sha) in $dest/code (identical apart from line endings)"
echo "Next: write $dest/read-me.md (Hebrew: what changed, WIP status)."
