import argparse
import os
import signal
from pathlib import Path

from .access import pair_code
from .hub import Hub
from .server import Server


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description="SeeU")
    p.add_argument(
        "--demo",
        action="store_true",
        help="In-memory sandbox, loopback only, no camera",
    )
    p.add_argument("--data", type=Path, default=Path(os.environ.get("SEEU_DATA", "data")))
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8890")))
    p.add_argument("--pair", action="store_true", help="Print a new single-use code")
    p.add_argument("--ttl", type=int, choices=[600, 86400, 172800], default=600)
    p.add_argument("--import-names", type=Path, help="Migrate legacy profiles once and exit")
    args = p.parse_args()
    if not args.demo:
        args.data.mkdir(parents=True, exist_ok=True)
    hub = Hub(args.data, args.demo)
    if args.import_names:
        hub.db.import_profiles(args.import_names)
        print("Imported profiles:", len(hub.db.profiles))
        return
    if args.pair:
        print(pair_code(hub.db, args.ttl))
        return
    with Server(("127.0.0.1" if args.demo else args.host, args.port), hub) as httpd:
        signal.signal(signal.SIGTERM, signal.default_int_handler)
        hub.run()
        print(
            "SeeU",
            httpd.server_address,
            "demo" if args.demo else "camera off",
            flush=True,
        )
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            hub.shutdown()


if __name__ == "__main__":
    main()
