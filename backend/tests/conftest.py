"""Shared test fixtures.

Tests must stay fast and must not depend on the 90 MB sentence-transformer
download, so the pipeline is exercised with a deterministic hashed bag-of-words
embedder. The production embedder implements the same two methods.
"""

from __future__ import annotations

import sys
import zlib
from pathlib import Path

import numpy as np
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.constants import TRAINABLE_CATEGORIES  # noqa: E402
from app.ml.classifier import TrainedModel, fit_base_model, fit_calibrated  # noqa: E402



class HashingEmbedder:
    """Deterministic 128-dim hashed token counts, L2-normalized."""

    model_name = "test-hash-embedder"
    dimension = 128

    def encode(self, texts, *, normalize: bool = True, use_cache: bool = False) -> np.ndarray:
        matrix = np.zeros((len(texts), self.dimension), dtype=np.float32)
        for row, text in enumerate(texts):
            for token in str(text).split():
                bucket = zlib.crc32(token.encode("utf-8")) % self.dimension
                matrix[row, bucket] += 1.0
            norm = np.linalg.norm(matrix[row])
            if normalize and norm > 0:
                matrix[row] /= norm
        return matrix

    def encode_one(self, text: str) -> np.ndarray:
        return self.encode([text])[0]


@pytest.fixture(scope="session")
def fake_embedder() -> HashingEmbedder:
    return HashingEmbedder()


@pytest.fixture(scope="session")
def tiny_corpus() -> tuple[list[str], list[str]]:
    markers = {
        "database_error": "dbfault deadlock",
        "api_failure": "apifault upstream",
        "login_failure": "authfault credential",
        "payment_issue": "payfault declined",
        "security_alert": "secfault intrusion",
        "resource_usage": "resfault memory",
        "workflow_error": "wffault transition",
        "user_action": "uafault profile",
    }
    texts: list[str] = []
    labels: list[str] = []
    fillers = ("alpha", "beta", "gamma", "delta", "epsilon")
    for category in TRAINABLE_CATEGORIES:
        marker = markers[category]
        for repeat in range(30):
            # No digits: the pipeline masks numbers, which would change the hashes.
            texts.append(f"{marker} common service log line {fillers[repeat % len(fillers)]}")
            labels.append(category)
    return texts, labels


@pytest.fixture(scope="session")
def tiny_model(tiny_corpus, fake_embedder) -> TrainedModel:
    texts, labels = tiny_corpus
    vectors = fake_embedder.encode(texts)
    base = fit_base_model(vectors, labels, seed=7)
    calibrated = fit_calibrated(base, vectors, labels, method="sigmoid", cv=3, seed=7)
    return TrainedModel(
        base=base,
        calibrated=calibrated,
        classes=tuple(str(c) for c in calibrated.classes_),
        method="sigmoid",
    )


@pytest.fixture(scope="session")
def tiny_pipeline(tiny_corpus, tiny_model, fake_embedder):
    from app.ml.ood import EvidenceIndex, OODStats
    from app.ml.pipeline import HybridPipeline

    texts, labels = tiny_corpus
    vectors = fake_embedder.encode(texts)
    # The tiny corpus has only six tokens, so fitted percentiles would sit inside
    # the distance between two fillers. Fixed, generous bounds keep the fixture
    # about pipeline wiring (the real percentiles are fitted by train.py).
    ood = OODStats(d50=0.05, d90=0.60, k=5)
    evidence = EvidenceIndex().fit(vectors, [f"T-{i}" for i in range(len(texts))], texts, labels)
    return HybridPipeline(
        model=tiny_model,
        ood=ood,
        embedder=fake_embedder,
        evidence=evidence,
        explain=False,
    )


@pytest.fixture(scope="session")
def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


# --------------------------------------------------------------------- API
@pytest.fixture(scope="session")
def api_pipeline():
    """The real trained pipeline, built once for the whole API test session."""
    from app.ml.registry import build_pipeline, load_artifacts

    return build_pipeline(load_artifacts(), explain=False)


@pytest.fixture()
def api_app(tmp_path: Path, api_pipeline, project_root: Path):
    from app.core.config import Settings
    from app.main import create_app

    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'api.db'}",
        artifacts_dir=str(project_root / "artifacts"),
        secret_key="test-secret-key-with-32-chars-minimum!",
        environment="test",
        rate_limit_per_minute=0,
        seed_on_startup=True,
        smtp_host="",
        smtp_port=587,
        smtp_user="",
        smtp_password="",
        smtp_from="",
        alert_email_to="",
    )
    return create_app(settings, pipeline=api_pipeline)


#: Test-only credentials. They live only in backend/tests: production seeds no
#: accounts unless ADMIN_EMAIL / ADMIN_PASSWORD are set on first start.
TEST_ACCOUNTS = {
    "admin": {"email": "admin@smartlog.ai", "password": "Admin@123", "full_name": "Ada Admin"},
    "analyst": {"email": "analyst@smartlog.ai", "password": "Analyst@123", "full_name": "Noah Analyst"},
    "viewer": {"email": "viewer@smartlog.ai", "password": "Viewer@123", "full_name": "Vera Viewer"},
}


def _create_test_users(app) -> None:
    """Insert the three role accounts straight into the test database."""
    from sqlalchemy import select

    from app.core.avatar import avatar_color
    from app.core.security import hash_password
    from app.db.models import User

    session = app.state.sessionmaker()
    try:
        for role, account in TEST_ACCOUNTS.items():
            exists = session.execute(
                select(User.id).where(User.email == account["email"])
            ).scalar_one_or_none()
            if exists is not None:
                continue
            session.add(
                User(
                    email=account["email"],
                    hashed_password=hash_password(account["password"]),
                    full_name=account["full_name"],
                    role=role,
                    avatar_color=avatar_color(account["email"]),
                )
            )
        session.commit()
    finally:
        session.close()


@pytest.fixture()
def client(api_app):
    from fastapi.testclient import TestClient

    with TestClient(api_app) as test_client:
        _create_test_users(api_app.fastapi_app)
        yield test_client


@pytest.fixture()
def tokens(client) -> dict[str, str]:
    result: dict[str, str] = {}
    for role, account in TEST_ACCOUNTS.items():
        response = client.post(
            "/api/v1/auth/login",
            json={"email": account["email"], "password": account["password"]},
        )
        assert response.status_code == 200, response.text
        result[role] = response.json()["access_token"]
    return result


@pytest.fixture()
def auth_headers(tokens) -> dict[str, dict[str, str]]:
    return {role: {"Authorization": f"Bearer {token}"} for role, token in tokens.items()}
