"""Lancement : depuis le dossier stemviz →  python -m live   (options : --port, --host, --config)"""
from __future__ import annotations

import argparse
import multiprocessing as mp
import shutil
import subprocess
from pathlib import Path

import uvicorn

from .config import LIVE_DIR, LiveConfig


def build_web():
    web = LIVE_DIR / "web"
    dist = web / "dist"
    srcs = list((web / "src").glob("*")) + [web / "overlay.html", web / "admin.html"]
    newest = max(p.stat().st_mtime for p in srcs)
    if dist.exists() and (dist / "overlay.js").exists() and (dist / "overlay.js").stat().st_mtime >= newest:
        return
    node = shutil.which("node")
    if not node:
        if (dist / "overlay.js").exists():
            return
        raise SystemExit("Node.js est nécessaire pour construire l'interface (une seule fois).")
    subprocess.run([node, str(web / "build.mjs")], check=True)


def main():
    ap = argparse.ArgumentParser(description="StemViz LIVE")
    ap.add_argument("--config", type=Path)
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    args = ap.parse_args()
    cfg = LiveConfig(args.config)
    build_web()
    host = args.host or cfg.get("host") or "127.0.0.1"
    port = args.port or int(cfg.get("port") or 8765)
    print(f"\n  StemViz LIVE\n  overlay (OBS, 1080×1920) : http://{host}:{port}/overlay\n"
          f"  admin                    : http://{host}:{port}/admin\n")
    from .server import create_app

    uvicorn.run(create_app(args.config), host=host, port=port, log_level="warning")


if __name__ == "__main__":
    mp.freeze_support()
    main()
