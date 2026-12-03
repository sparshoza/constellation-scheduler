import pytest


@pytest.mark.django_db
def test_health_reports_db_and_solver(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["db"] is True
    assert body["solver"] == "OPTIMAL"
    assert isinstance(body["ortools"], str)
