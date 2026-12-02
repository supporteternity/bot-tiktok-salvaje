"""PantallasTikTok: la implementación real (Playwright) del contrato `Pantallas` sobre el Navegador del bot.

- Tras cada paso se llama al vigía (`vigia.revisar`): si hay aviso, captcha, verificación o sesión
  cerrada, lanza AvisoTikTok y el núcleo decide. Desde el 1 dic (decisión del usuario) un aviso de TikTok solo se
  apunta y el bot sigue; captcha, verificación y sesión cerrada sí lo paran hasta que una persona lo mire. Nunca se
  resuelve nada solo.
- En `modo_prueba` (simulado=True) se hace todo menos pulsar enviar/publicar.
- La cuenta propia y la velocidad de tecleo se leen de `config` en cada llamada (el panel puede cambiarlas).
- Cuenta de empresa (30 nov, la del cliente lo es): la primera vez que TikTok lleva al bot al «Centro para empresas»
  se apunta (`cuenta_empresa` en config + evento con captura) y se repite lo que se estaba haciendo con la escena de
  empresa (ver chat.py). Solo si ni así se puede escribir un privado, el aviso sube y el bot para. La bandeja y los
  seguidores, si con cuenta de empresa no se pueden leer, se saltan (con un evento) sin parar al bot.
"""

from __future__ import annotations

import logging
import random
import sqlite3
import time
from datetime import UTC, datetime
from urllib.parse import urlparse

from playwright.sync_api import Error as ErrorPlaywright

from bot import config, vigilante
from bot.pantallas import AvisoTikTok, ErrorPantalla, InfoPerfil, ResultadoEnvio, ResultadoFijado, ResultadoRespuesta, vigia
from bot.pantallas import bandeja, chat, perfil, reel, studio_comentarios
from bot.pantallas.comun import Contexto
from bot.selectores import (RUTA_CENTRO_EMPRESAS, URL_BASE, URL_EN_BLANCO, URL_STUDIO_COMENTARIOS, sel, url_mensajes,
                            url_perfil)

log = logging.getLogger("bot.pantallas.tiktok")

REINTENTAR_LECTURA_EMPRESA_S = 6 * 3600  # cuenta de empresa: bandeja/seguidores bloqueados → otro intento a las 6 h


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
        self.ids_empresa: dict[str, str] = {}  # cuenta de empresa: @usuario → número interno (leído del perfil)
        # Cuenta de empresa: lecturas (bandeja / seguidores) que TikTok no deja hacer → hasta cuándo no se reintentan.
        # Sin esto, cada 4–8 min se volvía a abrir la página, el vigía guardaba otra captura (~240 al día) y se
        # visitaba TikTok para nada (auditoría 30 nov, M1). El evento sale una vez por lectura y arranque.
        self._lectura_bloqueada: dict[str, float] = {}
        self._lectura_avisada: set[str] = set()
        # Pestaña caída (la «carita triste» de Chrome, p. ej. sin memoria tras días abierta): Playwright solo lo
        # avisa con este evento; `is_closed()` sigue diciendo que está abierta y todo falla para siempre.
        self.caida = False
        self.captura_sesion: str | None = None
        self._captura_sesion_t: float | None = None
        pagina = getattr(nav, "pagina", None)
        if hasattr(pagina, "on"):
            pagina.on("crash", lambda *_: setattr(self, "caida", True))

    def comprobar_navegador(self) -> None:
        """Cada vuelta del bucle (también en pausa o parado): si cerraron Chrome, NavegadorCerrado.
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
                        tecleo_ms=tecleo, rng=self.rng, atajo=self.atajo, empresa=self.es_empresa(),
                        ids=self.ids_empresa, **self.esperas)

    # ------------------------------------------------------------ cuenta de empresa (30 nov)

    def es_empresa(self) -> bool:
        return bool(config.leer(self.conn, "cuenta_empresa"))

    def _marcar_empresa(self, detalle: str, captura: str | None = None) -> None:
        """Apunta que la cuenta es de empresa (una vez): config + evento con captura del Centro para empresas (sirve
        para calibrar la vía de empresa con la cuenta real)."""
        if self.es_empresa():
            return
        if captura is None:
            try:
                captura = str(self.nav.captura("centro-empresas-detectado")[0])
            except Exception as e:  # noqa: BLE001 — sin captura también se apunta
                log.warning("No se pudo guardar la captura: %s", e)
        config.guardar(self.conn, "cuenta_empresa", True)
        log.warning("Cuenta de empresa: desde ahora los chats se abren con la escena de empresa (%s)", detalle)
        with self.conn:
            self.conn.execute("INSERT INTO eventos (tipo, detalle, captura, creado_en) VALUES "
                              "('cuenta_empresa_detectada', ?, ?, ?)",
                              (detalle, captura, datetime.now(UTC).isoformat(timespec="seconds")))

    def _con_empresa(self, hacer):
        """Hace `hacer(ctx)`. Si TikTok lleva al Centro para empresas y la cuenta aún no constaba como de empresa, lo
        apunta y lo repite UNA vez con la escena de empresa. Nunca se repite si ya se pulsó enviar (`tras_enviar`):
        no se sabe si salió. Con la cuenta ya marcada, el aviso sube tal cual (la vía de empresa tampoco sirve)."""
        ctx = self.contexto()
        try:
            return hacer(ctx)
        except AvisoTikTok as e:
            if e.clase != "cuenta_empresa" or ctx.empresa:
                raise
            self._marcar_empresa(e.detalle, e.captura)
            if getattr(e, "tras_enviar", False):
                raise
            log.info("Se repite con la escena de empresa")
        return hacer(self.contexto())

    def _lectura(self, hacer, que: str):
        """Bandeja y seguidores con cuenta de empresa: si ni con la escena de empresa se pueden abrir, no es motivo
        para parar al bot (lo importante, los privados, va aparte): se salta la lectura y se apunta una vez.
        Devuelve None (no `[]`): una lectura que no se pudo hacer no es una bandeja vacía. Si se tomara por vacía, la
        primera vez se apuntaría «bandeja vacía» y, el día que se pudiera leer, todo lo antiguo parecería nuevo
        (respuestas a chats viejos y bienvenidas a todos los seguidores)."""
        if time.monotonic() < self._lectura_bloqueada.get(que, 0):
            return None
        try:
            return self._con_empresa(hacer)
        except AvisoTikTok as e:
            if e.clase != "cuenta_empresa":
                raise
            self._lectura_bloqueada[que] = time.monotonic() + REINTENTAR_LECTURA_EMPRESA_S
            if que not in self._lectura_avisada:
                self._lectura_avisada.add(que)
                log.warning("Cuenta de empresa: TikTok no deja leer %s fuera del Centro para empresas; se salta", que)
                with self.conn:
                    self.conn.execute(
                        "INSERT INTO eventos (tipo, detalle, captura, creado_en) VALUES ('bandeja_empresa', ?, ?, ?)",
                        (f"Con la cuenta de empresa no se puede leer {que}: {e.detalle}", e.captura,
                         datetime.now(UTC).isoformat(timespec="seconds")))
            return None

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
        self.acepto_solicitud = False

        def una_vez(ctx: Contexto) -> ResultadoEnvio:
            try:
                return chat.enviar(ctx, usuario, texto, simulado, solo_si_nuevo, user_id=user_id)
            finally:  # se acumula: si el primer intento aceptó una solicitud y se repite, sigue contando
                self.acepto_solicitud |= ctx.acepto_solicitud

        return self._con_empresa(una_vez)

    def leer_bandeja(self):
        return self._lectura(bandeja.leer_lista, "la bandeja de mensajes")

    def leer_chat(self, chat_en_lista, aceptar: bool):
        try:
            return self._con_empresa(lambda ctx: bandeja.leer_chat(ctx, chat_en_lista, aceptar))
        except AvisoTikTok as e:
            if e.clase != "cuenta_empresa":
                raise
            raise ErrorPantalla(f"Con la cuenta de empresa no se pudo abrir la conversación: {e.detalle}", e.captura) from e

    def seguidores_nuevos(self) -> list[str] | None:
        return self._lectura(bandeja.seguidores_nuevos, "los seguidores nuevos")

    def dm_ya_enviado(self, usuario: str, user_id: str | None = None) -> bool | None:
        return self._con_empresa(lambda ctx: chat.ya_enviado(ctx, usuario, user_id=user_id))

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
        carga = self.esperas.get("carga_ms", 20_000)
        pagina.goto(url_mensajes(self.es_empresa()), wait_until="domcontentloaded", timeout=carga)
        pagina.wait_for_timeout(2_000)
        if urlparse(pagina.url).path.startswith(RUTA_CENTRO_EMPRESAS):
            # Cuenta de empresa (30 nov): TikTok lleva los mensajes al Centro para empresas. No es un aviso: se apunta
            # y la sesión se mira en el perfil propio (página normal que trae el JSON con la cuenta iniciada).
            self._marcar_empresa(f"Al comprobar la sesión, TikTok llevó a {pagina.url}")
            cuenta = (config.leer(self.conn, "cuenta") or "").strip().lstrip("@")
            pagina.goto(url_perfil(cuenta) if cuenta else URL_BASE, wait_until="domcontentloaded", timeout=carga)
            pagina.wait_for_timeout(2_000)
        try:
            html = pagina.content()
        except ErrorPlaywright:  # «la página está navegando» (p. ej. una redirección tardía): se espera y otra vez
            pagina.wait_for_timeout(1_500)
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

        def mirar(url: str, nombres: tuple[str, ...], c: Contexto = ctx) -> None:
            vistos: list[str] = []
            c.ir(url)
            for nombre in nombres:
                if not c.aparece(c.loc(sel(nombre)), c.elemento_ms):
                    vistos.append(f"{nombre} ({url})")
            c.revisar()  # p. ej. TikTok llevó al Centro para empresas mientras se esperaba (D65)
            fallos.extend(vistos)  # solo si no hubo aviso: un intento que acabó en el Centro para empresas no cuenta

        mirar(url_perfil(ctx.cuenta), ("perfil_pagina", "icono_perfil_propio"))
        try:  # cuenta de empresa (30 nov): la bandeja, con la escena de empresa
            self._con_empresa(lambda c: mirar(url_mensajes(c.empresa), ("icono_mensajes", "chat_conversacion"), c))
        except AvisoTikTok as e:
            if e.clase != "cuenta_empresa":
                raise
            fallos.append("mensajes (cuenta de empresa: TikTok lleva al Centro para empresas)")
        # Studio y no la página del vídeo: abrir los comentarios del vídeo hace salir un captcha (25 nov).
        if self.conn.execute("SELECT 1 FROM reels WHERE activo = 1 LIMIT 1").fetchone():
            mirar(URL_STUDIO_COMENTARIOS, ("studio_lista_comentarios", "studio_comentario"))
        self.en_blanco()
        return (not fallos), ("todo encontrado" if not fallos else "no se encontró: " + ", ".join(fallos))
