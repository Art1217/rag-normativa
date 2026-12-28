import json

import pytest

from app import observability as obs


@pytest.fixture
def enviado(monkeypatch):
    lotes: list[dict] = []
    monkeypatch.setattr(obs, "enabled", lambda: True)
    monkeypatch.setattr(obs, "_post", lambda _, b: lotes.append(b) or True)
    return lotes


def attr(span: dict, key: str) -> str:
    return next(a["value"]["stringValue"] for a in span["attributes"] if a["key"] == key)


def test_traza_oculta_datos_y_reparte_el_costo(enviado):
    t = obs.RequestTrace("Mi DNI es 45678912, ¿puedo teletrabajar?", "seguro")
    t.observe({"type": "stage", "stage": "retrieval", "status": "start"}, 0.0)
    t.observe({"type": "stage", "stage": "retrieval", "status": "done", "ms": 900, "n": 30}, 0.001)
    t.observe({"type": "stage", "stage": "generation", "status": "done", "ms": 500}, 0.003)
    t.observe({"type": "answer", "answer": "Sí [1]."}, 0.003)
    t.finish()
    raiz, *etapas = enviado[0]["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert "45678912" not in str(enviado)
    assert attr(raiz, "langfuse.observation.input") == "Mi DNI es [DNI], ¿puedo teletrabajar?"
    assert [e["name"] for e in etapas] == ["retrieval", "generation"]
    costos = [json.loads(attr(e, "langfuse.observation.cost_details"))["total"] for e in etapas]
    assert costos == [0.001, 0.002]
    assert all(e["parentSpanId"] == raiz["spanId"] for e in etapas)


def test_cambiar_el_voto_reemplaza_el_anterior(enviado):
    obs.send_vote("a" * 32, True)
    obs.send_vote("a" * 32, False)
    a, b = enviado
    assert a["id"] == b["id"]
    assert (a["value"], b["value"]) == (1, 0)


def test_si_langfuse_falla_no_se_propaga(monkeypatch):
    def cae(*_, **__):
        raise obs.httpx.ConnectError("sin red")

    monkeypatch.setattr(obs, "enabled", lambda: True)
    monkeypatch.setattr(obs.httpx, "post", cae)
    assert obs.RequestTrace("hola", "rapido").finish() is False
