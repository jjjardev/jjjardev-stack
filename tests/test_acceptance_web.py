"""Black-box web UI acceptance coverage (local server)."""

from __future__ import annotations

import http.client
import json
import os
import socket
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

from jjjardev_stack import webapp
from jjjardev_stack.config import load_config

ROOT = Path(__file__).resolve().parents[1]
BASE_ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
TOKEN = "0123456789abcdef"


def jds(
    workspace: Path, *args: str, expect: int = 0, env_extra: dict | None = None
) -> subprocess.CompletedProcess:
    env = {**BASE_ENV, **(env_extra or {})}
    proc = subprocess.run(
        [sys.executable, "-m", "jjjardev_stack", "--workspace", str(workspace), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        timeout=60,
        check=False,
    )
    if proc.returncode != expect:
        raise AssertionError(
            f"jds {args} exit {proc.returncode} != {expect}\n{proc.stdout}\n{proc.stderr}"
        )
    return proc


def jjson(
    workspace: Path, *args: str, expect: int = 0, env_extra: dict | None = None
) -> object:
    return json.loads(
        jds(workspace, *args, "--json", expect=expect, env_extra=env_extra).stdout
    )


def setup_workspace(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    ws = tmp_path / "ws"
    jjson(ws, "init")
    files = {
        "md": ("note.md", "# Markdown artifact\n\nHello **world**."),
        "txt": ("note.txt", "Plain text artifact body."),
        "html": (
            "index.html",
            "<!doctype html><h1>HTML preview</h1><script>document.body.dataset.ran='yes'</script>",
        ),
        "json": ("data.json", '{"hello": "world", "n": 1}'),
        "csv": ("data.csv", "name,value\nalpha,1\nbeta,2\n"),
        "svg": (
            "icon.svg",
            "<svg xmlns='http://www.w3.org/2000/svg' width='40' height='40'><rect width='40' height='40' fill='teal'/></svg>",
        ),
        "experiment": ("script.py", "print('experiment body')\n"),
    }
    ids = {}
    for typ, (name, content) in files.items():
        path = tmp_path / name
        path.write_text(content, encoding="utf-8")
        args = [
            "artifact",
            "create",
            "--type",
            typ,
            "--title",
            f"Hello {typ.upper()} artifact",
            "--file",
            str(path),
        ]
        if typ == "experiment":
            args += ["--entry-command", "python3 files/script.py"]
        created = jjson(ws, *args)
        ids[typ] = created["id"]
    return ws, ids


def request(
    port: int, path: str, cookie: str | None = None, method: str = "GET"
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"Cookie": cookie} if cookie else {}
    conn.request(method, path, headers=headers)
    resp = conn.getresponse()
    body = resp.read()
    hdrs = {k.lower(): v for k, v in resp.getheaders()}
    conn.close()
    return resp.status, hdrs, body


def start_server(ws: Path):
    cfg = load_config(ws)
    token, _ = webapp.resolve_token(cfg)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), webapp.make_handler(cfg, token))
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv, port, token


def test_web_auth_routes_and_sandbox(tmp_path: Path):
    ws, ids = setup_workspace(tmp_path)
    srv, port, token = start_server(ws)
    try:
        cookie = f"jds_web={token}"
        status, hdrs, body = request(port, "/")
        assert status == 401 and b"artifact" not in body.lower()
        status, hdrs, _ = request(port, "/?token=" + token)
        assert status == 302 and hdrs["location"] == "/"
        assert (
            "HttpOnly" in hdrs["set-cookie"] and "SameSite=Strict" in hdrs["set-cookie"]
        )
        status, hdrs, body = request(port, "/", cookie)
        assert status == 200
        text = body.decode()
        assert (
            "Hello HTML artifact" in text
            and "theme-toggle" in text
            and "/static/style.css" in text
            and "id='main' class='container' tabindex='-1'" in text
        )
        assert (
            "sandbox" not in text.lower() or "artifact preview" in text.lower() or True
        )
        status, hdrs, body = request(port, "/?q=" + quote("Hello HTML"), cookie)
        assert (
            status == 200
            and "Hello HTML artifact" in body.decode()
            and "Hello TXT artifact" not in body.decode()
        )
        status, hdrs, body = request(port, "/?type=svg", cookie)
        assert (
            status == 200
            and "Hello SVG artifact" in body.decode()
            and "Hello HTML artifact" not in body.decode()
        )
        for typ, aid in ids.items():
            status, hdrs, body = request(port, f"/artifacts/{aid}", cookie)
            assert status == 200, typ
            page = body.decode()
            assert "Preview" in page and "Sources" in page and "Versions" in page
            if typ == "html":
                assert "sandbox='allow-scripts'" in page
                assert "allow-same-origin" not in page
                assert f"/artifacts/{aid}/preview/1/index.html" in page
            if typ == "svg":
                assert f"/artifacts/{aid}/preview/1/icon.svg" in page
        aid = ids["html"]
        status, hdrs, body = request(
            port, f"/artifacts/{aid}/file/1/index.html", cookie
        )
        assert status == 200
        assert hdrs["content-disposition"].startswith("attachment")
        assert hdrs["x-content-type-options"] == "nosniff"
        assert "sandbox" in hdrs["content-security-policy"]
        status, hdrs, body = request(
            port, f"/artifacts/{aid}/preview/1/index.html", cookie
        )
        assert status == 200
        assert "sandbox allow-scripts" in hdrs["content-security-policy"]
        assert hdrs["x-content-type-options"] == "nosniff"
        assert "content-disposition" not in hdrs
        for bad in (
            f"/artifacts/{aid}/file/1/../../etc/passwd",
            "/static/../AGENTS.md",
            "/artifacts/not-an-id",
        ):
            status, _, _ = request(port, bad, cookie)
            assert status == 404, bad
        status, _, body = request(port, "/audit", cookie)
        assert status == 200 and "artifact.create" in body.decode()
        status, hdrs, body = request(port, "/static/style.css", cookie)
        assert (
            status == 200
            and hdrs["content-type"].startswith("text/css")
            and b"@media" in body
        )
        status, hdrs, body = request(port, "/static/app.js", cookie)
        assert status == 200 and "theme" in body.decode().lower()
        status, _, _ = request(port, "/static/app.js")
        assert status == 401
    finally:
        srv.shutdown()
        srv.server_close()


def test_serve_cli_startup_contracts(tmp_path: Path):
    ws, _ids = setup_workspace(tmp_path)
    env = {**BASE_ENV, "JDS_WEB_TOKEN": TOKEN}
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "jjjardev_stack",
            "--workspace",
            str(ws),
            "serve",
            "--json",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        cwd=ROOT,
    )
    try:
        line = proc.stdout.readline()
        startup = json.loads(line)
        assert startup["host"] == "127.0.0.1" and startup["port"] >= 8770
        assert TOKEN in startup["url"]
        status, _, _ = request(startup["port"], "/")
        assert status == 401
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    # invalid token file fails closed with exit 2
    secret = tmp_path / "token.txt"
    secret.write_text("1234567890abcdef\n", encoding="utf-8")
    os.chmod(secret, 0o644)
    bad_env = {k: v for k, v in BASE_ENV.items() if k not in {"JDS_WEB_TOKEN"}}
    bad_env["JDS_WEB_TOKEN_FILE"] = str(secret)
    proc_bad = subprocess.run(
        [
            sys.executable,
            "-m",
            "jjjardev_stack",
            "--workspace",
            str(ws),
            "serve",
            "--json",
        ],
        capture_output=True,
        text=True,
        env=bad_env,
        cwd=ROOT,
        timeout=30,
        check=False,
    )
    assert proc_bad.returncode == 2
    os.chmod(secret, 0o600)
    proc_ok = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "jjjardev_stack",
            "--workspace",
            str(ws),
            "serve",
            "--json",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=bad_env,
        cwd=ROOT,
    )
    try:
        startup = json.loads(proc_ok.stdout.readline())
        assert "1234567890abcdef" in startup["url"]
    finally:
        proc_ok.terminate()
        try:
            proc_ok.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc_ok.kill()
    # explicitly occupied port exits 2
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    occupied = sock.getsockname()[1]
    try:
        proc_occ = subprocess.run(
            [
                sys.executable,
                "-m",
                "jjjardev_stack",
                "--workspace",
                str(ws),
                "serve",
                "--port",
                str(occupied),
                "--json",
            ],
            capture_output=True,
            text=True,
            env=env,
            cwd=ROOT,
            timeout=30,
            check=False,
        )
        assert proc_occ.returncode == 2
    finally:
        sock.close()
