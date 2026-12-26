#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
test "$(uname -m)" = aarch64
id k20build
install -d -o k20build -g k20build -m 700 /home/k20build/k20-xnu-p1
apt-get -o Acquire::Retries=2 -o Acquire::http::Timeout=20 update -qq
apt-get -o Acquire::Retries=2 install --no-install-recommends -y build-essential clang lld llvm uuid-dev nasm acpica-tools bison flex git python3-venv python3-dev python3-setuptools gettext zlib1g-dev libssl-dev ninja-build libxml2-dev mtools dosfstools device-tree-compiler rsync
for n in clang lld-link llvm-lib llvm-rc llvm-objcopy; do
  command -v "$n" || find /usr/lib -path "*/llvm-*/bin/$n" | head -1
done
df -h /
