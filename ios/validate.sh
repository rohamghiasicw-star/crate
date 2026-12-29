#!/bin/bash
# Structural validation only. This is everything a Mac WITHOUT a working Xcode build can prove
# about the iOS project: every Swift file parses, every plist-family file (Info.plist,
# entitlements, the pbxproj which is an OpenStep plist) lints, every asset-catalog JSON parses,
# the host tests run, and (when an iOS SDK is installed) every target type-checks in Release
# and DEBUG. With Xcode it also builds the app once for the simulator, in a folder of its own that is deleted
# afterwards (ADDIFY_DERIVED=<folder> keeps it). Running the app is the iOS build workflow's job; see README.md.
set -u
cd "$(dirname "$0")"
fail=0

echo "== swiftc -parse"
while IFS= read -r f; do
  if swiftc -parse "$f" 2>/tmp/addify-parse.err; then echo "PARSE OK   $f"
  else echo "PARSE FAIL $f"; cat /tmp/addify-parse.err; fail=1; fi
done < <(find . -name '*.swift' | sort)

echo "== plutil -lint"
while IFS= read -r f; do
  out=$(plutil -lint "$f" 2>&1); rc=$?
  echo "$out"; [ $rc -ne 0 ] && fail=1
done < <(find . \( -name '*.plist' -o -name '*.entitlements' -o -name 'project.pbxproj' \) | sort)

echo "== asset catalog JSON"
while IFS= read -r f; do
  if python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$f"; then echo "JSON OK    $f"
  else echo "JSON FAIL  $f"; fail=1; fi
done < <(find . -name 'Contents.json' | sort)

echo "== scheme XML"
while IFS= read -r f; do
  if xmllint --noout "$f" 2>&1; then echo "XML OK     $f"; else echo "XML FAIL   $f"; fail=1; fi
done < <(find . -name '*.xcscheme' | sort)

echo "== pbxproj cross-reference (every referenced UUID is defined)"
python3 - <<'PY' || fail=1
import re,sys
src=open('Addify.xcodeproj/project.pbxproj').read()
ids=re.findall(r'^\t\t([0-9A-F]{24}) ', src, re.M)
defined=set(ids)
refs=set(re.findall(r'\b([0-9A-F]{24})\b', src))
missing=sorted(r for r in refs if r not in defined)
dupes=sorted(i for i in set(ids) if ids.count(i)>1)
print("defined objects:", len(defined), "| referenced:", len(refs), "| missing:", missing, "| duplicates:", dupes)
sys.exit(1 if (missing or dupes) else 0)
PY

echo "== host unit checks (Foundation-only files, macOS toolchain, real execution; Release and DEBUG)"
tmpdir=$(mktemp -d)
for variant in release debug; do
  flags=""; [ "$variant" = debug ] && flags="-D DEBUG"
  # shellcheck disable=SC2086
  if swiftc -swift-version 5 $flags -o "$tmpdir/hosttests-$variant" Addify/SharedInbox.swift Addify/EngineConfig.swift Addify/ResultLabel.swift Addify/PendingShare.swift Addify/StoreFailure.swift tools/hosttests.swift 2>&1; then
    "$tmpdir/hosttests-$variant" | tee "$tmpdir/hosttests-$variant.out"
    grep -q '^FAIL' "$tmpdir/hosttests-$variant.out" && fail=1
    grep -q '^ALL PASS' "$tmpdir/hosttests-$variant.out" || fail=1
  else echo "HOST TEST COMPILE FAIL ($variant)"; fail=1; fi
done

echo "== xcodebuild (proof of compile; only meaningful with Xcode installed)"
derived="${ADDIFY_DERIVED:-$tmpdir/derived}"
sdkflags=""
if xcodebuild -version >/dev/null 2>&1; then
  if xcodebuild -project Addify.xcodeproj -scheme Addify -sdk iphonesimulator -derivedDataPath "$derived" -disablePackageRepositoryCache \
      -destination 'generic/platform=iOS Simulator' ARCHS=arm64 ONLY_ACTIVE_ARCH=NO CODE_SIGNING_ALLOWED=NO build > "$tmpdir/build.log" 2>&1; then
    echo "BUILD OK"; grep -E "warning: " "$tmpdir/build.log" | grep "/ios/" | sort -u | head -20
    sdkflags="-F $derived/Build/Products/Debug-iphonesimulator"
  else echo "BUILD FAIL"; grep -E "error:|BUILD FAILED" "$tmpdir/build.log" | sort -u | head -30; tail -5 "$tmpdir/build.log"; fail=1; fi
else
  echo "SKIPPED: xcodebuild needs Xcode.app; only Command Line Tools are installed on this Mac."
fi

echo "== type check against the iOS SDK (app and extension, Release and DEBUG), when the SDK is installed"
if sdk=$(xcrun --sdk iphonesimulator --show-sdk-path 2>/dev/null) && [ -d "$sdk" ]; then
  for variant in release debug; do
    flags=""; [ "$variant" = debug ] && flags="-D DEBUG"
    # shellcheck disable=SC2086
    if xcrun --sdk iphonesimulator swiftc -typecheck -sdk "$sdk" -target arm64-apple-ios16.0-simulator -swift-version 5 $flags $sdkflags Addify/*.swift 2>&1; then
      echo "TYPECHECK OK   app ($variant)"
    else echo "TYPECHECK FAIL app ($variant)"; fail=1; fi
    # shellcheck disable=SC2086
    if xcrun --sdk iphonesimulator swiftc -typecheck -sdk "$sdk" -target arm64-apple-ios16.0-simulator -swift-version 5 -application-extension $flags AddifyShare/ShareViewController.swift Addify/SharedInbox.swift 2>&1; then
      echo "TYPECHECK OK   extension ($variant)"
    else echo "TYPECHECK FAIL extension ($variant)"; fail=1; fi
  done
else
  echo "SKIPPED: no iOS simulator SDK on this Mac."
fi

echo "== app icon"
for f in Addify/Assets.xcassets/AppIcon.appiconset/*.png; do
  got=$(file "$f"); echo "$got"
  case "$got" in *"1024 x 1024, 8-bit/color RGB,"*) ;; *) echo "ICON FAIL  $f must be 1024 x 1024 RGB with no transparency"; fail=1 ;; esac
done
if python3 -c 'import json,os,sys; d=json.load(open("Addify/AppIcon.icon/icon.json")); sys.exit(not all(os.path.isfile("Addify/AppIcon.icon/Assets/"+l["image-name"]) for g in d["groups"] for l in g["layers"]))'; then
  echo "ICON OK    Addify/AppIcon.icon"; else echo "ICON FAIL  Addify/AppIcon.icon"; fail=1; fi
[ -n "${ADDIFY_DERIVED:-}" ] || rm -rf "$tmpdir"

[ $fail -eq 0 ] && echo "STRUCTURE OK" || { echo "STRUCTURE FAIL"; exit 1; }
