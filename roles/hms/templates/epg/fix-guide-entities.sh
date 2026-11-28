#!/bin/sh
# The iptv-org EPG grabber escapes an already-escaped source title once more,
# so programme titles arrive as `&amp;amp;` and players render the literal
# entity. Normalise the generated guide once a grab has finished.
set -eu

guide=/epg/public/guide.xml
[ -f "$guide" ] || exit 0
if ps | grep -q '[g]rab.ts'; then
    exit 0
fi
grep -q '&amp;amp;' "$guide" || exit 0

tmp="${guide}.tmp"
sed 's/&amp;amp;/\&amp;/g' "$guide" > "$tmp"
if ps | grep -q '[g]rab.ts'; then
    rm -f "$tmp"
    exit 0
fi
mv "$tmp" "$guide"
