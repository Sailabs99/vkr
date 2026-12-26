"""Локальный запуск собранного сайта из ярлыка Windows."""

import socket
import subprocess
import threading
import time
import webbrowser
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

import uvicorn

HOST = "127.0.0.1"
PORT = 8000
URL = f"http://{HOST}:{PORT}/"
local = build_opener(ProxyHandler({}))


def ready() -> bool:
    try:
        with local.open(URL, timeout=2) as page:
            return "Районы Москвы</title>" in page.read().decode("utf-8")
    except (OSError, UnicodeError):
        return False


def open_when_ready() -> None:
    for _ in range(120):
        if ready():
            webbrowser.open(URL)
            return
        time.sleep(0.5)
    print(f"Проверьте доступность сайта вручную по адресу {URL}")


def main() -> None:
    if ready():
        webbrowser.open(URL)
        return
    with socket.socket() as probe:
        if probe.connect_ex((HOST, PORT)) == 0:
            raise SystemExit(f"Порт {PORT} занят. Проверьте {URL}")

    frontend = Path(__file__).parent / "frontend"
    if not (frontend / "node_modules/.bin/vite.cmd").exists():
        subprocess.run(["npm.cmd", "ci"], cwd=frontend, check=True)
    subprocess.run(["npm.cmd", "run", "build"], cwd=frontend, check=True)
    print(f"Сайт {URL} работает, пока открыто это окно. Для остановки нажмите Ctrl+C.")
    threading.Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run("backend.main:app", host=HOST, port=PORT)


if __name__ == "__main__":
    main()
