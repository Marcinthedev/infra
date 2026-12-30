#!/usr/bin/env bash
# commit.sh "opis" polecenie infra.py...: wykonuje zmianę i pushuje ją na main.
# Gdy ktoś był szybszy, powtarza zmianę na nowszym main, więc żadne wydanie nie ginie.
set -euo pipefail
message=$1; shift
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
for try in 1 2 3 4 5; do
  git fetch -q origin main
  git reset -q --hard origin/main
  python3 scripts/infra.py "$@"
  git add -A apps tests RELEASES.md 2>/dev/null || git add -A apps tests
  if git diff --cached --quiet; then echo "Bez zmian"; exit 0; fi
  git commit -q -m "$message"
  if git push -q origin HEAD:main; then exit 0; fi
  sleep $((try * 2))
done
echo "::error::Nie udało się wypchnąć zmiany na main"; exit 1
