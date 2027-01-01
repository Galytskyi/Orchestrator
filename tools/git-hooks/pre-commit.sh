#!/bin/sh

# Stops a commit that would put a secret of EV Charging Lab into git.
#
# What counts as a secret here:
#   - the administrator token and other EVC_* tokens, passwords and keys;
#   - the security token of the ENTSO-E price API;
#   - the OCPP authorization key of a station, as "AuthorizationKey=..." or
#     as the OCPP JSON {"key": "AuthorizationKey", "value": "..."};
#   - a password inside a URL (ws, wss, http, https, postgres);
#   - GitHub and Jira (Atlassian) tokens, private keys;
#   - any password, secret, token or API key written as a quoted value;
#   - files that hold secrets: .env, keys and certificates, the private/
#     folder, the local settings of the coding assistant.
#
# The hook reads the staged version of every file the commit adds or changes,
# whole, as it will be committed. It prints the file and the line number,
# never the value.
#
# A value that is only a placeholder passes: "<token>", "${EVC_ADMIN_TOKEN}",
# or a value with "change-me", "example", "placeholder" or "your-" in it.
# Any other line with a fake value, such as one in a test, passes when it also
# holds the text "evc: not a secret".
#
# Install once after every clone, from the repository root:
#
#   cp tools/git-hooks/pre-commit.sh .git/hooks/pre-commit
#
# In the planning repository the hook also checks the languages of the
# showcase page, see part 3 below.

marker='evc: not a secret'
placeholder='change-?me|example|placeholder|your[-_]'

# File names are taken literally (a name may hold "*", "?" or ":"), and names
# with letters outside ASCII are printed as they are, not in quotes.
GIT_LITERAL_PATHSPECS=1
export GIT_LITERAL_PATHSPECS

found=0

report() {
    if [ "$found" -eq 0 ]; then
        echo "Commit stopped: the staged files hold what looks like a secret."
    fi
    found=1
    echo "  $1"
}

# 1. Files that must never be committed. The name is compared in lower case,
#    so "TLS.PEM" is caught as well as "tls.pem".

bad_files=$(git -c core.quotePath=false diff --cached --name-only --diff-filter=ACR |
    while IFS= read -r path; do
        lower=$(printf '%s' "$path" | tr 'A-Z' 'a-z')
        case "$lower" in
            .env.example | */.env.example) ;;
            .env | .env.* | */.env | */.env.*) echo "$path" ;;
            *.pem | *.key | *.p12 | *.pfx | *.jks) echo "$path" ;;
            private/* | */private/*) echo "$path" ;;
            .claude/settings.local.json) echo "$path" ;;
            id_rsa* | */id_rsa* | id_ed25519* | */id_ed25519*) echo "$path" ;;
        esac
    done)

while IFS= read -r path; do
    if [ -n "$path" ]; then
        report "file that holds secrets: $path"
    fi
done <<EOF
$bad_files
EOF

# 2. Values inside the staged files.
#
# Each rule: a name, then "i" for a rule that ignores case or "-" for one that
# does not, then the extended regular expression. The patterns are written so
# that they do not match their own text, so this file is checked like any
# other.

rules='EVC token, password or key|-|EVC_[A-Z_]*(TOKEN|PASSWORD|KEY)[[:space:]]*[=:][[:space:]]*["'\'']?[A-Za-z0-9_+/=-]{12,}
ENTSO-E security token|i|(securityToken|ENTSOE_[A-Z_]*TOKEN)["'\'']?[[:space:]]*[=:][[:space:]]*["'\'']?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}
OCPP authorization key|i|AuthorizationKey["'\'']?[[:space:]]*[,:=][[:space:]]*["'\'']?[0-9a-f]{16,}
OCPP authorization key|i|"key"[[:space:]]*:[[:space:]]*"AuthorizationKey".*"value"[[:space:]]*:[[:space:]]*"[0-9a-f]{16,}"
password inside a URL|i|(wss?|https?|postgres(ql)?)://[^/[:space:]:@]+:[^/[:space:]@]+@
GitHub token|-|(gh[oprsu]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{60,})
Jira (Atlassian) token|-|ATATT[A-Za-z0-9_=-]{20,}
private key|-|-----BEGIN ([A-Z]+ )?PRIVATE KEY-----
quoted password, secret, token or API key|i|(password|passwd|secret|token|api_?key)["'\'']?[[:space:]]*[:=][[:space:]]*["'\''][^"'\''[:space:]$<{][^"'\''[:space:]]{11,}["'\'']'

work="${TMPDIR:-/tmp}/evc-pre-commit.$$"
staged_list="$work.files"
grep_output="$work.hits"
git diff --cached --name-only -z --diff-filter=ACMR > "$staged_list"

# search <flag> <pattern>: runs git grep over the staged files and keeps the
# lines that match the pattern, hold no marker and are no placeholder.
# git grep exits with 1 when it finds nothing and above 1 on an error; an
# error makes xargs exit with 124 and the commit is stopped.
search() {
    xargs -0 sh -c '
        flag=$1 pattern=$2 marker=$3 placeholder=$4
        shift 4
        ignore_case=
        if [ "$flag" = "i" ]; then
            ignore_case=-i
        fi
        git -c core.quotePath=false grep --cached -n -z -I -E $ignore_case \
            -e "$pattern" --and --not -e "$marker" --and --not -e "$placeholder" \
            -- "$@"
        status=$?
        if [ "$status" -gt 1 ]; then
            exit 255
        fi
        exit 0
    ' sh "$1" "$2" "$marker" "$placeholder" < "$staged_list" > "$grep_output"
}

if [ -s "$staged_list" ]; then
    while IFS='|' read -r name case_flag pattern; do
        if ! search "$case_flag" "$pattern"; then
            report "the search for \"$name\" failed; check the hook"
            continue
        fi

        # git grep prints "file NUL line NUL text"; only "file:line" is kept.
        hits=$(tr '\000' '\001' < "$grep_output" | awk -F '\001' '{ print $1 ":" $2 }')

        while IFS= read -r hit; do
            if [ -n "$hit" ]; then
                report "$name: $hit"
            fi
        done <<HITS
$hits
HITS
    done <<RULES
$rules
RULES
fi

rm -f "$staged_list" "$grep_output"

if [ "$found" -ne 0 ]; then
    echo "Remove the secret and stage the file again; keep secrets in environment variables."
    echo "For a fake value of a test, add \"$marker\" to its line."
    exit 1
fi

# 3. The languages of the showcase page and its pictures. When the commit
#    touches the showcase (site/, assets/, its scripts, README.md and the
#    other pages of its texts), tools/showcase/check_languages.py must pass:
#    no language behind English, no picture out of date. The numbers of the
#    run on these pages are not checked (tools/showcase/make_table.py writes
#    them by hand).
#    The check reads the files of the working folder, as the scripts that
#    write them do.

showcase=$(git -c core.quotePath=false diff --cached --name-only |
    grep -E '^(site/|assets/|tools/showcase/|README\.md$|docs/inside\.md$|docs/results/main/)')

if [ -n "$showcase" ]; then
    python=$(command -v python || command -v python3)
    if ! PYTHONDONTWRITEBYTECODE=1 "$python" tools/showcase/check_languages.py; then
        echo "Commit stopped: the languages of the showcase are behind English; the list is above."
        exit 1
    fi
fi
exit 0
