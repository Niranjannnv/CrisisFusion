"""The double-click files. Only Windows can run them, so their parts are tested here."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from conftest import ROOT

spec = importlib.util.spec_from_file_location("launch", ROOT / "windows" / "launch.py")
launch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launch)


@pytest.fixture(autouse=True)
def not_running(monkeypatch):
    monkeypatch.setattr(launch, "page_answers", lambda: False)


def test_missing_docker_says_where_to_get_it(monkeypatch):
    monkeypatch.setattr(launch.shutil, "which", lambda _: None)
    with pytest.raises(launch.Problem, match="not installed"):
        launch.start()


def test_sleeping_docker_says_to_open_it(monkeypatch):
    monkeypatch.setattr(launch.shutil, "which", lambda _: "docker")
    monkeypatch.setattr(launch.subprocess, "run", lambda *_, **__: SimpleNamespace(returncode=1))
    with pytest.raises(launch.Problem, match="Open Docker Desktop"):
        launch.start()


def test_settings_are_made_once_and_never_replaced(monkeypatch, tmp_path):
    monkeypatch.setattr(launch, "ROOT", tmp_path)
    (tmp_path / ".env.example").write_text((ROOT / ".env.example").read_text(encoding="utf-8"))
    launch.make_settings()
    made = (tmp_path / ".env").read_text()
    password = re.search(r"^POSTGRES_PASSWORD=(\w+)$", made, re.M)[1]
    assert "change-me" not in made and f":{password}@localhost" in made
    launch.make_settings()
    assert (tmp_path / ".env").read_text() == made


def test_a_demo_that_fails_to_start_is_reported(monkeypatch):
    with pytest.raises(launch.Problem, match="could not start"):
        launch.watch(SimpleNamespace(poll=lambda: 1))


@pytest.mark.parametrize("name, action", [("Start demo.bat", "start"), ("Stop demo.bat", "stop")])
def test_the_windows_files(name, action):
    text = (ROOT / name).read_text(encoding="ascii")  # other letters can show up wrong
    assert f"windows\\launch.py {action}" in text and "pause" in text
    # Brackets in a message would end the block early.
    assert not [x for x in text.splitlines() if x.strip().startswith("echo ") and re.search("[()]", x)]
    # Windows needs its own line endings in these files.
    rule = subprocess.run(
        ["git", "check-attr", "eol", name], cwd=ROOT, capture_output=True, text=True
    )
    assert rule.stdout.strip().endswith("eol: crlf")


def test_the_online_copy_shows_its_own_address(monkeypatch, capsys):
    opened = []
    monkeypatch.setattr(launch.webbrowser, "open", opened.append)
    launch.show_page()
    assert opened == [launch.PAGE]
    monkeypatch.setenv("CODESPACE_NAME", "quiet-boat")
    monkeypatch.setenv("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev")
    launch.show_page()
    assert "https://quiet-boat-8010.app.github.dev" in capsys.readouterr().out
    assert len(opened) == 1  # GitHub opens the page there


def test_the_online_copy_starts_the_same_program():
    settings = (ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8")
    settings = json.loads(re.sub(r"^\s*//.*$", "", settings, flags=re.M))
    assert settings["postAttachCommand"] == "bash .devcontainer/start.sh"
    assert list(settings["portsAttributes"]) == [launch.PAGE.rsplit(":", 1)[1]]
    script = (ROOT / ".devcontainer" / "start.sh").read_text(encoding="utf-8")
    assert "windows/launch.py start" in script


@pytest.mark.skipif(sys.platform != "linux", reason="the online copy runs on Linux")
def test_ctrl_c_in_the_terminal_does_not_stop_the_online_start(tmp_path):
    """The editor presses Ctrl+C when it notices .venv. It did that in the first real run."""
    import pty

    (tmp_path / ".devcontainer").mkdir()
    shutil.copy(ROOT / ".devcontainer" / "start.sh", tmp_path / ".devcontainer")
    for name, script in [
        (".venv/bin/python", "echo Installing; sleep 2; echo Ready"),
        ("bin/docker", "exit 0"),
        ("bin/git", "exit 0"),
    ]:
        program = tmp_path / name
        program.parent.mkdir(parents=True, exist_ok=True)
        program.write_text(f"#!/bin/bash\n{script}\n")
        program.chmod(0o755)
    env = os.environ | {"TMPDIR": str(tmp_path), "PATH": f"{tmp_path}/bin:{os.environ['PATH']}"}
    process, terminal = pty.fork()
    if process == 0:
        os.chdir(tmp_path)
        os.execvpe("bash", ["bash", ".devcontainer/start.sh"], env)
    seen, give_up = b"", time.monotonic() + 15
    while b"start it again" not in seen and time.monotonic() < give_up:
        try:
            new = os.read(terminal, 4096)
        except OSError:  # the program has ended
            break
        if b"Installing" in new:
            os.write(terminal, b"\x03 source .venv/bin/activate\n")
        seen += new
    os.close(terminal)
    os.waitpid(process, 0)
    assert b"Ready" in seen
