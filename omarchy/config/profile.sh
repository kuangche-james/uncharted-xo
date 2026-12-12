# Loads the shared env file into login shells (#46), so a one-off
# `python -m analytics.poller` finds the same data/ as the Writer.
set -a
# shellcheck disable=SC1091 # the file setup.sh installs
. /etc/uncharted-xo/pulse.env
set +a
