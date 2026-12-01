from app.ingestion.chunking import (
    ARTICLE_RE,
    _split_text,
    chunk_articles,
    join_lines,
    split_articles,
    split_title,
)
from app.ingestion.models import Line, Source

SRC = Source(id="test", titulo="Ley de Prueba", tipo="ley", materia="laboral", url="http://x")


def lines(*texts: str, page: int = 1) -> list[Line]:
    return [Line(text=t, page=page) for t in texts]


class TestArticleRegex:
    def test_formatos_validos(self):
        for s, num in [
            ("Artículo 1.- Objeto", "1"),
            ("Artículo 1º.- CONCEPTO", "1"),
            ("Artículo 16-A.- Algo", "16"),
            ("“Artículo 7.- Todos tienen derecho", "7"),
            ("(10) Artículo 11°.- DOMICILIO FISCAL", "11"),
            ("(20)Artículo 18°.- RESPONSABLES", "18"),
            ("Artículo 72°-A.- PRESUNCIÓN", "72"),
        ]:
            m = ARTICLE_RE.match(s)
            assert m and m["num"] == num, s

    def test_referencias_no_son_articulos(self):
        assert not ARTICLE_RE.match("Artículo 29º de este Código o en la oportunidad")
        assert not ARTICLE_RE.match("Artículo 4º del Decreto Legislativo N° 953")


class TestSplitTitle:
    def test_titulo_en_dos_lineas(self):
        title, body = split_title(
            "Teletrabajo dentro del territorio",
            ["nacional o fuera de este", "6.1. Los trabajadores"],
        )
        assert title == "Teletrabajo dentro del territorio nacional o fuera de este"
        assert body == ["6.1. Los trabajadores"]

    def test_sin_titulo_constitucion(self):
        title, body = split_title(
            "Todos tienen derecho a la", ["protección de su salud, la del medio familiar.", "Otro"]
        )
        assert title == ""
        assert body[0] == "Todos tienen derecho a la"

    def test_titulo_mayusculas_en_linea_siguiente(self):
        title, body = split_title("", ["PRESUNCION DE DOMICILIO", "Cuando las personas"])
        assert title == "PRESUNCION DE DOMICILIO"
        assert body == ["Cuando las personas"]


def test_join_lines_une_columnas_y_respeta_incisos():
    out = join_lines(
        ["La obligación tributaria es", "exigible:", "1. Cuando deba", "ser determinada."]
    )
    assert out == "La obligación tributaria es exigible:\n1. Cuando deba ser determinada."


def test_join_lines_palabra_partida():
    assert join_lines(["la adminis-", "tración"]) == "la administración"


def test_split_articles_estructura_y_reinicio_de_numeracion():
    ls = lines(
        "CAPÍTULO I",
        "DISPOSICIONES GENERALES",
        "Artículo 1. Objeto",
        "La presente ley regula el teletrabajo en el país.",
        "Artículo 2. Ámbito",
        "Se aplica a entidades públicas y privadas del país.",
        "REGLAMENTO DE LA LEY N° 31572",
        "CAPÍTULO I",
        "DISPOSICIONES GENERALES",
        "Artículo 1. Objeto",
        "El presente reglamento desarrolla la ley de teletrabajo.",
    )
    arts = split_articles(ls, SRC)
    assert [a.article_id for a in arts] == ["test:0:1", "test:0:2", "test:1:1"]
    assert arts[0].path == ["CAPÍTULO I DISPOSICIONES GENERALES"]
    assert arts[2].norma.startswith("Reglamento De La Ley")
    assert arts[2].path == ["CAPÍTULO I DISPOSICIONES GENERALES"]


def test_heading_en_minusculas_no_cambia_path():
    ls = lines(
        "TÍTULO I",
        "DE LA OBLIGACIÓN",
        "Artículo 1.- CONCEPTO",
        "Conforme al",
        "Libro Tercero del presente Código se aplica lo dispuesto.",
        "Artículo 2.- OTRO",
        "Texto suficiente para no ser un índice del documento.",
    )
    arts = split_articles(ls, SRC)
    assert arts[1].path == ["TÍTULO I DE LA OBLIGACIÓN"]


def test_disposiciones_complementarias():
    ls = lines(
        "Artículo 1. Objeto",
        "Texto del artículo con longitud suficiente para indexar.",
        "DISPOSICIONES COMPLEMENTARIAS FINALES",
        "PRIMERA.- Vigencia",
        "La presente ley entra en vigencia al día siguiente de su publicación.",
    )
    arts = split_articles(ls, SRC)
    assert arts[-1].number == "DCF-1"
    assert arts[-1].label.startswith("Primera")


def test_split_text_largo_con_solapamiento():
    para = " ".join(f"Oración número {i}." for i in range(200))
    pieces = _split_text(para, max_chars=500, overlap=100)
    assert len(pieces) > 1
    assert all(len(p) <= 600 for p in pieces)


def test_chunk_ids_apuntan_al_padre():
    ls = lines("Artículo 1. Objeto", "Texto del artículo con longitud suficiente para indexar.")
    chunks = chunk_articles(split_articles(ls, SRC), SRC)
    assert chunks[0].chunk_id == "test:0:1:0"
    assert chunks[0].parent_id == "test:0:1"
    assert "Artículo 1. Objeto" in chunks[0].header()


def test_articulo_repetido_conserva_ambas_versiones():
    ls = lines(
        "Artículo 6°.- PRELACIÓN",
        "Las deudas por tributos gozan del privilegio general (texto anterior).",
        "Artículo 6°.- PRELACIÓN",
        "(9) Las deudas por tributos gozan de privilegio general (texto vigente).",
    )
    arts = split_articles(ls, SRC)
    assert [a.number for a in arts] == ["6", "6~2"]
    assert len({a.article_id for a in arts}) == 2


def test_articulo_partido_al_final_de_linea_no_es_articulo():
    ls = lines(
        "Artículo 1.- Incorporación",
        "Incorpórase el",
        "Artículo 23-",
        "A, que queda redactado de la siguiente manera.",
    )
    arts = split_articles(ls, SRC)
    assert len(arts) == 1


def test_weighted_rrf_prioriza_el_buscador_con_mas_peso():
    from app.retrieval.hybrid import Hit, weighted_rrf

    def hits(*ids: str) -> list[Hit]:
        return [Hit(chunk_id=i, score=0.0, payload={"parent_id": i}) for i in ids]

    dense, sparse = hits("a", "b", "c"), hits("c", "b", "a")
    # con pesos iguales "a" y "c" empatan arriba; "b" (2.º en ambas) queda último
    assert weighted_rrf([(dense, 1.0), (sparse, 1.0)])[-1].chunk_id == "b"
    assert weighted_rrf([(dense, 1.0), (sparse, 0.3)])[0].chunk_id == "a"
    assert weighted_rrf([(dense, 0.3), (sparse, 1.0)])[0].chunk_id == "c"
    # un documento presente en ambas listas suma de las dos
    fused = weighted_rrf([(hits("x", "y"), 1.0), (hits("y", "z"), 1.0)])
    assert fused[0].chunk_id == "y"
