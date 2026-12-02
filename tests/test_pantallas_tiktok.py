"""PantallasTikTok con Chrome real (sin ventana) contra el «TikTok falso» (tests/falso_tiktok.py).
Nada sale a internet. Comprueba el flujo, la verificación, el modo de prueba y que el vigía frena."""

import random
from pathlib import Path

import pytest

from bot import instalador as instalador_bot
from bot import config, navegador
from bot.pantallas import AvisoTikTok, ErrorPantalla
from bot.pantallas.tiktok import PantallasTikTok
from falso_tiktok import Comentario, FalsoTikTok, Persona
from conftest import AHORA, meter_comentario

hay_chrome = instalador_bot.hay_chrome()  # Mac, Windows (Program Files / LOCALAPPDATA) y Linux
pytestmark = pytest.mark.skipif(not hay_chrome, reason="Chrome no está instalado")


@pytest.fixture
def falso():
    return FalsoTikTok(personas={
        "ana": Persona("ana", "111", "Ana López"),
        "cerrada": Persona("cerrada", "222", mensajes="cerrados"),
        "noentrega": Persona("noentrega", "333", mensajes="no_entrega"),
        "sineco": Persona("sineco", "444", mensajes="sin_eco"),
        "vieja": Persona("vieja", "555", previos=1),
        "saludada": Persona("saludada", "556", previos=1, previos_texto="hola prueba"),
        "con_dominio": Persona("con_dominio", "557", previos=1, previos_texto="la clase está en academia.com/clase"),
        "nueva": Persona("nueva", "666", nueva=True),
        "rara": Persona("rara", "777", nueva=True, perfil_en_chat="otra"),
        "pierde": Persona("pierde", "888", mensajes="se_pierde"),
        "bloqueada": Persona("bloqueada", "889", mensajes="bloqueado"),
        # Caso real del 27 nov (@persona.dos): ya hay conversación (un «Hola» nuestro) y aun así la cabecera sale vacía.
        "sin_cabecera": Persona("sin_cabecera", "890", nueva=True, previos=1, previos_texto="Hola"),
        "otra_abierta": Persona("otra_abierta", "891", nueva=True, previos=1, previos_texto="Hola", conv_abierta="ana"),
        # Avisos rojos bajo el mensaje (textos del repositorio 11AnJo/tiktok_dm; en español, por calibrar).
        "rapida": Persona("rapida", "901", mensajes="no_entrega",
                          aviso_texto="You are sending messages too fast. Take a rest."),
        "rapida_es": Persona("rapida_es", "902", mensajes="no_entrega",
                             aviso_texto="Estás enviando mensajes demasiado rápido. Tómate un descanso."),
        "castigada": Persona("castigada", "903", mensajes="no_entrega",
                             aviso_texto="Due to multiple Community Guideline violations, you’re temporarily prevented "
                                         "from sending and receiving messages. View details in your app notifications."),
        "infringe": Persona("infringe", "904", mensajes="no_entrega",
                            aviso_texto="This message violated our Community Guidelines. We restrict certain content "
                                        "and actions to protect our community. If you believe this was a mistake, tap"),
        # Enlace directo al chat (auditoría 28 nov): abre la conversación de OTRA persona (ana) → se vuelve al perfil.
        "directo_raro": Persona("directo_raro", "906", previos=1, directo_otra="ana"),
        "limite": Persona("limite", "905", mensajes="no_entrega",
                          aviso_texto="Chat messages limit reached. You will not be able to send messages to this user."),
    })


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


# ------------------------------------------------------------------ perfil


def test_abrir_perfil_lee_id_y_nombre(tt):
    info = tt.abrir_perfil("@ana")
    assert info.existe and info.puede_mensaje
    assert (info.user_id, info.nombre) == ("111", "Ana López")


def test_perfil_inexistente(tt):
    info = tt.abrir_perfil("nadie")
    assert not info.existe and not info.puede_mensaje


# ------------------------------------------------------------------ mensaje privado


def test_envia_dm_escribiendo_y_verifica(tt, falso):
    tt.abrir_perfil("ana")
    texto = "Hola Ana 👋\nMira esto: https://example.com/?utm_source=tiktok · try again later"
    assert tt.enviar_dm("ana", texto, simulado=False) == "enviado"
    assert len(falso.enviados) == 1 and falso.enviados[0]["texto"].startswith("Hola Ana 👋")
    assert "Mira esto" in falso.enviados[0]["texto"]  # el salto de línea no envió a medias


def test_modo_prueba_no_envia_y_deja_el_cuadro_vacio(tt, falso):
    assert tt.enviar_dm("ana", "Hola de prueba", simulado=True) == "enviado"
    assert falso.enviados == []
    assert tt.nav.pagina.locator('[role="textbox"]').inner_text().strip() == ""


def test_dm_cerrado(tt, falso):
    assert tt.enviar_dm("cerrada", "Hola", simulado=False) == "cerrado"
    assert falso.enviados == []


def test_dm_no_entregado_cuenta_como_cerrado(tt):
    assert tt.enviar_dm("noentrega", "Hola", simulado=False) == "cerrado"


@pytest.mark.parametrize("usuario, clase", [
    ("rapida", "demasiado_rapido"), ("rapida_es", "demasiado_rapido"), ("castigada", "restringido")])
def test_aviso_de_ritmo_bajo_el_mensaje_frena(tt, falso, usuario, clase):
    """El aviso rojo bajo NUESTRO mensaje no lo ve el vigía (está dentro de la lista del chat). Si dice que vamos
    demasiado rápido o que la cuenta tiene los mensajes bloqueados, hay que frenar, no seguir con el siguiente."""
    with pytest.raises(AvisoTikTok) as e:
        tt.enviar_dm(usuario, "Hola", simulado=False)
    assert e.value.clase == clase
    assert getattr(e.value, "tras_enviar", False)  # ya se pulsó enviar: nunca se reenvía a ciegas
    assert e.value.captura and Path(e.value.captura).is_file()
    assert len(falso.enviados) == 1


def test_mensaje_rechazado_por_normas_es_bloqueado(tt):
    """Mismo trato que el rechazo 7195: no le llegó y se le invita en público a escribir."""
    assert tt.enviar_dm("infringe", "Hola", simulado=False) == "bloqueado"


def test_otros_avisos_bajo_el_mensaje_siguen_como_cerrado(tt):
    assert tt.enviar_dm("limite", "Hola", simulado=False) == "cerrado"


def test_tras_un_corte_un_mensaje_con_aviso_no_cuenta_como_enviado(tt):
    assert tt.enviar_dm("noentrega", "Hola", simulado=False) == "cerrado"
    assert tt.dm_ya_enviado("noentrega") is False  # se ve nuestro mensaje, pero con el aviso: no le llegó


def test_dm_sin_confirmacion_es_dudoso(tt, falso):
    assert tt.enviar_dm("sineco", "Hola", simulado=False) == "dudoso"
    assert len(falso.enviados) == 1


def test_dm_que_tiktok_no_guarda_no_cuenta_como_enviado(tt, falso):
    """Caso real del 25–26 nov (@persona.dos, @persona.tres, @persona.cuatro): el mensaje salió en
    pantalla, el bot lo dio por enviado, pero al volver a abrir el chat no estaba. Ahora se comprueba
    reabriendo el chat; si no está, queda «dudoso» (para revisar): no cuenta como enviado y no se reenvía."""
    assert tt.enviar_dm("pierde", "Hola, vi que te interesó nuestra academia", simulado=False) == "dudoso"
    assert len(falso.enviados) == 1


def test_chat_que_carga_despacio_al_reabrir_no_se_reenvia(tt, falso):
    """Auditoría 26 nov: TikTok SÍ lo guardó, pero al reabrir el chat los mensajes tardan más que la espera.
    «No se ve todavía» no es «no llegó»: si se diera por no enviado, el reintento lo mandaría otra vez."""
    falso.personas["ana"].carga_lenta_ms = 4_000  # más que verificar_ms (2 s en estas pruebas)
    assert tt.enviar_dm("ana", "Déjame tu número y te llamamos", simulado=False) == "dudoso"
    assert falso.personas["ana"].guardados == ["Déjame tu número y te llamamos"]


def test_dm_enviado_se_confirma_reabriendo_el_chat(tt, falso):
    assert tt.enviar_dm("ana", "Hola Ana", simulado=False) == "enviado"
    perfiles = [u for u in falso.visitas if u.rstrip("/").endswith("/@ana")]
    assert len(perfiles) == 2  # abrir para escribir + reabrir para comprobar


def test_dm_a_quien_nunca_habias_escrito_cabecera_vacia(tt, falso):
    """Caso real del 25 nov (@persona.dos): conversación nueva, la cabecera sale «@» sin nombre."""
    assert tt.enviar_dm("nueva", "Hola", simulado=False) == "enviado"
    assert len(falso.enviados) == 1


def test_cabecera_vacia_y_otro_perfil_no_escribe_y_se_sabe_que_no_salio(tt, falso):
    with pytest.raises(ErrorPantalla) as e:
        tt.enviar_dm("rara", "Hola", simulado=False)
    assert e.value.sin_enviar is True and falso.enviados == []


def test_cabecera_vacia_pero_chat_con_mensajes_de_otra_conversacion_no_escribe(tt, falso):
    """Si el chat abierto ya tiene mensajes y la conversación seleccionada es de OTRA persona, no se escribe.
    (Hasta el 27 nov se exigía chat vacío; con TikTok real, @persona.dos tenía un «Hola» nuestro y la cabecera
    vacía: ahora se acepta solo si la conversación seleccionada lleva su id.)"""
    falso.personas["nueva"].previos = 1
    falso.personas["nueva"].conv_abierta = "ana"
    with pytest.raises(ErrorPantalla) as e:
        tt.enviar_dm("nueva", "Hola", simulado=False)
    assert e.value.sin_enviar is True and falso.enviados == []


def test_fallo_de_playwright_antes_de_enviar_se_marca_sin_enviar(tt, falso, monkeypatch):
    from bot.pantallas import chat

    def explota(*_a, **_k):
        raise TimeoutError("clic tapado")

    monkeypatch.setattr(chat, "abrir", explota)
    with pytest.raises(ErrorPantalla) as e:
        tt.enviar_dm("ana", "Hola", simulado=False)
    assert e.value.sin_enviar is True


def test_respuesta_rechazada_por_tiktok_con_200_no_cuenta_como_publicada(tt, falso, conn):
    _reel_con(falso, conn)
    falso.publicar_rechaza = True
    with pytest.raises(ErrorPantalla) as e:
        tt.responder("r1", "c44", "Gracias", simulado=False)
    assert e.value.sin_enviar is True  # TikTok dijo que no: no salió, se puede reintentar


def test_respuesta_confirmada_por_tiktok_cuenta_aunque_studio_no_vacie_el_cuadro(tt, falso, conn):
    """Auditoría 26 nov: el servidor dijo que sí (status_code 0). Darla por fallida hacía que se publicara otra vez."""
    _reel_con(falso, conn, n=5)
    falso.studio_no_vacia = True
    assert tt.responder("r1", "c3", "Gracias", simulado=False) == "ok"
    assert len(falso.publicados) == 1


def test_respuesta_sin_contestacion_tras_publicar_no_se_puede_reintentar(tt, falso, conn):
    """Se pulsó enviar y no llegó respuesta (corte): pudo publicarse. Va con tras_enviar → el ejecutor la deja
    «dudosa» y no la vuelve a publicar."""
    _reel_con(falso, conn, n=5)
    falso.publicar_corta = True
    with pytest.raises(ErrorPantalla) as e:
        tt.responder("r1", "c3", "Gracias", simulado=False)
    assert getattr(e.value, "tras_enviar", False) is True
    assert not getattr(e.value, "sin_enviar", False)
    assert len(falso.publicados) == 1


def test_respuesta_que_falla_antes_de_publicar_se_puede_reintentar(tt, falso, conn, monkeypatch):
    from bot.pantallas import studio_comentarios

    def explota(*_a, **_k):
        raise RuntimeError("Timeout 2000ms exceeded")  # como un fallo de Playwright al escribir

    _reel_con(falso, conn, n=5)
    monkeypatch.setattr(studio_comentarios, "teclear", explota)
    with pytest.raises(ErrorPantalla) as e:
        tt.responder("r1", "c3", "Gracias", simulado=False)
    assert e.value.sin_enviar is True and falso.publicados == []


def test_dm_ya_enviado(tt):
    assert tt.dm_ya_enviado("vieja") is True
    assert tt.dm_ya_enviado("ana") is False  # chat vacío: no le llegó nada nuestro (auditoría 29 nov #7)
    assert tt.dm_ya_enviado("cerrada") is None


# ------------------------------------------------------------------ reel


def _reel_con(falso, conn, n=45):
    falso.reels["r1"] = [Comentario(f"c{i}", f"user{i}", f"comentario número {i}") for i in range(n)]
    for i in (3, 44):
        meter_comentario(conn, f"c{i}", f"user{i}", reel="r1", texto=f"comentario número {i}")


def test_responder_baja_por_la_lista_y_publica(tt, falso, conn):
    _reel_con(falso, conn)
    assert tt.responder("r1", "c44", "¡Gracias! Escríbenos ACADEMIA", simulado=False) == "ok"
    assert falso.publicados == [{"reel": "r1", "texto": "¡Gracias! Escríbenos ACADEMIA", "responde": True}]


def test_responder_en_modo_prueba_no_publica(tt, falso, conn):
    _reel_con(falso, conn)
    assert tt.responder("r1", "c3", "Gracias", simulado=True) == "ok"
    assert falso.publicados == []


def test_responder_comentario_borrado(tt, falso, conn):
    _reel_con(falso, conn)
    falso.reels["r1"] = [c for c in falso.reels["r1"] if c.cid != "c3"]
    assert tt.responder("r1", "c3", "Gracias", simulado=False) == "no_disponible"
    assert falso.publicados == []


def test_publicar_y_fijar(tt, falso, conn):
    _reel_con(falso, conn, n=3)
    assert tt.publicar_fijado("r1", "Escríbenos ACADEMIA por mensaje", simulado=False) == "fijado"
    assert len(falso.publicados) == 1 and not falso.publicados[0]["responde"]


def test_fijado_sin_confirmacion_no_se_repite(tt, falso, conn):
    _reel_con(falso, conn, n=3)
    falso.publicar_responde = False
    with pytest.raises(ErrorPantalla):
        tt.publicar_fijado("r1", "Escríbenos", simulado=False)


# ------------------------------------------------------------------ vigía, blanco y autoprueba


def test_sin_sesion_el_vigia_frena(tt, falso):
    falso.sesion = None
    with pytest.raises(AvisoTikTok) as e:
        tt.abrir_perfil("ana")
    assert e.value.clase == "sesion_cerrada" and Path(e.value.captura).is_file()


def test_aviso_en_mitad_del_envio_frena(tt, falso):
    tt.abrir_perfil("ana")
    falso.aviso = "Estás yendo demasiado rápido"
    with pytest.raises(AvisoTikTok) as e:
        tt.enviar_dm("ana", "Hola", simulado=False)
    assert e.value.clase == "demasiado_rapido"
    assert falso.enviados == []


def test_en_blanco_y_autoprueba(tt, falso, conn):
    _reel_con(falso, conn, n=3)
    ok, detalle = tt.autoprueba()
    assert ok, detalle
    assert tt.nav.pagina.url == "about:blank"
    assert falso.publicados == [] and falso.enviados == []


def test_respuesta_sin_confirmacion_es_error(tt, falso, conn):
    _reel_con(falso, conn, n=5)
    falso.publicar_responde = False
    with pytest.raises(ErrorPantalla):
        tt.responder("r1", "c3", "Gracias", simulado=False)


def test_responder_desde_studio_no_pulsa_eliminar_ni_abre_el_video(tt, falso, conn):
    _reel_con(falso, conn)
    assert tt.responder("r1", "c44", "Gracias", simulado=False) == "ok"
    assert not any("/eliminado" in v for v in falso.visitas)
    assert not any("/video/" in v for v in falso.visitas)  # la página del vídeo saca captcha: no se abre


# ---------------------------------------------------------------- D36 afinada (prueba real del 26 nov)


def test_si_ya_le_mandamos_un_enlace_no_se_repite(tt, falso):
    for usuario in ("vieja", "con_dominio"):
        assert tt.enviar_dm(usuario, "Hola, mira https://academia.com", simulado=False, solo_si_nuevo=True) == "ya_hablado"
    assert falso.enviados == []


def test_un_saludo_nuestro_sin_enlace_no_impide_mandar_el_enlace(tt, falso):
    """Prueba real del 26 nov: alguien escribió «hola prueba» a mano desde la cuenta; el bot creyó que ya tenía la
    info y no le mandó el enlace."""
    resultado = tt.enviar_dm("saludada", "Hola, mira https://academia.com", simulado=False, solo_si_nuevo=True)
    assert resultado == "enviado"
    assert [e["texto"] for e in falso.enviados] == ["Hola, mira https://academia.com"]


def test_si_tiktok_rechaza_el_privado_con_7195_se_sabe_al_momento(tt, falso):
    """27 nov: TikTok contesta «status_code 7195 / sending_ban» cuando no deja pasar un privado del bot. Antes el bot
    solo lo notaba al volver a abrir el chat (5 s de espera + recarga) y lo dejaba como «dudoso». Ahora lo lee en la
    respuesta del servidor: «bloqueado», sin recargar."""
    assert tt.enviar_dm("bloqueada", "Hola, aquí la info https://academia.com", simulado=False) == "bloqueado"
    assert len(falso.enviados) == 1  # se pulsó enviar una sola vez: nunca se reintenta


def test_un_privado_normal_no_se_confunde_con_un_rechazo(tt, falso):
    assert tt.enviar_dm("ana", "Hola, aquí la info https://academia.com", simulado=False) == "enviado"


def test_cabecera_vacia_con_conversacion_previa_se_reconoce_por_la_conversacion_seleccionada(tt, falso):
    """27 nov, con TikTok real: @persona.dos tenía un «Hola» nuestro y TikTok dejó la cabecera en «@». El bot no se
    fiaba y no escribía nada. La conversación seleccionada lleva el id de la persona: con eso basta."""
    assert tt.enviar_dm("sin_cabecera", "Hola, aquí la info https://academia.com", simulado=False,
                        solo_si_nuevo=True) == "enviado"
    assert len(falso.enviados) == 1


def test_cabecera_vacia_y_seleccionada_la_conversacion_de_otra_persona_no_se_escribe(tt, falso):
    with pytest.raises(ErrorPantalla):
        tt.enviar_dm("otra_abierta", "Hola, aquí la info https://academia.com", simulado=False, solo_si_nuevo=True)
    assert falso.enviados == []


# ------------------------------------------------------------------ enlace directo al chat (auditoría 28 nov)


def _directos(falso, user_id):
    """Visitas al chat por el enlace directo (sin pasar por el botón «Mensaje» del perfil)."""
    return [u for u in falso.visitas if f"u={user_id}" in u and "desde=perfil" not in u]


def _perfiles(falso, usuario):
    return [u for u in falso.visitas if u.split("?")[0].rstrip("/").endswith(f"/@{usuario}")]


def test_la_comprobacion_tras_enviar_va_por_el_enlace_directo(tt, falso):
    """Como el ejecutor: abre el perfil (¿existe?, ¿te sigue?…) y escribe pulsando «Mensaje» ahí mismo. Con su número
    interno, el chat se reabre para comprobar el envío sin volver a cargar el perfil: una página menos."""
    tt.abrir_perfil("ana")
    assert tt.enviar_dm("ana", "Hola Ana", simulado=False, user_id="111") == "enviado"
    assert len(_perfiles(falso, "ana")) == 1  # antes: 2 (abrir + reabrir para comprobar)
    assert len(_directos(falso, "111")) == 1


def test_sin_numero_interno_sigue_por_el_perfil(tt, falso):
    for user_id in (None, "u:ana"):  # «u:…» = aún no se sabe su número interno
        assert tt.enviar_dm("ana", "Hola Ana", simulado=False, user_id=user_id) == "enviado"
    assert _directos(falso, "111") == []


def test_tras_un_corte_se_comprueba_por_el_enlace_directo(tt, falso):
    assert tt.dm_ya_enviado("vieja", user_id="555") is True
    assert _perfiles(falso, "vieja") == [] and len(_directos(falso, "555")) == 1


def test_mensaje_posterior_por_el_enlace_directo(tt, falso):
    """Bienvenida, seguimiento… (el perfil no está abierto): se escribe sin pasar por el perfil."""
    assert tt.enviar_dm("vieja", "¿Pudiste ver la clase?", simulado=False, user_id="555") == "enviado"
    assert _perfiles(falso, "vieja") == []
    assert falso.personas["vieja"].guardados == ["¿Pudiste ver la clase?"]


def test_enlace_directo_a_quien_nunca_habias_escrito(tt, falso):
    """Cabecera vacía y sin datos del perfil en la página: vale si la conversación seleccionada lleva su número."""
    assert tt.enviar_dm("nueva", "Hola", simulado=False, user_id="666") == "enviado"
    assert _perfiles(falso, "nueva") == []


def test_enlace_directo_que_abre_otro_chat_vuelve_al_perfil_y_no_escribe_en_el_equivocado(tt, falso):
    assert tt.enviar_dm("directo_raro", "Hola", simulado=False, user_id="906") == "enviado"
    assert len(_perfiles(falso, "directo_raro")) >= 1
    assert falso.personas["directo_raro"].guardados == ["Hola"] and falso.personas["ana"].guardados == []


def test_enlace_directo_con_cabecera_vacia_y_otra_conversacion_vuelve_al_perfil(tt, falso):
    falso.personas["nueva"].previos = 1
    falso.personas["nueva"].conv_abierta = "ana"
    with pytest.raises(ErrorPantalla) as e:  # por el perfil tampoco se puede confirmar: no se escribe
        tt.enviar_dm("nueva", "Hola", simulado=False, user_id="666")
    assert e.value.sin_enviar is True and falso.enviados == []
    assert len(_directos(falso, "666")) == 1 and len(_perfiles(falso, "nueva")) == 1


def test_si_el_enlace_directo_falla_3_veces_seguidas_se_deja_de_usar(tt, falso):
    for _ in range(5):
        assert tt.dm_ya_enviado("directo_raro", user_id="906") is True
    assert len(_directos(falso, "906")) == 3


def test_un_acierto_reinicia_la_cuenta_de_fallos(tt, falso):
    for _ in range(2):
        tt.dm_ya_enviado("directo_raro", user_id="906")
    tt.dm_ya_enviado("vieja", user_id="555")
    for _ in range(2):
        tt.dm_ya_enviado("directo_raro", user_id="906")
    assert len(_directos(falso, "906")) == 4


# ------------------------------------------------------------------ cuenta de empresa (30 nov: la del cliente lo es)


def _eventos(conn, tipo):
    return conn.execute("SELECT detalle FROM eventos WHERE tipo = ?", (tipo,)).fetchall()


def _sin_escena(falso):
    """Visitas a /messages SIN la escena de empresa (con cuenta de empresa llevan al Centro para empresas)."""
    return [u for u in falso.visitas if "/messages" in u and "scene=business" not in u]


def test_cuenta_de_empresa_se_detecta_y_envia_por_la_escena_de_empresa(tt, falso, conn):
    """Antes el bot se paraba. Ahora apunta que la cuenta es de empresa (una vez, con evento) y repite con la escena
    de empresa: el mensaje sale y se comprueba como siempre."""
    falso.empresa = True
    assert tt.enviar_dm("ana", "Hola Ana", simulado=False, user_id="111") == "enviado"
    assert falso.personas["ana"].guardados == ["Hola Ana"] and len(falso.enviados) == 1
    assert config.leer(conn, "cuenta_empresa") is True
    assert len(_eventos(conn, "cuenta_empresa_detectada")) == 1
    assert any("scene=business&u=111" in u for u in falso.visitas)


def test_cuenta_de_empresa_ya_conocida_va_directa_por_la_escena(tt, falso, conn):
    falso.empresa = True
    config.guardar(conn, "cuenta_empresa", True)
    assert tt.enviar_dm("ana", "Hola Ana", simulado=False, user_id="111") == "enviado"
    assert _sin_escena(falso) == []


def test_cuenta_de_empresa_sin_numero_lo_lee_del_perfil_y_no_pulsa_mensaje(tt, falso, conn):
    """Sin número interno (ficha «u:usuario») se lee del perfil; nunca se pulsa «Mensaje» (lleva al Centro)."""
    falso.empresa = True
    config.guardar(conn, "cuenta_empresa", True)
    assert tt.enviar_dm("ana", "Hola Ana", simulado=False, user_id="u:ana") == "enviado"
    assert not any("desde=perfil" in u for u in falso.visitas)
    assert _sin_escena(falso) == []
    # El número se recuerda: el segundo mensaje no vuelve a abrir el perfil.
    perfiles = sum(1 for u in falso.visitas if u.rstrip("/").endswith("/@ana"))
    assert tt.enviar_dm("ana", "Otra vez", simulado=True, user_id="u:ana") == "enviado"
    assert sum(1 for u in falso.visitas if u.rstrip("/").endswith("/@ana")) == perfiles


def test_cuenta_de_empresa_en_modo_de_prueba_no_envia(tt, falso):
    falso.empresa = True
    assert tt.enviar_dm("ana", "Hola Ana", simulado=True, user_id="111") == "enviado"
    assert falso.enviados == []


def test_cuenta_de_empresa_chat_nuevo_con_cabecera_vacia(tt, falso, conn):
    falso.empresa = True
    config.guardar(conn, "cuenta_empresa", True)
    assert tt.enviar_dm("nueva", "Hola", simulado=False, user_id="666") == "enviado"
    assert falso.personas["nueva"].guardados == ["Hola"]


def test_cuenta_de_empresa_chat_de_otra_persona_no_escribe(tt, falso, conn):
    falso.empresa = True
    config.guardar(conn, "cuenta_empresa", True)
    with pytest.raises(ErrorPantalla):
        tt.enviar_dm("directo_raro", "Hola", simulado=False, user_id="906")
    assert falso.enviados == []


def test_cuenta_de_empresa_primer_mensaje_sin_cabecera_ni_seleccion_cuenta_como_enviado(tt, falso, conn):
    """Auditoría 30 nov (M2): tras el primer mensaje, la cabecera sigue en «@» y la lista no marca nada. Antes salía
    «dudoso» (contaba como «no llegó» y diez seguidos pausaban los privados)."""
    falso.empresa = True
    config.guardar(conn, "cuenta_empresa", True)
    falso.personas["nueva"].sin_seleccion = True
    assert tt.enviar_dm("nueva", "Hola", simulado=False, user_id="666") == "enviado"
    assert falso.personas["nueva"].guardados == ["Hola"]


def test_cuenta_de_empresa_sin_bandeja_no_se_reintenta_enseguida(tt, falso, conn):
    """Auditoría 30 nov (M1): sin esto, cada 4–8 min otra visita a TikTok y otra captura (~240 al día)."""
    falso.empresa = falso.escena_bloqueada = True
    assert tt.leer_bandeja() is None
    visitas = len(falso.visitas)
    assert tt.leer_bandeja() is None and len(falso.visitas) == visitas


def test_cuenta_de_empresa_mensajes_cerrados(tt, falso, conn):
    falso.empresa = True
    config.guardar(conn, "cuenta_empresa", True)
    assert tt.enviar_dm("cerrada", "Hola", simulado=False, user_id="222") == "cerrado"


def test_cuenta_de_empresa_sin_escena_para_sin_escribir(tt, falso, conn):
    """Si ni con la escena de empresa TikTok deja abrir el chat, el bot para y avisa (no escribe a ciegas)."""
    falso.empresa = falso.escena_bloqueada = True
    with pytest.raises(AvisoTikTok) as e:
        tt.enviar_dm("ana", "Hola", simulado=False, user_id="111")
    assert e.value.clase == "cuenta_empresa" and e.value.sin_enviar is True
    assert falso.enviados == []
    assert config.leer(conn, "cuenta_empresa") is True


def test_cuenta_de_empresa_comprobar_un_envio(tt, falso):
    falso.empresa = True
    assert tt.dm_ya_enviado("vieja", user_id="555") is True


def test_cuenta_de_empresa_la_sesion_se_mira_en_el_perfil(tt, falso, conn):
    """Antes «no dejaba entrar»: al comprobar la sesión, /messages llevaba al Centro para empresas y el bot paraba."""
    falso.empresa = True
    assert tt.cuenta_en_sesion() == "academia"
    assert config.leer(conn, "cuenta_empresa") is True


# ------------------------------------------------------------------ D65: avisos desconocidos y avisos que salen tarde


def test_aviso_desconocido_bajo_el_mensaje_para_al_bot_con_captura(tt, falso):
    """D67 (decisión del usuario): un aviso que el bot no conoce puede ser sobre NUESTRA cuenta → se para al primero."""
    falso.personas["noentrega"].aviso_texto = "Algo que TikTok nunca había dicho"
    with pytest.raises(AvisoTikTok) as e:
        tt.enviar_dm("noentrega", "Hola", simulado=False)
    assert e.value.clase == "aviso_chat" and "Algo que TikTok nunca había dicho" in e.value.detalle
    assert Path(e.value.captura).is_file() and getattr(e.value, "tras_enviar", False) is True


@pytest.mark.parametrize("texto", [
    "Cannot send messages due to this user's privacy settings",
    "Only friends can send messages to each other",
    "The message couldn’t be sent due to receiver’s settings. We will resend the message once they update their permission.",
    "The account you are trying to contact has been suspended and may not be able to receive your message.",
    "Chat messages limit reached. You will not be able to send messages to this user.",
    "No se puede enviar el mensaje debido a la configuración de privacidad de este usuario",
])
def test_avisos_conocidos_de_la_otra_persona_siguen_como_cerrado(texto):
    from bot.pantallas import chat
    assert chat.clasificar_aviso(texto) == "cerrado"


def test_aviso_que_sale_al_reabrir_el_chat_tambien_se_mira(tt, falso):
    """Antes, al reabrir el chat para confirmar, bastaba con ver el texto: se daba por enviado aunque tuviera aviso."""
    falso.personas["ana"].mensajes = "aviso_tarde"
    assert tt.enviar_dm("ana", "Hola Ana", simulado=False) == "cerrado"


def test_aviso_de_ritmo_al_reabrir_el_chat_frena(tt, falso):
    falso.personas["ana"].mensajes = "aviso_tarde"
    falso.personas["ana"].aviso_texto = "You are sending messages too fast. Take a rest."
    with pytest.raises(AvisoTikTok) as e:
        tt.enviar_dm("ana", "Hola Ana", simulado=False)
    assert e.value.clase == "demasiado_rapido" and getattr(e.value, "tras_enviar", False) is True


def test_aviso_desconocido_al_reabrir_el_chat(tt, falso):
    falso.personas["ana"].mensajes = "aviso_tarde"
    falso.personas["ana"].aviso_texto = "Texto nuevo de TikTok"
    with pytest.raises(AvisoTikTok) as e:
        tt.enviar_dm("ana", "Hola Ana", simulado=False)
    assert e.value.clase == "aviso_chat"


# ------------------------------------------------------------------ cuenta de empresa en la bandeja y la revisión diaria


def test_cuenta_de_empresa_lee_la_bandeja_por_la_escena(tt, falso, conn):
    falso.empresa = True
    chats = tt.leer_bandeja()
    assert {c.nombre for c in chats} >= {"Ana López"}
    assert config.leer(conn, "cuenta_empresa") is True


def test_cuenta_de_empresa_sin_bandeja_se_salta_sin_parar(tt, falso, conn):
    """Si ni con la escena se puede leer la bandeja, no se para al bot: se salta y se apunta UNA vez."""
    falso.empresa = falso.escena_bloqueada = True
    assert tt.leer_bandeja() is None  # None: «no se pudo leer», que no es lo mismo que una bandeja vacía
    assert tt.leer_bandeja() is None
    assert len(_eventos(conn, "bandeja_empresa")) == 1


def test_cuenta_de_empresa_bandeja_sin_leer_no_se_apunta_como_vacia(tt, falso, conn):
    """Revisión 30 nov: si la primera lectura no se pudo hacer y se tomaba por vacía, el día que se pudiera leer todo
    lo antiguo parecía nuevo (respuestas a chats viejos, bienvenidas a todos los seguidores)."""
    from bot.bandeja import LectorBandeja
    falso.empresa = falso.escena_bloqueada = True
    lector = LectorBandeja(conn, tt)
    assert lector.leer(AHORA) == 0 and lector.leer_seguidores(AHORA) == 0
    assert conn.execute("SELECT COUNT(*) FROM conversaciones").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM seguidores").fetchone()[0] == 0


def test_cuenta_de_empresa_en_la_revision_diaria(tt, falso, conn):
    falso.empresa = True
    ok, detalle = tt.autoprueba()
    assert ok, detalle
    assert config.leer(conn, "cuenta_empresa") is True


def test_cuenta_de_empresa_sin_escena_en_la_revision_diaria(tt, falso):
    falso.empresa = falso.escena_bloqueada = True
    ok, detalle = tt.autoprueba()
    assert not ok and "cuenta de empresa" in detalle and "icono_mensajes" not in detalle


# ------------------------------------------------------------------ D66: bandeja que carga despacio (TikTok real, 28 nov)


@pytest.mark.parametrize("lenta_ms", [0, 2_500])
def test_lee_y_abre_una_solicitud_aunque_la_lista_tarde_en_cargar(tt, falso, lenta_ms):
    """Caso real del 28 nov (@persona.cinco): el bot vio la solicitud al leer la lista, pero al volver a /messages
    para abrirla buscó «Solicitudes de mensajes» con la lista aún en barras grises y falló. Ahora espera a la lista."""
    falso.solicitudes = {"ana": "Hola, quiero info"}
    falso.bandeja_lenta_ms = lenta_ms
    chats = tt.leer_bandeja()
    solicitud = [c for c in chats if c.solicitud]
    assert [c.conv_id for c in solicitud] == ["0:1:111:1"]
    assert any(not c.solicitud for c in chats)  # las conversaciones normales también
    leido = tt.leer_chat(solicitud[0], aceptar=True)
    assert leido.usuario == "ana" and leido.aceptada is True
    assert [m.texto for m in leido.mensajes] == ["Hola, quiero info"]
    assert falso.aceptadas == ["ana"] and falso.pulsados_mal == []


def test_contestar_a_una_solicitud_sin_aceptar_la_acepta_y_escribe(tt, falso):
    """Caso real del 28 nov: el chat seguía como solicitud (sin cuadro de texto) y el envío fallaba con «no muestra
    ni el cuadro de texto ni el aviso de cerrado». Ahora se acepta (botón «Aceptar», nunca Bloquear/Eliminar)."""
    falso.solicitudes = {"ana": "Hola, quiero info"}
    assert tt.enviar_dm("ana", "Hola Ana, aquí tienes la info", simulado=False) == "enviado"
    assert falso.aceptadas == ["ana"] and falso.pulsados_mal == []
    assert falso.personas["ana"].guardados == ["Hola Ana, aquí tienes la info"]


def test_en_modo_de_prueba_una_solicitud_sin_aceptar_no_se_acepta(tt, falso):
    falso.solicitudes = {"ana": "Hola, quiero info"}
    with pytest.raises(ErrorPantalla) as e:
        tt.enviar_dm("ana", "Hola Ana", simulado=True)
    assert "solicitud" in e.value.detalle and falso.aceptadas == [] and falso.pulsados_mal == []


def test_bandeja_sin_solicitudes_no_espera_de_mas(tt, falso):
    import time
    inicio = time.monotonic()
    chats = tt.leer_bandeja()
    assert chats and not any(c.solicitud for c in chats)
    assert time.monotonic() - inicio < 6


# ------------------------------------------------------------------ auditoría 28 nov


@pytest.mark.parametrize("texto", [
    "Message limit reached",
    "You can't send or receive messages",
    "This account can’t send or receive messages due to multiple Community Guidelines violations.",
    "Has alcanzado el límite de mensajes",
])
def test_avisos_que_pueden_ser_de_nuestra_cuenta_no_cuentan_como_cerrado(texto):
    """Pueden hablar de NUESTRA cuenta: si fueran «cerrado», el bot seguiría escribiendo a todos sin frenar."""
    from bot.pantallas import chat
    assert chat.clasificar_aviso(texto) == "desconocido"


@pytest.mark.parametrize("texto, clase", [
    # Revisión 1 dic: «temporalmente» a secas también sale cuando es la OTRA cuenta la que no está disponible.
    ("Esta cuenta no está disponible temporalmente", "desconocido"),
    ("Se te ha impedido temporalmente enviar mensajes por infringir las normas", "restringido"),
    ("Temporalmente no puedes enviar mensajes", "restringido"),
    ("Due to multiple Community Guideline violations, you’re temporarily prevented from sending messages", "restringido"),
])
def test_aviso_temporal_solo_es_restringido_si_habla_de_nuestra_cuenta(texto, clase):
    from bot.pantallas import chat
    assert chat.clasificar_aviso(texto) == clase


def test_solicitud_que_no_se_puede_aceptar_no_corta_la_bandeja(tt, falso):
    falso.solicitudes = {"ana": "Hola, quiero info"}
    falso.texto_aceptar = "Akzeptieren"  # el bot no lo reconoce: no pulsa nada, pero lee el chat
    solicitud = [c for c in tt.leer_bandeja() if c.solicitud]
    leido = tt.leer_chat(solicitud[0], aceptar=True)
    assert leido.aceptada is False and [m.texto for m in leido.mensajes] == ["Hola, quiero info"]
    assert falso.aceptadas == [] and falso.pulsados_mal == []


def test_solicitudes_que_tardan_en_salir_tras_pulsar(tt, falso):
    falso.solicitudes = {"ana": "Hola, quiero info"}
    falso.solicitudes_lenta_ms = 2_500
    assert [c.conv_id for c in tt.leer_bandeja() if c.solicitud] == ["0:1:111:1"]


def test_conversacion_nueva_por_el_enlace_directo_no_apaga_el_atajo(tt, falso):
    """Antes, tres seguidas (p. ej. bienvenidas a seguidores nuevos) apagaban el atajo para todo el día."""
    falso.personas["nueva"].sin_seleccion = True
    for _ in range(4):
        tt.dm_ya_enviado("nueva", user_id="666")
    assert tt.atajo.fallos == 0 and len(_directos(falso, "666")) == 4  # se sigue probando cada vez


def test_aceptar_al_contestar_se_apunta(tt, falso):
    falso.solicitudes = {"ana": "Hola, quiero info"}
    tt.enviar_dm("ana", "Hola Ana", simulado=False)
    assert tt.acepto_solicitud is True
    tt.enviar_dm("vieja", "Hola", simulado=False)
    assert tt.acepto_solicitud is False
