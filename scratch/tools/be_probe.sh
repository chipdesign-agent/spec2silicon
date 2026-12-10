#!/usr/bin/env bash
# 浏览器验收前的只读环境探测：定位 node/npm、比较 dist 与源码新鲜度。不改动任何东西。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/web || exit 1

echo "--- npm path ---"
command -v npm || echo NO_NPM
echo "--- node search ---"
for c in node nodejs /usr/local/bin/node /usr/bin/node "$HOME/.nvm/versions/node"/*/bin/node; do
  if command -v "$c" >/dev/null 2>&1; then
    echo "FOUND: $c -> $("$c" -v 2>/dev/null)"
  fi
done
echo "--- nvm dir ---"
ls -d "$HOME/.nvm/versions/node"/*/bin 2>/dev/null || echo NO_NVM
echo "--- dist build time ---"
stat -c '%y %n' dist/index.html dist/assets/*.js 2>/dev/null | head
echo "--- newest src file ---"
find src index.html vite.config.ts -type f -printf '%T@ %TY-%Tm-%Td %TH:%TM %p\n' 2>/dev/null | sort -n | tail -n 3
