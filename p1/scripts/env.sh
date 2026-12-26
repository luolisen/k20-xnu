# Source from bash. Local, project-scoped PATH. Never write SDK/toolchain files into the system.
P1=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
export K20_WORK=${K20_WORK:-/Volumes/ExStorage/k20-xnu-p1}
W=$K20_WORK
S="$W/src/raphael"
M="$W/src/helium/Mu-Silicium"
C="/Volumes/K20P1Build/build"
export PATH="$W/tools/venv/bin:$W/tools/bin:$PATH"
export BISON_PKGDATADIR="$W/tools/bottles/bison/3.8.2/share/bison"
export PYTHONDONTWRITEBYTECODE=1
export COPYFILE_DISABLE=1
export LC_ALL=C
export TMPDIR="$W/tmp"
export THEOS="$S/xnu-deps/theos-mac"
umask 077
