#!/usr/bin/env bash
# check.sh [AREA...]: can this session run the repo's checks? (#231)
#
# Reports the vendored skills and, per area, whether the tools its checks need
# are here. For each one missing it prints the repair and the CI check that
# covers the area instead. With no AREA it checks them all; name the areas your
# issue touches to let only those decide the exit status.
#
# Changes nothing and uses no network, so it can't tell whether PyPI, GitHub or
# an Arch mirror can be reached. How to read it per platform: README.md here.
#
# Exits 0 when every area asked for can run, 1 when one can't, 2 on an unknown
# area.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
AREAS=(skills workflow analytics shell-standards infra omarchy exact-app arch-setup arch-exact)

# What stops the area being checked, a note for its OK line, and its CI check.
faults=()
note=""
ci=""

fault() { faults+=("$1"); }

# How long one probe may take. The tests shorten it.
PROBE_SECONDS="${PROBE_SECONDS:-20}"

# probe WHAT REPAIR COMMAND...: a fault, with the reason, unless COMMAND exits 0
# in time.
probe() {
  local what="$1" repair="$2" status=0 error reason
  shift 2
  error="$({ timeout -k 2 "$PROBE_SECONDS" "$@" >/dev/null; } 2>&1)" || status=$?
  case "$status" in
    0) return ;;
    124 | 137) reason="didn't finish in $PROBE_SECONDS seconds" ;;
    *) reason="exits $status${error:+ (${error##*$'\n'})}" ;;
  esac
  fault "$what: \`$*\` $reason. If running it again fails too, repair: $repair"
}

# need TOOL REPAIR: the tool is on PATH and really runs.
need() {
  if command -v "$1" >/dev/null; then
    probe "$1 is installed, but doesn't run" "$2" "$1" --version
  else
    fault "$1 is not installed. Repair: $2"
  fi
}

apt() { printf 'sudo apt-get update && sudo apt-get install -y %s' "$1"; }
need_apt() { need "$1" "$(apt "${2:-$1}")"; }
need_uv() { need "${1:-uv}" "$(apt pipx) && pipx install uv && export PATH=\"\$HOME/.local/bin:\$PATH\""; }
# The lint commands get their pinned shellcheck through uvx.
need_uvx() { need_uv uvx; }

# Every area that runs tests: Linux, and git, which their suites call.
need_base() {
  local system
  system="$(uname -s)" || system="unknown (uname failed)"
  [[ $system == Linux ]] || fault "this is $system, and the tests need Linux. Repair: use a remote Linux session (docs/agents/sdlc.md, step 1)"
  need_apt git
}

need_skills() {
  local listed path count=0
  if ! listed="$(git -C "$REPO" -c core.quotePath=false ls-tree -r --name-only HEAD .agents/skills 2>&1)"; then
    fault "\`git ls-tree\` can't list the skills: $listed"
    return
  fi
  while IFS= read -r path; do
    [[ $path == .agents/skills/* ]] || continue
    [[ ! $path =~ ^\.agents/skills/[^/]+/SKILL\.md$ ]] || count=$((count + 1))
    [[ -s "$REPO/$path" ]] || fault "$path is missing or empty. Repair, from the repo root: git checkout HEAD -- $path"
  done <<< "$listed"
  [[ $count -gt 0 ]] || fault "this commit has no skills in .agents/skills. Repair: check out a branch made from main"
  note="$count skills; read .agents/skills/<name>/SKILL.md"
}

# check_area AREA: fills in faults, and ci, the GitHub check that runs the same
# thing on a pull request. What each area's checks are: AGENTS.md.
check_area() {
  local as_root=() hook
  case "$1" in
    skills) need_skills ;;
    workflow)
      need_apt git
      need gh "https://github.com/cli/cli#installation"
      if ! hook="$(timeout -k 2 "$PROBE_SECONDS" git -C "$REPO" rev-parse --path-format=absolute --git-path hooks/pre-push 2>&1)"; then
        fault "cannot locate pre-push with git rev-parse. Check the clone and Git installation. $hook"
      elif [[ -x "$hook" && "$hook" -ef "$REPO/tools/git-hooks/pre-push" ]]; then
        note="pre-push on"
      else
        note="project pre-push off. To enable, run git config core.hooksPath tools/git-hooks"
      fi
      ;;
    analytics)
      ci=analytics
      need_base; need_uv
      ;;
    shell-standards)
      ci=shell-standards
      need_base; need_apt python3; need_apt bats; need_uvx
      ;;
    infra)
      ci=infra
      need_base; need_apt bats; need_apt qemu-img qemu-utils; need_apt gpg gnupg; need_apt gpg-agent; need_apt python3; need_uvx
      probe "python3 can't import yaml" "$(apt python3-yaml), which serves only /usr/bin/python3. Here python3 is $(command -v python3 || echo missing); for one outside /usr/bin: python3 -m pip install pyyaml" \
        python3 -c 'import yaml'
      ;;
    omarchy)
      ci=omarchy
      need_base; need_apt bats; need_apt jq; need_apt curl; need_apt python3; need_uv; need_uvx
      ;;
    exact-app)
      ci=exact-app
      need_base; need_apt bats; need_uvx
      ;;
    arch-setup) # omarchy/test/container.sh and systemd.sh
      ci="setup-container\` and \`systemd-container"
      need_base; need_apt docker docker.io
      probe "docker can't reach its daemon" "if it isn't running, run \`sudo dockerd\` in the background, if this platform allows it" docker info
      ;;
    arch-exact) # exact-app/scripts/check.sh in sandbox-root.sh's Arch root
      ci=exact-app
      need_base; need_apt curl; need_apt tar; need_apt zstd
      [[ $EUID -eq 0 ]] || as_root=(sudo -n)
      probe "sandbox-root.sh mounts folders as root, and this session can't" "none if the platform forbids it" "${as_root[@]}" unshare --mount true
      ;;
    *) fault "check.sh lists this area but has no checks for it" ;;
  esac
}

areas=("$@")
[[ $# -gt 0 ]] || areas=("${AREAS[@]}")
for area in "${areas[@]}"; do
  known=no
  for name in "${AREAS[@]}"; do
    [[ $name != "$area" ]] || known=yes
  done
  if [[ $known == no ]]; then
    printf 'check.sh: no area called "%s". Areas: %s\n' "$area" "${AREAS[*]}" >&2
    exit 2
  fi
done

result=0
for area in "${areas[@]}"; do
  faults=()
  note=""
  ci=""
  check_area "$area"
  if [[ ${#faults[@]} -eq 0 ]]; then
    printf 'OK    %s%s\n' "$area" "${note:+ ($note)}"
    continue
  fi
  result=1
  printf 'MISSING %s%s\n' "$area" "${note:+ ($note)}"
  printf '        %s\n' "${faults[@]}"
  [[ -z $ci ]] || printf "        Or let CI run it: the \`%s\` check on your pull request\n" "$ci"
done
exit "$result"
