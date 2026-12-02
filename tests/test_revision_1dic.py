"""1 dic, errores del cliente (registro de administración):
- «El texto escrito en el chat no coincide (quedó «👉🏼https://…» y tenía que ser «salvaje! Ya vi tu comentario…»)»:
  el texto del privado tiene saltos de línea y en el chat de TikTok Mayús+Intro también ENVÍA. Quedaba solo la última
  línea y el primer párrafo salía suelto (hasta 6 veces por persona). Ahora un salto de línea se escribe como un
  espacio: no se pulsa nunca Intro mientras se escribe (arreglo 1).
- «bucle: Locator.scroll_into_view_if_needed: Element is not attached to the DOM»: la lista de comentarios se redibuja
  mientras se baja por ella. Acercar el último comentario es solo una ayuda para bajar: si ya no está, se sigue
  (arreglo 2)."""

import random
from types import SimpleNamespace

from bot.pantallas import comun

TEXTO_CLIENTE = ("salvaje! Ya vi tu comentario en mi video. Aquí te paso la info; en cuanto la termines de ver, "
                 "mándame tu número para que mi equipo se ponga en contacto contigo de volada.\r\n\r\n"
                 "👉🏼https://academiasalvaje.com/vendedorsalvaje")


class ChatTikTok:
    """Como el chat real: Intro, con o sin Mayús, manda lo escrito y vacía el cuadro."""

    def __init__(self):
        self.cuadro, self.enviados, self.teclas = "", [], []

    def type(self, c):
        self.teclas.append(c)
        self.cuadro += c

    def press(self, tecla):
        self.teclas.append(tecla)
        if tecla.endswith("Enter"):
            self.enviados.append(self.cuadro)
            self.cuadro = ""

    def inner_text(self):
        return self.cuadro


def teclear(texto):
    chat = ChatTikTok()
    pagina = SimpleNamespace(keyboard=chat, wait_for_timeout=lambda ms: None)
    ctx = SimpleNamespace(pagina=pagina, rng=random.Random(0), tecleo_ms=(0, 0))
    comun.teclear(ctx, SimpleNamespace(click=lambda: None), texto)
    return chat


def test_el_texto_con_saltos_de_linea_no_sale_a_medias():
    chat = teclear(TEXTO_CLIENTE)
    assert chat.enviados == []  # nada salió mientras se escribía
    assert not any(t.endswith("Enter") for t in chat.teclas)
    assert comun.escrito_bien(chat, TEXTO_CLIENTE)  # el cuadro tiene el texto entero
    assert "de volada. 👉🏼https://academiasalvaje.com/vendedorsalvaje" in chat.cuadro


def test_cada_salto_de_linea_queda_como_un_solo_espacio():
    assert teclear("Hola\n\n\nMira  esto\r\ny esto").cuadro == "Hola Mira  esto y esto"


class Redibujado:
    def scroll_into_view_if_needed(self, timeout=None):
        raise Exception("Locator.scroll_into_view_if_needed: Element is not attached to the DOM")


def test_acercar_un_comentario_que_ya_no_esta_no_rompe_la_vuelta():
    comun.acercar(Redibujado())  # no lanza


# ------------------------------------------------------------------ mensajes repetidos (arreglo 3)
# En el CSV del cliente la misma persona recibía el primer párrafo 2–3 veces (o más): al teclear salía un trozo, el
# bot creía que no se había enviado nada («falló antes de pulsar enviar») y lo volvía a escribir y a reintentar.

import pytest  # noqa: E402

from bot import config, ejecutor  # noqa: E402
from bot.pantallas import ErrorPantalla, chat  # noqa: E402


class Mensaje:
    def __init__(self, texto):
        self.texto = texto

    def locator(self, css):
        return SimpleNamespace(count=lambda: 1, first=SimpleNamespace(inner_text=lambda: self.texto))


class Propios:
    """Mensajes nuestros en el chat (textos). `salen` = trozos que salen solos mientras se teclea; `cargan` = mensajes
    viejos que aparecen tarde mientras se teclea (el chat terminando de cargar)."""

    def __init__(self, textos=(), salen=0, cargan=()):
        self.textos, self.salen, self.cargan = list(textos), salen, list(cargan)

    def count(self):
        return len(self.textos)

    def nth(self, i):
        return Mensaje(self.textos[i])


class EditorQueEnvia:
    def __init__(self, propios):
        self.texto, self.propios, self.tecleos = "", propios, 0

    def inner_text(self):
        return self.texto


def ctx_falso():
    pagina = SimpleNamespace(wait_for_timeout=lambda ms: None)
    return SimpleNamespace(pagina=pagina, loc=lambda s: s, aparece=lambda *a: True, revisar=lambda: None,
                           error=lambda detalle: ErrorPantalla(detalle))


@pytest.fixture
def teclado_que_envia(monkeypatch):
    def teclear(ctx, editor, texto):
        editor.tecleos += 1
        p = editor.propios
        p.textos = p.cargan + p.textos  # lo viejo que carga tarde sale ARRIBA
        p.cargan = []
        if p.salen:  # sale el primer párrafo y en el cuadro queda el resto
            p.salen -= 1
            corte = texto.index("https")
            p.textos.append(texto[:corte].strip())
            editor.texto = texto[corte:]
        else:
            editor.texto = texto

    monkeypatch.setattr(chat, "teclear", teclear)
    monkeypatch.setattr(chat, "vaciar", lambda ctx, editor: setattr(editor, "texto", ""))


TEXTO = "salvaje! Ya vi tu comentario. https://academia.com"


def test_si_sale_un_trozo_mientras_se_escribe_no_se_vuelve_a_escribir(teclado_que_envia):
    propios = Propios(["hola"], salen=1)
    editor = EditorQueEnvia(propios)
    with pytest.raises(chat.SalioAMedias):
        chat._escribir(ctx_falso(), editor, TEXTO, propios, 1)
    assert editor.tecleos == 1  # una sola vez: nunca un segundo trozo
    assert editor.texto == ""  # lo que quedó en el cuadro no se manda


def test_un_trozo_que_sale_queda_dudoso_y_no_se_reintenta(teclado_que_envia, monkeypatch):
    """`enviar` devuelve «dudoso»: el ejecutor no lo reenvía nunca y le contesta en público (no pasa por la
    recuperación, que lo daba por enviado: auditoría 1 dic)."""
    propios = Propios(salen=1)
    monkeypatch.setattr(chat, "abrir", lambda *a, **k: True)
    monkeypatch.setattr(chat, "_propios", lambda ctx: propios)
    editor = EditorQueEnvia(propios)
    ctx = ctx_falso()
    ctx.loc = lambda s: SimpleNamespace(first=editor)
    assert chat.enviar(ctx, "ana", TEXTO, simulado=False) == "dudoso"
    assert editor.tecleos == 1 and len(propios.textos) == 1


def test_mensajes_viejos_que_cargan_tarde_no_son_un_trozo(teclado_que_envia):
    """Auditoría 1 dic: el chat termina de cargar mientras se teclea y aparecen mensajes nuestros viejos (aunque sean
    trozos del mismo texto mandados otro día): no es que haya salido nada ahora."""
    propios = Propios(cargan=["salvaje! Ya vi tu comentario."])
    editor = EditorQueEnvia(propios)
    chat._escribir(ctx_falso(), editor, TEXTO, propios, 0)
    assert editor.tecleos == 1 and editor.texto == TEXTO


def test_el_trozo_de_otro_dia_ya_visto_no_cuenta(teclado_que_envia):
    propios = Propios(["salvaje! Ya vi tu comentario."], cargan=["hola"])
    editor = EditorQueEnvia(propios)
    chat._escribir(ctx_falso(), editor, TEXTO, propios, 1)
    assert editor.texto == TEXTO


def test_sin_nada_enviado_se_escribe_bien_a_la_primera(teclado_que_envia):
    propios = Propios()
    editor = EditorQueEnvia(propios)
    chat._escribir(ctx_falso(), editor, TEXTO, propios, 0)
    assert editor.tecleos == 1 and editor.texto == TEXTO


def test_tras_un_corte_un_mensaje_nuestro_sin_enlace_no_es_el_privado(monkeypatch):
    """Auditoría 1 dic: la recuperación daba por entregado el privado con CUALQUIER mensaje nuestro (p. ej. el trozo
    sin enlace de ayer). Ahora solo si alguno lleva el enlace."""
    from bot.pantallas import chat as c

    class PropiosLoc(Propios):
        def locator(self, css):
            return SimpleNamespace(all_inner_texts=lambda: list(self.textos))

    monkeypatch.setattr(c, "abrir", lambda *a, **k: True)
    monkeypatch.setattr(c, "_aviso_de", lambda m: "")
    ctx = SimpleNamespace(aparece=lambda *a: True, verificar_ms=0)
    monkeypatch.setattr(c, "_propios", lambda ctx: PropiosLoc(["salvaje! Ya vi tu comentario."]))
    assert c.ya_enviado(ctx, "ana") is False
    monkeypatch.setattr(c, "_propios", lambda ctx: PropiosLoc(["salvaje! … 👉🏼https://academia.com/x"]))
    assert c.ya_enviado(ctx, "ana") is True


# ------------------------------------------------------------------ 3 intentos como mucho (arreglo 4)


def test_el_privado_se_intenta_3_veces_como_mucho(conn):
    assert config.leer(conn, "intentos_dm_antes_de_publica") == 3
    assert config.RANGOS["intentos_dm_antes_de_publica"] == (1, 3)
    assert ejecutor.INTENTOS_DM == (1, 3)
    with pytest.raises(config.ErrorConfig):
        config.guardar(conn, "intentos_dm_antes_de_publica", 5)


def test_un_5_guardado_antes_se_queda_en_3(conn):
    """El cliente tenía guardado hasta 5 (el máximo de antes): ahora cuenta como 3."""
    with conn:
        conn.execute("INSERT OR REPLACE INTO config (clave, valor, actualizado_en) "
                     "VALUES ('intentos_dm_antes_de_publica', '5', '2026-12-01')")
    ej = SimpleNamespace(conn=conn)
    assert ejecutor.Ejecutor._intentos_dm(ej) == 3


def test_los_mensajes_de_la_conversacion_tambien_3_intentos():
    assert ejecutor.INTENTOS_ENVIO == 3


# ------------------------------------------------------------------ tope por persona (arreglo 5, de raíz)
# Nunca dos privados del bot a la misma persona con menos de 30 min entre uno y otro, salvo que ella haya escrito
# entre medias o que el dueño lo pida a mano.

from datetime import timedelta  # noqa: E402

from bot.ritmo import iso  # noqa: E402
from conftest import AHORA, meter_comentario  # noqa: E402
from test_estados import PantallasFalsas, RitmoLibre, entorno, estado, hasta_parar  # noqa: E402,F401


def _envio(conn, usuario, tipo, cuando=AHORA):
    with conn:
        for t in ("pedir_numero", "animo", "confirmar_numero", "seguimiento"):
            if not conn.execute("SELECT 1 FROM textos WHERE tipo = ?", (t,)).fetchone():
                conn.execute("INSERT INTO textos (tipo, contenido) VALUES (?, ?)", (t, f"texto {t}"))
        conn.execute("INSERT OR IGNORE INTO contactos (user_id, usuario, etapa) VALUES (?, ?, 'B')",
                     (f"u:{usuario}", usuario))
        conn.execute("INSERT INTO envios (user_id, usuario, tipo, creado_en, listo_desde, actualizado_en) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (f"u:{usuario}", usuario, tipo, *(iso(cuando),) * 3))


def _bot_escribio(conn, usuario, cuando, clase="dm"):
    with conn:
        conn.execute("INSERT INTO mensajes (user_id, de, texto, clase, creado_en) VALUES (?, 'bot', 'x', ?, ?)",
                     (f"u:{usuario}", clase, iso(cuando)))


def test_dos_mensajes_seguidos_a_la_misma_persona_el_segundo_espera_30_min(entorno):  # noqa: F811
    conn, p, r, ej = entorno
    _envio(conn, "ana", "pedir_numero")
    _envio(conn, "ana", "animo")
    hasta_parar(ej, AHORA)
    assert [u for u, *_ in p.envios] == ["ana"]  # solo uno
    pendiente = conn.execute("SELECT estado, intentos, listo_desde FROM envios WHERE estado = 'pendiente'").fetchone()
    assert pendiente["intentos"] == 0  # esperar no es un fallo
    assert pendiente["listo_desde"] >= iso(AHORA + timedelta(minutes=30))
    hasta_parar(ej, AHORA + timedelta(minutes=29))
    assert len(p.envios) == 1
    hasta_parar(ej, AHORA + timedelta(minutes=31))
    assert len(p.envios) == 2


def test_si_la_persona_escribe_entre_medias_se_le_contesta_ya(entorno):  # noqa: F811
    conn, p, r, ej = entorno
    _bot_escribio(conn, "ana", AHORA - timedelta(minutes=5))
    with conn:
        conn.execute("INSERT INTO mensajes (user_id, de, texto, creado_en) VALUES ('u:ana', 'persona', '555 123', ?)",
                     (iso(AHORA - timedelta(minutes=1)),))
    _envio(conn, "ana", "confirmar_numero")
    hasta_parar(ej, AHORA)
    assert [u for u, *_ in p.envios] == ["ana"]


def test_el_mensaje_a_mano_del_dueno_no_espera(entorno):  # noqa: F811
    conn, p, r, ej = entorno
    _bot_escribio(conn, "ana", AHORA - timedelta(minutes=5))
    _envio(conn, "ana", "dm_manual")
    hasta_parar(ej, AHORA)
    assert [u for u, *_ in p.envios] == ["ana"]


def test_un_privado_que_tiktok_rechazo_no_cuenta(entorno):  # noqa: F811
    conn, p, r, ej = entorno
    _bot_escribio(conn, "ana", AHORA - timedelta(minutes=5), clase="rechazado")
    _envio(conn, "ana", "seguimiento")
    hasta_parar(ej, AHORA)
    assert [u for u, *_ in p.envios] == ["ana"]


def test_si_el_bot_le_acaba_de_escribir_su_comentario_espera_y_no_se_cierra(entorno):  # noqa: F811
    """Auditoría 1 dic: comentó dos reels seguidos y el primer privado quedó «dudoso» (sin enlace). El segundo
    comentario espera los 30 min y luego le lleva el enlace; antes se cerraba como «ya habíamos hablado» y el enlace
    no le llegaba nunca."""
    conn, p, r, ej = entorno
    meter_comentario(conn, "c1", "ana", user_id="u:ana")
    _bot_escribio(conn, "ana", AHORA - timedelta(minutes=5))
    hasta_parar(ej, AHORA)
    assert p.envios == [] and estado(conn, "c1") == "en_cola"
    hasta_parar(ej, AHORA + timedelta(minutes=26))
    assert [u for u, *_ in p.envios] == ["ana"] and "https://academia.com" in p.envios[0][1]


def test_en_modo_de_prueba_los_simulados_no_cuentan_para_el_tope(entorno):  # noqa: F811
    conn, p, r, ej = entorno
    _bot_escribio(conn, "ana", AHORA - timedelta(minutes=5), clase="simulado")
    _envio(conn, "ana", "seguimiento")
    hasta_parar(ej, AHORA)
    assert [u for u, *_ in p.envios] == ["ana"]


def test_un_comentario_en_publico_cortado_no_cuenta_como_privado(entorno):  # noqa: F811
    conn, p, r, ej = entorno
    _envio(conn, "ana", "publica_manual")
    with conn:
        conn.execute("UPDATE envios SET estado = 'enviando'")
    ej._envios(AHORA, [])
    assert conn.execute("SELECT COUNT(*) FROM mensajes WHERE de = 'bot'").fetchone()[0] == 0


def test_cada_privado_a_quien_comenta_queda_apuntado(entorno):  # noqa: F811
    conn, p, r, ej = entorno
    meter_comentario(conn, "c1", "ana")
    hasta_parar(ej, AHORA)
    assert len(p.envios) == 1
    assert conn.execute("SELECT COUNT(*) FROM mensajes WHERE de = 'bot'").fetchone()[0] == 1


# ------------------------------------------------------------------ filas de antes del cambio (auditoría 1 dic)


def test_un_comentario_que_ya_fallo_3_veces_va_directo_a_la_publica(entorno):  # noqa: F811
    conn, p, r, ej = entorno
    meter_comentario(conn, "c1", "ana", estado="error")
    with conn:
        conn.execute("UPDATE comentarios SET intentos = 4, actualizado_en = ? WHERE id = 'c1'", (iso(AHORA),))
    hasta_parar(ej, AHORA)
    assert p.envios == []  # sin un 5.º intento
    assert estado(conn, "c1") in ("alt_pendiente", "completado_cerrado")


def test_un_envio_que_ya_fallo_3_veces_no_se_intenta_otra_vez(entorno):  # noqa: F811
    conn, p, r, ej = entorno
    _envio(conn, "ana", "seguimiento")
    with conn:
        conn.execute("UPDATE envios SET intentos = 3")
    hasta_parar(ej, AHORA)
    assert p.envios == []
    assert conn.execute("SELECT estado FROM envios").fetchone()[0] == "error_final"


def test_la_respuesta_publica_tambien_3_intentos_como_mucho():
    assert ejecutor.INTENTOS_PUBLICA == 3
