#!/bin/bash
# Sets up a fresh Raspberry Pi 5 as a RAUS machine. On the Pi, open a terminal and paste:
#   curl -fsSL https://github.com/monster-puppet/raus/releases/latest/download/install.sh | bash
# It may be run again at any time. Beans, settings and results stay.
set -euo pipefail

# Where the software comes from: the newest release. It must be signed with this key.
KEY='SQUh96f4JXfTqARLcpVtBQX+5gLqG+wBf89BaVAcK80='
HOME_URL="${RAUS_URL:-https://github.com/monster-puppet/raus/releases/latest/download}"
# A website that offers one fixed package fills in these three (tools/package.py does that).
# Then exactly this package is installed from there, checked by its size and its fingerprint.
PACKAGE=''
PACKAGE_SIZE=''
PACKAGE_SHA=''
# MicroPython for a new Pico
UF2='https://micropython.org/resources/firmware/RPI_PICO-20260824-v1.29.0.uf2'
UF2_SHA='e1160e602e277d85920adb5fe741435edccba9ba6ecadc85fdab75252eeff4e9'
TEST="${RAUS_TEST:-}"                                       # for the automatic tests: no real Pi there
T=''                                                        # a folder for the download, removed at the end

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
note() { printf '  %s\n' "$*"; }
stop() { printf '\n\033[1;31m%s\033[0m\n' "$*" >&2; exit 1; }
answer() { local a=''; if [ -r /dev/tty ] && [ -z "$TEST" ]; then read -r -p "  $1 " a < /dev/tty || true; fi; printf '%s' "$a"; }

check_this_pi() {
  say 'RAUS: setting up this Raspberry Pi'
  [ "$(id -u)" -ne 0 ] || stop 'Please run this as your normal user, without sudo in front.'
  command -v sudo > /dev/null || stop 'This user cannot install programs.'
  if [ -z "$TEST" ]; then
    grep -q 'Raspberry Pi 5' /proc/device-tree/model 2> /dev/null || stop 'This is made for a Raspberry Pi 5.'
    [ "$(dpkg --print-architecture)" = arm64 ] || stop 'Please use the 64-bit version of Raspberry Pi OS.'
    command -v labwc > /dev/null || command -v startx > /dev/null || stop 'Please use Raspberry Pi OS with desktop, not the Lite version.'
  fi
  note 'It installs programs and changes a few settings of this Pi:'
  note '- cameras, Wi-Fi, switching off and the Pico may be used by your user'
  note '- the desktop opens without a password, and the machine page starts by itself, full screen'
  note '- programs of normal users may open web pages on port 80 (for setting up Wi-Fi with a phone)'
  sudo -v || stop 'Without your password it cannot install anything.'
}

install_programs() {
  say '1. Programs'
  sudo apt-get update -qq
  local wanted='python3-opencv python3-serial python3-aiohttp python3-cryptography network-manager'
  [ -n "$TEST" ] || wanted="$wanted python3-picamera2"
  # shellcheck disable=SC2086
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $wanted > /dev/null
  local extra
  for extra in wlopm chromium; do
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$extra" > /dev/null 2>&1 || note "$extra is not available, going on without it"
  done
}

# The newest release: its description must be signed by RAUS, and the package must be the one it describes.
download_release() {
  curl -fsSL "$HOME_URL/update.json" -o "$T/update.json" && curl -fsSL "$HOME_URL/update.json.sig" -o "$T/sig" \
    || stop 'The software could not be downloaded. Is the Pi online?'
  local file
  file="$(python3 - "$T" "$KEY" <<'PY'
import base64, json, re, sys
from cryptography.hazmat.primitives.asymmetric import ed25519
folder, key = sys.argv[1:3]
described = open(folder + '/update.json', 'rb').read()
try:
    signature = base64.b64decode(open(folder + '/sig').read())
    ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(key)).verify(signature, b'raus-update-v1\n' + described)
except Exception:
    sys.exit(1)
file = json.loads(described)['file']
assert re.fullmatch(r'raus-\d+\.\d+\.\d+\.zip', file)
print(file)
PY
)" || stop 'The download is not signed by RAUS. Nothing was installed.'
  curl -fsSL "$HOME_URL/$file" -o "$T/raus.zip" || stop 'The software could not be downloaded. Is the Pi online?'
  python3 - "$T" <<'PY' || stop 'The download is damaged. Please try again.'
import hashlib, json, sys
folder = sys.argv[1]
described = json.load(open(folder + '/update.json'))
package = open(folder + '/raus.zip', 'rb').read()
if len(package) != described['size'] or hashlib.sha256(package).hexdigest() != described['sha256']:
    sys.exit(1)
PY
}

# One fixed package: this installer was made for it and knows its fingerprint.
download_package() {
  curl -fsSL "$HOME_URL/$PACKAGE" -o "$T/raus.zip" || stop 'The software could not be downloaded. Is the Pi online?'
  python3 - "$T" "$PACKAGE_SIZE" "$PACKAGE_SHA" <<'PY' || stop 'The download is damaged. Please try again.'
import hashlib, sys
folder, size, fingerprint = sys.argv[1:4]
package = open(folder + '/raus.zip', 'rb').read()
if len(package) != int(size) or hashlib.sha256(package).hexdigest() != fingerprint:
    sys.exit(1)
PY
}

install_software() {
  say '2. RAUS software'
  T="$(mktemp -d)"; trap 'rm -r "$T"' EXIT
  if [ -n "$PACKAGE" ]; then download_package; else download_release; fi
  python3 - "$T" <<'PY' || stop 'The download is damaged. Please try again.'
import sys, zipfile
folder = sys.argv[1]
package = zipfile.ZipFile(folder + '/raus.zip')
if any(name.startswith('/') or '..' in name.split('/') or '\\' in name for name in package.namelist()):
    sys.exit(1)
package.extractall(folder + '/new')
PY
  [ -f "$T/new/launch.py" ] || stop 'This version cannot be installed this way.'
  if [ -d "$HOME/raus" ]; then
    # calibration and results of a very old version were kept in the program folder
    mkdir -p "$HOME/.raus"
    local kept
    for kept in calibration.json batches.csv; do
      if [ -f "$HOME/raus/pi/$kept" ] && [ ! -f "$HOME/.raus/$kept" ]; then cp "$HOME/raus/pi/$kept" "$HOME/.raus/$kept"; fi
    done
    local old
    old="$HOME/raus_before_$(date +%Y%m%d_%H%M%S)"; mv "$HOME/raus" "$old"; note "The old folder is kept as $old"
  fi
  mv "$T/new" "$HOME/raus"; note "Version $(cat "$HOME/raus/VERSION")"
}

change_settings() {
  say '3. Settings of the Pi'
  local group
  for group in video input dialout netdev; do
    if getent group "$group" > /dev/null; then sudo usermod -aG "$group" "$USER"; fi
  done
  sudo install -d /etc/polkit-1/rules.d /etc/NetworkManager/dnsmasq-shared.d
  sudo tee /etc/polkit-1/rules.d/50-raus.rules > /dev/null <<RULES
// RAUS: this user may change the Wi-Fi and switch the Pi off, without a password
polkit.addRule(function(action, subject) {
  if (subject.user == "$USER" && (action.id.indexOf("org.freedesktop.NetworkManager.") == 0 ||
      ["org.freedesktop.login1.power-off", "org.freedesktop.login1.power-off-multiple-sessions", "org.freedesktop.login1.reboot", "org.freedesktop.login1.reboot-multiple-sessions"].indexOf(action.id) >= 0))
    return polkit.Result.YES;
});
RULES
  # only while the machine opens its own small Wi-Fi: every web address leads to the machine, so the phone opens its page by itself
  echo 'address=/#/10.42.0.1' | sudo tee /etc/NetworkManager/dnsmasq-shared.d/50-raus.conf > /dev/null
  echo 'net.ipv4.ip_unprivileged_port_start=80' | sudo tee /etc/sysctl.d/50-raus.conf > /dev/null
  sudo sysctl -q -p /etc/sysctl.d/50-raus.conf 2> /dev/null || note 'Port 80 will be ready after a restart'
  if command -v raspi-config > /dev/null; then
    if [ -z "$(sudo raspi-config nonint get_wifi_country 2> /dev/null || true)" ]; then
      local country
      country="$(answer 'In which country is the Pi? Two letters, for example SE:' | tr '[:lower:]' '[:upper:]')"
      [[ "$country" =~ ^[A-Z]{2}$ ]] || country=SE
      sudo raspi-config nonint do_wifi_country "$country" || note 'The Wi-Fi country could not be set'
    fi
    sudo raspi-config nonint do_boot_behaviour B4 || note 'Please switch on automatic login in the settings of the Pi'
    sudo raspi-config nonint do_blanking 1 || true                # RAUS has its own standby
  fi
}

set_up_the_pico() {
  say '4. The Pico'
  if [ -z "$TEST" ]; then
    python3 "$HOME/raus/pico_first.py" "$UF2" "$UF2_SHA" || note 'You can run this installer again later to set up the Pico.'
  else
    note 'skipped in the test'
  fi
}

start_by_itself() {
  say '5. Starting by itself'
  python3 "$HOME/raus/launch.py" install
}

# Everything is inside functions and only starts on the last line: a download that broke off half-way does nothing.
main() {
  check_this_pi
  install_programs
  install_software
  change_settings
  set_up_the_pico
  start_by_itself
  say 'Done.'
  note 'After a restart, the guided setup opens on the touchscreen.'
  if [ -z "$TEST" ] && [ "$(answer 'Restart now? (y/n)')" = y ]; then sudo reboot; fi
}
main "$@"
