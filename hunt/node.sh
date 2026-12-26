# Source this from the repository root. Puts Node 26 or newer first on PATH.
# Downloads the official build, checked against its published hash, only if needed.
hunt_node_major() { node --version 2>/dev/null | sed 's/^v\([0-9]*\).*/\1/'; }
major=$(hunt_node_major)
if [ "${major:-0}" -lt 26 ]; then
  version=v26.15.1
  case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) platform=linux-x64 ;;
    Linux-aarch64|Linux-arm64) platform=linux-arm64 ;;
    Darwin-arm64) platform=darwin-arm64 ;;
    Darwin-x86_64) platform=darwin-x64 ;;
    *) echo "No Node 26 build known for this system. Install Node 26." >&2; exit 1 ;;
  esac
  name=node-$version-$platform
  home=${HUNT_NODE_HOME:-$HOME/.cache/stock-signal-hunt}
  if [ ! -x "$home/$name/bin/node" ]; then
    mkdir -p "$home"
    download=$(mktemp -d "$home/download.XXXXXX")
    (
      cd "$download"
      curl -fsSLO "https://nodejs.org/dist/$version/$name.tar.gz"
      curl -fsSLO "https://nodejs.org/dist/$version/SHASUMS256.txt"
      grep " $name.tar.gz\$" SHASUMS256.txt > expected.txt
      if command -v sha256sum >/dev/null 2>&1; then sha256sum -c expected.txt
      else shasum -a 256 -c expected.txt; fi
      tar xzf "$name.tar.gz"
      mv "$name" "$home/$name"
    ) >&2 || { echo "Could not install Node 26." >&2; exit 1; }
  fi
  PATH=$home/$name/bin:$PATH
  export PATH
fi
