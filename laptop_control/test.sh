#!/bin/sh
set -e
cd "$(dirname "$0")"
mkdir -p build
swiftc -parse-as-library Gestures.swift TestGestures.swift -o build/test
./build/test
