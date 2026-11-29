"""PantallasTikTok: la implementación real (Playwright) del contrato `Pantallas` sobre el Navegador del bot.

- Tras cada paso se llama al vigía (`vigia.revisar`): si hay aviso, captcha, verificación o sesión
  cerrada, lanza AvisoTikTok y el bucle frena. Nunca se resuelve nada solo.
- En `modo_prueba` (simulado=True) se hace todo menos pulsar enviar/publicar.
- La cuenta propia y la velocidad de tecleo se leen de `config` en cada llamada (el panel puede cambiarlas).
"""

from __future__ import annotations

import random
import sqlite3
import time

from playwright.sync_api import Error as ErrorPlaywright

from bot import config, vigilante
from bot.pantallas import InfoPerfil, ResultadoEnvio, ResultadoFijado, ResultadoRespuesta, vigia
from bot.pantallas import bandeja, chat, perfil, reel, studio_comentarios
from bot.pantallas.comun import Contexto
from bot.selectores import URL_EN_BLANCO, URL_MENSAJES, URL_STUDIO_COMENTARIOS, sel, url_perfil


class NavegadorCerrado(BaseException):
    """La ventana de Chrome del bot se cerró. Hereda de BaseException a propósito: no es un error técnico
    más (el bucle no debe contarlo ni pausarse 30 min); el proceso termina y el servicio lo reabre."""


class PantallasTikTok:
    def __init__(self, nav, conn: sqlite3.Connection, rng: random.Random | None = None, **esperas: int):
        self.nav, self.conn = nav, conn
        self.rng = rng or random.Random()
        self.esperas = esperas  # carga_ms / elemento_ms / verificar_ms (los tests las acortan)
        self.atajo = chat.Atajo()  # enlace directo al chat: se recuerda mientras el bot está abierto
        self.acepto_solicitud = False  # el último enviar_dm aceptó una solicitud de mensajes (auditoría 28 nov)
        # Pestaña caída (la «carita triste» de Chrome, p. ej. sin memoria tras días abierta): Playwright solo lo
        # avisa con este evento; `is_closed()` sigue diciendo que está abierta y todo falla para siempre.
        self.caida = False
        self.captura_sesion: str | None = None
        self._captura_sesion_t: float | None = None
        pagina = getattr(nav, "pagina", None)
        if hasattr(pagina, "on"):
            pagina.on("crash", lambda *_: setattr(self, "caida", True))

    def comprobar_navegador(self) -> None:
        """Cada vuelta del bucle (también en pausa o frenado): si cerraron Chrome, NavegadorCerrado.
        Se le pregunta de verdad al navegador: mientras el bot duerme, Playwright no se entera del cierre y
        `is_closed()` seguiría diciendo que está abierta."""
        self._vivo()
        try:
            self.nav.pagina.evaluate("1")
        except ErrorPlaywright as e:
            if self.caida or self.nav.pagina.is_closed() or "crash" in str(e).lower():
                raise NavegadorCerrado() from None
            raise

    def _vivo(self) -> None:
        pagina = getattr(self.nav, "pagina", None)
        if pagina is None or self.caida or pagina.is_closed():
            raise NavegadorCerrado()

    def contexto(self) -> Contexto:
        self._vivo()
        cuenta = (config.leer(self.conn, "cuenta") or "").strip().lstrip("@")
        tecleo = tuple(config.leer(self.conn, "velocidad_tecleo_ms"))
        return Contexto(nav=self.nav, cuenta=cuenta, revisar=lambda: self._revisar(cuenta),
                        tecleo_ms=tecleo, rng=self.rng, atajo=self.atajo, **self.esperas)

    def _revisar(self, cuenta: str) -> None:
        """El vigía tras cada paso. Cada paso es también un toque para el vigilante de cuelgues (D68): una lectura
        larga que sigue avanzando nunca se toma por un cuelgue."""
        vigilante.latido()
        vigia.revisar(self.nav, cuenta)

    # ------------------------------------------------------------ contrato Pantallas

    def abrir_perfil(self, usuario: str) -> InfoPerfil:
        return perfil.abrir(self.contexto(), usuario)

    def enviar_dm(self, usuario: str, texto: str, simulado: bool, solo_si_nuevo: bool = False,
                  user_id: str | None = None) -> ResultadoEnvio:
        ctx = self.contexto()
        self.acepto_solicitud = False
        try:
            return chat.enviar(ctx, usuario, texto, simulado, solo_si_nuevo, user_id=user_id)
        finally:
            self.acepto_solicitud = ctx.acepto_solicitud

    def leer_bandeja(self):
        return bandeja.leer_lista(self.contexto())

    def leer_chat(self, chat_en_lista, aceptar: bool):
        return bandeja.leer_chat(self.contexto(), chat_en_lista, aceptar)

    def seguidores_nuevos(self) -> list[str]:
        return bandeja.seguidores_nuevos(self.contexto())

    def dm_ya_enviado(self, usuario: str, user_id: str | None = None) -> bool | None:
        return chat.ya_enviado(self.contexto(), usuario, user_id=user_id)

    def responder(self, reel_id: str, comentario_id: str, texto: str, simulado: bool) -> ResultadoRespuesta:
        fila = self.conn.execute(
            "SELECT k.usuario, c.texto FROM comentarios c JOIN contactos k ON k.user_id = c.user_id WHERE c.id = ?",
            (comentario_id,),
        ).fetchone()
        if fila is None:
            return "no_disponible"
        # Desde TikTok Studio (25 nov): abrir los comentarios en la página del vídeo hace salir un captcha.
        return studio_comentarios.responder(self.contexto(), comentario_id, fila["usuario"], fila["texto"] or "",
                                            texto, simulado)

    def publicar_fijado(self, reel_id: str, texto: str, simulado: bool) -> ResultadoFijado:
        return reel.publicar_fijado(self.contexto(), reel_id, texto, simulado)

    def en_blanco(self) -> None:
        self._vivo()
        self.nav.pagina.goto(URL_EN_BLANCO)

    def cuenta_en_sesion(self) -> str | None:
        """@ de la cuenta con la sesión iniciada en el Chrome del bot (None = no hay sesión). Solo mira.
        Captcha y avisos siguen lanzando AvisoTikTok; «sin sesión» no, porque es justo lo que se pregunta."""
        self._vivo()
        pagina = self.nav.pagina
        pagina.goto(URL_MENSAJES, wait_until="domcontentloaded", timeout=self.esperas.get("carga_ms", 20_000))
        pagina.wait_for_timeout(2_000)
        html = pagina.content()
        aviso = vigia.analizar(html, pagina.url, "")
        if aviso is not None and aviso[0] != "sesion_cerrada":
            vigia.revisar(self.nav, "")
        usuario = vigia.usuario_en_sesion(html)
        if usuario is not None:
            self.captura_sesion, self._captura_sesion_t = None, None
        elif self._captura_sesion_t is None or time.monotonic() - self._captura_sesion_t > 3600:
            # Sin sesión se mira cada 5 min: una captura por hora basta (cada una pesa ~1 MB y no se borran hasta
            # dentro de unos días).
            try:
                png, _ = self.nav.captura("sin-sesion")
                self.captura_sesion, self._captura_sesion_t = str(png), time.monotonic()
            except Exception:  # noqa: BLE001 — sin captura también se avisa
                self.captura_sesion = None
        return usuario

    def autoprueba(self) -> tuple[bool, str]:
        """Abre perfil propio, mensajes y el reel más reciente SIN actuar y comprueba los selectores."""
        ctx = self.contexto()
        if not ctx.cuenta:
            return False, "falta la cuenta propia en Ajustes"
        fallos: list[str] = []

        def mirar(url: str, nombres: tuple[str, ...]) -> None:
            ctx.ir(url)
            for nombre in nombres:
                if not ctx.aparece(ctx.loc(sel(nombre)), ctx.elemento_ms):
                    fallos.append(f"{nombre} ({url})")
            ctx.revisar()  # p. ej. TikTok llevó al Centro para empresas mientras se esperaba (D65)

        mirar(url_perfil(ctx.cuenta), ("perfil_pagina", "icono_perfil_propio"))
        mirar(URL_MENSAJES, ("icono_mensajes", "chat_conversacion"))
        # Studio y no la página del vídeo: abrir los comentarios del vídeo hace salir un captcha (25 nov).
        if self.conn.execute("SELECT 1 FROM reels WHERE activo = 1 LIMIT 1").fetchone():
            mirar(URL_STUDIO_COMENTARIOS, ("studio_lista_comentarios", "studio_comentario"))
        self.en_blanco()
        return (not fallos), ("todo encontrado" if not fallos else "no se encontró: " + ", ".join(fallos))
