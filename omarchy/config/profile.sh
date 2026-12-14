# Loads the shared env file into login shells (#46), so a one-off
# `python -m analytics.poller` finds the same data/ as the Writer.
set -a
# shellcheck disable=SC1091 # the file setup.sh installs
. /etc/uncharted-xo/pulse.env
set +a

# rustup's cargo and the tools `exact setup` installs (wasm-bindgen) live in
# ~/.cargo/bin; without it on PATH, `exact setup` fails (#81 Q3). setup.sh's
# exact step sets it itself, since runuser reads no profile.
case ":$PATH:" in
  *":$HOME/.cargo/bin:"*) ;;
  *) PATH="$HOME/.cargo/bin:$PATH" ;;
esac
