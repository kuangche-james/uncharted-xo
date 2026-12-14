#!/bin/bash
# Throwaway: copy the prototype into the Arch root and build it for Linux (dev).
R=/opt/arch/root.x86_64
APP=$R/home/arch/hudproto
if [ ! -d $APP ]; then
  chroot $R su - arch -c "cd ~/exact && bun scripts/exact.mjs new ~/hudproto --name 'HUD Prototype' --bundle-id tw.uncharted.hudproto --with linux" || exit 1
  rm -f $APP/app.ts
fi
cp -r /home/user/uncharted-xo/exact-app-prototype/. $APP/
chroot $R chown -R arch:arch /home/arch/hudproto
chroot $R su - arch -c "cd ~/hudproto && bun exact.mjs feedback never >/dev/null 2>&1; CHROME=/usr/bin/chromium bun exact.mjs linux 2>&1" 
