# Local CI on macOS

Run [the Mac checks](scripts/check-macos.sh) from a trusted checkout before
merging a change that affects macOS. GitHub runs the Linux and Windows checks
on their usual triggers. Only a release tag matching `v*` or a manual run of
[macOS compatibility](.github/workflows/macos.yml) requests hosted Mac runners.

## Quick start

Use an Apple Silicon Mac with Git and [uv](https://docs.astral.sh/uv/).
Install Xcode Command Line Tools and CMake for native builds. The first run
downloads Python and dependencies. Allow extra time and disk space for the
media, scientific and machine learning packages.

```bash
git status --short
git rev-parse HEAD
./scripts/check-macos.sh all
```

The script tests **committed HEAD**. Commit the changes you intend to test
first. The command stops if the script itself differs from HEAD. It prints
the commit SHA, macOS version and architecture, creates a
detached temporary worktree, and installs each check into a fresh virtual
environment. It cleans up on exit. Your checkout and active environment stay
in place. A worktree does not sandbox code. Review changes before running
someone else's branch locally.

## Choose a check

| When | Command | Coverage |
|---|---|---|
| Routine development | `./scripts/check-macos.sh smoke` | Python 3.12 with dev and search dependencies, running tests marked `ci or smoke` |
| Before merging Mac-sensitive changes | `./scripts/check-macos.sh all` | Smoke plus the five Python 3.14 extras |
| Dependency or packaging changes | `./scripts/check-macos.sh extras` | Install MLX, audio, video, scientific and dedup separately and import the package |
| Retry one extra | `./scripts/check-macos.sh video 3.13` | One isolated install and import on the selected Python |
| Native extensions or Python compatibility | `./scripts/check-macos.sh deep 3.14` | Native probes, NumPy-sensitive suites and a PyInstaller executable |
| Weekly compatibility sweep or release candidate | `./scripts/check-macos.sh full` | All seven combinations in the hosted release matrix |

`full` runs smoke on 3.12, extras on 3.12, 3.13 and 3.14, and deep probes on
3.11, 3.13 and 3.14. The deep probes build llama.cpp and can take considerably
longer than the routine checks. Run the weekly sweep on demand. No background
service or persistent self-hosted runner is required.

## Record and reproduce results

Keep the `PASS` lines and pytest summary with the PR, including the tested
SHA. The command stops at the first failed install, import or test. Rerun
that check on the same commit to diagnose it, then retest after fixing it.
If the PR changes, record the new SHA. Local runs do not create GitHub checks.

To capture the complete log and preserve the exit status in Bash or Zsh, run

```bash
set -o pipefail
./scripts/check-macos.sh all 2>&1 | tee "${TMPDIR:-/tmp}/mac-$(git rev-parse --short HEAD).log"
```

## Hosted verification

For a clean hosted Mac run, select **Actions → macOS compatibility → Run
workflow** and choose a branch or tag. The equivalent GitHub CLI command is

```bash
gh workflow run macos.yml --ref main
```

The workflow runs the same script with one Python version per job. Each
extras job installs the five groups sequentially in separate environments.
A release tag starts this check alongside the existing build and publishing
workflows. It does not publish artifacts or block PyPI automatically. Review
the result before publishing the draft GitHub Release.

A missing runner is different from a failed test. Inspect the job annotations
and steps before diagnosing a queue timeout. Retry a release check on the same
tag using manual dispatch. Do not treat a failure after steps started as a
capacity issue.

## Other platforms and checks

- [CI](.github/workflows/ci.yml) owns Linux PR tests, coverage and browser
  checks. Run `bash scripts/dev/pre-commit-validation.sh` for local guardrails.
- [CI Full Matrix](.github/workflows/ci-full.yml) runs Linux and Windows
  daily and on manual dispatch. Windows runs the portable suite without xdist.
- [Extras Matrix](.github/workflows/ci-extras.yml) checks Linux installs for
  relevant PRs and weekly. [Deep Python Probe](.github/workflows/python-probe.yml)
  runs on Linux and Windows weekly, on probe changes and on manual dispatch.
- `scripts/run-local-ci.sh --list` lists additional developer tasks. Its
  pyenv matrix is separate from the Mac release matrix. Docker and `act`
  exercise Linux behavior on a Mac.

See the [CI matrix](docs/developer/ci-matrix.md) for job ownership. When
changing versions or extras, update the Mac script, workflow and
[workflow tests](tests/ci/test_workflows.py) together.
