"""Auditoría del registro del cliente (administracion-2.csv, 30 nov – 4 dic).

1. «El texto escrito en el chat no coincide (quedó «👉🏼https://…»)»: lo arregló el 1 dic `teclear` (saltos de línea
   como espacio). Además, la comparación tolera lo que TikTok cambia al pintar (blancos, tono de piel, «https://», la
   tarjeta del enlace) sin aceptar un texto cortado.
2. Cuenta de empresa con la cabecera en «@»: el chat se confirma por el avatar de sus mensajes o abriéndolo desde la
   lista (su número va en data-conv-id).
3. «No se pudo leer el número interno … en su perfil»: el número sale de su conversación de la bandeja; y una respuesta
   que acabó en error no se vuelve a poner en cola en 24 h.
4. Fallos pasajeros (Execution context destroyed, not attached, Page.goto Timeout): no cuentan como error ni mandan
   «el mismo fallo se repitió».
5. «No aparece la conversación … en la lista»: la lista es virtual (se baja con la rueda) y un chat que falla no
   corta la lectura ni manda «avisa a soporte».
6. «Falta un texto»: un tipo desactivado no se pone en cola; como mucho un aviso por tipo y día.
7. Correos sin internet: quedan en espera y salen al volver; no son «No salió un correo de aviso».
8. Revisión diaria con cuenta de empresa sin los iconos de la barra; «sesión cerrada» falsa con la cookie aún puesta.
"""

import json
import random
import smtplib
import socket
from datetime import timedelta
from types import SimpleNamespace

import pytest
from playwright.sync_api import Error as ErrorPlaywright

from bot import alertas, config, red, textos
from bot.bandeja import LectorBandeja
from bot.pantallas import ChatEnLista, ChatLeido, ErrorPantalla, MensajeChat, comun, vigia
from bot.pantallas.tiktok import PantallasTikTok
from bot.ritmo import iso
from conftest import AHORA

TEXTO = ("salvaje! Ya vi tu comentario en mi video. Aquí te paso la info.\r\n\r\n"
         "👉🏼https://academiasalvaje.com/vendedorsalvaje")


# =========================================================================== 1. comparación del texto


@pytest.mark.parametrize("visto", [
    "salvaje! Ya vi tu comentario en mi video. Aquí te paso la info. 👉🏼https://academiasalvaje.com/vendedorsalvaje",
    "salvaje! Ya vi tu comentario en mi video. Aquí te paso la info.\n\n👉🏼https://academiasalvaje.com/vendedorsalvaje",
    "salvaje! Ya vi tu comentario en mi video. Aquí te paso la info. 👉 https://academiasalvaje.com/vendedorsalvaje",
    "salvaje! Ya vi tu comentario en mi video. Aquí te paso la info. 👉🏼️ academiasalvaje.com/vendedorsalvaje/",
    # tarjeta de vista previa del enlace detrás del texto
    "salvaje! Ya vi tu comentario en mi video. Aquí te paso la info. 👉🏼https://academiasalvaje.com/vendedorsalvaje "
    "Academia Salvaje · Conviértete en vendedor",
])
def test_el_texto_entero_con_cambios_de_pantalla_coincide(visto):
    assert comun.mismo_texto(visto, TEXTO)


@pytest.mark.parametrize("visto", [
    "👉🏼https://academiasalvaje.com/vendedorsalvaje",  # el caso del registro: solo quedó la última línea
    "salvaje! Ya vi tu comentario en mi video. Aquí te paso la info.",  # falta el enlace
    "salvaje! Ya vi tu comentario en mi video. Aquí te paso la info. 👉🏼https://academiasalvaje.com/vendedorsalvaj",
    "salvaje! Ya vi tu comentario en mi vídeo. Aquí te paso la info. 👉🏼https://academiasalvaje.com/vendedorsalvaje",
    # escrito dos veces: no es una tarjeta
    "salvaje! Ya vi tu comentario en mi video. Aquí te paso la info. 👉🏼https://academiasalvaje.com/vendedorsalvaje "
    "salvaje! Ya vi tu comentario en mi video. Aquí te paso la info. 👉🏼https://academiasalvaje.com/vendedorsalvaje",
    "",
])
def test_un_texto_cortado_o_cambiado_no_coincide(visto):
    assert not comun.mismo_texto(visto, TEXTO)


def test_enlace_con_utm_cortado_no_coincide():
    texto = "Mira 👉🏼 https://academiasalvaje.com/vendedorsalvaje?utm_source=tiktok&utm_medium=dm"
    assert comun.mismo_texto("Mira 👉 https://academiasalvaje.com/vendedorsalvaje?utm_source=tiktok&utm_medium=dm", texto)
    assert not comun.mismo_texto("Mira 👉🏼 https://academiasalvaje.com/vendedorsalvaje?utm_source=ti", texto)


def test_sin_enlace_no_se_acepta_texto_de_mas():
    assert not comun.mismo_texto("Hola, ¿qué tal? y algo más", "Hola, ¿qué tal?")


def test_principio_y_trozo_toleran_lo_mismo():
    assert comun.empieza_igual("salvaje!  Ya vi tu\ncomentario en mi video…", TEXTO, 30)
    assert not comun.empieza_igual("Hola! Ya vi tu comentario", TEXTO, 30)
    assert comun.es_trozo_de("salvaje! Ya vi tu comentario", TEXTO)
    assert not comun.es_trozo_de("👉🏼https://academiasalvaje.com/vendedorsalvaje", TEXTO)
    assert not comun.es_trozo_de("", TEXTO)


def test_teclear_no_pulsa_intro_y_escribe_el_emoji_con_su_tono():
    teclas, pulsadas = [], []
    teclado = SimpleNamespace(type=teclas.append, press=pulsadas.append)
    ctx = SimpleNamespace(pagina=SimpleNamespace(keyboard=teclado, wait_for_timeout=lambda ms: None),
                          rng=random.Random(0), tecleo_ms=(0, 0))
    comun.teclear(ctx, SimpleNamespace(click=lambda: None), TEXTO)
    assert pulsadas == []
    escrito = "".join(teclas)
    assert "\n" not in escrito and "\r" not in escrito
    assert "info. 👉🏼https://" in escrito  # 👉 y 🏼 seguidos: el emoji sale con su tono
    assert comun.mismo_texto(escrito, TEXTO)


# =========================================================================== 4. fallos pasajeros


@pytest.mark.parametrize("detalle", [
    "bucle: Error: Page.evaluate: Execution context was destroyed, most likely because of a navigation",
    "bucle: Error: Locator.scroll_into_view_if_needed: Element is not attached to the DOM\nCall log: …",
    'bucle: TimeoutError: Page.goto: Timeout 20000ms exceeded.\nCall log:\n  - navigating to "https://…"',
    '7713741776591045406: Page.goto: Timeout 20000ms exceeded.\nCall log:\n  - navigating to "https://www.tiktok.com/@x"',
    "bucle: Error: Page.goto: net::ERR_NETWORK_CHANGED at https://www.tiktok.com/tiktokstudio/comment",
])
def test_fallos_pasajeros(detalle):
    assert red.es_transitorio(detalle)


@pytest.mark.parametrize("detalle", [
    "envío 3: No se pudo confirmar que el chat abierto es el de @x (cuenta de empresa)",
    "No aparece el botón «Mensaje» en el perfil de @ana",
    "Fallo antes de enviar a @x: Page.wait_for_timeout: Target page, context or browser has been closed",
    "Locator.click: Timeout 10000ms exceeded.",
])
def test_fallos_que_no_son_pasajeros(detalle):
    assert not red.es_transitorio(detalle)


def test_los_fallos_pasajeros_no_mandan_el_correo_de_fallo_repetido(conn, monkeypatch):
    enviados = []
    monkeypatch.setattr(alertas, "_enviar", lambda asunto, *a, **k: enviados.append(asunto) or True)
    with conn:
        for i in range(6):
            conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('error', ?, ?)",
                         ("bucle: Error: Page.evaluate: Execution context was destroyed, most likely because of a "
                          "navigation", iso(AHORA - timedelta(minutes=10 * i))))
    assert not alertas.revisar_fallos_repetidos(conn, AHORA)
    with conn:
        for i in range(5):
            conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('error', ?, ?)",
                         (f"envío {i}: No aparece el botón «Mensaje» en el perfil de @p{i}", iso(AHORA)))
    assert alertas.revisar_fallos_repetidos(conn, AHORA)  # un fallo de verdad sigue avisando
    assert len(enviados) == 1


class NavPasajero:
    """Pestaña viva que está cambiando de página: evaluate falla `fallos` veces con «context was destroyed»."""

    def __init__(self, fallos: int, mensaje="Page.evaluate: Execution context was destroyed, most likely because of "
                                             "a navigation"):
        self.fallos, self.mensaje, self.llamadas = fallos, mensaje, 0
        self.pagina = self

    def is_closed(self):
        return False

    def evaluate(self, _js):
        self.llamadas += 1
        if self.llamadas <= self.fallos:
            raise ErrorPlaywright(self.mensaje)
        return 1

    def wait_for_timeout(self, _ms):
        pass


@pytest.mark.parametrize("fallos", [1, 5])
def test_comprobar_el_navegador_mientras_cambia_de_pagina_no_es_un_error(conn, fallos):
    tt = PantallasTikTok(NavPasajero(fallos), conn)
    tt.comprobar_navegador()  # no lanza


def test_comprobar_el_navegador_otro_error_de_playwright_sigue_subiendo(conn):
    tt = PantallasTikTok(NavPasajero(1, "Page.evaluate: algo distinto"), conn)
    with pytest.raises(ErrorPlaywright):
        tt.comprobar_navegador()


# =========================================================================== 3. número interno por la conversación


def _conversacion(conn, conv_id, usuario):
    with conn:
        conn.execute("INSERT INTO conversaciones (conv_id, usuario, vista_previa, revisada_en) VALUES (?, ?, '', ?)",
                     (conv_id, usuario, iso(AHORA)))


def test_numero_de_la_persona_sale_de_su_conversacion(conn):
    config.guardar(conn, "cuenta_empresa", True)
    # Como en el registro: TikTok ordena los dos números de menor a mayor; el de la cuenta (7021…) va en todas.
    _conversacion(conn, "0:1:7021207814471451653:7147125085303063557", "lygi4ciutfoi3bx4iwu8vkk")
    _conversacion(conn, "0:1:7021207814471451653:7331833655360570411", "solorio2003")
    tt = PantallasTikTok(SimpleNamespace(pagina=None), conn)
    assert tt._uid_propio() == "7021207814471451653"
    tt._id_conocido("@lygi4ciutfoi3bx4iwu8vkk", "u:lygi4ciutfoi3bx4iwu8vkk")
    tt._id_conocido("Solorio2003", None)
    assert tt.ids_empresa == {"lygi4ciutfoi3bx4iwu8vkk": "7147125085303063557", "solorio2003": "7331833655360570411"}


def test_numero_de_la_cuenta_por_el_json_si_solo_hay_una_conversacion(conn):
    config.guardar(conn, "cuenta_empresa", True)
    _conversacion(conn, "0:1:100:900", "ana")
    html = ('<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">'
            + json.dumps({"__DEFAULT_SCOPE__": {"webapp.app-context": {"user": {"uid": "900", "uniqueId": "yo"}}}})
            + "</script>")
    tt = PantallasTikTok(SimpleNamespace(pagina=SimpleNamespace(content=lambda: html)), conn)
    tt._id_conocido("ana", None)
    assert tt.ids_empresa == {"ana": "100"}


def test_sin_cuenta_de_empresa_o_con_numero_no_se_toca(conn):
    _conversacion(conn, "0:1:1:2", "ana")
    _conversacion(conn, "0:1:1:3", "luis")
    tt = PantallasTikTok(SimpleNamespace(pagina=None), conn)
    tt._id_conocido("ana", None)
    assert tt.ids_empresa == {}
    config.guardar(conn, "cuenta_empresa", True)
    tt._id_conocido("ana", "555")
    assert tt.ids_empresa == {}


# =========================================================================== 3, 5 y 6. lector de la bandeja


class PantallasBandeja:
    acepto_solicitud = False

    def __init__(self, chats, leidos=None, fallan=()):
        self.chats, self.leidos, self.fallan = chats, leidos or {}, set(fallan)
        self.abiertos = []

    def leer_bandeja(self):
        return self.chats

    def leer_chat(self, chat, aceptar):
        self.abiertos.append(chat.conv_id)
        if chat.conv_id in self.fallan:
            raise ErrorPantalla(f"No aparece la conversación {chat.conv_id} en la lista")
        return self.leidos[chat.conv_id]


def _chat(n, previa="hola"):
    return ChatEnLista(conv_id=f"0:1:{n}:9", nombre=f"P{n}", vista_previa=previa)


def _primera_lectura(conn, chats):
    LectorBandeja(conn, PantallasBandeja(chats)).leer(AHORA)


def _contacto(conn, usuario, etapa="B"):
    with conn:
        conn.execute("INSERT INTO contactos (user_id, usuario, etapa, contactado) VALUES (?, ?, ?, 1)",
                     (f"u:{usuario}", usuario, etapa))


def test_un_chat_que_no_se_abre_no_corta_la_lectura_ni_avisa(conn):
    _primera_lectura(conn, [_chat(1), _chat(2)])
    _contacto(conn, "dos")
    chats = [_chat(1, "nuevo"), _chat(2, "nuevo")]
    leido = ChatLeido(usuario="dos", mensajes=(MensajeChat(True, "info"), MensajeChat(False, "quiero info")))
    p = PantallasBandeja(chats, {"0:1:2:9": leido}, fallan={"0:1:1:9"})
    assert LectorBandeja(conn, p).leer(AHORA) == 1
    assert p.abiertos == ["0:1:1:9", "0:1:2:9"]
    previas = dict(conn.execute("SELECT conv_id, vista_previa FROM conversaciones").fetchall())
    assert previas["0:1:1:9"] == "hola"  # el que falló no se marca como visto: se mira en la próxima lectura
    assert previas["0:1:2:9"] == "nuevo"


def test_si_fallan_todos_los_chats_si_sube(conn):
    _primera_lectura(conn, [_chat(1), _chat(2)])
    p = PantallasBandeja([_chat(1, "x"), _chat(2, "x")], fallan={"0:1:1:9", "0:1:2:9"})
    with pytest.raises(ErrorPantalla):
        LectorBandeja(conn, p).leer(AHORA)


def _textos_activos(conn, tipo, activo):
    with conn:
        conn.execute("UPDATE textos SET activo = ? WHERE tipo = ?", (int(activo), tipo))
        if activo and not textos.hay_activos(conn, tipo):
            conn.execute("INSERT INTO textos (tipo, contenido, activo) VALUES (?, 'texto', 1)", (tipo,))


def _leer_mensaje(conn, usuario, texto, n=1):
    leido = ChatLeido(usuario=usuario, mensajes=(MensajeChat(True, "la info"), MensajeChat(False, texto)))
    chat = _chat(n, texto)
    LectorBandeja(conn, PantallasBandeja([chat], {chat.conv_id: leido})).leer(AHORA)


def test_tipo_desactivado_no_se_pone_en_cola_ni_cuenta(conn):
    _primera_lectura(conn, [_chat(1)])
    _contacto(conn, "ana")
    for tipo in ("pedir_numero", "animo"):
        _textos_activos(conn, tipo, False)
    _leer_mensaje(conn, "ana", "me interesa mucho")
    assert conn.execute("SELECT COUNT(*) FROM envios").fetchone()[0] == 0
    assert conn.execute("SELECT respuestas_auto FROM contactos WHERE usuario = 'ana'").fetchone()[0] == 0


def test_tipo_desactivado_cuenta_como_enviado_y_las_dudas_pasan_a_persona(conn):
    _primera_lectura(conn, [_chat(1)])
    _contacto(conn, "ana")
    for tipo in ("pedir_numero", "animo"):
        _textos_activos(conn, tipo, False)
    _leer_mensaje(conn, "ana", "¿cuánto cuesta?")
    assert conn.execute("SELECT humano FROM contactos WHERE usuario = 'ana'").fetchone()[0] == 1


def test_numero_con_confirmar_desactivado_es_lead_sin_envio_y_un_aviso_al_dia(conn):
    _primera_lectura(conn, [_chat(1), _chat(2)])
    _contacto(conn, "ana")
    _contacto(conn, "luis")
    _textos_activos(conn, "confirmar_numero", False)
    _leer_mensaje(conn, "ana", "mi número es 801 555 1234", n=1)
    _leer_mensaje(conn, "luis", "mi número es 801 555 9876", n=2)
    assert conn.execute("SELECT COUNT(*) FROM envios").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM eventos WHERE tipo = 'falta_texto'").fetchone()[0] == 1


def test_apuntar_falta_una_vez_por_tipo_y_dia(conn):
    hoy, manana = iso(AHORA), iso(AHORA + timedelta(days=1))
    assert textos.apuntar_falta(conn, "seguimiento", "@a: No hay textos activos de tipo 'seguimiento'.", hoy)
    assert not textos.apuntar_falta(conn, "seguimiento", "@b: No hay textos activos de tipo 'seguimiento'.", hoy)
    assert textos.apuntar_falta(conn, "pedir_numero", "@b: No hay textos activos de tipo 'pedir_numero'.", hoy)
    assert textos.apuntar_falta(conn, "seguimiento", "@c: No hay textos activos de tipo 'seguimiento'.", manana)
    assert conn.execute("SELECT COUNT(*) FROM eventos WHERE tipo = 'falta_texto'").fetchone()[0] == 3


def test_respuesta_que_acabo_en_error_no_se_repite_en_24_h(conn):
    _primera_lectura(conn, [_chat(1)])
    with conn:
        conn.execute("INSERT INTO contactos (user_id, usuario, etapa) VALUES ('u:lygi', 'lygi', 'A')")
        conn.execute("INSERT INTO envios (user_id, usuario, tipo, estado, creado_en, listo_desde, actualizado_en) "
                     "VALUES ('u:lygi', 'lygi', 'dm', 'error_final', ?, ?, ?)",
                     (iso(AHORA - timedelta(hours=2)),) * 3)
    _leer_mensaje(conn, "lygi", "hola, info")
    assert conn.execute("SELECT COUNT(*) FROM envios WHERE estado = 'pendiente'").fetchone()[0] == 0


# =========================================================================== 7. correos sin internet


@pytest.fixture
def correo(conn, monkeypatch):
    estado = {"red": False, "enviados": []}

    def enviar(asunto, cuerpo, destinatarios, adjunto=None):
        if not estado["red"]:
            raise socket.gaierror(8, "nodename nor servname provided, or not known")
        estado["enviados"].append(asunto)
        return True

    monkeypatch.setattr(alertas, "_enviar", enviar)
    monkeypatch.setattr(alertas, "hay_internet", lambda: estado["red"])
    monkeypatch.setattr(alertas, "_red_vista", None)
    monkeypatch.setattr(alertas, "RED_VISTA_S", 0)
    return estado


def _eventos(conn, tipo):
    return [f[0] for f in conn.execute("SELECT detalle FROM eventos WHERE tipo = ? ORDER BY id", (tipo,))]


def test_correo_sin_internet_queda_en_espera_y_sale_al_volver(conn, correo):
    from bot.freno import Alerta

    alerta = Alerta("aviso", "🟡 Bot de TikTok · Estuvo 1 h sin internet", "cuerpo")
    assert not alertas.enviar_alerta(conn, alerta, AHORA)
    assert not alertas.enviar_alerta(conn, alerta, AHORA + timedelta(minutes=1))
    assert _eventos(conn, "alerta_fallida") == []  # no es «No salió un correo de aviso»
    assert len(_eventos(conn, "correo_en_espera")) == 1  # uno, aunque se pida dos veces
    assert not alertas.reintentar_en_espera(conn, AHORA + timedelta(minutes=2))  # sigue sin internet
    correo["red"] = True
    assert alertas.reintentar_en_espera(conn, AHORA + timedelta(minutes=3))
    assert correo["enviados"] == [alerta.asunto]
    assert not alertas.reintentar_en_espera(conn, AHORA + timedelta(minutes=4))  # no se repite
    assert correo["enviados"] == [alerta.asunto]


def test_no_responde_en_espera_no_sale_si_el_bot_ya_da_senales(conn, correo):
    with conn:
        conn.execute("UPDATE estado_bot SET modo = 'activo', ultimo_latido = ? WHERE id = 1",
                     (iso(AHORA - timedelta(minutes=40)),))
    assert not alertas.revisar_latido(conn, AHORA)
    assert len(_eventos(conn, "correo_en_espera")) == 1 and _eventos(conn, "alerta_fallida") == []
    with conn:  # la computadora despertó: el bot vuelve a latir antes que el wifi
        conn.execute("UPDATE estado_bot SET ultimo_latido = ? WHERE id = 1", (iso(AHORA + timedelta(minutes=1)),))
    correo["red"] = True
    assert not alertas.reintentar_en_espera(conn, AHORA + timedelta(minutes=2))
    assert correo["enviados"] == []


def test_con_internet_un_fallo_de_conexion_sigue_siendo_un_fallo(conn, correo, monkeypatch):
    monkeypatch.setattr(alertas, "hay_internet", lambda: True)
    from bot.freno import Alerta

    assert not alertas.enviar_alerta(conn, Alerta("aviso", "asunto", "cuerpo"), AHORA)
    assert len(_eventos(conn, "alerta_fallida")) == 1 and _eventos(conn, "correo_en_espera") == []


def test_contrasena_mal_no_se_toma_por_falta_de_internet(conn, monkeypatch):
    def enviar(*_a, **_k):
        raise smtplib.SMTPAuthenticationError(535, b"bad")

    monkeypatch.setattr(alertas, "_enviar", enviar)
    monkeypatch.setattr(alertas, "hay_internet", lambda: False)
    monkeypatch.setattr(alertas, "_red_vista", None)
    from bot.freno import Alerta

    alertas.enviar_alerta(conn, Alerta("aviso", "asunto", "cuerpo"), AHORA)
    assert len(_eventos(conn, "alerta_fallida")) == 1


# =========================================================================== 8. sesión cerrada falsa


def _html_sin_cuenta():
    datos = {"__DEFAULT_SCOPE__": {"webapp.app-context": {"language": "es"}}}
    return ('<html><body><div data-e2e="user-page"></div><script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" '
            f'type="application/json">{json.dumps(datos)}</script></body></html>')


class NavSesion:
    def __init__(self, html, cookies):
        self._html, self._cookies, self.url = html, cookies, "https://www.tiktok.com/messages"
        self.pagina = self
        self.context = SimpleNamespace(cookies=lambda url=None: self._cookies)

    def content(self):
        return self._html

    def captura(self, nombre):
        raise RuntimeError("sin capturas en la prueba")


def test_pagina_sin_cuenta_pero_con_la_cookie_de_sesion_no_para(caplog):
    nav = NavSesion(_html_sin_cuenta(), [{"name": "sessionid", "value": "abc"}])
    vigia.revisar(nav, "academia")  # no lanza


def test_pagina_sin_cuenta_y_sin_cookie_es_sesion_cerrada():
    from bot.pantallas import AvisoTikTok

    nav = NavSesion(_html_sin_cuenta(), [{"name": "otra", "value": "x"}])
    with pytest.raises(AvisoTikTok) as e:
        vigia.revisar(nav, "academia")
    assert e.value.clase == "sesion_cerrada"


def test_boton_de_iniciar_sesion_para_aunque_haya_cookie():
    from bot.pantallas import AvisoTikTok

    nav = NavSesion('<button data-e2e="top-login-button">Iniciar sesión</button>', [{"name": "sessionid", "value": "a"}])
    with pytest.raises(AvisoTikTok) as e:
        vigia.revisar(nav, "academia")
    assert e.value.clase == "sesion_cerrada"


def test_uid_de_la_cuenta_en_el_json():
    html = ('<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">'
            + json.dumps({"__DEFAULT_SCOPE__": {"webapp.app-context": {"user": {"uid": "7021", "uniqueId": "yo"}}}})
            + "</script>")
    assert vigia.uid_en_sesion(html) == "7021"
    assert vigia.uid_en_sesion(_html_sin_cuenta()) is None


# =========================================================================== 2 y 5. con Chrome (páginas hechas a mano)

from bot import instalador as instalador_bot  # noqa: E402
from bot import navegador  # noqa: E402
from bot.pantallas import bandeja as pantalla_bandeja  # noqa: E402
from bot.pantallas import chat as pantalla_chat  # noqa: E402

con_chrome = pytest.mark.skipif(not instalador_bot.hay_chrome(), reason="Chrome no está instalado")


@pytest.fixture(scope="module")
def nav():
    if not instalador_bot.hay_chrome():
        pytest.skip("Chrome no está instalado")
    n = navegador.Navegador(visible=False).abrir()
    try:
        yield n
    finally:
        n.cerrar()


def _ctx(nav, empresa=True):
    return comun.Contexto(nav=nav, cuenta="academia", revisar=lambda: None, rng=random.Random(0), carga_ms=2_000,
                          elemento_ms=1_000, verificar_ms=1_000, empresa=empresa)


def _mensaje(cuenta, texto):
    return (f'<div data-e2e="dm-new-chat-item"><a href="/@{cuenta}"><span data-e2e="chat-avatar"></span></a>'
            f'<div data-e2e="dm-new-message-text"><p>{texto}</p></div></div>')


def _chat_empresa(mensajes, conversaciones=""):
    return (f'<div data-e2e="dm-new-conversation-list">{conversaciones}</div>'
            '<div data-e2e="dm-new-chatbox"><p data-e2e="chat-uniqueid">@</p>'
            f'<div data-e2e="dm-new-message-list" role="log">{"".join(mensajes)}</div></div>')


@con_chrome
def test_empresa_chat_confirmado_por_el_avatar_de_sus_mensajes(nav):
    nav.pagina.set_content(_chat_empresa([_mensaje("academia", "info"), _mensaje("ana", "gracias")]))
    assert pantalla_chat._avatares_son_de(_ctx(nav), "ana")
    assert pantalla_chat._avatares_son_de(_ctx(nav), "ANA")


@con_chrome
@pytest.mark.parametrize("mensajes", [
    [_mensaje("academia", "info")],  # solo nuestros: no se sabe
    [_mensaje("luis", "hola"), _mensaje("ana", "hola")],  # hay otra persona: no
    [_mensaje("luis", "hola")],
    [],
])
def test_empresa_avatares_que_no_confirman(nav, mensajes):
    nav.pagina.set_content(_chat_empresa(mensajes))
    assert not pantalla_chat._avatares_son_de(_ctx(nav), "ana")


_LISTA_JS = """
<script>
document.querySelectorAll('[data-e2e="dm-new-conversation-item"]').forEach(el => el.addEventListener('click', () => {
  document.querySelectorAll('[data-e2e="dm-new-conversation-item"]').forEach(x => x.setAttribute('aria-selected', 'false'));
  el.setAttribute('aria-selected', 'true');
  document.querySelector('[data-e2e="chat-uniqueid"]').textContent = '@' + el.dataset.usuario;
}));
</script>"""


def _item(conv, usuario, sel=False):
    return (f'<div data-e2e="dm-new-conversation-item" data-conv-id="{conv}" data-usuario="{usuario}" '
            f'aria-selected="{"true" if sel else "false"}">{usuario}</div>')


@con_chrome
def test_empresa_chat_confirmado_abriendolo_desde_la_lista(nav):
    conversaciones = _item("0:1:100:900", "luis") + _item("0:1:555:900", "ana")
    nav.pagina.set_content(_chat_empresa([_mensaje("academia", "info")], conversaciones) + _LISTA_JS)
    assert pantalla_chat._abrir_desde_lista(_ctx(nav), "ana", "555")
    assert nav.pagina.locator('[aria-selected="true"]').get_attribute("data-conv-id") == "0:1:555:900"


@con_chrome
def test_empresa_sin_su_conversacion_en_la_lista_no_confirma(nav):
    nav.pagina.set_content(_chat_empresa([_mensaje("academia", "info")], _item("0:1:100:900", "luis")) + _LISTA_JS)
    assert not pantalla_chat._abrir_desde_lista(_ctx(nav), "ana", "555")
    assert nav.pagina.locator('[aria-selected="true"]').count() == 0  # no se pulsó nada


_LISTA_VIRTUAL = """
<div data-e2e="dm-new-conversation-list" style="height:200px;overflow-y:auto;position:relative" id="lista">
  <div id="alto" style="height:%(alto)dpx;position:relative"></div>
</div>
<script>
const total = %(total)d, fila = 50, lista = document.getElementById('lista'), alto = document.getElementById('alto');
function pintar() {
  const desde = Math.floor(lista.scrollTop / fila), hasta = Math.min(total, desde + 5);
  alto.innerHTML = '';
  for (let i = desde; i < hasta; i++) {
    const d = document.createElement('div');
    d.setAttribute('data-e2e', 'dm-new-conversation-item');
    d.setAttribute('data-conv-id', '0:1:' + (1000 + i) + ':900');
    d.style = 'position:absolute;top:' + (i * fila) + 'px;height:' + fila + 'px;width:100%%';
    d.textContent = 'persona ' + i;
    alto.appendChild(d);
  }
}
lista.addEventListener('scroll', pintar);
pintar();
</script>"""


@con_chrome
def test_bandeja_virtual_se_baja_hasta_encontrar_la_conversacion(nav):
    """Caso del 3 dic: la conversación estaba más abajo de lo que la lista virtual pinta al abrir la bandeja."""
    nav.pagina.set_content(_LISTA_VIRTUAL % {"total": 30, "alto": 30 * 50})
    ctx = _ctx(nav)
    item = nav.pagina.locator('[data-e2e="dm-new-conversation-item"][data-conv-id="0:1:1020:900"]')
    assert item.count() == 0
    assert pantalla_bandeja._buscar_en_lista(ctx, item)


@con_chrome
def test_bandeja_virtual_sin_la_conversacion_para_al_llegar_al_final(nav):
    nav.pagina.set_content(_LISTA_VIRTUAL % {"total": 8, "alto": 8 * 50})
    item = nav.pagina.locator('[data-e2e="dm-new-conversation-item"][data-conv-id="0:1:5555:900"]')
    assert not pantalla_bandeja._buscar_en_lista(_ctx(nav), item)


def test_id_de_la_persona_en_la_conversacion():
    assert pantalla_bandeja._id_de_la_persona("0:1:7021207814471451653:7147125085303063557",
                                               "7021207814471451653") == "7147125085303063557"
    assert pantalla_bandeja._id_de_la_persona("0:1:5:9", "9") == "5"
    assert pantalla_bandeja._id_de_la_persona("0:1:5:9", None) is None
    assert pantalla_bandeja._id_de_la_persona("0:1:5:9", "7") is None
