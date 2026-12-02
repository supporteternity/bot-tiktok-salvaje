"""1 dic (auditoría del núcleo): un test por arreglo.
1. Corte en «dm_enviando» que no se puede confirmar (o aviso al comprobar): pudo salir, así que cuenta para el tope de
   30 min entre privados (ENTRE_PRIVADOS, §G). Antes no se apuntaba y otro privado podía salir al momento.
2. `reglas.siguiente` lee la configuración una vez para toda la cola (antes una por comentario en espera).
3. El paso 2 del ejecutor lee el máximo de intentos una vez por paso (antes una por comentario en «error»)."""

from bot import config, reglas
from bot.pantallas import AvisoTikTok
from conftest import AHORA, meter_comentario
from test_estados import entorno, estado, hasta_parar  # noqa: F401 — fixture compartida


def test_corte_sin_confirmar_cuenta_para_el_tope_entre_privados(entorno):  # noqa: F811
    conn, p, r, ej = entorno
    meter_comentario(conn, "c1", "ana", estado="dm_enviando")
    p.ya_enviado = None  # no se pudo mirar el chat
    hasta_parar(ej)
    assert estado(conn, "c1") == "dudoso"
    assert p.envios == []
    assert reglas.privado_reciente(conn, "u:ana", AHORA) is not None  # nada más le sale en 30 min


def test_aviso_al_comprobar_el_corte_cuenta_para_el_tope(entorno):  # noqa: F811
    conn, p, r, ej = entorno
    meter_comentario(conn, "c1", "ana", estado="dm_enviando")

    def aviso(usuario, user_id=None):
        raise AvisoTikTok("demasiado_rapido", "demasiado rápido")

    p.dm_ya_enviado = aviso
    ej.paso(AHORA)
    assert estado(conn, "c1") == "dudoso"
    assert reglas.privado_reciente(conn, "u:ana", AHORA) is not None


def test_siguiente_lee_la_configuracion_una_sola_vez(conn, monkeypatch):
    # ana tiene un comentario en «error» (a medias): sus otros 6 comentarios esperan.
    meter_comentario(conn, "c0", "ana", estado="error")
    for i in range(1, 7):
        meter_comentario(conn, f"c{i}", "ana", hace_min=i)
    llamadas = []
    original = config.leer_todo
    monkeypatch.setattr(config, "leer_todo", lambda c: llamadas.append(1) or original(c))
    assert reglas.siguiente(conn, AHORA) is None
    assert len(llamadas) == 1


def test_paso_lee_el_maximo_de_intentos_una_vez(entorno, monkeypatch):  # noqa: F811
    conn, p, r, ej = entorno
    for i in range(5):
        meter_comentario(conn, f"e{i}", f"p{i}", estado="error")
    llamadas = []
    original = ej._intentos_dm
    monkeypatch.setattr(ej, "_intentos_dm", lambda: llamadas.append(1) or original())
    ej.paso(AHORA)
    assert len(llamadas) == 1
