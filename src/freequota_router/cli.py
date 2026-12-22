"""Command line entry point: `freequota-router serve|status|ask`."""

from __future__ import annotations

import argparse
import json
import os
import sys

from .router import Provider, QuotaRouter, RouterError, default_providers
from .server import serve


def load_providers(config_path: str | None) -> list[Provider]:
    if not config_path:
        return [p for p in default_providers() if p.base_url]
    with open(config_path, "r", encoding="utf-8") as handle:
        raw = json.load(handle)
    providers = []
    for entry in raw.get("providers", []):
        providers.append(
            Provider(
                name=entry["name"],
                base_url=entry["base_url"],
                model=entry["model"],
                api_key_env=entry.get("api_key_env", ""),
                extra_headers=entry.get("extra_headers", {}),
                cooldown_seconds=float(entry.get("cooldown_seconds", 60)),
            )
        )
    if not providers:
        raise SystemExit(f"no providers found in {config_path}")
    return providers


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="freequota-router")
    parser.add_argument("--config", help="JSON config file (see examples/)")
    sub = parser.add_subparsers(dest="command", required=True)

    serve_parser = sub.add_parser("serve", help="run the local endpoint")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8787)

    sub.add_parser("status", help="show which providers are configured")

    ask_parser = sub.add_parser("ask", help="send one prompt through the router")
    ask_parser.add_argument("prompt")

    args = parser.parse_args(argv)
    router = QuotaRouter(load_providers(args.config))

    if args.command == "serve":
        serve(router, host=args.host, port=args.port)
        return 0
    if args.command == "status":
        for row in router.status():
            mark = "ready" if row["configured"] else "no key"
            print(f"{row['name']:<12} {mark:<7} {row['model']}")
        return 0
    if args.command == "ask":
        try:
            result = router.chat([{"role": "user", "content": args.prompt}])
        except RouterError as exc:
            print(f"error: {exc}", file=sys.stderr)
            print(json.dumps(exc.attempts, indent=2), file=sys.stderr)
            return 1
        print(result["choices"][0]["message"]["content"])
        print(f"\n[served by {result['_router']['provider']}]", file=sys.stderr)
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
