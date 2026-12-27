#!/usr/bin/env bash
# Run from a trusted checkout. Each install uses a fresh virtual environment.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: scripts/check-macos.sh [smoke|all|full]
       scripts/check-macos.sh [extras|mlx|audio|video|scientific|dedup] [3.12|3.13|3.14]
       scripts/check-macos.sh deep [3.11|3.13|3.14]

Tests committed HEAD. Default: smoke (3.12). Extras and deep default to 3.14.
all = smoke + five isolated extras. full = complete release matrix.
EOF
}

mode=${1:-smoke}
version=${2:-3.14}
if (( $# > 2 )); then usage >&2; exit 2; fi
case "$mode:${2-}" in
  -h:|--help:) usage; exit 0 ;;
  smoke:|smoke:3.12|all:|full:|deep:|deep:3.1[134]) ;;
  *)
    case "$mode" in
      extras|mlx|audio|video|scientific|dedup)
        [[ $version == 3.1[234] ]] || { usage >&2; exit 2; } ;;
      *) usage >&2; exit 2 ;;
    esac ;;
esac
[[ $(uname -s) == Darwin ]] || { echo "macOS required" >&2; exit 2; }
driver=$(git hash-object --no-filters "$0")
cd "$(git rev-parse --show-toplevel)"
sha=$(git rev-parse HEAD)
if [[ $driver != "$(git rev-parse "$sha:scripts/check-macos.sh")" ]]; then
  echo "Mac check script differs from HEAD. Commit or restore it before testing." >&2
  exit 2
fi
echo "Testing committed HEAD $sha on macOS $(sw_vers -productVersion) $(uname -m)"
if [[ -n $(git status --porcelain) ]]; then
  echo "Uncommitted and untracked files are excluded." >&2
fi
unset PYTHONPATH VIRTUAL_ENV PYTHONHOME
root=$(mktemp -d "${TMPDIR:-/tmp}/lfo-mac.XXXXXXXX")
root=$(cd "$root" && pwd -P)
cleanup() {
  git worktree remove --force "$root/source" >/dev/null 2>&1 || true
  rm -rf -- "$root"
}
trap cleanup EXIT
git worktree add -q --detach "$root/source" "$sha"

run_check() (
  cd "$root/source"
  local check=$1 py=$2 env_dir="$root/venv"
  echo "Checking $check on Python $py"
  if [[ ${GITHUB_ACTIONS:-} == true ]]; then
    # actions/setup-python selects the interpreter for this matrix entry.
    python -m venv "$env_dir"
  else
    command -v uv >/dev/null || { echo "Install uv to run local checks" >&2; exit 2; }
    uv venv --seed --python "$py" "$env_dir"
  fi
  export VIRTUAL_ENV="$env_dir" PATH="$env_dir/bin:$PATH" PYTHONUTF8=1
  actual=$(python -c 'import sys; print("%d.%d" % sys.version_info[:2])')
  [[ $actual == "$py" ]] || { echo "Expected Python $py, found $actual" >&2; exit 1; }
  case "$check" in
    smoke)
      bash scripts/pip_install_retry.sh -e '.[dev,search]'
      pytest tests/ --strict-markers --timeout=30 -n auto --override-ini="addopts=" -m 'ci or smoke' ;;
    deep)
      RUNNER_TEMP="$root/$py" bash scripts/ci/deep-python-probe.sh ;;
    *)
      bash scripts/pip_install_retry.sh -e ".[$check]"
      python -c "import file_organizer; print('import OK')" ;;
  esac
  echo "PASS $check Python $py $sha"
  rm -rf -- "$env_dir"
)

run_extras() {
  local extra
  for extra in mlx audio video scientific dedup; do run_check "$extra" "$1"; done
}

case "$mode" in
  smoke) run_check smoke 3.12 ;;
  all) run_check smoke 3.12; run_extras 3.14 ;;
  full)
    run_check smoke 3.12
    for py in 3.12 3.13 3.14; do run_extras "$py"; done
    for py in 3.11 3.13 3.14; do run_check deep "$py"; done ;;
  extras) run_extras "$version" ;;
  *) run_check "$mode" "$version" ;;
esac
