"""Command line entry point: python -m piwebapi_sim / piwebapi-sim."""
from __future__ import annotations

import argparse
import socket
from pathlib import Path

from .app import create_app
from .certs import generate_self_signed
from .config import load_settings


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="piwebapi-sim", description="AVEVA PI Web API simulator")
    p.add_argument("--host", default="0.0.0.0", help="bind address (default 0.0.0.0)")
    p.add_argument("--port", type=int, default=8445, help="port (default 8445)")
    p.add_argument("--config", default="config.yaml", help="config file (default config.yaml)")
    p.add_argument("--ssl-cert", help="PEM certificate file for HTTPS")
    p.add_argument("--ssl-key", help="PEM private key file for HTTPS")
    p.add_argument("--gen-cert", action="store_true",
                   help="create data/cert.pem + data/key.pem (self-signed) if missing and serve HTTPS")
    return p


def main(argv: list[str] | None = None, run=None) -> None:
    args = build_parser().parse_args(argv)
    if run is None:
        import uvicorn
        run = uvicorn.run
    settings = load_settings(args.config)
    kwargs = {"host": args.host, "port": args.port}
    cert, key = args.ssl_cert, args.ssl_key
    if args.gen_cert and not cert:
        cert, key = "data/cert.pem", "data/key.pem"
        if not Path(cert).exists() or not Path(key).exists():
            generate_self_signed(cert, key, ["localhost", "127.0.0.1", socket.gethostname()])
    if cert:
        if not key:
            raise SystemExit("--ssl-key is required with --ssl-cert")
        kwargs.update(ssl_certfile=str(cert), ssl_keyfile=str(key))
    scheme = "https" if cert else "http"
    print(f"PI Web API Simulator: {scheme}://{args.host}:{args.port}/piwebapi  (docs: /docs)")
    run(create_app(settings), **kwargs)


if __name__ == "__main__":
    main()
