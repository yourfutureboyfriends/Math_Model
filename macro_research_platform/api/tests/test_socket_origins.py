"""The live socket accepts the Vite dev server wherever it lands (5173 busy → 5174 …), and nothing else new."""
from api import main


def test_vite_dev_ports_are_allowed_and_other_origins_are_not():
    ok = ["http://localhost:5173", "http://localhost:5174", "http://127.0.0.1:5191", "http://localhost:5199"]
    no = ["http://localhost:5200", "http://localhost:51740", "http://evil.example:5174", "https://localhost:5174", "", None]
    assert all(main._socket_origin_allowed(o) for o in ok)
    assert not any(main._socket_origin_allowed(o) for o in no)
    assert all(main._socket_origin_allowed(o) for o in main.FRONTEND_ORIGINS if o)
