#!/usr/bin/env bash
# 使い方: save.sh "コミットメッセージ" パス...
msg="$1"; shift
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
for p in "$@"; do [ -e "$p" ] && git add -f "$p"; done
if git diff --cached --quiet; then echo "変更なし"; exit 0; fi
git commit -m "$msg"
for i in 1 2 3 4 5; do
  git pull --rebase -X theirs origin "${GITHUB_REF_NAME}" && git push origin "HEAD:${GITHUB_REF_NAME}" && exit 0
  sleep $((i*10))
done
exit 1
