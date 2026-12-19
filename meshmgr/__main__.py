"""Command line: serve | pair | set-password | probe."""
from __future__ import annotations

import argparse
import getpass
import json
import logging
import sys

from .config import KEYRING_ACCOUNT, KEYRING_SERVICE, Settings


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="meshmgr", description="On-premise monitor for a TP-Link HB710 mesh")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="run the collector and dashboard")
    sub.add_parser("pair", help="print a one-time code for pairing a phone (the server must be running here)")
    sub.add_parser("set-password", help="save the router admin password in the OS credential store")
    pr = sub.add_parser("probe", help="log in once, read every object, print the raw and parsed result")
    pr.add_argument("--raw", action="store_true", help="print raw router objects too")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    s = Settings.from_env()

    if a.cmd == "set-password":
        import keyring

        pw = getpass.getpass(f"Router admin password at {s.router_url}: ")
        if not pw:
            print("nothing saved")
            return 1
        keyring.set_password(KEYRING_SERVICE, KEYRING_ACCOUNT, pw)
        print(f"saved in the OS credential store (service '{KEYRING_SERVICE}')")
        return 0

    if a.cmd == "pair":
        import urllib.request

        try:
            req = urllib.request.Request(f"http://127.0.0.1:{s.port}/api/pair/code", method="POST")
            with urllib.request.urlopen(req, timeout=10) as r:
                print(f"Pairing code: {json.load(r)['code']}  (works once, for 10 minutes)")
        except OSError as e:
            print(f"no answer from the server on port {s.port}: {e}", file=sys.stderr)
            return 1
        return 0

    if a.cmd == "probe":
        from .parse import OBJECTS, normalise
        from .router import HB710

        pw = s.password()
        if not pw:
            print("no password saved: run `python -m meshmgr set-password` first", file=sys.stderr)
            return 1
        r = HB710(s.router_url, s.username, pw, s.verify_tls)
        r.login()
        try:
            raw = r.read_many(OBJECTS)
        finally:
            r.logout()
        if a.raw:
            print(json.dumps(raw, indent=2))
        print(json.dumps(normalise(raw), indent=2))
        return 0

    if a.cmd == "serve":
        import uvicorn

        from .web import create_app

        print(f"Dashboard: http://{s.bind}:{s.port}/  (router {s.router_url}, every {s.poll_seconds}s)")
        uvicorn.run(create_app(s), host=s.bind, port=s.port, log_level="warning")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
