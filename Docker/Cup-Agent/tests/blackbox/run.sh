#!/usr/bin/env bash
# Black-box test: Cup must survive a registry 429 (fake registries + the cup binary in one network-less container).
# Usage: run.sh [IMAGE]   default: the image the compose file runs (weekly rebuild: rebuild-local.conf `test`, $IMAGE)
#        run.sh ghcr.io/sergi0g/cup:v3.6.0   -> red (exits on a 429)
set -euo pipefail
D=(/usr/bin/docker); /usr/bin/docker info >/dev/null 2>&1 || D=(sudo -n /usr/bin/docker)  # real binaries: `timeout` cannot run an exported shell function
here=$(cd "$(dirname "$0")" && pwd)
proj=$(cd "$here/../.." && pwd)
image=${1:-${IMAGE:-$(cd "$proj" && "${D[@]}" compose config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["cup-agent"]["image"])')}}
bin=$proj/tests/.bin/cup
mkdir -p "$(dirname "$bin")"
cid=$("${D[@]}" create "$image")
trap '"${D[@]}" rm "$cid" >/dev/null 2>&1 || true' EXIT
rm -f "$bin"; "${D[@]}" cp "$cid:/cup" - | tar -x -C "$(dirname "$bin")"  # tar as the caller: the file is not root-owned
chmod -R a+rX "$proj/tests"
echo "image under test: $image"
timeout "${TEST_TIMEOUT:-300}" "${D[@]}" run --rm --network none --user 65534:65534 --cap-drop ALL --read-only --tmpfs /tmp --security-opt no-new-privileges \
  -v "$here:/tests:ro" -v "$(dirname "$bin"):/sut:ro" -w /tests -e PYTHONDONTWRITEBYTECODE=1 -e SUT=/sut/cup \
  --entrypoint python python:3.15.3-alpine3.25 -m unittest -v test_blackbox 2>&1
