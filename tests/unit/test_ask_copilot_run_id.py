from unittest.mock import patch

from fastapi.testclient import TestClient

from devlensx.api.main import app, global_state

SAMPLE_MODEL = {
    "repo": "demo-repo",
    "repo_path": "eval_repos/spring-petclinic",
    "classes": [
        {"name": "OwnerController", "kind": "class", "file": "src/OwnerController.java", "line_start": 1, "line_end": 10},
        {"name": "OwnerRepository", "kind": "interface", "file": "src/OwnerRepository.java", "line_start": 1, "line_end": 5},
    ],
    "relationships": [
        {"source": "OwnerController", "target": "OwnerRepository", "type": "INJECTS"},
    ],
}


def _ask(answer_text: str, run_id_in_state: str = "", req_run_id: str | None = None):
    fake_result = {
        "answer": answer_text,
        "matched_symbols": [],
        "citations": ["src/OwnerController.java#L1-L10"],
        "verdict": "VERIFIED_EVIDENCE",
    }
    saved = dict(global_state)
    global_state.clear()
    global_state["repo_model"] = SAMPLE_MODEL
    if run_id_in_state:
        global_state["analysis_run_id"] = run_id_in_state
    try:
        with patch("devlensx.reasoning.engine.RepositoryReasoningEngine.answer_repository_question", return_value=fake_result):
            client = TestClient(app)
            body = {"question": "How do modules connect?"}
            if req_run_id is not None:
                body["analysis_run_id"] = req_run_id
            return client.post("/api/copilot/ask", json=body, headers={"Host": "localhost"})
    finally:
        global_state.clear()
        global_state.update(saved)


def test_ask_returns_fallback_analysis_run_id_and_verified_claim():
    r = _ask("OwnerController injects OwnerRepository.", run_id_in_state="run_fallback_123")
    assert r.status_code == 200
    data = r.json()
    assert data["analysis_run_id"] == "run_fallback_123"
    assert any(c["ui_status"] == "VERIFIED" for c in data["claim_checks"])
    assert data["partly_checked_sentences"] == []
    assert data["unchecked_sentences"] == []


def test_ask_without_analysis_run_id_never_verifies():
    r = _ask("OwnerController injects OwnerRepository.", run_id_in_state="")
    assert r.status_code == 200
    data = r.json()
    assert data["analysis_run_id"] == ""
    assert data["claim_checks"] == []
    assert data["verification_notice"] == "Analyze a repository first"
    assert data["verdict"] == "NO_ANALYSIS_RUN"
    assert len(data["unchecked_sentences"]) == 1


def test_ask_marks_sentence_with_extra_details_as_partly_checked():
    answer = (
        "OwnerController injects OwnerRepository and handles billing retries gracefully. "
        "It is a clean layer."
    )
    r = _ask(answer, run_id_in_state="run_partly_456")
    assert r.status_code == 200
    data = r.json()
    assert data["analysis_run_id"] == "run_partly_456"
    assert any(c["ui_status"] == "VERIFIED" for c in data["claim_checks"])
    assert data["partly_checked_sentences"] == [
        "OwnerController injects OwnerRepository and handles billing retries gracefully."
    ]
    assert data["unchecked_sentences"] == ["It is a clean layer."]
