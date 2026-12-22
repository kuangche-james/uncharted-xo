# shellcheck shell=bash
# Sourced by scripts that change shared state only for the length of their run
# (CODING_STANDARDS.md, A cancelled run puts back what it changed).

# cleanup_on_exit COMMAND: runs `COMMAND STATUS` once, however the script ends:
# at its end, on a failure, or cancelled by Ctrl-C (INT, 130), TERM (143) or
# the HUP a dropped SSH session sends (129). The script then exits with STATUS.
# With only an EXIT trap, COMMAND would see a cancelled run as a success.
# Bash runs it once the foreground command ends.
cleanup_on_exit() {
  CLEANUP_COMMAND="$1"
  trap 'exit 130' INT
  trap 'exit 143' TERM
  trap 'exit 129' HUP
  trap 'run_cleanup "$?"' EXIT
}

# shellcheck disable=SC2329 # run by the EXIT trap
run_cleanup() {
  # From here a second Ctrl-C or a hang-up must not cut the cleanup short.
  trap "" INT TERM HUP
  # `|| true` also turns errexit off inside, so one failed step skips no other.
  "$CLEANUP_COMMAND" "$1" || true
  exit "$1"
}
