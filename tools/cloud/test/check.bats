#!/usr/bin/env bats
# tools/cloud/check.sh as a contributor runs it, in a throwaway repo whose PATH
# holds only fake tools and the few real commands the script itself uses.

setup() {
  # Set by a git hook, these would point the fixtures' git at another repo.
  unset "${!GIT_@}"
  REPO="$BATS_TEST_TMPDIR/repo"
  BIN="$BATS_TEST_TMPDIR/bin"
  mkdir -p "$REPO/tools/cloud" "$BIN"
  cp "$BATS_TEST_DIRNAME/../check.sh" "$REPO/tools/cloud/"
  for skill in tdd code-review; do
    mkdir -p "$REPO/.agents/skills/$skill"
    echo "name: $skill" > "$REPO/.agents/skills/$skill/SKILL.md"
  done
  git -C "$REPO" init -q
  git -C "$REPO" add .
  commit
  for real in bash env dirname timeout git true sleep; do
    ln -s "$(command -v "$real")" "$BIN/$real"
  done
  for tool in gh uv uvx bats jq qemu-img python3 docker curl tar zstd gpg gpg-agent unshare sudo; do
    fake "$tool" 'exit 0'
  done
  fake uname 'echo Linux'
}

commit() { git -C "$REPO" -c commit.gpgsign=false -c user.name=t -c user.email=t@example.invalid commit -qm test; }

# A fake TOOL that runs BODY.
fake() {
  rm -f "$BIN/$1"
  printf '#!/bin/sh\n%s\n' "$2" > "$BIN/$1"
  chmod +x "$BIN/$1"
}

check() {
  run env PATH="$BIN" "$REPO/tools/cloud/check.sh" "$@"
}

@test "with every tool and skill there, every area can run and the exit is 0" {
  check
  [ "$status" -eq 0 ]
  for area in skills workflow analytics shell-standards infra omarchy exact-app arch-setup arch-exact; do
    [[ "$output" == *"OK    $area"* ]]
  done
  [[ "$output" == *"2 skills"* ]]
  [[ "$output" != *MISSING* ]]
}

@test "a missing tool fails its area, and names the repair and the CI check that covers it" {
  rm "$BIN/qemu-img"
  check infra
  [ "$status" -eq 1 ]
  [[ "$output" == *"MISSING infra"* ]]
  [[ "$output" == *"qemu-img is not installed"* ]]
  [[ "$output" == *"apt-get install -y qemu-utils"* ]]
  [[ "$output" == *'`infra` check'* ]]
}

@test "taking away any one tool an area's checks use fails that area, and only for that tool" {
  local area tools tool
  while read -r area tools; do
    for tool in $tools; do
      mv "$BIN/$tool" "$BATS_TEST_TMPDIR/away"
      check "$area"
      mv "$BATS_TEST_TMPDIR/away" "$BIN/$tool"
      echo "$area without $tool: exit $status, $output"
      [ "$status" -eq 1 ]
      [[ "$output" == *"$tool is not installed. Repair: "* ]]
      [ "$(grep -c 'is not installed' <<< "$output")" -eq 1 ]
    done
  done << 'TOOLS'
workflow git gh
analytics git uv
shell-standards git bats python3 uvx
infra git bats qemu-img gpg gpg-agent python3 uvx
omarchy git bats jq curl python3 uv uvx
exact-app git bats uvx
arch-setup git docker
arch-exact git curl tar zstd
TOOLS
}

# repair_and_recheck TOOL AREA: in one shell, as a contributor would, runs the
# repair check.sh prints for the missing TOOL, exactly as printed, then checks
# AREA again.
repair_and_recheck() {
  local line
  check "$2"
  [ "$status" -eq 1 ]
  line="$(grep "$1 is not installed. Repair: " <<< "$output")"
  # shellcheck disable=SC2016 # expanded by the inner shell
  run env PATH="$BIN" HOME="$BATS_TEST_TMPDIR/home" bash -c 'eval "$1" && "$2" "$3"' _ \
    "${line#*Repair: }" "$REPO/tools/cloud/check.sh" "$2"
  echo "$2 without $1, after the repair: exit $status, $output"
}

# A fake apt-get that, once updated, puts back from $AWAY what each Ubuntu
# package holds, and a fake sudo that runs what it is given (check.sh adds -n when
# it isn't root).
fake_apt() {
  AWAY="$BATS_TEST_TMPDIR/away"
  mkdir -p "$AWAY"
  fake sudo '[ "$1" != -n ] || shift; exec "$@"'
  fake apt-get "
    if [ \"\$1\" = update ]; then : > '$AWAY/updated'; exit; fi
    [ \"\$1 \$2\" = 'install -y' ] && [ -e '$AWAY/updated' ] || exit 100
    case \"\$3\" in
      qemu-utils) tool=qemu-img ;;
      gnupg) tool=gpg ;;
      docker.io) tool=docker ;;
      git | bats | jq | curl | tar | zstd | python3 | gpg-agent | pipx) tool=\$3 ;;
      *) echo \"E: Unable to locate package \$3\" >&2; exit 100 ;;
    esac
    exec $(command -v mv) \"$AWAY/\$tool\" '$BIN/'"
}

@test "running the repair printed for a missing apt tool makes its area OK" {
  local area tools tool
  fake_apt
  while read -r area tools; do
    for tool in $tools; do
      rm -f "$AWAY/updated"
      mv "$BIN/$tool" "$AWAY/"
      repair_and_recheck "$tool" "$area"
      [ "$status" -eq 0 ]
      [[ "$output" == "OK    $area" ]]
    done
  done << 'TOOLS'
infra git bats qemu-img gpg gpg-agent python3
omarchy jq curl
arch-setup docker
arch-exact tar zstd
TOOLS
}

@test "running the repair printed for a missing uv makes its area OK in the same shell" {
  fake_apt
  fake pipx "[ \"\$*\" = 'install uv' ] || exit 2
    $(command -v mkdir) -p \"\$HOME/.local/bin\"
    exec $(command -v mv) '$AWAY/uv' '$AWAY/uvx' \"\$HOME/.local/bin/\""
  mv "$BIN/pipx" "$AWAY/"
  mv "$BIN/uv" "$BIN/uvx" "$AWAY/"
  repair_and_recheck uv analytics
  [ "$status" -eq 0 ]
  [[ "$output" == "OK    analytics" ]]
}

@test "a missing tool leaves the areas that don't use it runnable" {
  rm "$BIN/qemu-img"
  check
  [ "$status" -eq 1 ]
  [[ "$output" == *"OK    analytics"* ]]
  [[ "$output" == *"OK    omarchy"* ]]
}

@test "only the areas asked for decide the exit status" {
  rm "$BIN/docker"
  check analytics infra
  [ "$status" -eq 0 ]
  [[ "$output" != *arch-setup* ]]
}

@test "a tool that is there but doesn't run fails its area" {
  fake uv 'exit 127'
  check analytics
  [ "$status" -eq 1 ]
  [[ "$output" == *"uv is installed, but"*"exits 127"* ]]
}

@test "a tool that hangs, even one that ignores TERM, fails its area in bounded time" {
  fake uv "trap '' TERM; while :; do sleep 1; done"
  PROBE_SECONDS=1 check analytics
  [ "$status" -eq 1 ]
  [[ "$output" == *"uv is installed, but"*"didn't finish in 1 seconds"* ]]
}

@test "a missing Python module that the infra tests import fails infra" {
  fake python3 'case "$*" in *yaml*) echo "ModuleNotFoundError: yaml" >&2; exit 1 ;; esac'
  check infra
  [ "$status" -eq 1 ]
  [[ "$output" == *"ModuleNotFoundError"* ]]
  [[ "$output" == *"python3-yaml"* ]]
  # apt's module doesn't reach a python3 from pyenv, so the line says which it is.
  [[ "$output" == *"python3 is $BIN/python3"*"python3 -m pip install pyyaml"* ]]
}

@test "docker without a running daemon fails arch-setup" {
  fake docker 'case "$1" in info) echo "permission denied on docker.sock" >&2; exit 1 ;; esac'
  check arch-setup
  [ "$status" -eq 1 ]
  [[ "$output" == *"daemon"* ]]
  [[ "$output" == *"permission denied on docker.sock"* ]]
  [[ "$output" == *'`setup-container` and `systemd-container` check'* ]]
}

@test "a docker daemon that never answers is reported as a timeout" {
  fake docker 'case "$1" in info) while :; do sleep 1; done ;; esac'
  PROBE_SECONDS=1 check arch-setup
  [ "$status" -eq 1 ]
  [[ "$output" == *"docker info"*"didn't finish in 1 seconds"* ]]
}

@test "arch-exact fails where the session may not mount, even with every tool there" {
  fake unshare 'echo "Operation not permitted" >&2; exit 1'
  fake sudo 'echo "Operation not permitted" >&2; exit 1'
  check arch-exact
  [ "$status" -eq 1 ]
  [[ "$output" == *"unshare --mount true"*"Operation not permitted"* ]]
  [[ "$output" == *'`exact-app` check'* ]]
}

@test "a skill the checkout lost is named, with the command that brings it back" {
  rm "$REPO/.agents/skills/tdd/SKILL.md"
  check skills
  [ "$status" -eq 1 ]
  [[ "$output" == *"git checkout HEAD -- .agents/skills/tdd/SKILL.md"* ]]
  (cd "$REPO" && git checkout -q HEAD -- .agents/skills/tdd/SKILL.md)
  check skills
  [ "$status" -eq 0 ]
}

@test "a skill whose other files are gone is not all there" {
  echo more > "$REPO/.agents/skills/tdd/tests.md"
  git -C "$REPO" add .
  commit
  rm "$REPO/.agents/skills/tdd/tests.md"
  check skills
  [ "$status" -eq 1 ]
  [[ "$output" == *"git checkout HEAD -- .agents/skills/tdd/tests.md"* ]]
}

@test "a checkout git can't read, or with no skills, never counts as all skills there" {
  git -C "$REPO" rm -rqf --cached .agents
  commit
  check skills
  [ "$status" -eq 1 ]
  rm -rf "$REPO/.git"
  check skills
  [ "$status" -eq 1 ]
  [[ "$output" == *"git ls-tree"* ]]
}

@test "outside Linux no area that runs tests is runnable, whatever is installed" {
  fake uname 'echo MINGW64_NT'
  check skills analytics
  [ "$status" -eq 1 ]
  [[ "$output" == *"OK    skills"* ]]
  [[ "$output" == *"MISSING analytics"* ]]
  [[ "$output" == *"remote Linux"* ]]
}

@test "an area that doesn't exist exits 2 and lists the areas" {
  check analytcs
  [ "$status" -eq 2 ]
  [[ "$output" == *"analytcs"* ]]
  [[ "$output" == *"shell-standards"* ]]
  # Two names in one argument are not an area either.
  check "arch-setup arch-exact"
  [ "$status" -eq 2 ]
  check $'analytics\nbogus'
  [ "$status" -eq 2 ]
}

@test "workflow reports the opt-in command without enabling the hook" {
  mkdir -p "$REPO/tools/git-hooks"
  touch "$REPO/tools/git-hooks/pre-push"
  chmod +x "$REPO/tools/git-hooks/pre-push"
  check workflow
  [ "$status" -eq 0 ]
  [[ "$output" == *"git config core.hooksPath tools/git-hooks"* ]]
  run git -C "$REPO" config --local --get core.hooksPath
  [ "$status" -eq 1 ]
  git -C "$REPO" config core.hooksPath tools/git-hooks
  check workflow
  [ "$status" -eq 0 ]
  [[ "$output" == *"pre-push on"* ]]
}

@test "workflow reports opt-in when gh fails and distinguishes a failed Git probe" {
  fake gh 'exit 2'
  check workflow
  [ "$status" -eq 1 ]
  [[ "$output" == *"git config core.hooksPath tools/git-hooks"* ]]
  fake gh 'exit 0'
  fake git 'if [ "$1" = --version ]; then exit 0; fi; exit 128'
  check workflow
  [ "$status" -eq 1 ]
  [[ "$output" == *"cannot locate"* ]]
  [[ "$output" != *"pre-push off"* ]]
}
