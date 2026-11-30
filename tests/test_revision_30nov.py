"""30 nov, primeros errores con el cliente (cuenta de empresa):
- «No se pudo confirmar que el chat abierto es el de @…»: se repetía en cada reintento y pausaba al bot. Ahora no
  se reintenta ni cuenta para el freno: se le contesta en público (arreglo 3).
- «El texto escrito en el chat no coincide»: se deja asentar el chat y se teclea otra vez una vez (arreglo 4)."""

import random
from datetime import timedelta
from types import SimpleNamespace

import pytest

from bot import alertas, ejecutor
from bot.freno import Freno
from bot.pantallas import ChatSinConfirmar, ErrorPantalla, chat
from bot.ritmo import iso
from conftest import AHORA, meter_comentario
from test_alertas import correo  # noqa: F401 — fixture del correo falso
from test_estados import PantallasFalsas, RitmoLibre, entorno, estado  # noqa: F401 — fixture


def sin_confirmar(usuario="ana"):
    e = ChatSinConfirmar(f"No se pudo confirmar que el chat abierto es el de @{usuario} (cuenta de empresa)",
                         "/capturas/x.png")
    e.sin_enviar = True
    return e


def eventos(conn, tipo):
    return conn.execute("SELECT COUNT(*) FROM eventos WHERE tipo = ?", (tipo,)).fetchone()[0]


# ------------------------------------------------------------------ arreglo 3


def test_chat_sin_confirmar_se_le_contesta_en_publico_sin_reintentar(entorno):  # noqa: F811
    conn, p, r, ej = entorno
    meter_comentario(conn, "c1", "ana")
    p.fallo_en, p.fallo = "envio", sin_confirmar()
    ej.paso(AHORA)
    assert estado(conn, "c1") == "alt_pendiente"
    k = conn.execute("SELECT contactado, resultado FROM contactos WHERE usuario = 'ana'").fetchone()
    assert k["contactado"] and k["resultado"] == ejecutor.NO_ENTREGADO  # si escribe, recibe el enlace
    assert eventos(conn, "chat_sin_confirmar") == 1 and eventos(conn, "error") == 0
    assert ej.freno.errores_seguidos == 0
    assert "perfil" in r.hechos  # pausa antes del siguiente
    # La respuesta pública sale en el paso siguiente (la del texto «respuesta_alt»)
    p.fallo_en = None
    ej.paso(AHORA)
    assert p.respuestas and p.respuestas[0][1] == "Síguenos y escríbenos ACADEMIA"


def test_muchos_chats_sin_confirmar_no_pausan_al_bot(entorno):  # noqa: F811
    conn, p, r, ej = entorno
    for i in range(8):
        meter_comentario(conn, f"c{i}", f"persona{i}")
    p.fallo_en, p.fallo = "envio", sin_confirmar()
    for _ in range(8):
        assert ej.paso(AHORA).freno is None
    assert conn.execute("SELECT modo FROM estado_bot WHERE id = 1").fetchone()[0] == "activo"
    assert eventos(conn, "pausa_errores") == 0


def test_chat_sin_confirmar_tras_pulsar_enviar_sigue_como_antes(entorno):  # noqa: F811
    """Si ya se pulsó enviar no se sabe si salió: lo resuelve la recuperación (nunca se reenvía), como siempre."""
    conn, p, r, ej = entorno
    meter_comentario(conn, "c1", "ana")
    e = ChatSinConfirmar("No se pudo confirmar que el chat abierto es el de @ana")
    e.tras_enviar = True
    p.fallo_en, p.fallo = "envio", e
    ej.paso(AHORA)
    assert estado(conn, "c1") == "dm_enviando"
    assert eventos(conn, "chat_sin_confirmar") == 0


def test_otros_errores_siguen_reintentandose_y_contando(entorno):  # noqa: F811
    conn, p, r, ej = entorno
    meter_comentario(conn, "c1", "ana")
    e = ErrorPantalla("No se abrió el chat con @ana")
    e.sin_enviar = True
    p.fallo_en, p.fallo = "envio", e
    ej.paso(AHORA)
    assert estado(conn, "c1") == "error" and ej.freno.errores_seguidos == 1


def test_muchos_chats_sin_confirmar_avisan_a_soporte_una_vez(conn, correo):  # noqa: F811
    with conn:
        for i in range(alertas.VECES_SIN_CONFIRMAR):
            conn.execute("INSERT INTO eventos (tipo, detalle, captura, creado_en) VALUES ('chat_sin_confirmar', ?, NULL, ?)",
                         (f"c{i}: No se pudo confirmar que el chat abierto es el de @p{i}", iso(AHORA - timedelta(hours=1))))
    assert alertas.revisar_chats_sin_confirmar(conn, AHORA) is True
    assert alertas.revisar_chats_sin_confirmar(conn, AHORA + timedelta(minutes=5)) is False  # una al día


def test_pocos_chats_sin_confirmar_no_avisan(conn, correo):  # noqa: F811
    with conn:
        conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('chat_sin_confirmar', 'x', ?)", (iso(AHORA),))
    assert alertas.revisar_chats_sin_confirmar(conn, AHORA) is False


# ------------------------------------------------------------------ arreglo 4


class EditorFalso:
    """Cuadro de texto que pierde letras las primeras `pierde` veces que se teclea (chat aún cargando)."""

    def __init__(self, pierde):
        self.texto, self.pierde, self.tecleos = "", pierde, 0

    def inner_text(self):
        return self.texto


def ctx_falso(editor):
    pagina = SimpleNamespace(wait_for_timeout=lambda ms: None)
    return SimpleNamespace(pagina=pagina, loc=lambda s: s, aparece=lambda *a: True, revisar=lambda: None,
                           error=lambda detalle: ErrorPantalla(detalle))


@pytest.fixture
def teclado(monkeypatch):
    def teclear(ctx, editor, texto):
        editor.tecleos += 1
        editor.texto = texto[: len(texto) // 2] if editor.tecleos <= editor.pierde else texto

    monkeypatch.setattr(chat, "teclear", teclear)
    monkeypatch.setattr(chat, "vaciar", lambda ctx, editor: setattr(editor, "texto", ""))


def test_si_se_pierden_letras_se_teclea_otra_vez(teclado):
    editor = EditorFalso(pierde=1)
    chat._escribir(ctx_falso(editor), editor, "Hola Ana, mira https://academia.com")
    assert editor.tecleos == 2 and editor.texto == "Hola Ana, mira https://academia.com"


def test_si_vuelve_a_fallar_el_error_dice_que_quedo_escrito(teclado):
    editor = EditorFalso(pierde=5)
    with pytest.raises(ErrorPantalla) as e:
        chat._escribir(ctx_falso(editor), editor, "Hola Ana, mira https://academia.com")
    assert editor.tecleos == chat.INTENTOS_ESCRIBIR
    assert "quedó «Hola Ana, mira ht»" in e.value.detalle
    assert editor.texto == ""  # no se deja nada a medias en el chat
