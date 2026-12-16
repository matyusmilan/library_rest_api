#!/usr/bin/env bash
# Mutation spot check: breaks the application on purpose, one small change at a time, runs the
# whole test suite against each broken copy and reports whether any test noticed.
#
#   KILLED       at least one test failed: the tests notice this kind of defect
#   SURVIVED     no test failed: a gap in the tests
#   NOT APPLIED  the edit did not match the code (it changed since this script was written)
#
# The failing test names of every mutant are saved in the output directory, so two runs can be
# compared with `diff`. That is how a test refactoring is checked: run it before and after,
# and the same tests must fail.
#
# Usage: scripts/mutation_check.sh [output-directory]    (default: /tmp/mutation-check)
# It edits files under app/ temporarily and restores them with `git checkout`, so it refuses
# to run when app/ has uncommitted changes. Takes about 3 minutes.

set -u
cd "$(git rev-parse --show-toplevel)" || exit 1
out_dir=${1:-/tmp/mutation-check}
mkdir -p "$out_dir"

if [ -n "$(git status --short app)" ]; then
  echo "app/ has uncommitted changes; commit or stash them first." >&2
  exit 1
fi

printf "%-26s %-12s %s\n" "MUTANT" "RESULT" "FAILING TESTS"

mutate() {
  local name=$1 file=$2 expr=$3
  sed -i "$expr" "$file"
  if git diff --quiet -- "$file"; then
    printf "%-26s %-12s\n" "$name" "NOT APPLIED"
    return
  fi
  uv run pytest -q --tb=no -p no:cacheprovider 2>&1 \
    | grep -E "^FAILED|^ERROR" | sed 's/ - .*//' | LC_ALL=C sort > "$out_dir/$name.txt"
  git checkout -q -- app
  local failing
  failing=$(grep -c . "$out_dir/$name.txt")
  if [ "$failing" -gt 0 ]; then
    printf "%-26s %-12s %s\n" "$name" "KILLED" "$failing"
  else
    printf "%-26s %-12s %s\n" "$name" "SURVIVED" "0"
  fi
}

# name                     file                              edit
mutate M1_no_stock_check    app/services/loan_service.py  's/\.where(Book\.id == book_id, Book\.available_copies > 0)/.where(Book.id == book_id)/'
mutate M2_double_return     app/services/loan_service.py  '/^            Loan\.returned_at\.is_(None),$/d'
mutate M3_page_off_by_one   app/services/book_service.py  's/\.limit(limit)/.limit(limit + 1)/'
mutate M4_conflict_as_400   app/error_handlers.py         's/status\.HTTP_409_CONFLICT/status.HTTP_400_BAD_REQUEST/'
mutate M5_delete_active     app/services/book_service.py  's/Loan\.returned_at\.is_not(None)/Loan.returned_at.is_(None)/'
mutate M6_any_isbn          app/schemas/book.py           's/if _ISBN_10_RE\.match(compact) or _ISBN_13_RE\.match(compact):/if True:/'
mutate M7_own_isbn_conflict app/services/book_service.py  's/query = query\.filter(Book\.id != owner_id)/pass/'
mutate M8_naive_timestamps  app/models/types.py           's/return value\.replace(tzinfo=UTC)/return value/'
mutate M9_history_oldest    app/services/loan_service.py  's/\.order_by(Loan\.id\.desc())/.order_by(Loan.id)/'

echo "Failing test names per mutant: $out_dir/<mutant>.txt"
