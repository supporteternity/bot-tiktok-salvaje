"""Bandeja de mensajes y notificaciones de seguidores (PLAN-OFICIAL §17, P7 y P8). Solo lee, salvo aceptar una
solicitud de mensajes cuando se pide (y nunca en modo de prueba).

- `leer_lista`: conversaciones de /messages (y, si hay, las de «Solicitudes de mensajes»), sin abrirlas.
- `leer_chat`: abre una conversación, lee el @usuario de la cabecera y sus mensajes (nuestros o de la persona).
- `seguidores_nuevos`: panel de notificaciones → «Seguidores» → @usuarios de los avisos.

CONFIRMADO: lista, conversación, nombre, cabecera y mensajes (fixtures chat_*.html). POR CALIBRAR: la entrada de
solicitudes y la lista de notificaciones (ver selectores.py).
"""

from __future__ import annotations

import logging
import re
import time
from urllib.parse import urlparse

from bot.pantallas import ChatEnLista, ChatLeido, ErrorPantalla, MensajeChat
from bot.pantallas.comun import Contexto, normalizar
from bot.selectores import RE_BOTON_ACEPTAR, TEXTOS_SEGUIDOR_NUEVO, sel, url_chat, url_mensajes

log = logging.getLogger("bot.pantallas.bandeja")

MAX_CHATS = 30  # solo los de arriba: la lista va del más reciente al más viejo
MAX_SEGUIDORES = 50
# D66 (TikTok real, 28 nov): la lista sale enseguida pero con barras grises y se rellena después. Cuánto se espera,
# como mucho, a que salga alguna conversación o la entrada «Solicitudes de mensajes» (una bandeja vacía no la tiene).
ESPERA_LISTA_MS = 10_000


def _ir_a_mensajes(ctx: Contexto) -> None:
    ctx.ir(url_mensajes(ctx.empresa))  # cuenta de empresa (30 nov): con la escena de empresa
    if not ctx.aparece(ctx.loc(sel("bandeja_lista")), ctx.carga_ms):
        ctx.revisar()
        raise ctx.error("No carga la lista de mensajes")
    # Hasta que salga lo de dentro (no basta con la caja de la lista: al principio solo trae barras grises).
    ctx.aparece(ctx.loc(sel("chat_conversacion")).or_(ctx.loc(sel("bandeja_solicitudes"))), ESPERA_LISTA_MS)
    ctx.revisar()


def _chats_visibles(ctx: Contexto, solicitud: bool) -> list[ChatEnLista]:
    chats = []
    items = ctx.loc(sel("chat_conversacion"))
    for i in range(min(items.count(), MAX_CHATS)):
        item = items.nth(i)
        conv_id = item.get_attribute("data-conv-id")
        if not conv_id:
            continue
        nombre = item.locator(sel("bandeja_chat_nombre").css)
        chats.append(ChatEnLista(conv_id=conv_id, nombre=normalizar(nombre.first.inner_text()) if nombre.count() else "",
                                 vista_previa=normalizar(item.inner_text()), solicitud=solicitud))
    return chats


def _abrir_solicitudes(ctx: Contexto, espera_ms: int = 0) -> bool:
    """Pulsa «Solicitudes de mensajes» y espera a que salgan. `espera_ms`: cuánto esperar a que aparezca la entrada
    (al abrir una solicitud que ya se vio en la lista, tiene que estar: se espera más)."""
    entrada = ctx.loc(sel("bandeja_solicitudes"))
    hay = ctx.aparece(entrada, espera_ms) if espera_ms else (entrada.count() > 0 and entrada.first.is_visible())
    if not hay:
        return False
    antes = _ids_visibles(ctx)
    entrada.first.click()
    ctx.revisar()
    ctx.pagina.wait_for_timeout(ctx.rng.uniform(800, 1500))
    # Auditoría 28 nov: esperar a que CAMBIE la lista (las conversaciones normales ya estaban a la vista: esperar a
    # «alguna conversación» volvía al instante y, con TikTok lento, se leía la lista vieja).
    # Con el reloj de verdad y su propio margen (como la carga de la lista): contando vueltas, con el equipo
    # cargado la espera real se quedaba corta.
    fin = time.monotonic() + ESPERA_LISTA_MS / 1000
    while _ids_visibles(ctx) == antes and time.monotonic() < fin:
        ctx.pagina.wait_for_timeout(250)
    return True


def _ids_visibles(ctx: Contexto) -> list[str]:
    items = ctx.loc(sel("chat_conversacion"))
    return [items.nth(i).get_attribute("data-conv-id") or "" for i in range(min(items.count(), MAX_CHATS))]


def leer_lista(ctx: Contexto) -> list[ChatEnLista]:
    _ir_a_mensajes(ctx)
    ctx.pagina.wait_for_timeout(ctx.rng.uniform(800, 1500))
    chats = _chats_visibles(ctx, solicitud=False)
    if _abrir_solicitudes(ctx):
        vistos = {c.conv_id for c in chats}
        chats += [c for c in _chats_visibles(ctx, solicitud=True) if c.conv_id not in vistos]
    return chats


def _mensajes(ctx: Contexto) -> tuple[MensajeChat, ...]:
    items = ctx.loc(sel("chat_mensaje"))
    propios = f'a[href="/@{ctx.cuenta}" i]'
    salida = []
    for i in range(items.count()):
        item = items.nth(i)
        texto = item.locator(sel("chat_mensaje_texto").css)
        salida.append(MensajeChat(propio=item.locator(propios).count() > 0,
                                  texto=normalizar(texto.first.inner_text()) if texto.count() else ""))
    return tuple(salida)


def aceptar_solicitud(ctx: Contexto) -> bool:
    """Pulsa «Aceptar» en el recuadro de la solicitud abierta y comprueba que se aceptó (el recuadro se va y sale el
    cuadro de texto). D66: antes se pulsaba el recuadro entero (en el centro, sobre el texto) y se daba por aceptada
    sin comprobarlo; TikTok real no la aceptaba. Si no está el botón «Aceptar» (texto exacto), no se pulsa nada."""
    botones = ctx.loc(sel("chat_solicitud_botones")).filter(has_text=re.compile(RE_BOTON_ACEPTAR, re.I))
    if botones.count() != 1:
        raise ctx.error("No se encontró el botón «Aceptar» de la solicitud de mensajes")
    botones.first.click()
    ctx.revisar()
    try:
        ctx.loc(sel("chat_solicitud")).first.wait_for(state="hidden", timeout=ctx.elemento_ms)
    except Exception:  # noqa: BLE001 — TimeoutError de Playwright
        log.warning("Se pulsó «Aceptar» pero la solicitud sigue sin aceptar")
        return False
    ctx.aparece(ctx.loc(sel("chat_editor")), ctx.elemento_ms)
    ctx.revisar()
    return True


VUELTAS_RUEDA = 10  # como mucho, cuántas veces se baja la lista buscando una conversación que no está a la vista
PASO_RUEDA = 600


def _buscar_en_lista(ctx: Contexto, item) -> bool:
    """Auditoría 3 dic («No aparece la conversación 0:1:… en la lista», 2 correos «avisa a soporte»): la lista de
    conversaciones es VIRTUAL (solo están en la página las filas que se ven; cada una con «position: absolute»). Al
    volver a la bandeja para abrir un chat, la lista sale arriba del todo y una conversación que en la lectura estaba
    más abajo (o que bajó porque otras recibieron mensajes) ya no está en la página. Se baja la lista con la rueda del
    ratón hasta que sale o hasta que deja de cambiar."""
    lista = ctx.loc(sel("bandeja_lista"))
    if not lista.count():
        return False
    antes = None
    for _ in range(VUELTAS_RUEDA):
        ids = _ids_visibles(ctx)
        if ids == antes:
            return False  # ya no baja más: no está
        antes = ids
        try:
            lista.first.hover()
            # Menos que lo que se ve de la lista: si se baja más de una pantalla, una fila puede quedar sin pintarse.
            caja = lista.first.bounding_box() or {}
            ctx.pagina.mouse.wheel(0, max(100, min(PASO_RUEDA, int((caja.get("height") or PASO_RUEDA) * 0.7))))
        except Exception as e:  # noqa: BLE001 — lista redibujada: se mira lo que haya
            log.debug("No se pudo bajar la lista de mensajes: %s", e)
        ctx.pagina.wait_for_timeout(ctx.rng.uniform(400, 700))
        if item.count():
            return True
    return item.count() > 0


def _id_de_la_persona(conv_id: str, uid_propio: str | None) -> str | None:
    """El número interno de la otra persona en «0:1:<id>:<id>» (TikTok los ordena de menor a mayor, así que no se
    sabe cuál es cuál sin el de la cuenta propia)."""
    ids = [p for p in conv_id.split(":")[2:] if p.isdigit()]
    if not uid_propio or uid_propio not in ids:
        return None
    otros = [i for i in ids if i != uid_propio]
    return otros[0] if len(otros) == 1 else None


def _abrir_por_enlace(ctx: Contexto, conv_id: str, uid_propio: str | None) -> bool:
    """Plan B (auditoría 3 dic): abrir la conversación con el enlace directo al chat de la persona. Solo vale si
    después la conversación marcada en la lista es justo esa: si no, no se lee (podría ser el chat de otra)."""
    otro = _id_de_la_persona(conv_id, uid_propio)
    if not otro:
        return False
    ctx.ir(url_chat(otro, empresa=ctx.empresa))
    abierta = ctx.loc(sel("chat_conversacion_abierta"))
    if not ctx.aparece(abierta, ctx.elemento_ms) or abierta.count() != 1:
        return False
    return (abierta.first.get_attribute("data-conv-id") or "") == conv_id


def leer_chat(ctx: Contexto, chat: ChatEnLista, aceptar: bool, uid_propio=None) -> ChatLeido:
    """`uid_propio`: función que da el número interno de la cuenta del bot (para el plan B del enlace directo)."""
    _ir_a_mensajes(ctx)
    if chat.solicitud and not _abrir_solicitudes(ctx, ctx.elemento_ms):
        raise ctx.error("No se encontró «Solicitudes de mensajes» para abrir una solicitud")
    conv_id = chat.conv_id.replace("\\", "").replace('"', "")
    item = ctx.pagina.locator(f'{sel("chat_conversacion").css}[data-conv-id="{conv_id}"]')
    if ctx.aparece(item) or _buscar_en_lista(ctx, item):
        item.first.click()
    elif not (uid_propio is not None and not chat.solicitud and _abrir_por_enlace(ctx, conv_id, uid_propio())):
        raise ctx.error(f"No aparece la conversación {chat.conv_id} en la lista")
    ctx.revisar()
    cabecera = ctx.loc(sel("chat_usuario"))
    if not ctx.aparece(ctx.loc(sel("chat_lista_mensajes")), ctx.carga_ms):
        ctx.revisar()
        raise ctx.error(f"No se abrió la conversación {chat.conv_id}")
    ctx.aparece(ctx.loc(sel("chat_mensaje")), 3_000)
    usuario = None
    if cabecera.count():
        m = re.match(r"^\s*@(\S+)\s*$", cabecera.first.inner_text() or "")
        usuario = m.group(1) if m else None

    aceptada = False
    recuadro = ctx.loc(sel("chat_solicitud"))
    if aceptar and recuadro.count() and recuadro.first.is_visible():
        try:
            aceptada = aceptar_solicitud(ctx)
        except ErrorPantalla as e:
            # Auditoría 28 nov: sin esto, una solicitud que no se puede aceptar cortaba la lectura de TODA la bandeja
            # en cada vuelta (y los chats de detrás no se leían nunca). Se leen sus mensajes igualmente.
            log.warning("No se pudo aceptar la solicitud de %s: %s", chat.conv_id, e.detalle)
    mensajes = _mensajes(ctx)
    ctx.revisar()
    return ChatLeido(usuario=usuario, mensajes=mensajes, aceptada=aceptada)


def seguidores_nuevos(ctx: Contexto) -> list[str]:
    # Solo /messages de verdad: /business-suite/messages (cuenta de empresa) también lleva «/messages» y allí no hay
    # barra de arriba (revisión 30 nov).
    if urlparse(ctx.pagina.url or "").path.rstrip("/") != "/messages":
        _ir_a_mensajes(ctx)  # cualquier página con la barra de arriba sirve; esta ya está mapeada
    abrir = ctx.loc(sel("notificaciones_abrir")).filter(visible=True)  # «Actividad» o la campana, la que se vea
    if not ctx.aparece(abrir):
        raise ctx.error("No aparece el botón de notificaciones («Actividad»)")
    abrir.first.click()
    ctx.revisar()
    pestana = ctx.loc(sel("notificaciones_seguidores")).filter(visible=True)
    if not ctx.aparece(pestana):
        raise ctx.error("No aparece la pestaña «Seguidores» de las notificaciones")
    pestana.first.click()
    ctx.revisar()
    ctx.pagina.wait_for_timeout(ctx.rng.uniform(1200, 2000))
    avisos = ctx.loc(sel("notificaciones_aviso")).filter(visible=True)
    leidos = []
    for i in range(min(avisos.count(), MAX_SEGUIDORES * 3)):
        aviso = avisos.nth(i)
        titulo, texto = aviso.locator(sel("notificaciones_aviso_usuario").css), aviso.locator(sel("notificaciones_aviso_texto").css)
        leidos.append((titulo.first.get_attribute("href") if titulo.count() else None,
                       texto.first.inner_text() if texto.count() else ""))
    ctx.pagina.keyboard.press("Escape")
    ctx.revisar()
    return usuarios_que_siguen(leidos, ctx.cuenta)


def usuarios_que_siguen(avisos: list[tuple[str | None, str]], cuenta: str) -> list[str]:
    """@usuarios de los avisos «empezó a seguirte» (enlace del título, texto del aviso), sin repetir ni la cuenta propia.
    Se mira el texto aunque se esté en la pestaña «Seguidores», por si la pestaña no se llegó a cambiar."""
    usuarios: list[str] = []
    for href, texto in avisos:
        m = re.match(r"^/@([^/?#]+)", href or "")
        if not m or not any(t in normalizar(texto).casefold() for t in TEXTOS_SEGUIDOR_NUEVO):
            continue
        if m.group(1).casefold() != cuenta.casefold() and m.group(1) not in usuarios:
            usuarios.append(m.group(1))
    return usuarios[:MAX_SEGUIDORES]
