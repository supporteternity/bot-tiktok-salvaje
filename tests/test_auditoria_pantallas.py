"""Auditoría de pantallas (1 dic): «No se encontró en Studio el comentario X»."""

import random
import time

import pytest

from bot import config, navegador
from bot import instalador as instalador_bot
from bot.pantallas import ErrorPantalla, studio_comentarios
from bot.pantallas.tiktok import PantallasTikTok
from conftest import meter_comentario
from falso_tiktok import Comentario, FalsoTikTok, Persona

pytestmark = pytest.mark.skipif(not instalador_bot.hay_chrome(), reason="Chrome no está instalado")


@pytest.fixture
def falso():
    return FalsoTikTok(personas={"ana": Persona("ana", "111", "Ana López")})


@pytest.fixture
def tt(conn, falso):
    config.guardar(conn, "velocidad_tecleo_ms", [1, 3])
    nav = navegador.Navegador(visible=False).abrir()
    falso.instalar(nav.contexto)
    try:
        yield PantallasTikTok(nav, conn, random.Random(1), carga_ms=5_000, elemento_ms=2_000, verificar_ms=2_000,
                              asentar_ms=100)
    finally:
        nav.cerrar()


def _reel(falso, n=25):
    falso.reels["r1"] = [Comentario(f"c{i}", f"user{i}", f"comentario número {i}") for i in range(n)]


def test_persona_que_cambio_de_arroba_se_encuentra_con_lo_que_trae_la_api(tt, falso, conn):
    """Guardado como @antiguo; Studio ya lo pinta como @user20: antes bajaba 150 veces y fallaba."""
    _reel(falso)
    meter_comentario(conn, "c20", "antiguo", reel="r1", texto="comentario número 20")
    inicio = time.monotonic()
    assert tt.responder("r1", "c20", "Gracias", simulado=False) == "ok"
    assert falso.publicados == [{"reel": "r1", "texto": "Gracias", "responde": True}]
    assert time.monotonic() - inicio < 60


def test_texto_guardado_distinto_se_reconoce_por_el_texto_de_la_api(tt, falso, conn):
    _reel(falso)
    meter_comentario(conn, "c20", "user20", reel="r1", texto="texto que Studio pinta de otra forma 😀")
    assert tt.responder("r1", "c20", "Gracias", simulado=False) == "ok"
    assert len(falso.publicados) == 1


def test_visto_en_la_api_pero_no_en_la_pagina_falla_pronto_sin_150_vueltas(tt, falso, conn, monkeypatch):
    """La API lo trae pero la página no lo pinta (y hay dos de la misma persona): error rápido, sin publicar."""
    _reel(falso)
    falso.reels["r1"].append(Comentario("c99", "user20", "otro de la misma persona"))
    meter_comentario(conn, "c20", "user20", reel="r1", texto="comentario número 20")
    # Ni con el texto guardado ni con el de la API casa nada en la página.
    monkeypatch.setattr(studio_comentarios, "_item",
                        lambda ctx, u, t: ctx.loc(studio_comentarios.sel("studio_comentario")).filter(
                            has_text="no existe en la página") if t else
                        ctx.loc(studio_comentarios.sel("studio_comentario")).filter(
                            has=ctx.pagina.locator(f'a[href$="/@{u}" i]')))
    vueltas = []
    real = studio_comentarios._bajar
    monkeypatch.setattr(studio_comentarios, "_bajar", lambda ctx: (vueltas.append(1), real(ctx)))
    with pytest.raises(ErrorPantalla, match="No se encontró en Studio"):
        tt.responder("r1", "c20", "Gracias", simulado=False)
    assert len(vueltas) < 20
    assert falso.publicados == []


def test_bajar_pone_el_puntero_sobre_la_lista_antes_de_la_rueda(tt, falso, conn):
    _reel(falso)
    ctx = tt.contexto()
    ctx.ir(studio_comentarios.URL_STUDIO_COMENTARIOS)
    ctx.pagina.wait_for_selector(studio_comentarios.sel("studio_comentario").css)
    caja = ctx.loc(studio_comentarios.sel("studio_lista_comentarios")).first.bounding_box()
    ctx.pagina.evaluate("window.__pos = null; window.addEventListener('wheel', e => window.__pos = [e.clientX, e.clientY])")
    studio_comentarios._bajar(ctx)
    ctx.pagina.wait_for_timeout(100)
    x, y = ctx.pagina.evaluate("window.__pos")
    assert caja["x"] <= x <= caja["x"] + caja["width"]
    assert caja["y"] <= y <= caja["y"] + caja["height"]


# ------------------------------------------------------------------ «Page.goto: Timeout 20000ms»

class _PaginaLenta:
    def __init__(self, llega: bool):
        self.url, self.llega = "about:blank", llega

    def goto(self, url, **_):
        from playwright.sync_api import TimeoutError as PlaywrightTimeout
        if self.llega:
            self.url = url + "?lang=es"
        raise PlaywrightTimeout("Page.goto: Timeout 20000ms exceeded.")


class _Nav:
    def __init__(self, pagina):
        self.pagina = pagina


def test_goto_lento_que_ya_llego_sigue_adelante():
    from bot.pantallas.comun import Contexto
    revisado = []
    ctx = Contexto(nav=_Nav(_PaginaLenta(llega=True)), cuenta="academia", revisar=lambda: revisado.append(1))
    ctx.ir("https://www.tiktok.com/tiktokstudio/comment")
    assert revisado == [1]


def test_goto_lento_que_no_llego_sigue_fallando():
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    from bot.pantallas.comun import Contexto
    ctx = Contexto(nav=_Nav(_PaginaLenta(llega=False)), cuenta="academia", revisar=lambda: None)
    with pytest.raises(PlaywrightTimeout):
        ctx.ir("https://www.tiktok.com/tiktokstudio/comment")
