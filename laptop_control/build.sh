#!/bin/sh
# Builds build/HandControl.app with Apple's own tools (no downloads).
set -e
cd "$(dirname "$0")"
app=build/HandControl.app
mkdir -p "$app/Contents/MacOS"
cp Info.plist "$app/Contents/"
swiftc -O -parse-as-library Gestures.swift HandControl.swift -o "$app/Contents/MacOS/HandControl"
codesign --force --sign - "$app"
echo "Built $PWD/$app"
