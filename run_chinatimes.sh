#!/bin/bash
# 舊 MacBook launchd 每 5 分鐘：用瀏覽器抓中時快訊 → 推到 push-data 分支（獨立 clone，不碰工作目錄）
set -uo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA="$HOME/LifeOS/media-wall-pushdata"
PY=/usr/bin/python3
for p in /opt/homebrew/bin/python3 /usr/local/bin/python3; do [ -x "$p" ] && PY="$p" && break; done
cd "$DATA" || exit 1
git pull --rebase --autostash --quiet origin push-data 2>&1 || true
"$PY" "$SRC/chinatimes_scraper.py" "$DATA/chinatimes_push.json" || exit 1
git add chinatimes_push.json
git diff --staged --quiet && exit 0
git commit --quiet -m "chinatimes push $(TZ=Asia/Taipei date +'%Y-%m-%dT%H:%M')"
for i in 1 2 3; do git push --quiet origin push-data 2>&1 && exit 0; git pull --rebase --autostash -X theirs --quiet origin push-data 2>&1 || git rebase --abort 2>/dev/null; sleep 5; done
exit 1
