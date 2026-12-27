# shellcheck shell=bash
# Shared bats helpers for infra/gcp tests.
#
# Every test runs with the fake gcloud (test/bin/gcloud) first on PATH, so no
# test can reach real GCP. A test declares each command it expects with
# expect_gcloud; any other command fails, and teardown fails the test for it.

TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC2034 # used by the .bats files
GCP_DIR="$(dirname "$TEST_DIR")"

# setup_fake_gcloud and teardown_fake_gcloud are the default setup and
# teardown below; a .bats file that also needs the fake curl defines its own
# setup and teardown and calls both pairs.
setup_fake_gcloud() {
  FAKE_GCLOUD_DIR="$(mktemp -d)"
  export FAKE_GCLOUD_DIR
  mkdir -p "$FAKE_GCLOUD_DIR/expect"
  : > "$FAKE_GCLOUD_DIR/calls.log"
  : > "$FAKE_GCLOUD_DIR/calls_at.log"
  : > "$FAKE_GCLOUD_DIR/unexpected.log"
  PATH="$TEST_DIR/bin:$PATH"
}

teardown_fake_gcloud() {
  local unexpected
  unexpected="$(gcloud_unexpected)"
  rm -rf "$FAKE_GCLOUD_DIR"
  if [[ -n "$unexpected" ]]; then
    printf 'fake gcloud got undeclared commands:\n%s\n' "$unexpected" >&2
    return 1
  fi
}

setup() {
  # Set by a git hook, these would point git at the caller's repository.
  unset "${!GIT_@}"
  setup_fake_gcloud
}
teardown() { teardown_fake_gcloud; }

# expect_gcloud [--once] [--take SECONDS] [--send-hup] [--exit N] [--stdout TEXT] [--stderr TEXT] -- ARG...
# Declares that `gcloud ARG...` (exact arguments) may be called. Every call
# with those arguments prints TEXT and exits N (default 0). With --once, only
# the first such call gets this answer; later calls get the next declaration of
# the same command, so a test can script a failure followed by a retry. With
# --take, the call answers only after SECONDS. With --send-hup, the calling script gets a HUP first, as from a dropped SSH session.
expect_gcloud() {
  local code=0 out="" err="" once=no take=0 hup=no
  while [[ $# -gt 0 && "$1" != "--" ]]; do
    case "$1" in
      --once) once=yes; shift ;;
      --take) take="$2"; shift 2 ;;
      --send-hup) hup=yes; shift ;;
      --exit) code="$2"; shift 2 ;;
      --stdout) out="$2"; shift 2 ;;
      --stderr) err="$2"; shift 2 ;;
      *) printf 'expect_gcloud: unknown option %s\n' "$1" >&2; return 2 ;;
    esac
  done
  shift # the --
  local key dir d n
  key="$(printf '%q ' "$@")"
  # A command declared without --once answers every call, so nothing declared
  # after it could ever answer.
  for d in "$FAKE_GCLOUD_DIR"/expect/*/; do
    [[ -f "$d/argv" && ! -f "$d/once" && "$(cat "$d/argv")" == "$key" ]] || continue
    printf 'expect_gcloud: already declared: %s\n' "$*" >&2
    return 2
  done
  # Numbered in declaration order: the fake answers from the first that matches.
  n=$(find "$FAKE_GCLOUD_DIR/expect" -mindepth 1 -maxdepth 1 | wc -l)
  dir="$(printf '%s/expect/%04d' "$FAKE_GCLOUD_DIR" "$n")"
  mkdir "$dir"
  [[ "$once" == yes ]] && : > "$dir/once"
  printf '%s' "$take" > "$dir/take"
  [[ "$hup" == yes ]] && : > "$dir/send-hup"
  printf '%s' "$key" > "$dir/argv"
  printf '%s' "$code" > "$dir/exit"
  printf '%s' "$out" > "$dir/stdout"
  printf '%s' "$err" > "$dir/stderr"
}

# gcloud_calls prints every gcloud command received, one per line, in order.
gcloud_calls() { cat "$FAKE_GCLOUD_DIR/calls.log"; }

# calls_in_order ARRAY_NAME... checks each command was called, in that order.
# A command may give its --metadata-from-file paths literally or as @.
calls_in_order() {
  local name want i=0
  local -a calls at
  mapfile -t calls < "$FAKE_GCLOUD_DIR/calls.log"
  mapfile -t at < "$FAKE_GCLOUD_DIR/calls_at.log"
  for name in "$@"; do
    local -n cmd="$name"
    want="${cmd[*]}"
    while (( i < ${#calls[@]} )) && [[ "${calls[i]}" != "$want" && "${at[i]}" != "$want" ]]; do
      (( ++i ))
    done
    (( i < ${#calls[@]} )) || { printf 'not called (in order): %s\n' "$want" >&2; return 1; }
    (( ++i ))
  done
}

# gcloud_unexpected prints the received commands no test declared.
gcloud_unexpected() { cat "$FAKE_GCLOUD_DIR/unexpected.log"; }

# metadata_file KEY prints the path of the copy the fake gcloud kept of the
# last --metadata-from-file KEY=PATH it received.
metadata_file() {
  local f="$FAKE_GCLOUD_DIR/metadata/$1"
  if [[ ! -f "$f" ]]; then
    printf 'metadata_file: no --metadata-from-file key %s was passed\n' "$1" >&2
    return 1
  fi
  printf '%s\n' "$f"
}
