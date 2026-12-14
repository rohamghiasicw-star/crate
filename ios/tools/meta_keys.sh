#!/bin/sh
# META SDK keys (MetaEvents.swift). Build phase on the Addify target, runs after Info.plist processing.
# Reads appId + clientToken from ~/.addify-keys/meta.properties (outside the repo, never committed) and writes
# FacebookAppID / FacebookClientToken into the BUILT Info.plist only. No file, or a bad value: both keys are
# removed, MetaEvents.start() sees no App ID, the SDK is never called, and it makes no network request.
# Prints only on/off. Never echo the values: the client token must not reach a build log (the repo is public).
set -eu
PLIST="${TARGET_BUILD_DIR}/${INFOPLIST_PATH}"
PROPS="${ADDIFY_META_PROPERTIES:-$HOME/.addify-keys/meta.properties}"
PB=/usr/libexec/PlistBuddy
val() { [ -f "$PROPS" ] && sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" "$PROPS" | tail -1 | tr -d '\r' | sed 's/[[:space:]]*$//' || true; }
ID="$(val appId)"; TOK="$(val clientToken)"
$PB -c "Delete :FacebookAppID" "$PLIST" >/dev/null 2>&1 || true
$PB -c "Delete :FacebookClientToken" "$PLIST" >/dev/null 2>&1 || true
case "$ID" in ''|*[!0-9]*) ID="" ;; esac
case "$TOK" in ''|*[!0-9a-fA-F]*) TOK="" ;; esac
if [ -n "$ID" ] && [ -n "$TOK" ]; then
  $PB -c "Add :FacebookAppID string $ID" "$PLIST"
  $PB -c "Add :FacebookClientToken string $TOK" "$PLIST"
  echo "Meta SDK: ON (keys from meta.properties)"
else
  [ -f "$PROPS" ] && echo "warning: meta.properties present but appId/clientToken missing or malformed; Meta SDK OFF"
  echo "Meta SDK: OFF (no usable meta.properties)"
fi
