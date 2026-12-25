#!/bin/bash
# Tests install.sh in an empty Debian, the base of Raspberry Pi OS: docker run --rm -v "$PWD:/src:ro" debian:13 bash /src/tools/test_install.sh
# Everything runs with the versions that a Pi would get. Not tested here: cameras, touchscreen, the Pico, a real Wi-Fi.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq; apt-get install -y -qq sudo curl python3 python3-cryptography procps iproute2 > /dev/null 2>&1
useradd -m -s /bin/bash pi; echo 'pi ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/pi
printf '#!/bin/bash\necho "$@" >> /tmp/raspi.log\n' > /usr/local/bin/raspi-config; chmod +x /usr/local/bin/raspi-config
cp -r /src /tmp/src; chown -R pi /tmp/src; cat > /tmp/go.sh <<'GO'
set -euo pipefail
cd /tmp/src
# a pretend GitHub with a pretend key
python3 - <<'PY'
import base64, re, subprocess, os
from cryptography.hazmat.primitives import serialization as s
from cryptography.hazmat.primitives.asymmetric import ed25519
k = ed25519.Ed25519PrivateKey.generate(); pub = base64.b64encode(k.public_key().public_bytes(s.Encoding.Raw, s.PublicFormat.Raw)).decode(); sec = base64.b64encode(k.private_bytes(s.Encoding.Raw, s.PrivateFormat.Raw, s.NoEncryption())).decode()
for p, a, b in (('install.sh', r"KEY='[^']+'", f"KEY='{pub}'"), ('pi/raus/update.py', r"(?m)^KEY = '[^']+'", f"KEY = '{pub}'")): t = open(p).read(); t, n = re.subn(a, b, t, count=1); assert n; open(p, 'w').write(t)
open('/tmp/sec', 'w').write(sec)
PY
sudo apt-get install -y -qq python3-aiohttp > /dev/null 2>&1
RAUS_SIGNING_KEY="$(cat /tmp/sec)" python3 tools/package.py /tmp/web > /dev/null
(cd /tmp/web && python3 -m http.server 8999 > /dev/null 2>&1 &) ; sleep 1
export RAUS_TEST=1 RAUS_URL=http://127.0.0.1:8999 USER=pi
n=0; bad=0; ok() { n=$((n+1)); if eval "$2"; then echo "ok  $1"; else echo "BAD $1"; bad=$((bad+1)); fi; }
curl -fsSL "$RAUS_URL/install.sh" | bash > /tmp/log1 2>&1 || { cat /tmp/log1; exit 1; }
ok 'software is there' '[ "$(cat ~/raus/VERSION)" = "$(cat /tmp/src/VERSION)" ]'
ok 'starts by itself' 'grep -q raus/start.sh ~/.config/autostart/quaker-sorter.desktop && [ -x ~/raus/start.sh ]'
ok 'rights for this user only' 'sudo grep -q "subject.user == \"pi\"" /etc/polkit-1/rules.d/50-raus.rules'
ok 'every address leads to the machine in its own Wi-Fi' 'grep -q "10.42.0.1" /etc/NetworkManager/dnsmasq-shared.d/50-raus.conf'
ok 'user may use cameras, touch and the Pico' 'id -nG pi | grep -q video && id -nG pi | grep -q dialout && id -nG pi | grep -q input'
ok 'settings of the Pi' 'grep -q "do_wifi_country SE" /tmp/raspi.log && grep -q "do_boot_behaviour B4" /tmp/raspi.log'
mkdir -p ~/.raus; echo '{"mine": 1}' > ~/.raus/keep.json; curl -fsSL "$RAUS_URL/install.sh" | bash > /tmp/log2 2>&1 || { cat /tmp/log2; exit 1; }
ok 'second time: own data stays, old folder is kept' 'grep -q mine ~/.raus/keep.json && ls -d ~/raus_before_* > /dev/null'
cp /tmp/web/raus-*.zip /tmp/good.zip; Z="$(ls /tmp/web/raus-*.zip)"; echo x >> "$Z"; B="$(ls -d ~/raus_before_* | wc -l)"
ok 'damaged download is refused, nothing changes' '! bash install.sh > /tmp/log3 2>&1 && grep -q damaged /tmp/log3 && [ "$(ls -d ~/raus_before_* | wc -l)" = "$B" ]'
cp /tmp/good.zip "$Z"; sed -i 's/"notes"/"Notes"/' /tmp/web/update.json
ok 'wrong signature is refused' '! bash install.sh > /tmp/log4 2>&1 && grep -q "not signed" /tmp/log4'
cd ~/raus && (python3 launch.py virtual > /tmp/run.log 2>&1 &); for i in $(seq 40); do curl -fs http://127.0.0.1:8642/link/state > /dev/null 2>&1 && break; sleep 1; done
ok 'machine runs with the programs of this Debian' 'curl -fs http://127.0.0.1:8642/state | grep -q "\"version\": \"$(cat VERSION)\"" && curl -fs http://127.0.0.1:8642/link/state | grep -q "\"able\": true"'
pkill -f launch.py; sleep 3
ok 'nothing stays behind when the launcher ends' '! pgrep -f "web.py virtual" > /dev/null'
cd /tmp/src/pi && python3 test_system.py | tail -1 && python3 test_vision.py | tail -1 && cd .. && python3 test_pico_first.py | tail -1 && (cd pi && python3 test_api.py > /tmp/api.log 2>&1; grep '^BAD\|right$' /tmp/api.log | tail -5; tail -1 /tmp/api.log | grep -q . ; ! grep -q '^BAD' /tmp/api.log)
echo "$((n-bad)) of $n right"; [ "$bad" = 0 ]
GO
sudo -u pi -H bash /tmp/go.sh
