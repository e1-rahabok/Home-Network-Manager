"""Settings, read from environment variables (or a local .env file that git ignores).

The router admin password is never read from this repo. It comes from, in order:
  1. the HB710_PASSWORD environment variable (Docker / systemd on an always-on box), or
  2. the OS credential store via `keyring` (Windows Credential Manager on the laptop),
     saved with `python -m meshmgr set-password`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

KEYRING_SERVICE = "hb710-mesh-manager"
KEYRING_ACCOUNT = "router"  # one fixed entry; older installs saved it under the login name


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass
class Settings:
    router_url: str = "https://192.168.0.1"
    # The HB710 ISP firmware logs the web admin in as "user" (its login page sets adminType="user").
    username: str = "user"
    poll_seconds: int = 60
    db_path: Path = Path("data/mesh.db")
    bind: str = "127.0.0.1"
    port: int = 8710
    verify_tls: bool = False  # the router uses a self-signed certificate
    extra_ping: dict[str, str] = field(default_factory=dict)  # ip -> label
    raw_keep: int = 200  # raw router snapshots kept for troubleshooting
    # Outbound reachability checks (the server is never reachable from the Internet).
    internet_targets: dict[str, str] = field(default_factory=lambda: {"1.1.1.1": "Cloudflare DNS",
                                                                      "8.8.8.8": "Google DNS"})
    dns_check_host: str = "www.google.com"
    # Variant printed on each unit's label, by unit name, because the router does not report it for satellites.
    unit_labels: dict[str, str] = field(default_factory=dict)
    backup_dir: str = ""  # where zips of the private files go (off when empty; see backup.py)
    # Phone notifications (off unless both are set; see notify.py).
    ntfy_url: str = ""
    ntfy_topic: str = ""
    ntfy_token: str = field(default="", repr=False)

    @classmethod
    def from_env(cls) -> "Settings":
        _load_dotenv(Path(".env"))
        s = cls()
        s.router_url = os.getenv("HB710_URL", s.router_url).rstrip("/")
        s.username = os.getenv("HB710_USERNAME", s.username)
        s.poll_seconds = max(15, int(os.getenv("POLL_SECONDS", s.poll_seconds)))
        s.db_path = Path(os.getenv("DB_PATH", str(s.db_path)))
        s.bind = os.getenv("BIND", s.bind)
        s.port = int(os.getenv("PORT", s.port))
        s.verify_tls = os.getenv("VERIFY_TLS", "0") == "1"
        # EXTRA_PING="192.168.0.20=NAS,1.1.1.1=Internet"
        for item in filter(None, os.getenv("EXTRA_PING", "").split(",")):
            ip, _, label = item.partition("=")
            s.extra_ping[ip.strip()] = (label or ip).strip()
        if "INTERNET_PING" in os.environ:
            s.internet_targets = {}
            for item in filter(None, os.environ["INTERNET_PING"].split(",")):
                ip, _, label = item.partition("=")
                s.internet_targets[ip.strip()] = (label or ip).strip()
        s.dns_check_host = os.getenv("DNS_CHECK_HOST", s.dns_check_host)
        for item in filter(None, os.getenv("UNIT_LABELS", "").split(",")):
            name, _, label = item.partition("=")
            s.unit_labels[name.strip()] = label.strip()
        s.backup_dir = os.getenv("BACKUP_DIR", "").strip()
        s.ntfy_url = os.getenv("NTFY_URL", "").strip()
        s.ntfy_topic = os.getenv("NTFY_TOPIC", "").strip()
        s.ntfy_token = os.getenv("NTFY_TOKEN", "").strip()
        return s

    def password(self) -> str | None:
        env = os.getenv("HB710_PASSWORD")
        if env:
            return env
        try:
            import keyring

            for account in (KEYRING_ACCOUNT, self.username, "admin", "user"):
                pw = keyring.get_password(KEYRING_SERVICE, account)
                if pw:
                    return pw
            return None
        except Exception:
            return None
