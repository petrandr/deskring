#!/bin/sh
# Once per project: makes the key that signs the package source, gives it to GitHub, and turns
# the source on. Needs gpg, and gh logged in as an owner. The key is kept in one file: whoever
# has it can sign updates, and without it every user has to add the source again.
set -eu
umask 077
repo=$(gh repo view --json nameWithOwner --jq .nameWithOwner)
file=${1:-$HOME/deskring-source-key.asc}
[ ! -e "$file" ] || { echo "$file exists already. Nothing was changed." >&2; exit 1; }
if { gh secret list --repo "$repo" --json name --jq '.[].name'
     gh secret list --repo "$repo" --env github-pages --json name --jq '.[].name' 2>/dev/null ||
         true; } | grep -qx SOURCE_KEY; then
    echo "$repo has a key already. A new one would lock out who uses the source." >&2
    exit 1
fi
printf 'Make a signing key for %s and turn on its package source? [y/N] ' "$repo"
read -r answer
[ "$answer" = y ] || exit 1

GNUPGHOME=$(mktemp -d)
export GNUPGHOME
trap 'gpgconf --kill all; rm -rf "${GNUPGHOME:?}"' EXIT
gpg --batch --quiet --passphrase '' --quick-gen-key "Deskring package source" rsa4096 sign never
gpg --batch --armor --export-secret-keys > "$file"
gh secret set SOURCE_KEY --repo "$repo" < "$file"
gh api "repos/$repo/pages" --silent 2>/dev/null ||
    gh api -X POST "repos/$repo/pages" -f build_type=workflow --silent
gh workflow run source.yml --repo "$repo"
echo "Done. The source is being built. Now put $file into your password manager or another
safe place, and delete it here."
