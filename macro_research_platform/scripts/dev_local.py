#!/usr/bin/env python3
"""Run the API and UI together from a normal local terminal."""
import argparse
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]


def listener(port):
    result = subprocess.run(['lsof', '-t', '-iTCP:' + str(port), '-sTCP:LISTEN'], capture_output=True, text=True)
    return sorted(set(int(p) for p in result.stdout.split()))


def restart_owned(port):
    for pid in listener(port):
        result = subprocess.run(['lsof', '-a', '-p', str(pid), '-d', 'cwd', '-Fn'], capture_output=True, text=True)
        directories = [line[1:] for line in result.stdout.splitlines() if line.startswith('n')]
        if not any(Path(d) in (ROOT, ROOT / 'frontend') for d in directories):
            raise RuntimeError(f'Port {port} belongs to another project (PID {pid}); leaving it running.')
        os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + 10
    while listener(port) and time.monotonic() < deadline:
        time.sleep(.2)
    if listener(port):
        raise RuntimeError(f'Port {port} is still occupied; close its server terminal first.')


def check_proxy():
    # Preserve configured proxies. Never silently bypass a required network proxy.
    for key in ('HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy', 'ALL_PROXY', 'all_proxy'):
        value = os.environ.get(key)
        if not value:
            continue
        proxy = urlparse(value)
        if proxy.hostname in ('127.0.0.1', 'localhost', '::1'):
            try:
                with socket.create_connection((proxy.hostname, proxy.port or 80), timeout=2):
                    pass
            except OSError:
                raise RuntimeError(f'{key} points to an unavailable local proxy. Run this script from a fresh Mac Terminal, or restore your configured proxy. No proxy settings were changed.') from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--restart', action='store_true', help='Replace only this project\'s listeners on ports 8000 and 5173')
    args = parser.parse_args()
    check_proxy()
    python = next((p for p in (ROOT / '.venv/bin/python', ROOT.parent / '.venv/bin/python') if p.exists()), None)
    node = shutil.which('node')
    if not python or not node or not (ROOT / 'frontend/node_modules/vite/bin/vite.js').exists():
        raise RuntimeError('Install the project Python environment and frontend dependencies before starting.')
    for port in (8000, 5173):
        if args.restart:
            restart_owned(port)
        elif listener(port):
            raise RuntimeError(f'Port {port} is occupied. Use --restart to replace this project\'s existing servers.')
    logs = ROOT / 'logs'
    logs.mkdir(exist_ok=True)
    children = []
    handles = []
    try:
        api_log = open(logs / 'dev-api.log', 'ab', buffering=0)
        handles.append(api_log)
        env = {**os.environ, 'RUNTIME_API_PORT': '8000'}
        api = subprocess.Popen([str(python), '-m', 'uvicorn', 'api.main:socket_app', '--host', '127.0.0.1', '--port', '8000'], cwd=ROOT, env=env, stdout=api_log, stderr=api_log)
        children.append(api)
        local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.monotonic() + 120
        while True:
            if api.poll() is not None:
                raise RuntimeError('API startup failed. See logs/dev-api.log.')
            try:
                with local.open('http://127.0.0.1:8000/api/health', timeout=2) as response:
                    if response.status == 200:
                        break
            except OSError:
                pass
            if time.monotonic() > deadline:
                raise RuntimeError('API startup timed out. See logs/dev-api.log.')
            time.sleep(.5)
        ui_log = open(logs / 'dev-ui.log', 'ab', buffering=0)
        handles.append(ui_log)
        children.append(subprocess.Popen([node, 'node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '5173', '--strictPort'], cwd=ROOT / 'frontend', env={**os.environ, 'VITE_API_HOST': '127.0.0.1', 'VITE_API_PORT': '8000'}, stdout=ui_log, stderr=ui_log))
        print('Opening http://localhost:5173/ — leave this terminal open. Ctrl+C stops both services '
              '(the API stops its ML job supervisor and releases running jobs for recovery on the next start).', flush=True)
        if sys.platform == 'darwin':
            subprocess.run(['open', 'http://localhost:5173/'], check=False)
        while all(child.poll() is None for child in children):
            time.sleep(1)
        raise RuntimeError('A service stopped. See logs/dev-api.log and logs/dev-ui.log.')
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
        for handle in handles:
            handle.close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
