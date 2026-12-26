"""One command runner that works the same on Windows, macOS and Linux.

    python run.py setup       create .venv and install packages (first time only)
    python run.py dashboard   start the dashboard at http://localhost:8501
    python run.py stop        stop a dashboard that is still running
    python run.py all         rebuild data, answers, analyses, PDF, then run tests
    python run.py test        run the tests only

On macOS/Linux use `python3` instead of `python` if `python` is not found.
Uses only the standard library, so it runs before anything is installed.
"""
import os
import signal
import subprocess
import sys
import threading
import venv
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
WIN = os.name == "nt"
PY = VENV / ("Scripts/python.exe" if WIN else "bin/python")
PORT = "8501"
# UTF-8 everywhere: the reports contain the rupee sign, which the default
# Windows code page cannot print or write.
ENV = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")


def sh(*args):
    print(">", " ".join(str(a) for a in args), flush=True)
    subprocess.run([str(a) for a in args], cwd=ROOT, env=ENV, check=True)


def need_venv():
    if not PY.exists():
        sys.exit("No .venv found. Run this first:  python run.py setup")


def setup():
    if sys.version_info < (3, 9):
        sys.exit("Python 3.9 or newer is required. You have " + sys.version.split()[0])
    if not PY.exists():
        print("Creating .venv ...", flush=True)
        venv.EnvBuilder(with_pip=True).create(VENV)
    sh(PY, "-m", "pip", "install", "--quiet", "--upgrade", "pip")
    sh(PY, "-m", "pip", "install", "--quiet", "-r", "requirements-dev.txt")
    print("\nSetup done. Next:  python run.py dashboard")


def build_all():
    need_venv()
    for script in ("pipeline", "unit_economics", "experiment", "bonus", "figures", "build_report"):
        sh(PY, f"src/{script}.py")
    test()


def test():
    need_venv()
    sh(PY, "-m", "pytest", "-q")


def dashboard():
    need_venv()
    url = f"http://localhost:{PORT}"
    print(f"Starting the dashboard at {url}  (press Ctrl+C here to stop)", flush=True)
    threading.Timer(4, webbrowser.open, [url]).start()   # open the browser once the server is up
    try:
        sh(PY, "-m", "streamlit", "run", "app/dashboard.py", "--server.port", PORT)
    except KeyboardInterrupt:
        print("\nDashboard stopped.")


def pids_on_port():
    if WIN:
        out = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True).stdout
        return sorted({line.split()[-1] for line in out.splitlines()
                       if f":{PORT} " in line and "LISTENING" in line})
    out = subprocess.run(["lsof", "-ti", f"tcp:{PORT}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
    return sorted(set(out.split()))


def stop():
    pids = pids_on_port()
    if not pids:
        print(f"Nothing is running on port {PORT}.")
        return
    for pid in pids:
        if WIN:
            subprocess.run(["taskkill", "/PID", pid, "/F", "/T"], check=False)
        else:
            os.kill(int(pid), signal.SIGTERM)
    print(f"Stopped the dashboard on port {PORT}.")


COMMANDS = {"setup": setup, "dashboard": dashboard, "stop": stop, "all": build_all, "test": test}

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd not in COMMANDS:
        sys.exit(__doc__)
    try:
        COMMANDS[cmd]()
    except subprocess.CalledProcessError as err:
        sys.exit(f"\nStep failed (exit code {err.returncode}). See the message above.")
