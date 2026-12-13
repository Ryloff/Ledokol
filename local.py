import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
packages = ROOT / ".local" / "packages"
if packages.is_dir():
    sys.path.insert(0, str(packages))
sys.path.insert(0, str(ROOT))

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["setup", "serve", "serve-public", "stop-db"])
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    if args.command in {"serve", "serve-public"}:
        import uvicorn

        public = args.command == "serve-public"
        uvicorn.run("public_iis:create_public_app" if public else "app:app", factory=public,
                    host="127.0.0.1", port=args.port or (8002 if public else 8001))
    elif args.command == "setup":
        from setup_demo import start_database

        start_database()
    else:
        from setup_demo import DATA, run_pg

        run_pg("pg_ctl", "-D", DATA, "-m", "fast", "-w", "stop")
