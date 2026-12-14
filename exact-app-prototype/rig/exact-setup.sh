#!/bin/bash
# Throwaway: Exact at the pin inside the Arch root, as arch.
set -euxo pipefail
R=/opt/arch/root.x86_64
cat > $R/home/arch/setup-exact.sh <<'IN'
set -euxo pipefail
cd ~
export GIT_SSL_CAINFO=/etc/ssl/certs/ca-certificates.crt CARGO_HTTP_CAINFO=/etc/ssl/certs/ca-certificates.crt NODE_EXTRA_CA_CERTS=/etc/ssl/certs/ca-certificates.crt
if [ ! -d exact ]; then mkdir exact && cd exact && git init -q && git remote add origin https://github.com/expo/exact.git && git fetch -q --depth 1 origin e525fdb8735f6fc44e4e97eb7c538ee1a2301853 && git checkout -q FETCH_HEAD; cd ~; fi
cd exact
export PATH=$HOME/.cargo/bin:$PATH
rustup default stable >/dev/null 2>&1 || true
for i in 1 2 3; do CHROME=/usr/bin/chromium bun scripts/exact.mjs setup && break; sleep 5; done
bun scripts/exact.mjs setup --check --platform linux
echo SETUP-OK
IN
chown 1000:1000 $R/home/arch/setup-exact.sh
chroot $R su - arch -c "env HTTPS_PROXY=$HTTPS_PROXY https_proxy=$HTTPS_PROXY NO_PROXY=$NO_PROXY no_proxy=$NO_PROXY bash ~/setup-exact.sh"
