#!/bin/sh
set -eu
cd "$(dirname "$0")"
case "$1" in
    start|status|get) ;;
    *) echo "Use start, status or get" >&2; exit 2 ;;
esac
cmd=$(iconv -f UTF-8 -t UTF-16LE "$1.ps1" | base64 | tr -d '\r\n')
if [ "$(printf '%s' "$cmd" | wc -c)" -gt 8030 ]; then
    echo "Command too long" >&2
    exit 1
fi
remote() {
    ssh -T -o ConnectTimeout=10 winbench "powershell.exe -NoProfile -NonInteractive -EncodedCommand $cmd"
}
case "$1" in
start)
    for f in clean9.py cases.json system_prompt.txt rubric.md; do
        test -s "payload/$f"
    done
    {
        printf '{'
        sep=''
        for f in clean9.py cases.json system_prompt.txt rubric.md; do
            printf '%s"%s":"' "$sep" "$f"
            base64 < "payload/$f" | tr -d '\r\n'
            printf '"'
            sep=','
        done
        printf '}\n'
    } | remote
    ;;
status) remote < /dev/null ;;
get)
    work=$(mktemp -d ./download-XXXXXXXX)
    remote < /dev/null > "$work/data.b64"
    file="clean9-results-$(date +%Y%m%d-%H%M%S).zip"
    if [ "$(uname -s)" = Darwin ]; then
        base64 -D < "$work/data.b64" > "$work/report.zip"
    else
        base64 -d < "$work/data.b64" > "$work/report.zip"
    fi
    unzip -tq "$work/report.zip"
    mv -n "$work/report.zip" "$file"
    rm "$work/data.b64"
    rmdir "$work"
    echo "Saved $(pwd)/$file"
    ;;
esac
