"""Open Casares News from a source checkout or the portable demo."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import webbrowser

ROOT = Path(__file__).resolve().parents[1]


class AppHandler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".mjs": "text/javascript"}

    def log_message(self, *_args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if sys.version_info < (3, 12):
        parser.error("Se necesita Python 3.12 o posterior.")
    site = ROOT
    if (ROOT / "edition.py").is_file():
        result = subprocess.run([sys.executable, str(ROOT / "edition.py"), "build"], cwd=ROOT, check=False)
        if result.returncode:
            return result.returncode
        site = ROOT / "dist"
    if not (site / "index.html").is_file() or not (site / "news.json").is_file():
        parser.error("Descomprimí todo el ZIP antes de abrir Casares News.")
    handler = partial(AppHandler, directory=site)
    for port in [args.port] if args.port is not None else range(8000, 8011):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), handler)
            break
        except OSError:
            continue
    else:
        parser.error("Puerto local ocupado. Probá con --port 8080.")
    with server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Casares News está disponible en {url}", flush=True)
        print("Cerrá esta ventana o presioná Ctrl+C para detener el servidor.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
