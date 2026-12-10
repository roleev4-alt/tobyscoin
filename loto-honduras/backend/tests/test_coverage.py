"""Método principal v1.2: diseño de cobertura + anti-popularidad."""
import numpy as np
from fastapi.testclient import TestClient

from app import stats as st
from app.coverage import exact_probabilities, independent_reference, line_probabilities, recommend
from app.main import app, store
from app.synthetic import synthetic_draws

client = TestClient(app)
DRAWS = synthetic_draws()


def test_single_ticket_probability_is_exact():
    lp = line_probabilities()
    p3 = sum(lp[k] for k in range(3, 7))
    assert abs(exact_probabilities([[1, 2, 3, 4, 5, 6]])[3] - p3) < 1e-12
    assert abs(sum(lp.values()) - 1) < 1e-12


def test_five_tickets_are_disjoint_and_beat_random():
    r = recommend(DRAWS, 5)
    T = [j["combinacion"] for j in r["jugadas"]]
    assert len({n for t in T for n in t}) == 30 and r["max_compartidos"] == 0
    assert all(len(set(t)) == 6 and t == sorted(t) and 1 <= t[0] and t[-1] <= st.NUM_MAX for t in T)
    assert r["probabilidades"]["3"] > r["referencia_azar"]["3"]
    assert r["probabilidades"]["2"] > r["referencia_azar"]["2"]


def test_more_tickets_than_numbers_improve_coverage():
    r = recommend(DRAWS, 10, iterations=200)
    T = [tuple(j["combinacion"]) for j in r["jugadas"]]
    assert len(set(T)) == 10
    assert r["probabilidades"]["3"] > independent_reference(10)[3] * 100


def test_reproducible():
    a = [j["combinacion"] for j in recommend(DRAWS, 5, seed=7)["jugadas"]]
    b = [j["combinacion"] for j in recommend(DRAWS, 5, seed=7)["jugadas"]]
    assert a == b


def test_api_and_live_v12():
    store.clear_draws()
    for e in store.live():
        store.delete_live(e["id"])
    store.insert_draws(DRAWS[:-1], "test")
    r = client.post("/api/coverage", json={"jugadas": 5}).json()
    assert len(r["jugadas"]) == 5 and r["hash"]
    target = DRAWS[-1].fecha.isoformat()
    assert client.post("/api/live/freeze", json={"fecha_sorteo": target, "version": "v1.2", "jugadas": 5}).status_code == 200
    assert client.post("/api/live/freeze", json={"fecha_sorteo": target, "version": "v1.0"}).status_code == 200
    store.insert_draws([DRAWS[-1]], "test")
    L = client.get("/api/live").json()
    assert L["resumen"]["v1.2"]["jugadas"] == 5 and L["resumen"]["v1.0"]["jugadas"] == 10
    assert all("prob_3_mas" in x for x in L["registros"])
    store.clear_draws()


def test_never_returns_excluded_patterns():
    from app.coverage import excluded
    import numpy as np
    assert excluded(np.array([[1, 2, 3, 4, 20, 30], [2, 4, 12, 22, 30, 32], [1, 3, 5, 7, 9, 11], [3, 6, 9, 12, 15, 18]])).all()
    assert not excluded(np.array([[5, 11, 14, 24, 26, 30]])).any()
    for n in (5, 20, 50):
        T = np.array([j["combinacion"] for j in recommend(DRAWS, n, iterations=300)["jugadas"]])
        assert not excluded(T).any()
        odd = (T % 2 == 1).sum(1)
        assert ((odd >= 2) & (odd <= 4)).all()
