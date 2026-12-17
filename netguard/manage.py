#!/usr/bin/env python3
"""Install NetGuard's nonprivileged systemd user services on a Linux TRex host."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from dashboard import read_profiles

ROOT = Path(__file__).resolve().parent
UNITS = ("netguard-collector.service", "netguard-dashboard.service")


def quote(value):
    value = str(value)
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Control characters are not allowed in unit arguments.")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def api_path(trex_dir):
    choices = [trex_dir / "automation/trex_control_plane/interactive",
               trex_dir / "automation/trex_control_plane/stf"]
    for path in choices:
        if not path.is_dir():
            continue
        env = dict(os.environ, PYTHONPATH=str(path))
        probe = subprocess.run([sys.executable, "-c", "from collector import load_stl_api; load_stl_api()"],
                               cwd=ROOT, env=env, capture_output=True, text=True, timeout=20)
        if probe.returncode == 0:
            return path
    raise ValueError("Matching TRex Python API was not importable. Check --trex-dir and its dependencies.")


def unit(description, argv, path):
    return "\n".join([
        "[Unit]", "Description=" + description, "StartLimitIntervalSec=0",
        "[Service]", "Type=simple", "WorkingDirectory=" + str(ROOT).replace("%", "%%"),
        "Environment=" + quote("PYTHONPATH=" + str(path)),
        "ExecStart=" + " ".join(quote(x) for x in argv),
        "Restart=always", "RestartSec=5", "TimeoutStopSec=90", "UMask=0077",
        "NoNewPrivileges=true", "[Install]", "WantedBy=default.target", ""
    ])


def build_units(path, server, ports, port, profiles):
    collector = [sys.executable, ROOT / "collector.py", "--server", server, "--ports", *ports]
    dashboard = [sys.executable, ROOT / "dashboard.py", "--port", port, "--trex", server]
    for profile in profiles:
        dashboard += ["--link", profile]
    return dict(zip(UNITS, [unit("NetGuard read-only TRex collector", collector, path),
                            unit("NetGuard authenticated dashboard", dashboard, path)]))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--trex-dir", type=Path, required=True)
    p.add_argument("--server", default="localhost")
    p.add_argument("--ports", type=int, nargs="+", default=[0, 1])
    p.add_argument("--port", type=int, default=8001)
    p.add_argument("--profile", type=Path, action="append", default=[])
    p.add_argument("--enable", action="store_true", help="Write and enable the user services")
    args = p.parse_args()
    if os.geteuid() == 0:
        p.error("Run as your normal Linux user, not root.")
    if not (1 <= args.port <= 65535) or len(set(args.ports)) != len(args.ports) or any(n < 0 for n in args.ports):
        p.error("Invalid ports.")
    try:
        profiles = [path.resolve() for path in args.profile]
        read_profiles(profiles)
        path = api_path(args.trex_dir.resolve())
        units = build_units(path, args.server, args.ports, args.port, profiles)
        if not args.enable:
            for name, content in units.items():
                print(name + "\n" + content)
            print("Preview only. Stop old manual collector/dashboard processes, then add --enable.")
            return
        subprocess.run(["systemctl", "--user", "show-environment"], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["bash", str(ROOT / "install.sh")], check=True)
        dest = Path.home() / ".config/systemd/user"
        dest.mkdir(parents=True, exist_ok=True)
        for name, content in units.items():
            (dest / name).write_text(content, encoding="utf-8")
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "enable", "--now", *UNITS], check=True)
        for name in UNITS:
            subprocess.run(["systemctl", "--user", "is-active", "--quiet", name], check=True)
        print("Enabled NetGuard user services. Use sudo loginctl enable-linger $USER for boot without login.")
        print("TRex/DPDK engines and ARP setup are separate administrator-controlled steps.")
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        p.error(str(e))


if __name__ == "__main__":
    main()
