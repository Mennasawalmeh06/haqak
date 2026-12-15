"""Start HAQAK:  python run.py   then open http://127.0.0.1:8000"""
import argparse
import socket
import threading
import time
import webbrowser

import uvicorn


def _open_when_ready(host: str, port: int, url: str, timeout: float = 180.0) -> None:
    """Open the browser only once the server accepts connections (first start can be slow)."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            with socket.create_connection((host, port), timeout=1):
                webbrowser.open(url)
                return
        except OSError:
            time.sleep(0.5)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Run the HAQAK web app")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    url = f"http://{a.host}:{a.port}"
    print(f"\n  HAQAK is starting at {url}  (Ctrl+C to stop)\n")
    if not a.no_browser:
        threading.Thread(target=_open_when_ready, args=(a.host, a.port, url), daemon=True).start()
    uvicorn.run("haqak.api:app", host=a.host, port=a.port, log_level="info")
