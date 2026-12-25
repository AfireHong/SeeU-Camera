#!/bin/bash
# Run from an extracted release as root. Never start a camera as a side effect.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(id -u) == 0 ]] || { echo 'Run as root' >&2; exit 1; }
[[ $# -le 1 && ( $# == 0 || $1 == --migrate-legacy || $1 == --migrate-rock2a ) ]] || { echo 'Usage: install.sh [--migrate-legacy]' >&2; exit 2; }
migrate=false
[[ $# == 1 ]] && migrate=true
legacy=(rock2a-vision.service rock2a-camera.service)
for unit in "${legacy[@]}"; do
  if systemctl is-active --quiet "$unit"; then
    echo "Stop $unit before migration." >&2
    exit 1
  fi
  if systemctl is-enabled --quiet "$unit" 2>/dev/null && ! $migrate; then
    echo "Use --migrate-legacy to retire the old autostart." >&2
    exit 1
  fi
done
echo '4b82da9944b88577175ee23a459dce2e26e6e4be573def65b1055dc2d9720186  seeu/models/nanodet.onnx' | sha256sum -c -
/usr/bin/python3 -B -c 'import cv2, numpy, seeu.camera, seeu.server'
command -v v4l2-ctl >/dev/null || { echo 'Install v4l-utils for camera discovery.' >&2; exit 1; }
for element in v4l2src appsink videoconvert jpegenc; do gst-inspect-1.0 "$element" >/dev/null; done
for element in appsrc jpegparse h264parse mp4mux jpegdec videoscale x264enc; do
  if ! gst-inspect-1.0 "$element" >/dev/null 2>&1; then
    echo "Optional loop recorder plugin missing: $element. Check GStreamer packages in README.md." >&2
  fi
done
getent group video >/dev/null
if ! id seeu &>/dev/null; then
  useradd --system --user-group --home-dir /var/lib/seeu --no-create-home --shell /usr/sbin/nologin seeu
fi
[[ $(id -u seeu) != 0 && $(id -gn seeu) == seeu && $(getent passwd seeu | cut -d: -f6) == /var/lib/seeu ]] || { echo 'Unexpected account seeu' >&2; exit 1; }
install -d -m 0700 -o seeu -g seeu /var/lib/seeu
install -d -m 0755 /opt/seeu/releases
base=/opt/seeu
release=$(mktemp -d "$base/releases/$(date -u +%Y%m%d-%H%M%S)-XXXX")
chmod 0755 "$release"
cp -R seeu deploy LICENSE "$release/"
find "$release" -type d -name __pycache__ -prune -exec rm -rf '{}' +
chown -R root:root "$release"
chmod -R u=rwX,go=rX "$release"
if $migrate && [[ -f /var/lib/rock2a-camera/names.json ]]; then
  source=/var/lib/rock2a-camera/names.json
  chmod 600 "$source"
  install -m 0600 -o seeu -g seeu "$source" /var/lib/seeu/.import
  trap 'rm -f /var/lib/seeu/.import' EXIT
  (cd "$release"; runuser -u seeu -- /usr/bin/python3 -B -m seeu --data /var/lib/seeu --import-names /var/lib/seeu/.import)
  rm -f /var/lib/seeu/.import
fi
previous=$(readlink -f "$base/current" || true)
activate() {
  local dir=$1
  ln -s "$dir" "$base/.new-$$"
  mv -Tf "$base/.new-$$" "$base/current"
  install -m 0644 "$dir/deploy/seeu.service" /etc/systemd/system/seeu.service
  install -m 0755 "$dir/deploy/seeuctl" /usr/local/sbin/seeuctl
  systemctl daemon-reload
  systemctl restart seeu.service
}
check() {
  /usr/bin/python3 - <<'PY'
import http.client,time
for _ in range(25):
    conn=http.client.HTTPConnection("127.0.0.1",8890,timeout=1)
    try:
        conn.request("GET","/api/seeu/state")
        response=conn.getresponse()
        if response.status==401 and response.getheader("Server","").startswith("SeeU"):
            break
    except OSError:
        pass
    finally:
        conn.close()
    time.sleep(.2)
else:
    raise SystemExit("SeeU readiness failed")
PY
}
activate "$release"
if ! check; then
  systemctl stop seeu.service
  if [[ -f $previous/deploy/seeu.service && $previous != "$base/current" ]]; then
    activate "$previous"
    check
  fi
  exit 1
fi
if [[ -f $previous/deploy/seeu.service && $previous != "$base/current" ]]; then
  ln -sfn "$previous" "$base/previous"
fi
if $migrate; then
  for unit in "${legacy[@]}"; do
    if systemctl is-enabled --quiet "$unit" 2>/dev/null; then systemctl disable "$unit"; fi
  done
fi
systemctl enable seeu.service
echo "Installed $release with shutter closed. Run seeuctl pair to pair a browser."
