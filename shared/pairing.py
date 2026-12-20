"""Local LAN discovery and secure pairing helpers for connecting Android to the Windows AI Brain."""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Dict, List


def get_lan_ipv4_addresses() -> List[str]:
    """Return non-loopback local IPv4 addresses on this Windows machine."""
    candidates: List[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            # Does not send packets; asks OS routing table for preferred outbound interface IP.
            sock.connect(("8.8.8.8", 80))
            primary = sock.getsockname()[0]
            if primary and not primary.startswith("127."):
                candidates.append(primary)
    except OSError:
        pass

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = str(info[4][0])
            if ip and not ip.startswith("127.") and ip not in candidates:
                candidates.append(ip)
    except OSError:
        pass

    return candidates


def build_pairing_info(port: int, token: str) -> Dict[str, object]:
    """Build connection details for NOVAAndroid on the same Wi-Fi/hotspot."""
    ips = get_lan_ipv4_addresses()
    urls = [f"http://{ip}:{port}" for ip in ips] or [f"http://127.0.0.1:{port}"]
    return {
        "recommended_url": urls[0],
        "candidate_urls": urls,
        "port": port,
        "token_configured": bool(token),
        "auth_header": "X-NOVA-Token",
    }


def main() -> int:
    from brain.config import get_config

    cfg = get_config()
    info = build_pairing_info(cfg.port, cfg.auth_token)
    print("=== NOVA JARVIS DEVICE PAIRING ===")
    print(f"Recommended Brain URL : {info['recommended_url']}")
    print(f"All Candidate URLs    : {', '.join(info['candidate_urls'])}")
    print(f"Auth Token            : {cfg.auth_token}")
    print("Run Brain in LAN mode : .\\.venv\\Scripts\\python.exe -m uvicorn brain.server:app --host 0.0.0.0 --port 8000")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
