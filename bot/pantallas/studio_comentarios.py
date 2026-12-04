"""TikTok Studio · comentarios (PLAN-OFICIAL §9 P1, tareas C1 y D3).

Leer: `leer_nuevos` (solo lee). Responder en público: `responder` (D3, desde el 25 nov se responde aquí y no
en la página del vídeo, porque abrir los comentarios del vídeo hace salir un captcha; Studio no).

Lee el JSON que la propia página pide al servidor (page.on("response")) bajando por la lista hasta llegar
a un comentario ya guardado (la lista va de más nuevo a más viejo) o al final. Lo que se escape se
recupera en el repaso por reel (C2).

POR CALIBRAR: URL de la página, ruta de su API, formato del JSON y orden de la lista. Sin sesión de
TikTok no se ha podido ver. No hay plan B por HTML hasta ver la página: si no llegan datos, error con
captura (es un error técnico: el bot hace una pausa corta y lo vuelve a intentar; 1 dic).
"""

from __future__ import annotations

from collections.abc import Callable

import logging

from bot.pantallas import AvisoTikTok, ErrorPantalla, ResultadoRespuesta
from bot.pantallas.comun import Contexto, Escucha, acercar, normalizar, teclear
from bot.pantallas.reel import ComentarioLeido, es_lista_comentarios, leer_api_comentarios
from bot.selectores import API_PUBLICAR_COMENTARIO, API_STUDIO_COMENTARIOS, URL_STUDIO_COMENTARIOS, sel

log = logging.getLogger("bot.pantallas.studio")

MAX_CARGAS = 30
MAX_REPASO = 150  # repaso completo: ~1.500 comentarios como mucho
PREFIJO = 40  # caracteres del comentario para reconocerlo en la página
MAX_TRAS_VISTO = 6  # vueltas que se deja a la página para pintar un comentario que ya llegó por la API
# 3 dic: vueltas seguidas sin que llegue ninguna tanda nueva de la API (la lista dejó de cargar) antes de dejarlo
# para más tarde. Antes se bajaba 150 veces (~4 min) para nada y el fallo gastaba uno de los 3 intentos.
MAX_SIN_DATOS = 25


def leer_nuevos(ctx: Contexto, conocido: Callable[[str], bool], max_cargas: int = MAX_CARGAS) -> list[ComentarioLeido]:
    """Comentarios de Studio desde el más nuevo hasta el primero ya conocido (incluido el lote donde aparece).
    Para el repaso completo se pasa `conocido` que siempre dice que no y más cargas: lee toda la lista."""
    leidos: dict[str, ComentarioLeido] = {}
    hubo_datos = False
    with Escucha(ctx.pagina, API_STUDIO_COMENTARIOS) as escucha:
        ctx.ir(URL_STUDIO_COMENTARIOS)
        if not ctx.aparece(ctx.loc(sel("studio_lista_comentarios")), ctx.carga_ms):
            ctx.revisar()
            raise ctx.error("No carga la lista de comentarios de TikTok Studio")
        ctx.revisar()
        hay_mas, llegado = True, False
        for vuelta in range(max_cargas):
            ctx.pagina.wait_for_timeout(ctx.rng.uniform(800, 1600))
            for datos in escucha.nuevos_json():
                lote, hay_mas_lote = leer_api_comentarios(datos)
                if not lote and not es_lista_comentarios(datos):
                    continue  # otra respuesta de la API de Studio, no la lista
                hubo_datos, hay_mas = True, hay_mas_lote
                leidos.update((c.id, c) for c in lote)
                llegado |= any(conocido(c.id) for c in lote)
            if llegado or (hubo_datos and not hay_mas) or (not hubo_datos and vuelta >= 4):
                break
            _bajar(ctx)  # 1 dic (auditoría): con el puntero sobre la lista (ver _bajar)
            ctx.revisar()
    if not hubo_datos:
        raise ctx.error("TikTok Studio no envió la lista de comentarios (¿cambió la página o su API?)")
    return list(leidos.values())


def _bajar(ctx: Contexto) -> None:
    """Baja por la lista de Studio para que cargue más.
    1 dic (auditoría): la rueda del ratón actúa sobre lo que hay BAJO el puntero. Al responder no se acercaba nada
    antes de girarla: con el puntero fuera de la lista (p. ej. en (0, 0) tras abrir Chrome, o encima del menú) la
    lista, que tiene su propio scroll, no se movía, no pedía más comentarios y tras 150 vueltas salía «No se encontró
    en Studio el comentario X». Ahora se acerca el último comentario (eso ya carga más) y se pone el puntero encima
    de la lista antes de girar la rueda."""
    ultimo = ctx.loc(sel("studio_comentario"))
    try:
        if ultimo.count():
            acercar(ultimo.last)
        caja = ctx.loc(sel("studio_lista_comentarios")).first.bounding_box(timeout=2_000)
        if caja and caja["width"] > 0 and caja["height"] > 0:
            # Centro de la lista, sin pasar de 300 px desde su borde (la lista puede ser más alta que la ventana).
            ctx.pagina.mouse.move(caja["x"] + caja["width"] / 2, caja["y"] + min(caja["height"] / 2, 300))
    except Exception as e:  # noqa: BLE001 — la lista se redibuja: se gira la rueda igualmente
        log.debug("No se pudo poner el puntero sobre la lista de Studio: %s", e)
    ctx.pagina.mouse.wheel(0, 1200)


def _no_encontrado(ctx: Contexto, detalle: str) -> ErrorPantalla:
    """3 dic: Studio no enseña el comentario (muy abajo en la lista, la lista no carga más o no lo pinta). No es un
    fallo de la respuesta: el ejecutor lo reintenta más tarde sin gastar intentos y, si se repite, responde desde la
    página del reel (`no_encontrado`)."""
    err = ctx.error(detalle)
    err.no_encontrado = True
    return err


def contar_respuestas(ctx: Contexto, comentario_id: str, max_cargas: int = MAX_REPASO) -> int | None:
    """3 dic. Solo lee: cuántas respuestas tiene el comentario según la API de Studio (`replyCount`). None si no se
    puede saber (no aparece en la lista o la API no trae el número). Sirve para reintentar una respuesta pública
    «dudosa» solo si es seguro que NO se publicó (0 respuestas): nunca se publica dos veces."""
    with Escucha(ctx.pagina, API_STUDIO_COMENTARIOS) as escucha:
        ctx.ir(URL_STUDIO_COMENTARIOS)
        if not ctx.aparece(ctx.loc(sel("studio_lista_comentarios")), ctx.carga_ms):
            ctx.revisar()
            raise ctx.error("No carga la lista de comentarios de TikTok Studio")
        ctx.revisar()
        hay_mas, sin_datos = True, 0
        for _ in range(max_cargas):
            ctx.pagina.wait_for_timeout(ctx.rng.uniform(900, 1600))
            llegaron = False
            for datos in escucha.nuevos_json():
                lote, hay_mas_lote = leer_api_comentarios(datos)
                if lote or es_lista_comentarios(datos):
                    hay_mas, llegaron = hay_mas_lote, True
                    for c in lote:
                        if c.id == comentario_id:
                            return c.respuestas
            sin_datos = 0 if llegaron else sin_datos + 1
            if not hay_mas or sin_datos > MAX_SIN_DATOS:
                return None
            _bajar(ctx)
            ctx.revisar()
    return None


def _item(ctx: Contexto, usuario: str, texto: str):
    usuario = usuario.strip().lstrip("@")
    item = ctx.loc(sel("studio_comentario")).filter(has=ctx.pagina.locator(f'a[href$="/@{usuario}" i]'))
    prefijo = normalizar(texto)[:PREFIJO]
    return item.filter(has_text=prefijo) if prefijo else item


def responder(ctx: Contexto, comentario_id: str, usuario: str, texto_comentario: str, texto: str,
              simulado: bool) -> ResultadoRespuesta:
    """Responde en público a un comentario desde Studio. Baja por la lista hasta verlo (lo reconoce por
    @usuario y texto), pulsa «Responder», escribe a ritmo humano y envía. En modo de prueba escribe y borra.
    "no_disponible" si Studio dice que el comentario ya no está (borrado).
    Como en el chat (auditoría 26 nov): un fallo ANTES de pulsar enviar lleva `sin_enviar` (se puede reintentar);
    uno DESPUÉS lleva `tras_enviar` (pudo publicarse: el ejecutor no la vuelve a publicar)."""
    try:
        return _responder(ctx, comentario_id, usuario, texto_comentario, texto, simulado)
    except (ErrorPantalla, AvisoTikTok) as e:
        if not getattr(e, "tras_enviar", False):
            e.sin_enviar = True
        raise
    except Exception as e:  # noqa: BLE001 — Playwright antes de pulsar enviar (lo de después ya va marcado)
        err = ErrorPantalla(f"Fallo antes de publicar la respuesta al comentario {comentario_id}: {e}")
        err.sin_enviar = True
        raise err from e


def _responder(ctx: Contexto, comentario_id: str, usuario: str, texto_comentario: str, texto: str,
               simulado: bool) -> ResultadoRespuesta:
    visto = False
    with Escucha(ctx.pagina, API_STUDIO_COMENTARIOS) as escucha:
        ctx.ir(URL_STUDIO_COMENTARIOS)
        if not ctx.aparece(ctx.loc(sel("studio_lista_comentarios")), ctx.carga_ms):
            ctx.revisar()
            raise ctx.error("No carga la lista de comentarios de TikTok Studio")
        ctx.revisar()
        # El buscador de Studio NO encuentra por @usuario (probado el 25 nov: «Aún no hay comentarios»):
        # se baja por la lista, que va de más nuevo a más viejo.
        item = _item(ctx, usuario, texto_comentario)
        hay_mas = True
        tras_visto = 0
        sin_datos = 0
        usuario_api = usuario
        for _ in range(MAX_REPASO):  # las respuestas pendientes pueden estar muy abajo en cuentas con mucho volumen
            ctx.pagina.wait_for_timeout(ctx.rng.uniform(900, 1600))
            llegaron = False
            for datos in escucha.nuevos_json():
                lote, hay_mas_lote = leer_api_comentarios(datos)
                if lote or es_lista_comentarios(datos):
                    hay_mas, llegaron = hay_mas_lote, True
                    for c in lote:
                        if c.id == comentario_id and not visto:
                            visto = True
                            # 1 dic (auditoría): «No se encontró en Studio el comentario X». Se buscaba con el
                            # @usuario y el texto guardados al detectarlo; si la persona cambió de @ o el texto
                            # guardado no es el que pinta Studio, el comentario llegaba por la API pero nunca
                            # aparecía en la página y se bajaba 150 veces (~4 min) para nada. Al verlo en la API
                            # se busca con lo que trae TikTok ahora.
                            if c.usuario.casefold() != usuario.strip().lstrip("@").casefold() or \
                                    normalizar(c.texto)[:PREFIJO] != normalizar(texto_comentario)[:PREFIJO]:
                                log.info("Comentario %s: Studio lo trae como @%s «%s»", comentario_id, c.usuario,
                                         normalizar(c.texto)[:PREFIJO])
                                item = _item(ctx, c.usuario, c.texto).or_(item)
                            usuario_api = c.usuario
            if item.count():
                break
            if not hay_mas and not visto:
                return "no_disponible"
            if visto:
                tras_visto += 1
                if tras_visto > MAX_TRAS_VISTO:
                    # 1 dic (auditoría): la API ya lo trajo pero la página no lo pinta con su texto (emojis,
                    # menciones o texto recortado). Último intento: el único comentario de esa persona en la lista.
                    # Si hay varios o ninguno, error (no se responde a ciegas).
                    suyo = _item(ctx, usuario_api, "")
                    if suyo.count() == 1:
                        log.info("Comentario %s: se reconoce solo por @%s", comentario_id, usuario_api)
                        item = suyo
                        break
                    raise _no_encontrado(ctx, f"No se encontró en Studio el comentario {comentario_id} "
                                              f"(TikTok lo envía, pero la página no lo muestra)")
            else:
                sin_datos = 0 if llegaron else sin_datos + 1
                if sin_datos > MAX_SIN_DATOS:
                    raise _no_encontrado(ctx, f"No se encontró en Studio el comentario {comentario_id} "
                                              f"(la lista dejó de cargar)")
            _bajar(ctx)
            ctx.revisar()
        else:
            raise _no_encontrado(ctx, f"No se encontró en Studio el comentario {comentario_id}")
    item = item.first
    item.hover()
    boton = item.locator(sel("studio_comentario_responder").css)
    if not ctx.aparece(boton):
        raise ctx.error(f"No aparece «Responder» en el comentario {comentario_id}")
    boton.first.click()
    editor = ctx.loc(sel("studio_editor_respuesta"))
    if not ctx.aparece(editor):
        raise ctx.error("No aparece el cuadro para escribir la respuesta en Studio")
    editor = editor.first
    ctx.revisar()

    teclear(ctx, editor, texto)
    ctx.revisar()
    if normalizar(texto) not in normalizar(editor.input_value()):
        editor.fill("")
        raise ctx.error("El texto escrito en la respuesta no coincide")
    if simulado:
        editor.fill("")
        ctx.revisar()
        return "ok"

    enviar = ctx.loc(sel("studio_boton_enviar"))
    if not ctx.aparece(enviar):
        editor.fill("")
        raise ctx.error("No aparece el botón de enviar la respuesta en Studio")
    # CONFIRMADO en el primer envío real (25 nov): Studio publica en /api/comment/publish/ (200).
    try:
        with ctx.pagina.expect_response(lambda r: API_PUBLICAR_COMENTARIO in r.url, timeout=ctx.verificar_ms) as info:
            enviar.first.click()
        respuesta = info.value
        ok_servidor = respuesta.ok
        try:  # TikTok suele contestar 200 con status_code ≠ 0 cuando rechaza (spam, demasiado rápido)
            cuerpo = respuesta.json()
            if isinstance(cuerpo, dict) and cuerpo.get("status_code", 0) not in (0, "0"):
                ok_servidor = False
                log.warning("TikTok rechazó la respuesta: %s", cuerpo.get("status_msg") or cuerpo.get("status_code"))
        except Exception:  # noqa: BLE001 — sin JSON: vale el código HTTP
            pass
        log.info("Respuesta publicada desde Studio: %s %s ok=%s", respuesta.status, respuesta.url.split("?")[0], ok_servidor)
    except Exception as e:  # noqa: BLE001 — sin respuesta reconocible: se mira la página
        log.warning("Sin respuesta reconocible al publicar en Studio: %s", e)
        ok_servidor = None
    # Ya se pulsó enviar. Salvo que TikTok la haya rechazado, pudo publicarse: los fallos van con `tras_enviar`.
    try:
        ctx.revisar()
        # Al publicarse, Studio vacía o cierra el cuadro.
        vacio = (not editor.is_visible()) or normalizar(editor.input_value()) == ""
    except (ErrorPantalla, AvisoTikTok) as e:
        e.tras_enviar = ok_servidor is not False
        raise
    except Exception as e:  # noqa: BLE001
        err = ErrorPantalla(f"Fallo al comprobar la respuesta al comentario {comentario_id}: {e}")
        err.tras_enviar = ok_servidor is not False
        raise err from e
    if ok_servidor is False:
        raise ctx.error(f"TikTok rechazó la respuesta al comentario {comentario_id}")  # no salió: se puede reintentar
    if ok_servidor or vacio:  # el servidor dijo que sí (status_code 0) o Studio vació el cuadro
        return "ok"
    err = ctx.error(f"No se pudo confirmar la respuesta al comentario {comentario_id}")
    err.tras_enviar = True
    raise err
