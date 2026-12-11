from contextlib import contextmanager
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, insert
from sqlalchemy.orm import Session

from app.db.models import Complaint, Entity, ModelResult, MonthlyFeature, Prediction, Recall
from app.db.session import get_db
from app.main import app
from app.mock_data import MOCK_ALERTS
from scripts.seed_mock import seed_mock

MAR, APR, MAY = date(2019, 3, 1), date(2019, 4, 1), date(2019, 5, 1)

# slug: (spike_flag, spike_ratio) in April 2019
SPIKE_ROWS = {
    "a_spike_big": (1, 4.0),
    "b_spike_small": (1, 2.0),
    "c_moderate": (0, 1.8),
    "d_low": (0, 0.9),
    "e_no_ratio": (0, None),
}


@pytest.fixture
def client(db):
    def override():
        with Session(db) as session:
            yield session

    app.dependency_overrides[get_db] = override
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@contextmanager
def count_statements(engine):
    statements = []

    def before(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", before)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", before)


def _add_entity(conn, slug, n):
    return conn.scalar(insert(Entity).returning(Entity.id), {
        "entity_id": slug, "make": "FORD" if n % 2 == 0 else "HONDA", "model": slug.upper(),
        "model_year": 2016, "system": "SUSPENSION", "source": "nhtsa",
    })


def _feature(fk, month, complaints, flag=0, ratio=None, expected=None, poisson_p=None, rel_slope12=None):
    return {"entity_fk": fk, "month": month, "complaints": complaints, "spike_flag": flag, "spike_ratio": ratio,
            "expected": expected, "poisson_p": poisson_p, "rel_slope12": rel_slope12}


def _complaint(cmplid, fk, day, text=None, crash=None, fire=None):
    return {"cmplid": cmplid, "entity_fk": fk, "complaint_date": day, "cdescr": text, "crash": crash, "fire": fire}


def _prediction(fk, month, score, category=None, recall=None):
    return {"entity_fk": fk, "month": month, "model_version": "v1", "risk_score": score,
            "risk_category": category, "predicted_recall_12m": recall}


@pytest.fixture
def data(db):
    """Five groups with spike data up to April 2019, plus rows in May 2019 that must not leak into April."""
    fks = {}
    with db.begin() as conn:
        for n, (slug, (flag, ratio)) in enumerate(SPIKE_ROWS.items()):
            fk = fks[slug] = _add_entity(conn, slug, n)
            conn.execute(insert(MonthlyFeature), [
                _feature(fk, MAR, 2),
                _feature(fk, APR, 5, flag, ratio, expected=2.5, poisson_p=0.0005, rel_slope12=0.6),
                _feature(fk, MAY, 50, 1, 20.0 if slug == "e_no_ratio" else 1.0),
            ])
        a, d = fks["a_spike_big"], fks["d_low"]
        conn.execute(insert(Complaint), [
            _complaint(1, a, date(2019, 3, 10), "old, no crash"),
            _complaint(2, a, date(2019, 3, 20), "crash", crash=True),
            _complaint(3, a, date(2019, 4, 30), "newest"),
            _complaint(4, a, date(2019, 4, 2), "april"),
            _complaint(5, a, date(2019, 5, 1), "FUTURE", fire=True),
        ])
        conn.execute(insert(Recall), [
            {"campno": "19V001000", "entity_fk": a, "recall_date": date(2019, 4, 15), "defect_summary": "known"},
            {"campno": "19V999000", "entity_fk": a, "recall_date": date(2019, 5, 2), "defect_summary": "FUTURE"},
        ])
        # Scored predictions exist only from May, so April is spike mode.
        conn.execute(insert(Prediction), [
            _prediction(a, MAY, 0.3, "LOW", False),
            _prediction(d, MAY, 0.9, "CRITICAL", True),
            _prediction(d, APR, None),
        ])
    return fks


def _ids(response):
    assert response.status_code == 200, response.text
    return [row["entity_id"] for row in response.json()]


def test_empty_database(client):
    assert client.get("/api/alerts").json() == []
    assert client.get("/api/alerts?as_of=2019-04").json() == []
    overview = client.get("/api/overview").json()
    assert overview["groups_monitored"] == 0 and overview["as_of_date"] is None
    assert overview["complaints_change_pct"] is None and overview["is_mock"] is False
    assert overview["severity_counts"] == {"CRITICAL": 0, "HIGH": 0, "MODERATE": 0, "LOW": 0}
    assert overview["earliest_available_month"] is None and overview["severity_source"] is None
    assert client.get("/api/overview?as_of=2019-04").json()["groups_monitored"] == 0
    assert client.get("/api/vehicles/anything").status_code == 404
    assert client.get("/api/model-results").json() == []


def test_alerts_spike_ranking(client, data):
    response = client.get("/api/alerts?as_of=2019-04")
    assert _ids(response) == list(SPIKE_ROWS)
    first = response.json()[0]
    assert first["ranking_source"] == "spike_baseline"
    assert first["risk_score"] is None and first["risk_category"] is None
    assert first["severity"] == "HIGH" and first["severity_source"] == "rule-based"
    assert first["spike_ratio"] == 4.0 and first["complaint_count"] == 7
    assert first["as_of_date"] == "2019-04" and first["is_mock"] is False
    assert first["sample_complaints"] == []
    detail = client.get("/api/vehicles/a_spike_big?as_of=2019-04").json()
    assert detail["sample_complaints"] == ["crash", "newest", "april"]
    # Rule-based factors still use the sample counts without the texts.
    assert first["top_risk_factors"] == detail["top_risk_factors"]


@pytest.mark.parametrize("severity, expected", [
    ("CRITICAL", ["a_spike_big", "b_spike_small"]),
    ("high", ["a_spike_big", "b_spike_small"]),
    ("MODERATE", ["c_moderate"]),
    ("LOW", ["d_low", "e_no_ratio"]),
])
def test_severity_spike_mapping(client, data, severity, expected):
    response = client.get(f"/api/alerts?as_of=2019-04&severity={severity}")
    assert _ids(response) == expected
    assert {row["severity_source"] for row in response.json()} == {"rule-based"}


def test_moderate_needs_minimum_complaints(client, data, db):
    """A high ratio on fewer than 5 complaints is LOW, in alerts, the filter and severity_counts alike."""
    with db.begin() as conn:
        fk = _add_entity(conn, "f_ratio_few", 1)
        conn.execute(insert(MonthlyFeature), [_feature(fk, APR, 4, 0, 6.0)])
    alerts = {a["entity_id"]: a for a in client.get("/api/alerts?as_of=2019-04").json()}
    assert alerts["f_ratio_few"]["severity"] == "LOW"
    assert alerts["c_moderate"]["severity"] == "MODERATE"  # exactly 5 complaints
    assert _ids(client.get("/api/alerts?as_of=2019-04&severity=MODERATE")) == ["c_moderate"]
    assert "f_ratio_few" in _ids(client.get("/api/alerts?as_of=2019-04&severity=LOW"))
    counts = client.get("/api/overview?as_of=2019-04").json()["severity_counts"]
    assert counts == {"CRITICAL": 0, "HIGH": 2, "MODERATE": 1, "LOW": 3}


def test_severity_invalid(client, data):
    assert client.get("/api/alerts?severity=URGENT").status_code == 422


def test_category_filter_needs_model_scores(client, data):
    assert _ids(client.get("/api/alerts?as_of=2019-04&category=CRITICAL")) == []
    assert _ids(client.get("/api/alerts?as_of=2019-05&category=critical")) == ["d_low"]


def test_alerts_model_ranking(client, data):
    response = client.get("/api/alerts?as_of=2019-05")
    # Groups without a scored prediction are left out in model mode.
    assert _ids(response) == ["d_low", "a_spike_big"]
    top = response.json()[0]
    assert top["ranking_source"] == "model" and top["risk_score"] == 0.9
    assert top["severity"] == "CRITICAL" and top["severity_source"] == "model"
    assert _ids(client.get("/api/alerts?as_of=2019-05&severity=CRITICAL")) == ["d_low"]
    assert _ids(client.get("/api/alerts?as_of=2019-05&severity=LOW")) == ["a_spike_big"]


def test_alerts_make_and_limit(client, data):
    assert _ids(client.get("/api/alerts?as_of=2019-04&make=honda")) == ["b_spike_small", "d_low"]
    assert _ids(client.get("/api/alerts?as_of=2019-04&limit=2")) == ["a_spike_big", "b_spike_small"]


def test_alerts_default_to_latest_month(client, data):
    assert client.get("/api/alerts").json()[0]["ranking_source"] == "model"


@pytest.mark.parametrize("path", ["/api/alerts", "/api/overview", "/api/vehicles/a_spike_big",
                                  "/api/vehicles/a_spike_big/history"])
@pytest.mark.parametrize("bad", ["2019-13", "2019-4", "april"])
def test_invalid_as_of(client, data, path, bad):
    response = client.get(f"{path}?as_of={bad}")
    assert response.status_code == 422
    assert "YYYY-MM" in response.json()["detail"]


def test_vehicle_detail_rule_based(client, data):
    response = client.get("/api/vehicles/a_spike_big?as_of=2019-04")
    assert response.status_code == 200
    detail = response.json()
    assert detail["official_recall"] == {"recalled": True, "recall_date": "2019-04-15",
                                         "campaign_id": "19V001000", "defect_summary": "known"}
    factors = detail["top_risk_factors"]
    assert factors and all(f["factor"].endswith("(rule-based)") for f in factors)
    details = {f["factor"]: f["detail"] for f in factors}
    assert details["Crash or fire reports (rule-based)"] == "1 of 4 sampled complaints report a crash or fire"
    assert details["Complaint volume vs baseline (rule-based)"] == "5 complaints this month vs 2.5 expected (4.0x)"


def test_vehicle_detail_model(client, data):
    detail = client.get("/api/vehicles/d_low?as_of=2019-05").json()
    assert detail["risk_score"] == 0.9 and detail["predicted_recall_within_12m"] is True
    # In model mode the detail still returns groups without a prediction.
    detail = client.get("/api/vehicles/c_moderate?as_of=2019-05").json()
    assert detail["risk_score"] is None and detail["ranking_source"] == "model"


def test_vehicle_not_found(client, data):
    assert client.get("/api/vehicles/nope").status_code == 404
    assert client.get("/api/vehicles/nope/history").status_code == 404


def test_vehicle_history(client, data):
    response = client.get("/api/vehicles/a_spike_big/history?as_of=2019-04")
    assert response.status_code == 200
    body = response.json()
    assert [p["month"] for p in body["points"]] == ["2019-03", "2019-04"]
    assert body["points"][1]["spike_ratio"] == 4.0 and body["as_of_date"] == "2019-04"


def test_overview_spike_mode(client, data):
    body = client.get("/api/overview?as_of=2019-04").json()
    assert body == {
        "as_of_date": "2019-04", "ranking_source": "spike_baseline", "groups_monitored": 5,
        "groups_flagged": 2, "complaints_this_month": 25, "complaints_last_month": 10,
        "complaints_change_pct": 150.0, "recalls_last_12m": 1, "earliest_available_month": "2019-03",
        "latest_available_month": "2019-05",
        "severity_counts": {"CRITICAL": 0, "HIGH": 2, "MODERATE": 1, "LOW": 2},
        "severity_source": "rule-based", "makes": [{"make": "FORD", "groups": 3}, {"make": "HONDA", "groups": 2}],
        "is_mock": False,
    }


def test_overview_makes_follow_as_of_month(client, data, db):
    with db.begin() as conn:
        fk = conn.scalar(insert(Entity).returning(Entity.id), {
            "entity_id": "kia_only_may", "make": "KIA", "model": "SOUL", "model_year": 2016,
            "system": "SUSPENSION", "source": "nhtsa"})
        conn.execute(insert(MonthlyFeature), [_feature(fk, MAY, 3)])
    april = client.get("/api/overview?as_of=2019-04").json()["makes"]
    may = client.get("/api/overview?as_of=2019-05").json()["makes"]
    assert [m["make"] for m in april] == ["FORD", "HONDA"]
    assert may == [{"make": "FORD", "groups": 3}, {"make": "HONDA", "groups": 2}, {"make": "KIA", "groups": 1}]
    assert client.get("/api/overview?as_of=2018-01").json()["makes"] == []


def test_overview_model_mode(client, data):
    body = client.get("/api/overview?as_of=2019-05").json()
    assert body["ranking_source"] == "model" and body["groups_flagged"] == 1
    assert body["recalls_last_12m"] == 2
    assert body["severity_counts"] == {"CRITICAL": 1, "HIGH": 0, "MODERATE": 0, "LOW": 1}
    assert body["severity_source"] == "model"


def test_overview_severity_counts_match_alerts(client, data):
    for as_of in ("2019-04", "2019-05"):
        counts = client.get(f"/api/overview?as_of={as_of}").json()["severity_counts"]
        alerts = client.get(f"/api/alerts?as_of={as_of}").json()
        assert sum(counts.values()) == len(alerts)
        for severity, n in counts.items():
            assert sum(a["severity"] == severity for a in alerts) == n, (as_of, severity)


def test_model_results(client, db):
    with db.begin() as conn:
        conn.execute(insert(ModelResult), [
            {"model_name": "xgb", "model_version": "v2", "k": 20, "pr_auc": 0.4, "eval_start": date(2020, 1, 1),
             "source": "nhtsa"},
            {"model_name": "xgb", "model_version": "v1", "k": 10, "pr_auc": 0.3, "eval_start": None,
             "source": "mock"},
        ])
    body = client.get("/api/model-results").json()
    assert [r["model_version"] for r in body] == ["v1", "v2"]
    assert body[0]["is_mock"] is True and body[1]["eval_start"] == "2020-01-01"


def test_timemachine_unknown_entity(client):
    assert client.get("/api/timemachine/nope").status_code == 404
    assert client.get("/api/timemachine/ford_explorer_2016_suspension").status_code == 200


def test_no_future_rows_leak(client, data):
    """Nothing dated after April 2019 shows up in any April response."""
    alerts = client.get("/api/alerts?as_of=2019-04").json()
    assert alerts[0]["ranking_source"] == "spike_baseline"
    assert _ids(client.get("/api/alerts?as_of=2019-04&limit=1")) == ["a_spike_big"]
    assert all("FUTURE" not in text for row in alerts for text in row["sample_complaints"])
    assert all(row["official_recall"] is None or row["official_recall"]["campaign_id"] == "19V001000"
               for row in alerts)

    detail = client.get("/api/vehicles/a_spike_big?as_of=2019-04").json()
    assert "FUTURE" not in detail["sample_complaints"]
    assert detail["official_recall"]["campaign_id"] == "19V001000"
    assert detail["complaint_count"] == 7

    history = client.get("/api/vehicles/e_no_ratio/history?as_of=2019-04").json()
    assert [p["month"] for p in history["points"]] == ["2019-03", "2019-04"]

    overview = client.get("/api/overview?as_of=2019-04").json()
    assert overview["complaints_this_month"] == 25 and overview["groups_flagged"] == 2
    assert overview["recalls_last_12m"] == 1
    assert overview["severity_counts"] == {"CRITICAL": 0, "HIGH": 2, "MODERATE": 1, "LOW": 2}


def test_no_future_predictions_leak_into_severity_counts(client, data, db):
    """A June prediction must not change May's model-mode severity counts."""
    with db.begin() as conn:
        conn.execute(insert(Prediction), [_prediction(data["a_spike_big"], date(2019, 6, 1), 0.99, "CRITICAL", True)])
    counts = client.get("/api/overview?as_of=2019-05").json()["severity_counts"]
    assert counts == {"CRITICAL": 1, "HIGH": 0, "MODERATE": 0, "LOW": 1}


def _add_many(db, n):
    with db.begin() as conn:
        for i in range(n):
            fk = _add_entity(conn, f"extra_{i:02d}", i)
            conn.execute(insert(MonthlyFeature), [_feature(fk, APR, 1, 1, 3.0), _feature(fk, MAY, 1)])
            conn.execute(insert(Complaint), [_complaint(1000 + i, fk, APR)])
            conn.execute(insert(Recall), [{"campno": f"19V{i:03d}500", "entity_fk": fk, "recall_date": APR}])
            conn.execute(insert(Prediction), [_prediction(fk, MAY, 0.5, "HIGH")])


EXPECTED_STATEMENTS = [
    ("/api/alerts?as_of=2019-04", 4),
    ("/api/alerts?as_of=2019-05", 4),
    ("/api/alerts", 5),
    ("/api/vehicles/a_spike_big?as_of=2019-04", 5),
    ("/api/vehicles/a_spike_big", 6),
    ("/api/vehicles/a_spike_big/history?as_of=2019-04", 2),
    ("/api/overview?as_of=2019-04", 2),
    ("/api/overview?as_of=2019-05", 2),
    ("/api/overview", 3),
    ("/api/model-results", 1),
]


def test_statement_counts(client, data, db):
    """Statement count per request is fixed, whatever the number of groups returned."""
    for extra in (0, 15):
        if extra:
            _add_many(db, extra)
        for path, expected in EXPECTED_STATEMENTS:
            with count_statements(db) as statements:
                assert client.get(path).status_code == 200
            assert len(statements) == expected, (path, extra, statements)
    assert len(client.get("/api/alerts?as_of=2019-04").json()) == 20
    # makes comes from the same overview statement, whatever the number of groups
    assert sum(m["groups"] for m in client.get("/api/overview?as_of=2019-04").json()["makes"]) == 20


def test_mock_seed_view(client, db):
    seed_mock(db)
    alerts = client.get("/api/alerts").json()
    expected = sorted(MOCK_ALERTS, key=lambda a: -a["risk_score"])
    assert [a["entity_id"] for a in alerts] == [a["entity_id"] for a in expected]
    for got, want in zip(alerts, expected):
        for field in ("risk_score", "risk_category", "as_of_date", "complaint_count", "lead_time_months",
                      "top_risk_factors", "official_recall"):
            assert got[field] == want[field], (got["entity_id"], field)
        assert got["is_mock"] is True and got["sample_complaints"] == []
        detail = client.get(f"/api/vehicles/{got['entity_id']}").json()
        assert detail["sample_complaints"] == want["sample_complaints"], got["entity_id"]
    assert client.get("/api/overview").json()["is_mock"] is True
