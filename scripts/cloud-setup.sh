#!/usr/bin/env bash
# T-099 (D-260): set up a Claude cloud session (Ubuntu, 4 vCPU, 16 GB) so the four suites can run there:
#   1. Python 3.13 venv at server/.venv from server/requirements.lock.txt (exact pins, --no-deps, as server/Dockerfile);
#   2. Node 24 check, then `npm ci` in web/ (the lockfile's exact tree) and the deps check;
#   3. the Playwright browser of the pinned @playwright/test: Chromium only (playwright.config.ts: chromium, headless),
#      as the headless shell, the only browser the suite starts.
# Fails fast on the first error, prints each step's time and the total, aims for <= 5 min (the cloud cache limit).
# Reads no key and no .env file, writes none, touches no photo; it only installs what the lockfiles pin.
# Run from anywhere:  bash scripts/cloud-setup.sh
# Written on Windows and checked with `bash -n` only: NOT yet run on Linux (first run = the CTO's cloud trial,
# docs/cloud-trial.md).
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVER="$REPO/server"
WEB="$REPO/web"
PY_WANT="3.13"
NODE_WANT="24"
BUDGET_S=300
T0=$(date +%s)

fail() { echo "cloud-setup: FAILED - $*" >&2; exit 1; }
step_start() { STEP="$1"; TS=$(date +%s); echo "cloud-setup: [$STEP] ..."; }
step_end() { echo "cloud-setup: [$STEP] done in $(( $(date +%s) - TS )) s"; }
on_exit() {
  local rc=$?
  if [ "$rc" -ne 0 ]; then echo "cloud-setup: stopped in step [${STEP:-start}] after $(( $(date +%s) - T0 )) s (exit $rc)" >&2; fi
  return "$rc"
}
trap on_exit EXIT

[ "$(uname -s)" = "Linux" ] || fail "this script is for the Linux cloud machine (uname: $(uname -s))"
[ -f "$SERVER/requirements.lock.txt" ] || fail "server/requirements.lock.txt is missing"
[ -f "$WEB/package-lock.json" ] || fail "web/package-lock.json is missing"
command -v git >/dev/null || fail "git is not on PATH (some server tests read the repo with git)"

# ---------------------------------------------------------------- 1. Python 3.13 venv
step_start "python $PY_WANT venv"
PY=""
for c in "python$PY_WANT" python3 python; do
  if command -v "$c" >/dev/null && [ "$("$c" -c 'import sys; print("%d.%d" % sys.version_info[:2])')" = "$PY_WANT" ]; then
    PY="$(command -v "$c")"; break
  fi
done
if [ -z "$PY" ] && command -v pyenv >/dev/null; then
  v="$(pyenv versions --bare 2>/dev/null | grep -E "^${PY_WANT//./\\.}(\.|$)" | sort -V | tail -n 1 || true)"
  [ -n "$v" ] && PY="$(pyenv root)/versions/$v/bin/python"
fi
if [ -z "$PY" ] && command -v uv >/dev/null; then
  PY="$(uv python find "$PY_WANT" 2>/dev/null || true)"
  if [ -z "$PY" ]; then uv python install "$PY_WANT" && PY="$(uv python find "$PY_WANT")"; fi
fi
[ -n "$PY" ] || fail "no Python $PY_WANT found (PATH, pyenv, uv) - install Python $PY_WANT in the environment image"
echo "cloud-setup: using $PY ($("$PY" --version 2>&1))"
if [ ! -x "$SERVER/.venv/bin/python" ] || [ "$("$SERVER/.venv/bin/python" -c 'import sys; print("%d.%d" % sys.version_info[:2])')" != "$PY_WANT" ]; then
  "$PY" -m venv --clear "$SERVER/.venv"
fi
VPY="$SERVER/.venv/bin/python"
"$VPY" -m pip install --quiet --disable-pip-version-check --no-deps -r "$SERVER/requirements.lock.txt"
"$VPY" -m pip check
"$VPY" -c "import cv2, numpy, fastapi, reportlab, PIL; print('cloud-setup: server imports OK (opencv', cv2.__version__ + ')')"
step_end

# ---------------------------------------------------------------- 2. Node 24 + npm ci
step_start "node $NODE_WANT + npm ci"
node_major() { node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo none; }
# T-099 trial: the Claude cloud image ships Node 24 at /opt/node24/bin but puts Node 22 on PATH (no NVM_DIR set).
if [ "$(node_major)" != "$NODE_WANT" ] && [ -x "/opt/node$NODE_WANT/bin/node" ]; then
  export PATH="/opt/node$NODE_WANT/bin:$PATH"
fi
if [ "$(node_major)" != "$NODE_WANT" ] && [ -s "${NVM_DIR:-$HOME/.nvm}/nvm.sh" ]; then
  # shellcheck disable=SC1091
  . "${NVM_DIR:-$HOME/.nvm}/nvm.sh"
  nvm install "$NODE_WANT" >/dev/null && nvm use "$NODE_WANT" >/dev/null
fi
[ "$(node_major)" = "$NODE_WANT" ] || fail "Node $NODE_WANT is needed, found $(node -v 2>/dev/null || echo 'no node') - set Node $NODE_WANT in the environment image"
echo "cloud-setup: node $(node -v), npm $(npm -v)"
(cd "$WEB" && npm ci --no-audit --no-fund --loglevel=error)
(cd "$WEB" && node scripts/deps-check.mjs)
step_end

# ---------------------------------------------------------------- 3. Playwright browser (pinned version, Chromium only)
step_start "playwright chromium"
PW_PIN="$(cd "$WEB" && node -p 'require("./package.json").devDependencies["@playwright/test"]')"
PW_HAVE="$(cd "$WEB" && node -p 'require("./node_modules/@playwright/test/package.json").version')"
[ "$PW_PIN" = "$PW_HAVE" ] || fail "@playwright/test is $PW_HAVE in node_modules, package.json pins $PW_PIN"
PW_CLI="$WEB/node_modules/@playwright/test/cli.js"
# --with-deps adds the system libraries and fonts Chromium needs (apt; needs root or sudo). The Hebrew quote PDF in
# e2e/carpenter.e2e.ts needs a Hebrew-capable system font; the Playwright deps bring fonts-freefont-ttf, which has one.
if [ "$(id -u)" = "0" ] || sudo -n true 2>/dev/null; then
  (cd "$WEB" && node "$PW_CLI" install --with-deps --only-shell chromium)
else
  echo "cloud-setup: WARNING - no root / sudo: browser installed without system libraries and fonts; e2e may fail to start Chromium" >&2
  (cd "$WEB" && node "$PW_CLI" install --only-shell chromium)
fi
echo "cloud-setup: playwright $PW_HAVE, chromium headless shell installed"
step_end

TOTAL=$(( $(date +%s) - T0 ))
echo "cloud-setup: OK in $TOTAL s (budget $BUDGET_S s)"
[ "$TOTAL" -le "$BUDGET_S" ] || echo "cloud-setup: WARNING - over the $BUDGET_S s budget ($TOTAL s); report it in the trial table" >&2
