"""Tests for trusted forwarded-IP and X-Forwarded-Proto handling over an explicit UDS boundary."""

from __future__ import annotations

import asyncio
import json

import httpx
from starlette.requests import Request

import database
import main as main_module
from security import extract_client_ip, is_trusted_proxy_request
from tests.conftest import create_tenant_with_users


def _make_req(server=("127.0.0.1", 8000), headers=(), client=("198.51.100.8", 1234)):
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers],
            "server": server,
            "client": client,
        }
    )


def _uds_app(socket_path: str):
    """Wrap the ASGI app so requests appear on the configured UDS (uvicorn sets server=(path, None), client=None)."""
    async def wrapper(scope, receive, send):
        patched = dict(scope)
        patched["server"] = (socket_path, None)
        patched["client"] = None
        await main_module.app(patched, receive, send)
    return wrapper


def test_direct_tcp_never_trusts_forged_headers(monkeypatch):
    monkeypatch.setenv("NEXUS_TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("NEXUS_TRUSTED_PROXY_SOCKET_PATH", "/run/nexusos/backend.sock")
    req = _make_req(
        headers=(
            ("CF-Connecting-IP", "203.0.113.9"),
            ("X-Forwarded-For", "203.0.113.10"),
            ("X-Real-IP", "203.0.113.11"),
        )
    )
    assert is_trusted_proxy_request(req) is False
    assert extract_client_ip(req) == "198.51.100.8"


def test_tcp_with_non_none_port_or_relative_socket_path_rejected(monkeypatch):
    monkeypatch.setenv("NEXUS_TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("NEXUS_TRUSTED_PROXY_SOCKET_PATH", "/run/nexusos/backend.sock")
    fake_tcp = _make_req(server=("/run/nexusos/backend.sock", 8000), headers=(("CF-Connecting-IP", "203.0.113.9"),))
    assert is_trusted_proxy_request(fake_tcp) is False
    assert extract_client_ip(fake_tcp) == "198.51.100.8"

    monkeypatch.setenv("NEXUS_TRUSTED_PROXY_SOCKET_PATH", "relative.sock")
    rel_uds = _make_req(server=("relative.sock", None), headers=(("CF-Connecting-IP", "203.0.113.9"),))
    assert is_trusted_proxy_request(rel_uds) is False
    assert extract_client_ip(rel_uds) == "198.51.100.8"


def test_uds_accepts_single_valid_cf_connecting_ip_and_ignores_forged_xff(monkeypatch):
    monkeypatch.setenv("NEXUS_TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("NEXUS_TRUSTED_PROXY_SOCKET_PATH", "/run/nexusos/backend.sock")
    uds = ("/run/nexusos/backend.sock", None)

    v4 = _make_req(
        uds,
        headers=(
            ("X-Forwarded-For", "198.51.100.99, 203.0.113.9"),
            ("X-Real-IP", "198.51.100.77"),
            ("CF-Connecting-IP", "203.0.113.9"),
        ),
        client=None,
    )
    assert extract_client_ip(v4) == "203.0.113.9"

    v6 = _make_req(uds, headers=(("CF-Connecting-IP", "2001:0db8:0000::1"),), client=None)
    assert extract_client_ip(v6) == "2001:db8::1"

    missing_cf = _make_req(
        uds,
        headers=(("X-Forwarded-For", "203.0.113.10"), ("X-Real-IP", "203.0.113.11")),
        client=None,
    )
    assert extract_client_ip(missing_cf) is None


def test_uds_rejects_invalid_duplicate_and_comma_list_cf_headers(monkeypatch):
    monkeypatch.setenv("NEXUS_TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("NEXUS_TRUSTED_PROXY_SOCKET_PATH", "/run/nexusos/backend.sock")
    uds = ("/run/nexusos/backend.sock", None)

    assert extract_client_ip(_make_req(uds, (("CF-Connecting-IP", "not-an-ip"),), client=None)) is None
    assert extract_client_ip(_make_req(uds, (("CF-Connecting-IP", "203.0.113.1"), ("CF-Connecting-IP", "203.0.113.2")), client=None)) is None
    assert extract_client_ip(_make_req(uds, (("CF-Connecting-IP", "203.0.113.1, 203.0.113.2"),), client=None)) is None


def test_uds_requires_explicit_opt_in_flag(monkeypatch):
    monkeypatch.delenv("NEXUS_TRUST_PROXY_HEADERS", raising=False)
    monkeypatch.setenv("NEXUS_TRUSTED_PROXY_SOCKET_PATH", "/run/nexusos/backend.sock")
    req = _make_req(("/run/nexusos/backend.sock", None), (("CF-Connecting-IP", "203.0.113.9"),))
    assert is_trusted_proxy_request(req) is False
    assert extract_client_ip(req) == "198.51.100.8"


def test_https_redirect_trusts_only_single_x_forwarded_proto_on_uds(monkeypatch, temp_db_path):
    monkeypatch.setenv("NEXUS_ENFORCE_HTTPS", "true")
    monkeypatch.setenv("NEXUS_TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("NEXUS_TRUSTED_PROXY_SOCKET_PATH", "/run/nexusos/backend.sock")

    async def _run():
        transport = httpx.ASGITransport(app=_uds_app("/run/nexusos/backend.sock"))
        async with httpx.AsyncClient(transport=transport, base_url="http://nexus.example.test") as ac:
            ok = await ac.get("/api/status", headers={"X-Forwarded-Proto": "https"}, follow_redirects=False)
            assert ok.status_code == 200

            comma = await ac.get("/api/status", headers={"X-Forwarded-Proto": "https, http"}, follow_redirects=False)
            assert comma.status_code == 301

            dup = await ac.get(
                "/api/status",
                headers=[("X-Forwarded-Proto", "https"), ("X-Forwarded-Proto", "https")],
                follow_redirects=False,
            )
            assert dup.status_code == 301

            plain = await ac.get("/api/status", headers={"X-Forwarded-Proto": "http"}, follow_redirects=False)
            assert plain.status_code == 301

    asyncio.run(_run())


def test_uds_login_and_audit_log_record_cf_connecting_ip_not_forged_xff(monkeypatch, db_session):
    monkeypatch.setenv("NEXUS_ENFORCE_HTTPS", "true")
    monkeypatch.setenv("NEXUS_TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("NEXUS_TRUSTED_PROXY_SOCKET_PATH", "/run/nexusos/backend.sock")
    _, users, password = create_tenant_with_users(db_session, "CF Tunnel Dummy 3PL", "cftunnel")
    owner = users["owner"]

    async def _run():
        transport = httpx.ASGITransport(app=_uds_app("/run/nexusos/backend.sock"))
        async with httpx.AsyncClient(transport=transport, base_url="http://nexus.example.test") as ac:
            login = await ac.post(
                "/api/auth/login",
                json={"email": owner.email, "password": password, "device_label": "CF-Tunnel-Test"},
                headers={
                    "X-Forwarded-Proto": "https",
                    "X-Forwarded-For": "198.51.100.99, 203.0.113.44",
                    "X-Real-IP": "198.51.100.88",
                    "CF-Connecting-IP": "203.0.113.44",
                },
            )
            assert login.status_code == 200, login.text
            token = login.json()["token"]
            sess_id = login.json()["session_id"]

            trucks = await ac.get(
                "/api/trucks",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-Forwarded-Proto": "https",
                    "X-Forwarded-For": "198.51.100.77, 2001:db8::44",
                    "CF-Connecting-IP": "2001:0db8::44",
                },
            )
            assert trucks.status_code == 200, trucks.text
            return sess_id

    sess_id = asyncio.run(_run())
    db_session.expire_all()
    sess = db_session.query(database.UserSession).filter(database.UserSession.id == sess_id).one()
    assert sess.last_ip == "2001:db8::44"

    login_log = (
        db_session.query(database.AuditLog)
        .filter(database.AuditLog.tenant_id == owner.tenant_id, database.AuditLog.action == "USER_LOGIN")
        .order_by(database.AuditLog.seq.desc())
        .first()
    )
    assert login_log is not None
    assert json.loads(login_log.details_json)["client_ip"] == "203.0.113.44"

    view_log = (
        db_session.query(database.AuditLog)
        .filter(database.AuditLog.tenant_id == owner.tenant_id, database.AuditLog.action == "TRUCKS_VIEWED")
        .order_by(database.AuditLog.seq.desc())
        .first()
    )
    assert view_log is not None
    assert json.loads(view_log.details_json)["client_ip"] == "2001:db8::44"
