"""Gate Item 4 tests: HTTPS 301 enforcement, security headers, env secrets, and git repo hygiene."""
from __future__ import annotations

from pathlib import Path
import subprocess

from fastapi.testclient import TestClient

from main import app

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_security_headers_attached_to_responses(client):
    resp = client.get("/api/status")
    assert resp.status_code == 200
    assert "max-age=31536000" in resp.headers.get("strict-transport-security", "")
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.headers.get("x-frame-options") == "DENY"
    assert resp.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert "default-src 'none'" in resp.headers.get("content-security-policy", "")
    assert resp.headers.get("cache-control") == "no-store"


def test_https_enforcement_redirects_http_with_301(monkeypatch, temp_db_path):
    monkeypatch.setenv("NEXUS_ENFORCE_HTTPS", "true")
    monkeypatch.setenv("NEXUS_TRUST_PROXY_HEADERS", "true")

    with TestClient(app, base_url="http://nexus.example.test") as http_client:
        resp = http_client.get("/api/status", follow_redirects=False)
        assert resp.status_code == 301
        assert resp.headers["location"].startswith("https://nexus.example.test/api/status")

        # A direct TCP caller cannot spoof HTTPS with a forwarded header.
        forged = http_client.get("/api/status", headers={"X-Forwarded-Proto": "https"}, follow_redirects=False)
        assert forged.status_code == 301


def test_git_repository_has_no_venv_db_env_or_hardcoded_credentials():
    """Verify git index contains no venv, SQLite DBs, .env secrets, or legacy credentials."""
    tracked = subprocess.run(
        ["git", "ls-files"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()

    forbidden = [
        f
        for f in tracked
        if (
            f.startswith("backend/venv/")
            or "/venv/" in f
            or "/.venv/" in f
            or f.endswith((".db", ".sqlite", ".sqlite3", ".pem", ".key"))
            or f in {".env", "backend/.env", "frontend/.env", "frontend/.env.local"}
        )
    ]
    assert not forbidden, f"Forbidden files tracked in git: {forbidden[:10]}"

    legacy_email = "admin@" + "nexus.os"
    legacy_pass = "password" + "123"
    for rel in tracked:
        p = REPO_ROOT / rel
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        assert legacy_email not in text, f"Legacy hardcoded email found in {rel}"
        assert legacy_pass not in text, f"Legacy hardcoded password found in {rel}"
