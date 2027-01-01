from fastapi.testclient import TestClient

from devlensx.api.main import app, global_state


def test_digest_returns_400_when_no_repo_loaded():
    saved = dict(global_state)
    global_state.clear()
    try:
        client = TestClient(app)
        r_post = client.post("/api/wiki/digest", json={}, headers={"Host": "localhost"})
        r_get = client.get("/api/wiki/digest/current", headers={"Host": "localhost"})
        assert r_post.status_code == 400
        assert r_get.status_code == 400
        assert "No repository is loaded" in r_post.json()["detail"]
        assert "No repository is loaded" in r_get.json()["detail"]
    finally:
        global_state.clear()
        global_state.update(saved)
