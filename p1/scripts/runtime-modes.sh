#!/bin/bash
# Imported binaries may retain the builder's 0700. The non-root window server
# has to load the GL bridge and all its transitive libraries.
set -euo pipefail
root=${1:?userland root}
test -d "$root/lib" && test -d "$root/etc" && test ! -L "$root/lib"
for file in "$root"/lib/*.dylib "$root"/lib/*.driver/HakiosAudio; do
    [[ -f $file ]] || continue
    test ! -L "$file"
    chmod 0755 "$file"
done
for file in "$root"/lib/*.driver/Info.plist "$root"/xpc/extensions.plist{,.sig}; do
    [[ -f $file ]] || continue
    test ! -L "$file"
    chmod 0644 "$file"
done
