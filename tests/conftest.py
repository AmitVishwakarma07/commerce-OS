from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from commerceos.auth import Principal, get_current_principal
from commerceos.db import get_session
from commerceos.main import app
from commerceos.models import Base, Organization
from commerceos.seed import seed_synthetic_data


@pytest.fixture
def session() -> Session:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with testing_session() as db:
        yield db
    engine.dispose()


@pytest.fixture
def seeded_session(session: Session) -> Session:
    seed_synthetic_data(session, end_date=date(2025, 3, 31))
    session.flush()
    return session


@pytest.fixture
def client(seeded_session: Session):
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert organization is not None

    def override_session():
        yield seeded_session

    def override_principal():
        return Principal("test-owner", organization.id, "owner")

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_current_principal] = override_principal
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
