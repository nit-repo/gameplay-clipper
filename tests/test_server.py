import json
from fastapi.testclient import TestClient


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("CLIPPER_TOKEN", "tok"); monkeypatch.setenv("CLIPPER_OUT", str(tmp_path))
    import importlib, server.app as app
    importlib.reload(app)
    return TestClient(app.app), app


def test_auth_and_validation(monkeypatch, tmp_path):
    c, _ = _client(monkeypatch, tmp_path)
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/runs").status_code == 401
    h = {"Authorization": "Bearer tok"}
    assert c.get("/api/runs", headers=h).json() == []
    assert c.post("/api/jobs", headers=h, json={"url": "/etc/passwd"}).status_code == 422   # no local paths


def test_runs_and_file_serving(monkeypatch, tmp_path):
    c, _ = _client(monkeypatch, tmp_path)
    d = tmp_path / "2026_x"; d.mkdir()
    (d / "01_score80.mp4").write_bytes(b"vid")
    (d / "report.json").write_text(json.dumps({"meta": {"title": "T"}, "clips": [
        {"file": "01_score80.mp4", "start": 1, "end": 20, "signal_score": .8}]}))
    (tmp_path.parent / "secret.mp4").write_bytes(b"s")
    h = {"Authorization": "Bearer tok"}
    assert c.get("/api/runs", headers=h).json()[0]["clips"][0]["file"] == "01_score80.mp4"
    assert c.get("/files/2026_x/01_score80.mp4?token=tok").content == b"vid"
    assert c.get("/files/2026_x/01_score80.mp4").status_code == 401
    assert c.get("/files/..%2Fsecret.mp4/x.mp4?token=tok").status_code in (400, 404)


def test_config_and_ai_key_required(monkeypatch, tmp_path):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    c, _ = _client(monkeypatch, tmp_path)
    h = {"Authorization": "Bearer tok"}
    assert c.get("/api/config", headers=h).json()["ai"]["gemini"] is False
    assert c.post("/api/jobs", headers=h, json={"url": "https://x.y/v", "ai_rank": "gemini"}).status_code == 400
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    assert c.get("/api/config", headers=h).json()["ai"]["gemini"] is True


def test_captions_flag_reaches_cli(monkeypatch, tmp_path):
    c, app = _client(monkeypatch, tmp_path)
    seen = []
    class FakeP:
        stdout = iter(["[done] 1 clips -> x/2026_run\n"])
        def wait(self): return 0
    monkeypatch.setattr(app.subprocess, "Popen", lambda cmd, **k: (seen.append(cmd), FakeP())[1])
    for caps in (True, False):
        app.JOBS["j"] = {"id": "j", "log": [], "status": "queued"}
        app._run("j", app.JobIn(url="https://x.y/v", captions=caps))
    assert "--no-caption" not in seen[0] and "--no-caption" in seen[1]
