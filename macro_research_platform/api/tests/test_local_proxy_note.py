"""A dead local system proxy is named as the cause of a failed feed probe (api/health_sources.py)."""
import socket
import urllib.request

from api import health_sources as H


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_a_refusing_local_proxy_is_named(monkeypatch):
    port = _free_port()                                            # nothing listens there
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": f"http://127.0.0.1:{port}"})
    note = H.local_proxy_problem()
    assert note and f"127.0.0.1:{port}" in note and "proxy/VPN app" in note
    out = H._with_proxy_note({"status": "down", "detail": "Max retries exceeded"})
    assert out["cause"] == "local_proxy" and out["detail"].startswith("this Mac's network proxy") and "Max retries" in out["detail"]


def test_no_note_without_a_local_proxy_or_when_it_answers(monkeypatch):
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {})
    assert H.local_proxy_problem() is None
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": f"http://127.0.0.1:{srv.getsockname()[1]}"})
    try:
        assert H.local_proxy_problem() is None
        assert H._with_proxy_note({"status": "live", "detail": "ok"}) == {"status": "live", "detail": "ok"}
    finally:
        srv.close()
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "http://proxy.corp.example:8080"})
    assert H.local_proxy_problem() is None                          # only a local proxy is checked
