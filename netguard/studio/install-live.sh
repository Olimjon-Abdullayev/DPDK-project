#!/bin/sh
set -eu

if [ "$#" -ne 3 ] || [ "$(id -u)" -ne 0 ]; then
    printf 'Usage: sudo sh install-live.sh STUDIO_USER LAB_INTERFACE LAB_IPV4\n' >&2
    exit 1
fi

studio_user=$1
lab_interface=$2
lab_address=$3
if [ "$lab_interface" = auto ]; then
    lab_interface=$(ip -o -4 addr show | awk -v addr="$lab_address" '{split($4,a,"/"); if (a[1]==addr) print $2}')
fi
if ! printf '%s\n' "$studio_user" | grep -Eq '^[a-z_][a-z0-9_-]{0,31}$' ||
   ! printf '%s\n' "$lab_interface" | grep -Eq '^[a-zA-Z0-9_.-]{1,15}$'; then
    printf 'Invalid user or interface name.\n' >&2
    exit 1
fi

id "$studio_user" >/dev/null
test "$(id -u "$studio_user")" -ne 0
test -x /usr/bin/tcpdump
ip -o -4 addr show dev "$lab_interface" | awk '{print $4}' | cut -d/ -f1 | grep -Fxq -- "$lab_address"

source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
install -d -m 0755 /usr/local/lib/netguard-studio
install -m 0644 "$source_dir/live_capture.py" /usr/local/lib/netguard-studio/live_capture.py

unit_file=$(mktemp)
trap 'rm -f -- "$unit_file"' EXIT HUP INT TERM
cat > "$unit_file" <<EOF
[Unit]
Description=NetGuard Studio bounded lab capture
After=network.target

[Service]
User=$studio_user
ExecStart=/usr/bin/python3 -B /usr/local/lib/netguard-studio/live_capture.py $lab_interface $lab_address /run/netguard-capture/agent.sock
RuntimeDirectory=netguard-capture
RuntimeDirectoryMode=0700
AmbientCapabilities=CAP_NET_RAW
CapabilityBoundingSet=CAP_NET_RAW
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
install -m 0644 "$unit_file" /etc/systemd/system/netguard-capture.service
systemctl daemon-reload
systemctl enable netguard-capture.service
systemctl restart netguard-capture.service
