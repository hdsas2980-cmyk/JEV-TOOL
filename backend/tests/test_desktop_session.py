import io
import json

import pytest

from jev_workspace.desktop_session import REQUEST_LIMIT, serve


@pytest.fixture
def root(tmp_path):
    (tmp_path / "jev.env").write_text("JEV_STORAGE_ENGINE=sqlite\n", encoding="utf-8")
    return tmp_path


def run(root, text, dispatch):
    output = io.StringIO()
    status = serve(root, io.StringIO(text), output, dispatch=dispatch)
    return status, [json.loads(line) for line in output.getvalue().splitlines()]


def test_repeated_read_and_eof(root):
    calls = []
    def read(path, action):
        calls.append((path, action))
        return {"action": action, "revision": len(calls)}
    status, rows = run(root, ''.join(json.dumps({"id": n, "action": "settings"}) + "\n" for n in range(1, 31)), read)
    assert status == 0 and len(rows) == 30 and all(row["ok"] for row in rows)
    assert all(path == root for path, _ in calls)


@pytest.mark.parametrize("payload", [
    {"id": 1, "action": "save-settings"}, {"id": 1, "action": "auth-reset"},
    {"id": 1, "action": "start"}, {"id": 1, "action": "stop"},
    {"id": 1, "action": "reveal-secret"}, {"id": 1, "action": "data-backup"},
    {"id": 1, "action": "settings", "root": "C:/other"},
    {"id": True, "action": "settings"}, {"id": 0, "action": "settings"},
    {"id": "secret-password", "action": "settings"},
    {"id": 2**40, "action": "settings"}, {"id": 1, "action": []}, [], None,
])
def test_forbidden_or_malformed_never_dispatch(root, payload):
    calls = []
    status, rows = run(root, json.dumps(payload) + "\n", lambda *args: calls.append(args))
    assert status == 0 and not rows[0]["ok"] and not calls
    assert "secret-password" not in json.dumps(rows)


def test_error_is_redacted_and_next_read_recovers(root):
    def read(path, action):
        if action == "data-status":
            raise RuntimeError("PASSWORD=private-value")
        return {"ready": True}
    _, rows = run(root, '{"id":1,"action":"data-status"}\n{"id":2,"action":"settings"}\n', read)
    assert not rows[0]["ok"] and rows[1]["ok"]
    assert "private-value" not in json.dumps(rows)


@pytest.mark.parametrize("text", ['x'*(REQUEST_LIMIT+1)+'\n', '钉'*2000+'\n', '{"id":1,"action":"settings"}'])
def test_oversized_or_truncated_stops_session(root, text):
    calls = []
    status, rows = run(root, text, lambda *args: calls.append(args))
    assert status == 2 and not rows[0]["ok"] and not calls


def test_duplicate_keys_rejected(root):
    calls = []
    _, rows = run(root, '{"id":1,"action":"stop","action":"settings"}\n', lambda *args: calls.append(args))
    assert not rows[0]["ok"] and not calls


def test_large_result_and_non_finite_rejected(root):
    for value in ["x"*(3*1024*1024), float("nan")]:
        _, rows = run(root, '{"id":1,"action":"settings"}\n', lambda *args, value=value: value)
        assert not rows[0]["ok"]


def test_missing_installation_rejected(tmp_path):
    with pytest.raises(ValueError):
        serve(tmp_path, io.StringIO(), io.StringIO())


def test_cli_session_does_not_start_business_service(root, monkeypatch):
    from jev_workspace import cli
    observed = []
    monkeypatch.setattr("jev_workspace.desktop_session.serve", lambda *args: observed.append(args[0]) or 0)
    with pytest.raises(SystemExit) as result:
        cli.main(["--root", str(root), "--desktop-read-session"])
    assert result.value.code == 0 and observed == [root]


@pytest.mark.parametrize("extra", [["--control", "start"], ["--desktop-control", "settings"], ["--port", "8766"]])
def test_cli_session_rejects_mixed_actions(root, extra):
    from jev_workspace import cli
    with pytest.raises(SystemExit) as result:
        cli.main(["--root", str(root), "--desktop-read-session", *extra])
    assert result.value.code == 2
