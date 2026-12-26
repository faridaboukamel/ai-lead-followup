import json

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models import LeadIn

GOOD_ANSWER = {
    "language": "en", "intent": "website", "budget_aed": 25000, "urgency": "medium",
    "summary": "A pottery shop wants an online store.",
    "reply": "Hello Maya, thank you for your enquiry about an online store. "
             "Could you share some sites you like? Kind regards, the Palmline Studio team",
}


@pytest.fixture
def lead():
    return LeadIn(name="Maya Rahal", email="maya@example.com", phone="050 010 0101",
                  company="Cedar & Clay",
                  message="We want an online store with 60 products. Our budget is AED 25,000.")


@pytest.fixture
def make_client(tmp_path):
    """Build a test client; keyword arguments override settings."""
    def build(**overrides) -> TestClient:
        settings = Settings(**{"database_path": str(tmp_path / "test.db"), **overrides})
        return TestClient(create_app(settings))
    return build


@pytest.fixture
def client(make_client):
    return make_client()


class FakeAPI:
    """Stands in for the Anthropic API at the HTTP level, so the real SDK still runs."""

    def __init__(self):
        self.requests = []
        self.answer = GOOD_ANSWER
        self.stop_reason = "end_turn"
        self.status = 200

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        if self.status != 200:
            error = {"type": "error", "error": {"type": "api_error", "message": "test"}}
            return httpx2.Response(self.status, json=error)
        text = self.answer if isinstance(self.answer, str) else json.dumps(self.answer)
        return httpx2.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": "test",
            "content": [{"type": "text", "text": text}], "stop_reason": self.stop_reason,
            "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
        })


@pytest.fixture
def fake_api(monkeypatch):
    api = FakeAPI()
    real_client = anthropic.Anthropic

    def build(**kwargs):
        kwargs["max_retries"] = 0
        transport = httpx2.MockTransport(api.handle)
        return real_client(**kwargs, http_client=httpx2.Client(transport=transport))

    monkeypatch.setattr(anthropic, "Anthropic", build)
    return api
