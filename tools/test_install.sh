#!/bin/bash
# Tests install.sh in an empty Debian, the base of Raspberry Pi OS:
#   docker run --rm -v "$PWD:/src:ro" debian:13 bash /src/tools/test_install.sh
# Everything runs with the versions that a Pi would get. Not tested here: cameras, touchscreen, the Pico, a real Wi-Fi.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq sudo curl python3 python3-cryptography procps iproute2 > /dev/null 2>&1
useradd -m -s /bin/bash pi
echo 'pi ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/pi
printf '#!/bin/bash\necho "$@" >> /tmp/raspi.log\n' > /usr/local/bin/raspi-config     # a pretend raspi-config that writes down what it is asked
chmod +x /usr/local/bin/raspi-config
cp -r /src /tmp/src
chown -R pi /tmp/src

cat > /tmp/go.sh <<'GO'
set -euo pipefail
cd /tmp/src

# ---- a pretend GitHub with a pretend key
python3 - <<'PY'
import base64, re
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
key = ed25519.Ed25519PrivateKey.generate()
public = base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
secret = base64.b64encode(key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())).decode()
for path, old, new in (('install.sh', r"(?m)^KEY='[^']+'", f"KEY='{public}'"), ('pi/raus/update.py', r"(?m)^KEY = '[^']+'", f"KEY = '{public}'")):
    text = open(path).read()
    text, count = re.subn(old, new, text, count=1)
    assert count, path
    open(path, 'w').write(text)
open('/tmp/secret', 'w').write(secret)
PY
sudo apt-get install -y -qq python3-aiohttp > /dev/null 2>&1
RAUS_SIGNING_KEY="$(cat /tmp/secret)" python3 tools/package.py /tmp/web > /dev/null
(cd /tmp/web && python3 -m http.server 8999 > /dev/null 2>&1 &)
sleep 1
export RAUS_TEST=1 RAUS_URL=http://127.0.0.1:8999 USER=pi

count=0
bad=0
ok() { count=$((count+1)); if eval "$2"; then echo "ok  $1"; else echo "BAD $1"; bad=$((bad+1)); fi; }

# ---- a new Pi
curl -fsSL "$RAUS_URL/install.sh" | bash > /tmp/log1 2>&1 || { cat /tmp/log1; exit 1; }
ok 'software is there' '[ "$(cat ~/raus/VERSION)" = "$(cat /tmp/src/VERSION)" ]'
ok 'starts by itself' 'grep -q raus/start.sh ~/.config/autostart/quaker-sorter.desktop && [ -x ~/raus/start.sh ]'
ok 'rights for this user only' 'sudo grep -q "subject.user == \"pi\"" /etc/polkit-1/rules.d/50-raus.rules'
ok 'every address leads to the machine in its own Wi-Fi' 'grep -q "10.42.0.1" /etc/NetworkManager/dnsmasq-shared.d/50-raus.conf'
ok 'user may use cameras, touch and the Pico' 'id -nG pi | grep -q video && id -nG pi | grep -q dialout && id -nG pi | grep -q input'
ok 'settings of the Pi' 'grep -q "do_wifi_country SE" /tmp/raspi.log && grep -q "do_boot_behaviour B4" /tmp/raspi.log'

# ---- the installer once more, and downloads that are not right
mkdir -p ~/.raus
echo '{"mine": 1}' > ~/.raus/keep.json
curl -fsSL "$RAUS_URL/install.sh" | bash > /tmp/log2 2>&1 || { cat /tmp/log2; exit 1; }
ok 'second time: own data stays, old folder is kept' 'grep -q mine ~/.raus/keep.json && ls -d ~/raus_before_* > /dev/null'
cp /tmp/web/raus-*.zip /tmp/good.zip
package="$(ls /tmp/web/raus-*.zip)"
echo x >> "$package"
kept="$(ls -d ~/raus_before_* | wc -l)"
ok 'damaged download is refused, nothing changes' '! bash install.sh > /tmp/log3 2>&1 && grep -q damaged /tmp/log3 && [ "$(ls -d ~/raus_before_* | wc -l)" = "$kept" ]'
cp /tmp/good.zip "$package"
sed -i 's/"notes"/"Notes"/' /tmp/web/update.json
ok 'wrong signature is refused' '! bash install.sh > /tmp/log4 2>&1 && grep -q "not signed" /tmp/log4'

# ---- one fixed package from a website, as the RAUS website offers it
python3 tools/package.py /tmp/site --pinned http://127.0.0.1:8998 > /dev/null
(cd /tmp/site && python3 -m http.server 8998 > /dev/null 2>&1 &)
sleep 1
ok 'the installer of a website installs its package' '(unset RAUS_URL; curl -fsSL http://127.0.0.1:8998/install.sh | bash > /tmp/log5 2>&1) && [ "$(cat ~/raus/VERSION)" = "$(cat /tmp/src/VERSION)" ] && [ -f ~/raus/pi/web.py ]'
kept="$(ls -d ~/raus_before_* | wc -l)"
echo x >> "$(ls /tmp/site/raus-*.zip)"
ok 'and refuses another package than its own' '! (unset RAUS_URL; curl -fsSL http://127.0.0.1:8998/install.sh | bash > /tmp/log6 2>&1) && grep -q damaged /tmp/log6 && [ "$(ls -d ~/raus_before_* | wc -l)" = "$kept" ]'

# ---- the machine itself, with the programs of this Debian
cd ~/raus
(python3 launch.py virtual > /tmp/run.log 2>&1 &)
for _ in $(seq 40); do curl -fs http://127.0.0.1:8642/link/state > /dev/null 2>&1 && break; sleep 1; done
ok 'machine runs with the programs of this Debian' 'curl -fs http://127.0.0.1:8642/state | grep -q "\"version\": \"$(cat VERSION)\"" && curl -fs http://127.0.0.1:8642/link/state | grep -q "\"able\": true"'
styles="$(cd pi/page && ls *.css 2> /dev/null | sed 's|^|page/|' || true)"
scripts="$(cd pi/page && ls *.js 2> /dev/null | sed 's|^|page/|' || true)"
ok 'the control page and its files come' '[ -n "$styles" ] && [ -n "$scripts" ] && curl -fs http://127.0.0.1:8642/ -o /tmp/page.html && grep -qi "<html" /tmp/page.html && (for f in $styles $scripts inter.woff2 wall_bright.jpg wall_dark.jpg films/pour.mp4; do curl -fs "http://127.0.0.1:8642/$f" -o /dev/null || exit 1; done)'
pkill -f launch.py
sleep 3
ok 'nothing stays behind when the launcher ends' '! pgrep -f "web.py virtual" > /dev/null'

# ---- switching on: the browser opens when the page answers, not before and not much later
mkdir -p /tmp/fake
# a pretend browser that writes down when it was opened and what the page answered
printf '#!/bin/bash\necho "$(date +%%s) $(curl -s -o /dev/null -w "%%{http_code}" "${@: -1}/state")" > /tmp/browser.log\n' > /tmp/fake/chromium
chmod +x /tmp/fake/chromium
# this machine takes 12 seconds longer to start: a browser that only waits a fixed time would find no page
sed 's/python3 launch.py;/sleep 12; python3 launch.py virtual;/' ~/raus/start.sh > /tmp/start_virtual.sh
began="$(date +%s)"
(PATH="/tmp/fake:$PATH" bash /tmp/start_virtual.sh > /tmp/start.log 2>&1 &)
for _ in $(seq 80); do [ -s /tmp/browser.log ] && break; sleep 1; done
opened=0
answer=''
read -r opened answer < /tmp/browser.log || true
ok 'switched on: the browser opens when the page answers' 'grep -q "sleep 12; python3 launch.py virtual;" /tmp/start_virtual.sh && [ "$answer" = 200 ] && [ $((opened - began)) -ge 12 ] && [ $((opened - began)) -lt 50 ]'
pkill -f start_virtual.sh || true
pkill -f launch.py || true
sleep 3

# ---- the tests, with the programs of this Debian
cd /tmp/src
python3 tests/run.py vision twin system pico pico_first page web api > /tmp/tests.log 2>&1 || true
grep -E '^(====|BAD|FAILED|left out|all tests)|right$' /tmp/tests.log || tail -8 /tmp/tests.log
ok 'the tests pass with the programs of this Debian' 'grep -q "^all tests passed" /tmp/tests.log'
echo "$((count-bad)) of $count right"
[ "$bad" = 0 ]
GO
sudo -u pi -H bash /tmp/go.sh
