"""Starts and stops the demo for "Start demo.bat" and "Stop demo.bat".

The online copy on GitHub Codespaces uses it too, through .devcontainer/start.sh.

It uses only what comes with Python, because it installs everything else.
"""

import hashlib
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = "http://127.0.0.1:8010"
STOP_FILE = ROOT / ".stop-demo"  # its arrival tells the running demo to stop
LONGEST_START = 180  # seconds


class Problem(Exception):
    """Something the person can fix. The text says how."""


def say(text):
    print(f"\n{text}", flush=True)


def run(*command, failed):
    if subprocess.run(command, cwd=ROOT).returncode:
        raise Problem(f"{failed}\nThe lines above say what went wrong.")


def page_answers():
    # Ask this computer directly, even if the internet goes through a proxy.
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with direct.open(f"{PAGE}/api/state", timeout=5) as answer:
            return answer.status == 200
    except OSError:
        return False


def online_page():
    """The dashboard's web address on GitHub Codespaces, or None on your own computer."""
    name = os.environ.get("CODESPACE_NAME")
    domain = os.environ.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN")
    return f"https://{name}-8010.{domain}" if name and domain else None


def show_page():
    if page := online_page():
        say(f"Ready. If no page opens, hold Ctrl and click this link:\n{page}")
        say("Keep this tab open. To stop, use Stop codespace at https://github.com/codespaces")
        return
    say(f"Ready. If no page opens, type {PAGE} into your browser.")
    say("Keep this window open. To stop, double-click 'Stop demo'.")
    webbrowser.open(PAGE)


def check_docker():
    if not shutil.which("docker"):
        raise Problem(
            "Docker Desktop is not installed.\n"
            "1. Get it from https://docs.docker.com/desktop/setup/install/windows-install/\n"
            "2. Install it, restart the computer if it asks, and open it once.\n"
            "3. Double-click 'Start demo' again."
        )
    asked = subprocess.run(["docker", "version"], capture_output=True)
    if asked.returncode and online_page():
        raise Problem("Docker did not start on this online computer. Stop it and open it again.")
    if asked.returncode:
        raise Problem(
            "Docker Desktop is not running yet.\n"
            "1. Open Docker Desktop from the Start menu.\n"
            "2. Wait until it says 'Engine running'. This can take a minute or two.\n"
            "3. Double-click 'Start demo' again."
        )


def make_settings():
    """Create .env with a new password. An existing file is never touched."""
    settings = ROOT / ".env"
    if not settings.exists():
        example = (ROOT / ".env.example").read_text(encoding="utf-8")
        text = example.replace("change-me", secrets.token_hex(12))
        settings.write_text(text, encoding="utf-8")


def install_packages():
    """Install what requirements.txt lists, unless that was done already."""
    wanted = ROOT / "requirements.txt"
    done = Path(sys.prefix) / "installed-requirements.txt"
    code = hashlib.sha256(wanted.read_bytes()).hexdigest()
    if done.exists() and done.read_text(encoding="utf-8") == code:
        return
    say("Installing Python packages. The first time takes a few minutes.")
    pip = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    run(*pip, "-r", str(wanted), failed="The Python packages could not be installed.")
    done.write_text(code, encoding="utf-8")


def start():
    if page_answers():
        say("The demo is already running.")
        show_page()
        return
    check_docker()
    make_settings()
    install_packages()
    say("Starting the database and queue. The first time takes several minutes.")
    run(
        *("docker", "compose", "up", "-d", "--build", "--wait"),
        failed="The database and queue could not start.",
    )
    STOP_FILE.unlink(missing_ok=True)
    demo = subprocess.Popen([sys.executable, "-m", "planner.demo"], cwd=ROOT)
    try:
        watch(demo)
    except KeyboardInterrupt:
        pass
    finally:
        if demo.poll() is None:
            demo.terminate()
        demo.wait()
        STOP_FILE.unlink(missing_ok=True)
    say("The demo has stopped. Your decisions are saved.")


def watch(demo):
    """Open the page when it is ready, then wait until the demo should stop."""
    give_up = time.monotonic() + LONGEST_START
    while not page_answers():
        if demo.poll() is not None:
            raise Problem("The demo could not start. The lines above say what went wrong.")
        if STOP_FILE.exists():
            return
        if time.monotonic() > give_up:
            raise Problem("The demo is taking too long to start. Close this window and try again.")
        time.sleep(0.5)
    show_page()
    while demo.poll() is None and not STOP_FILE.exists():
        time.sleep(0.5)


def stop():
    if page_answers():
        STOP_FILE.touch()
        for _ in range(40):
            if not page_answers():
                break
            time.sleep(0.5)
        else:
            STOP_FILE.unlink(missing_ok=True)
            raise Problem("The demo did not stop. Close its window instead.")
    if shutil.which("docker") and not subprocess.run(
        ["docker", "version"], capture_output=True
    ).returncode:
        run("docker", "compose", "stop", failed="The database and queue could not be stopped.")
    say("Everything has stopped. Your decisions are saved.")


def main():
    try:
        {"start": start, "stop": stop}[sys.argv[1]]()
    except Problem as problem:
        say(str(problem))
        sys.exit(1)


if __name__ == "__main__":
    main()
