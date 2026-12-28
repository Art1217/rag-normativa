from datetime import date
from types import SimpleNamespace as NS

import pytest

from app.agent import loop, tools
from app.retrieval.hybrid import Hit


class TestHerramientas:
    def test_uit(self):
        assert tools.calcular_uit(2026, uits=2)["resultado"] == "2 UIT de 2026 = S/ 11,000"
        assert tools.calcular_uit(2026, soles=82500)["resultado"] == "S/ 82,500 = 15 UIT de 2026"
        assert tools.calcular_uit(2025, uits=0.1)["resultado"].endswith("S/ 535")

    def test_uit_sin_publicar_no_se_inventa(self):
        assert "error" in tools.calcular_uit(2027, uits=1)

    def test_semana_santa(self):
        # Jueves y viernes santo publicados para 2026 y 2027
        for d in (date(2026, 4, 2), date(2026, 4, 3), date(2027, 3, 25), date(2027, 3, 26)):
            assert tools.feriado(d) == "Semana Santa"
        assert tools.feriado(date(2026, 4, 1)) is None

    @pytest.mark.parametrize(
        "desde,dias,vence",
        [
            # Contados a mano con el calendario de 2026
            ("2026-07-01", 20, "lunes 3 de agosto de 2026"),  # salta 23, 28 y 29 de julio
            ("2026-04-06", 15, "lunes 27 de abril de 2026"),
            ("2026-04-01", 1, "lunes 6 de abril de 2026"),  # Semana Santa + fin de semana
            ("2026-01-09", 1, "lunes 12 de enero de 2026"),
        ],
    )
    def test_dias_habiles(self, desde, dias, vence):
        assert tools.sumar_dias_habiles(desde, dias)["resultado"].endswith(vence)

    def test_dias_habiles_fuera_de_rango(self):
        assert "error" in tools.sumar_dias_habiles("2020-01-01", 5)
        assert "error" in tools.sumar_dias_habiles("mañana", 5)

    def test_calcular(self):
        assert tools.calcular("(1500 / 30) * 10 * 5")["resultado"].endswith("= 2,500")

    @pytest.mark.parametrize("malo", ["__import__('os')", "2**99999", "1/0", "x + 1", "'a'*9"])
    def test_calcular_no_ejecuta_codigo(self, malo):
        assert "error" in tools.calcular(malo)


def _consumir(gen):
    eventos = []
    while True:
        try:
            eventos.append(next(gen))
        except StopIteration as s:
            return eventos, s.value


def _resp(texto=None, *calls):
    return NS(
        text=texto,
        function_calls=[NS(name=n, args=a) for n, a in calls],
        candidates=[NS(content=NS(role="model", parts=[]))],
    )


class TestBucle:
    def test_busca_calcula_y_responde(self, monkeypatch):
        hit = Hit("a:0:1:0", 1.0, {"norma": "Ley", "label": "Artículo 1", "text": "2 UIT"})
        monkeypatch.setattr(tools, "buscar", lambda c: [hit])
        guion = iter(
            [
                _resp(None, ("buscar_normativa", {"consulta": "multa"})),
                _resp(None, ("calcular_uit", {"anio": 2026, "uits": 2})),
                _resp("Son S/ 11,000 [1]."),
            ]
        )
        monkeypatch.setattr(loop, "chat_with_tools", lambda *a, **k: next(guion))
        eventos, (texto, fuentes, calculos) = _consumir(loop.run_agent("¿cuánto es?"))
        assert texto == "Son S/ 11,000 [1]." and fuentes.hits == [hit]
        assert "11,000" in calculos[0]
        assert [p["tool"] for p in eventos[-1]["pasos"]] == ["buscar_normativa", "calcular_uit"]

    def test_no_se_queda_en_bucle(self, monkeypatch):
        ofrecidas = []

        def terco(_, __, decls, **k):
            ofrecidas.append(decls)
            return (
                _resp("listo") if decls is None else _resp(None, ("calcular", {"expresion": "1+1"}))
            )

        monkeypatch.setattr(loop, "chat_with_tools", terco)
        _, (texto, _, _) = _consumir(loop.run_agent("x"))
        assert texto == "listo" and len(ofrecidas) == loop.MAX_PASOS + 1

    def test_argumentos_invalidos_no_rompen(self, monkeypatch):
        guion = iter([_resp(None, ("calcular_uit", {"año": 2026})), _resp("ok")])
        monkeypatch.setattr(loop, "chat_with_tools", lambda *a, **k: next(guion))
        assert _consumir(loop.run_agent("x"))[1][0] == "ok"
