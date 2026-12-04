"""Ejecutor: máquina de estados de un comentario (PLAN-OFICIAL §1, §6).

Cada llamada a `paso(ahora)` hace COMO MUCHO UNA acción de escritura en TikTok, en este orden:
1. Recuperar un comentario que se quedó en `dm_enviando` (corte a mitad de envío): nunca reenvía a ciegas.
2. Pasar a `en_cola` los `error` cuya espera de reintento (10/30 min) ya pasó.
3. §17: mensajes privados de la tabla `envios` (respuestas en la conversación, seguimiento, bienvenida). Las
   respuestas en la conversación van primero: el instructivo pide contestar «de inmediato».
4. Respuestas públicas pendientes (`resp_pendiente`, `alt_pendiente`, `rec_pendiente`), si el ritmo deja.
5. El siguiente comentario en cola (reglas.siguiente): mensaje privado, o en `solo_publicas` pasa a `alt_pendiente`.
   Antes de mandar el enlace se mira el chat (D36): si ya hay mensajes nuestros, no se manda otra vez.

1 dic (decisión del usuario): nada deja la cola parada. Un privado que no sale tras `intentos_dm_antes_de_publica`
intentos (3 como mucho) pasa a la respuesta pública de privados cerrados («escríbenos», D47); una respuesta pública
que sigue fallando acaba en `error_final`; un fallo inesperado del propio bot con un comentario o un envío cuenta como
un intento de ese comentario o envío, y el bot sigue con los demás.
"""

from __future__ import annotations

import logging
import random
import re
import sqlite3
import time as reloj
from dataclasses import dataclass
from datetime import datetime, timedelta

from bot import config, db, reglas, textos
from bot.freno import Freno, Resultado
from bot.pantallas import AvisoTikTok, ChatSinConfirmar, ErrorPantalla, InfoPerfil, Pantallas
from bot.ritmo import _fecha, iso

log = logging.getLogger("bot.ejecutor")

# Con el cupo general lleno, a quien se miró y no sigue la cuenta no se le vuelve a mirar en este tiempo.
VOLVER_A_MIRAR = timedelta(hours=12)
ESPERAS_REINTENTO = (timedelta(minutes=10), timedelta(minutes=30), timedelta(minutes=90))
MAX_REINTENTOS = len(ESPERAS_REINTENTO)
# Resultado de la persona cuando TikTok no dejó que le llegara el mensaje privado (D47). No es CON_INFO: sigue en
# la etapa A y, si escribe, recibe el enlace.
NO_ENTREGADO = "dm_no_entregado"
# Mensaje privado pedido a mano desde el Registro («Enviar mensaje privado ahora»): el texto «dm» de siempre.
A_MANO = "dm_manual"
PUBLICA_A_MANO = "publica_manual"  # botón «Comentar en público ahora» del Registro (27 nov)
# Respuesta pública a punto de publicarse o publicada sin guardar aún (auditoría 29 nov #1). Solo dura un paso.
PUBLICANDO = "resp_enviando"
# Evento: no se pudo confirmar que el chat abierto era el de la persona; no se le escribió (30 nov).
CHAT_SIN_CONFIRMAR = "chat_sin_confirmar"
# Respuestas públicas pendientes de un comentario (cada una con sus propios reintentos).
PENDIENTES_PUBLICAS = ("resp_pendiente", "alt_pendiente", "rec_pendiente")
# 1 dic (decisión del usuario): intentos del privado a quien comentó antes de contestarle en público «mándame mensaje»
# (clave `intentos_dm_antes_de_publica`: 3 por defecto y como máximo; antes hasta 5).
INTENTOS_DM = (1, 3)
# 1 dic (decisión del usuario): los mensajes privados de la conversación (bienvenida, seguimiento, a mano…) también
# se intentan 3 veces en total como mucho (antes 4: el primero y 3 reintentos).
INTENTOS_ENVIO = 3
# 1 dic (decisión del usuario): la respuesta pública, 3 intentos en total como mucho (antes 4).
INTENTOS_PUBLICA = 3
# 3 dic (prioridad del cliente: a todo el que recibe el privado se le contesta en su comentario). En el registro del
# cliente las respuestas se perdían por fallos pasajeros que gastaban los 3 intentos en ~1 h: «No se encontró en
# Studio el comentario» (3 veces el 7713765065165619998), «Page.goto: Timeout», «Target page… has been closed». Esos
# fallos (y los avisos de TikTok que no paran al bot) ya no gastan intentos: la respuesta se aplaza con espera
# creciente (~28 h en total) y, si Studio sigue sin encontrar el comentario, se responde desde la página del reel.
ESPERAS_APLAZO = (timedelta(minutes=15), timedelta(minutes=30), timedelta(hours=1), timedelta(hours=2),
                  timedelta(hours=4), timedelta(hours=8), timedelta(hours=12))
MAX_APLAZOS = len(ESPERAS_APLAZO)
# Tras estos aplazos por «Studio no lo encuentra», se prueba desde el reel (abrir los comentarios del vídeo puede sacar
# un captcha, 25 nov: por eso no a la primera).
AL_REEL_TRAS = 2
# Una respuesta «dudosa» (pudo salir) solo se reintenta si TikTok dice que el comentario no tiene NINGUNA respuesta.
# Se espera antes de mirarlo para que el número de respuestas de TikTok esté al día.
ESPERA_COMPROBAR = timedelta(minutes=30)
# Fallos de la página que no dependen de la respuesta: se reintenta más tarde (aplazo), sin gastar intentos.
_PASAJERO = re.compile(
    r"timeout|target page, context or browser has been closed|has been closed|execution context was destroyed|"
    r"net::err_|not attached to the dom|no carga la lista de comentarios|no se encontró en studio", re.IGNORECASE)
# 1 dic (de raíz, mensajes seguidos a una misma persona en el CSV del cliente): el bot nunca le manda dos privados a la
# misma persona con menos de esto entre uno y otro, salvo que ella haya escrito entre medias (o que el dueño lo pida a
# mano desde el Registro). Cada privado que sale (o que pudo salir) queda en `mensajes` (de = 'bot').
ENTRE_PRIVADOS = reglas.ENTRE_PRIVADOS
RECHAZADO = reglas.PRIVADO_RECHAZADO  # clase en `mensajes` de un privado que TikTok no dejó pasar (7195)
SIMULADO = reglas.PRIVADO_SIMULADO  # clase en `mensajes` de un privado del modo de prueba (no salió)


def id_tiktok(user_id: str | None) -> str | None:
    """El número interno de TikTok de la persona, o None si aún no se sabe (fichas provisionales «u:usuario»).
    Con él, el chat se abre con el enlace directo (auditoría 28 nov)."""
    return user_id if user_id and user_id.isdigit() else None


@dataclass(frozen=True)
class Paso:
    trabajo: bool  # se avanzó algo (estado o acción)
    espera_hasta: datetime | None = None  # si no se pudo actuar por ritmo, cuándo volver
    freno: Resultado | None = None  # resultado del freno: aviso de TikTok (1 dic: casi siempre solo informativo) o errores
    problema: str | None = None  # algo que necesita a una persona (p. ej. no hay textos)
    comentario_id: str | None = None


class Ejecutor:
    def __init__(self, conn: sqlite3.Connection, pantallas: Pantallas, ritmo, freno: Freno, rng: random.Random | None = None):
        self.conn = conn
        self.pantallas = pantallas
        self.ritmo = ritmo
        self.freno = freno
        self.rng = rng or random.Random()
        self._inicio = reloj.monotonic()  # inicio del paso en curso: cada acción guarda cuánto tardó (27 nov)

    def _ms(self) -> int:
        return max(1, round((reloj.monotonic() - self._inicio) * 1000))

    # ------------------------------------------------------------ utilidades de base

    def _comentario(self, cid: str) -> sqlite3.Row:
        return self.conn.execute(
            "SELECT c.*, p.usuario, p.nombre, p.resultado AS resultado_contacto, p.contactado, p.etapa "
            "FROM comentarios c JOIN contactos p ON p.user_id = c.user_id WHERE c.id = ?",
            (cid,),
        ).fetchone()

    def _estado(self, cid: str, estado: str, ahora: datetime, **extra) -> None:
        if estado in ("dm_enviado", "completado", "completado_cerrado", "completado_publica", "completado_recordatorio",
                      "saltado_contactado"):
            extra.setdefault("ultimo_error", None)  # salió bien: el panel no debe enseñar un error viejo
            extra.setdefault("publica_de", None)  # 3 dic: ya no hay respuesta pública a medias
        campos = ", ".join(f"{k} = ?" for k in extra)
        sql = f"UPDATE comentarios SET estado = ?, actualizado_en = ?{', ' + campos if campos else ''} WHERE id = ?"
        with db.junto(self.conn):
            self.conn.execute(sql, (estado, iso(ahora), *extra.values(), cid))

    def _accion(self, tipo: str, c: sqlite3.Row, resultado: str, ahora: datetime, texto_id: int | None = None,
                seguidor: bool = False) -> None:
        with db.junto(self.conn):
            self.conn.execute(
                "INSERT INTO acciones (tipo, comentario_id, reel_id, texto_id, resultado, hecho_en, seguidor, duracion_ms) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (tipo, c["id"], c["reel_id"], texto_id, resultado, iso(ahora), int(seguidor), self._ms()),
            )

    def _hay_textos(self, tipo: str) -> bool:
        return self.conn.execute("SELECT 1 FROM textos WHERE tipo = ? AND activo = 1 LIMIT 1", (tipo,)).fetchone() is not None

    @staticmethod
    def _listo(c: sqlite3.Row, ahora: datetime) -> bool:
        """¿Ya pasó la espera de reintento? (sin intentos fallidos, siempre listo)"""
        if c["intentos"] == 0:
            return True
        espera = ESPERAS_REINTENTO[min(c["intentos"], MAX_REINTENTOS) - 1]
        return ahora >= _fecha(c["actualizado_en"]) + espera

    # ------------------------------------------------------------ paso principal

    def paso(self, ahora: datetime) -> Paso:
        self._inicio = reloj.monotonic()
        cfg = config.leer_todo(self.conn)
        self._reponer_si_toca(cfg, ahora)
        self._reparar_a_medias(cfg, ahora)
        self._respuestas_cortadas(ahora)

        esperas: list[datetime] = []

        # 1. recuperación tras un corte en dm_enviando. 1 dic: abrir su chat es una acción más; si un aviso de TikTok
        # acaba de dejar la pausa del ritmo en marcha, espera su turno (antes el aviso frenaba al bot entero).
        fila = self.conn.execute("SELECT id FROM comentarios WHERE estado = 'dm_enviando' ORDER BY comentado_en LIMIT 1").fetchone()
        turno = getattr(self.ritmo, "proxima_accion", None)
        if fila and isinstance(turno, datetime) and ahora < turno:
            esperas.append(turno)
        elif fila:
            return self._recuperar(self._comentario(fila["id"]), cfg, ahora)

        # 2. errores cuya espera ya pasó → vuelven a la cola
        maximo = self._intentos_dm()  # 1 dic (auditoría): una lectura por paso, no una por comentario en «error»
        for f in self.conn.execute("SELECT id FROM comentarios WHERE estado = 'error'").fetchall():
            c = self._comentario(f["id"])
            if c["intentos"] >= maximo:
                # Auditoría 1 dic: fila de antes del cambio (cuando se podía insistir hasta 5): ya agotó sus intentos.
                self._privado_a_publica(c, c["intentos"], c["ultimo_error"] or "sin detalle", ahora)
                continue
            if self._listo(c, ahora):
                self._estado(c["id"], "en_cola", ahora)

        # 3. mensajes privados fuera de comentarios (§17)
        hecho = self._envios(ahora, esperas)
        if hecho is not None:
            return hecho

        # 4. respuestas públicas pendientes. 3 dic: también las «dudosas» (pudo salir) si TikTok deja comprobar que
        # el comentario no tiene ninguna respuesta (nunca se publica dos veces).
        pendientes = self.conn.execute(
            "SELECT id FROM comentarios WHERE estado IN ('resp_pendiente', 'alt_pendiente', 'rec_pendiente') "
            "OR (? AND estado = 'dudoso' AND publica_de IS NOT NULL) ORDER BY comentado_en, id",
            (self._se_puede_comprobar(),)
        ).fetchall()
        falta: str | None = None
        for f in pendientes:
            c = self._comentario(f["id"])
            if not self._listo_publica(c, ahora):
                continue
            tipo = self._tipo_publica(c)
            if self._origen(c) != "rec_pendiente" and not self._hay_textos(tipo):
                # 1 dic: sin textos de este tipo, esta respuesta espera (no se pierde), pero no frena a las demás ni
                # a los privados de la cola. Si al final no hay nada más que hacer, el panel pide el texto.
                falta = falta or f"No hay textos activos de tipo '{tipo}': escríbelos en el panel."
                continue
            decision = self.ritmo.puede(textos.ACCION_DE_TIPO[tipo], ahora)
            if decision.ok:
                return self._comentario_a_salvo(c["id"], ahora, lambda: self._responder(c, tipo, cfg, ahora))
            if decision.hasta:
                esperas.append(decision.hasta)
            break  # el resto de pendientes tampoco puede ahora

        # 5. siguiente comentario en cola
        contar_rec = "SELECT COUNT(*) FROM comentarios WHERE estado = 'rec_pendiente'"
        recordatorios = self.conn.execute(contar_rec).fetchone()[0]
        cid = reglas.siguiente(self.conn, ahora)
        if not cid and self.conn.execute(contar_rec).fetchone()[0] > recordatorios:
            return Paso(True)  # D35: alguien que vuelve a comentar quedó esperando su respuesta pública
        if cid:
            c = self._comentario(cid)
            if cfg["modo_publica"] == "solo_publicas":
                with db.junto(self.conn):
                    reglas.marcar_contactado(self.conn, c["user_id"], "publica", ahora)
                    self._estado(cid, "alt_pendiente", ahora)
                return Paso(True, comentario_id=cid)
            decision = self.ritmo.puede("dm", ahora)
            general, seguidores = self.ritmo.cupo_dm(ahora, False), self.ritmo.cupo_dm(ahora, True)
            if decision.ok and general.ok:
                return self._comentario_a_salvo(cid, ahora, lambda: self._dm(c, cfg, ahora))
            if decision.ok and seguidores.ok:
                # Cupo general lleno: se sigue escribiendo a quien sigue la cuenta. Los demás no pierden su sitio.
                otro = reglas.siguiente(self.conn, ahora, sin_mirar_desde=ahora - VOLVER_A_MIRAR)
                if otro:
                    return self._comentario_a_salvo(
                        otro, ahora, lambda: self._dm(self._comentario(otro), cfg, ahora, solo_seguidores=True))
                esperas.append(general.hasta)
            elif decision.ok:
                esperas.append(min(general.hasta, seguidores.hasta))
            elif decision.hasta:
                esperas.append(decision.hasta)

        return Paso(False, espera_hasta=min(esperas) if esperas else None, problema=falta)

    # ------------------------------------------------------------ red de seguridad (1 dic)

    def _comentario_a_salvo(self, cid: str, ahora: datetime, hacer) -> Paso:
        """1 dic (decisión del usuario: el bot no se frena por nada salvo captcha, verificación, sesión o internet).
        Un fallo inesperado (un fallo del propio bot, no de TikTok) con un comentario no puede repetirse en cada vuelta
        y dejar la cola parada para siempre: cuenta como un intento fallido de ese comentario y el bot sigue."""
        try:
            return hacer()
        except AvisoTikTok:
            raise
        except Exception as e:  # noqa: BLE001
            log.exception("Fallo inesperado con el comentario %s", cid)
            c = self._comentario(cid)
            if c is None or c["estado"] in ("dm_enviando", PUBLICANDO):
                return Paso(True, comentario_id=cid)  # lo resuelve la recuperación de la vuelta siguiente (sin reenviar)
            try:
                return self._por_error(cid, e, ahora)
            except Exception:  # noqa: BLE001 — último recurso: fuera de la cola, con su nota
                log.exception("No se pudo apuntar el fallo del comentario %s", cid)
                self._estado(cid, "error_final", ahora, ultimo_error=f"fallo inesperado del bot: {e}"[:500])
                return Paso(True, comentario_id=cid)

    def _envio_a_salvo(self, e: sqlite3.Row, ahora: datetime, hacer) -> Paso:
        """Como `_comentario_a_salvo`, para los mensajes de la bandeja: un fallo inesperado cuenta como intento (se
        reintenta y queda en el registro); si ya se había pulsado enviar, la vuelta siguiente lo deja «dudoso»."""
        try:
            return hacer()
        except AvisoTikTok:
            raise
        except Exception as error:  # noqa: BLE001
            log.exception("Fallo inesperado con el envío %s", e["id"])
            fila = self.conn.execute("SELECT * FROM envios WHERE id = ?", (e["id"],)).fetchone()
            if fila is not None and fila["estado"] == "pendiente":
                self._intento_fallido(fila, f"fallo inesperado del bot: {error}"[:500], ahora)
            return Paso(True)

    # ------------------------------------------------------------ mensaje privado

    def _dm(self, c: sqlite3.Row, cfg: dict, ahora: datetime, solo_seguidores: bool = False) -> Paso:
        cid = c["id"]
        if not self._hay_textos("dm"):
            return Paso(False, problema="No hay textos activos de mensaje privado: escríbelos en el panel.", comentario_id=cid)
        try:
            perfil = self.pantallas.abrir_perfil(c["usuario"])
            # Cada perfil abierto lleva su pausa aunque no se escriba nada (no gasta tope: no va a `acciones`).
            # Sin ella, con cuentas cerradas o inexistentes seguidas, abría un perfil por segundo (auditoría 26 nov).
            if not perfil.existe:
                self.ritmo.hecho("perfil", ahora)
                self._estado(cid, "saltado_no_disponible", ahora, ultimo_error="la cuenta no existe")
                return Paso(True, comentario_id=cid)

            c = self._unificar_contacto(c, perfil)
            # Solo a quien nunca le llegó y comenta en otro reel (auditoría 29 nov #4: quien ya tiene el enlace, nunca).
            otra_vez = bool(c["contactado"]) and reglas.reel_nuevo(self.conn, c, ahora)
            if c["contactado"] and not otra_vez:
                self.ritmo.hecho("perfil", ahora)
                self._estado(cid, "saltado_contactado", ahora)
                return Paso(True, comentario_id=cid)

            self._apuntar_si_sigue(c, perfil, ahora)
            if solo_seguidores and perfil.te_sigue is not True:
                # No sigue la cuenta (o no se sabe) y el cupo general está lleno: se queda en la cola, en su sitio.
                self._accion("perfil", c, "no_sigue" if perfil.te_sigue is False else "sin_saber", ahora)
                self.ritmo.hecho("perfil", ahora)
                self.freno.accion_ok()
                return Paso(True, comentario_id=cid)
            seguidor = perfil.te_sigue is True and self.ritmo.cupo_dm(ahora, True).ok

            if not perfil.puede_mensaje:
                return self._cerrado(c, ahora)

            if not cfg["modo_prueba"] and self._privado_reciente(c["user_id"], ahora) is not None:
                # 1 dic (de raíz): el bot le acaba de escribir (p. ej. mientras se abría su perfil) y no ha contestado:
                # no se le escribe ahora. Vuelve a la cola sin contar intento; `reglas.evaluar` lo deja esperar hasta
                # que pasen los 30 min (auditoría 1 dic: cerrarlo como «ya habíamos hablado» la dejaba sin enlace).
                log.info("@%s: el bot le escribió hace menos de %s min; su comentario espera",
                         c["usuario"], int(ENTRE_PRIVADOS.total_seconds() // 60))
                self._estado(cid, "en_cola", ahora)
                self.ritmo.hecho("perfil", ahora)
                return Paso(True, comentario_id=cid)
            texto_id, texto = textos.preparar(self.conn, "dm", perfil.nombre or c["nombre"], c["reel_id"], self.rng)
            self._estado(cid, "dm_enviando", ahora)  # ANTES de pulsar enviar (§6)
            # D36: si ya tiene el enlace en el chat, no se repite (también a quien nunca le llegó, 27 nov).
            try:
                resultado = self.pantallas.enviar_dm(c["usuario"], texto, simulado=cfg["modo_prueba"],
                                                     solo_si_nuevo=True,
                                                     user_id=id_tiktok(c["user_id"]))
            finally:
                self._apuntar_aceptacion(ahora)
        except AvisoTikTok as aviso:
            return self._por_aviso(cid, aviso, ahora)
        except (textos.SinTextos, textos.SinLanding) as e:
            # 1 dic (auditoría): el perfil ya se abrió; sin su turno, cada vuelta lo reabría sin fin (cada ≤60 s).
            self.ritmo.hecho("perfil", ahora)
            return Paso(False, problema=str(e), comentario_id=cid)
        except ChatSinConfirmar as e:
            if getattr(e, "sin_enviar", False):
                return self._chat_sin_confirmar(c, e, ahora)
            return self._por_error(cid, e, ahora)  # tras pulsar enviar: lo resuelve la recuperación, como siempre
        except Exception as e:  # noqa: BLE001 — cualquier fallo técnico
            return self._por_error(cid, e, ahora)

        if resultado == "cerrado":
            return self._cerrado(c, ahora)
        rechazado = resultado == "bloqueado"  # 27 nov: TikTok contestó 7195; por lo demás, igual que «no llegó»
        if rechazado:
            resultado = "dudoso"

        self.freno.accion_ok()
        if resultado == "ya_hablado":  # D36: ya tenía mensajes nuestros (ManyChat, el equipo…): sin enlace otra vez
            return self._ya_hablado(c, ahora)
        if resultado == "dudoso":
            # Pulsó enviar pero el mensaje no quedó en el chat. Visto con TikTok real (26 nov): TikTok rechaza
            # algunos primeros mensajes a desconocidos («no se envió para proteger nuestra comunidad», código 7195).
            # Nunca se reenvía (D46). D47: se le contesta en público («escríbenos…», texto «respuesta_alt») y la
            # persona queda en la etapa A, así que cuando escriba ella, el bot le manda el enlace en esa
            # conversación (si ya hubiera un mensaje nuestro en el chat, no se repite: D36).
            with db.junto(self.conn):
                if rechazado:  # en el mismo grupo que su «dudoso» (auditoría 29 nov #15)
                    self._apuntar_rechazo(c["usuario"], ahora)
                self._accion("dm", c, "dudoso", ahora, texto_id, seguidor=seguidor)
                if not cfg["modo_prueba"] and not rechazado:  # 7195: no le llegó
                    self._apuntar_privado(c["user_id"], texto, ahora)
                reglas.marcar_contactado(self.conn, c["user_id"], NO_ENTREGADO, ahora, c["reel_id"])
                self._estado(cid, self._tras_cerrado(c), ahora, intentos=0,
                             ultimo_error="TikTok no dejó enviar el mensaje privado: se le invita en público a escribir")
                # 1 dic: queda en el registro, pero ya no abre ninguna pausa de privados: el siguiente se intenta igual.
                self._apuntar_no_llego(c["usuario"], rechazado, ahora)
            self.ritmo.hecho("dm", ahora)
            return Paso(True, comentario_id=cid)

        with db.junto(self.conn):
            self._accion("dm", c, "simulado" if cfg["modo_prueba"] else "ok", ahora, texto_id, seguidor=seguidor)
            if not cfg["modo_prueba"]:
                self._apuntar_privado(c["user_id"], texto, ahora)
            self._dm_enviado(c, cfg, ahora)
        textos.marcar_usado(self.conn, texto_id)
        self.ritmo.hecho("dm", ahora)
        return Paso(True, comentario_id=cid)

    def _apuntar_rechazo(self, usuario: str, ahora: datetime) -> None:
        with db.junto(self.conn):
            self.conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('privado_rechazado', ?, ?)",
                              (f"TikTok no dejó pasar el privado a @{usuario} (código 7195)", iso(ahora)))

    def _apuntar_no_llego(self, usuario: str, rechazado: bool, ahora: datetime) -> None:
        """29 nov: cada privado que no llega queda en el registro, con cuántos van seguidos (panel de administración)."""
        seguidos = reglas.privados_seguidos_sin_llegar(self.conn)
        detalle = (f"No llegó el privado a @{usuario}" + (" (rechazo 7195)" if rechazado else "")
                   + f": {seguidos} seguidos sin llegar")
        self.conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('privado_no_llego', ?, ?)",
                          (detalle, iso(ahora)))
        log.warning(detalle)

    def _apuntar_aceptacion(self, ahora: datetime) -> None:
        """Auditoría 28 nov: si para escribir hubo que aceptar una solicitud de mensajes, es una acción más en TikTok
        (como cuando la acepta la lectura de la bandeja): se apunta para que cuente en el ritmo."""
        if getattr(self.pantallas, "acepto_solicitud", False):
            with self.conn:
                self.conn.execute("INSERT INTO acciones (tipo, resultado, hecho_en) VALUES ('aceptar', 'ok', ?)",
                                  (iso(ahora),))

    def _chat_sin_confirmar(self, c: sqlite3.Row, error: ChatSinConfirmar, ahora: datetime) -> Paso:
        """30 nov (primeros errores con el cliente): no se pudo confirmar que el chat abierto fuera el suyo y no se
        escribió nada. Reintentarlo fallaba igual y cada fallo sumaba al freno (5 seguidos = pausa de 30 min; la 3.ª
        pausa en un día para el bot). Ahora se la trata como a quien tiene los privados cerrados (D47): se le contesta
        en público y, si escribe, recibe el enlace en esa conversación. No cuenta como error ni como privado que no
        llegó; queda en el registro con su captura y, si pasa a menudo, se avisa a soporte (alertas)."""
        with db.junto(self.conn):
            reglas.marcar_contactado(self.conn, c["user_id"], NO_ENTREGADO, ahora, c["reel_id"])
            self._estado(c["id"], self._tras_cerrado(c), ahora, intentos=0,
                         ultimo_error="No se pudo confirmar su chat (no se le escribió): se le invita en público a escribir")
            self.conn.execute("INSERT INTO eventos (tipo, detalle, captura, creado_en) VALUES (?, ?, ?, ?)",
                              (CHAT_SIN_CONFIRMAR, f"{c['id']}: {error.detalle}"[:500], error.captura, iso(ahora)))
        log.warning("@%s: %s. Se le contestará en público", c["usuario"], error.detalle)
        self.ritmo.hecho("perfil", ahora)  # se abrieron su perfil y su chat: pausa antes del siguiente
        return Paso(True, comentario_id=c["id"])

    def _apuntar_si_sigue(self, c: sqlite3.Row, perfil: InfoPerfil, ahora: datetime) -> None:
        te_sigue = None if perfil.te_sigue is None else int(perfil.te_sigue)
        with self.conn:
            self.conn.execute("UPDATE contactos SET te_sigue = ?, sigue_mirado_en = ? WHERE user_id = ?",
                              (te_sigue, iso(ahora), c["user_id"]))

    @staticmethod
    def _tras_dm(c: sqlite3.Row, cfg: dict) -> str:
        """Estado final de un comentario cuyo mensaje privado salió: su respuesta pública pendiente, o terminado."""
        return "resp_pendiente" if cfg["modo_publica"] == "todos" and not c["ofensivo"] else "completado"

    @classmethod
    def _tras_dm_dudoso(cls, c: sqlite3.Row, cfg: dict) -> str:
        """3 dic: el privado pudo salir (corte al enviar, no se pudo comprobar). Nunca se reenvía, pero con «todos» su
        respuesta pública sí sale (antes quedaba «dudoso» y nunca se le contestaba en el comentario). Como el
        privado no se volverá a tocar, no hay riesgo de duplicarlo."""
        siguiente = cls._tras_dm(c, cfg)
        return siguiente if siguiente == "resp_pendiente" else "dudoso"

    @staticmethod
    def _tras_cerrado(c: sqlite3.Row) -> str:
        return "completado_cerrado" if c["ofensivo"] else "alt_pendiente"  # D3: ofensivo, nunca en público

    def _dm_enviado(self, c: sqlite3.Row, cfg: dict, ahora: datetime) -> None:
        # Auditoría 26 nov (hallazgo 20): antes pasaba por «dm_enviado» y después a su estado final, en dos
        # guardados. Si el bot se cerraba entre los dos, el comentario se quedaba en «dm_enviado» para siempre
        # (nada lo recoge): su respuesta pública no salía y los otros comentarios de esa persona tampoco avanzaban.
        with db.junto(self.conn):
            reglas.marcar_contactado(self.conn, c["user_id"], "dm_enviado", ahora, c["reel_id"])
            self._estado(c["id"], self._tras_dm(c, cfg), ahora, intentos=0, ultimo_error=None)

    def _cerrado(self, c: sqlite3.Row, ahora: datetime) -> Paso:
        with db.junto(self.conn):
            self._accion("dm", c, "cerrado", ahora)  # no cuenta para los topes…
            reglas.marcar_contactado(self.conn, c["user_id"], "dm_cerrado", ahora, c["reel_id"])
            self._estado(c["id"], self._tras_cerrado(c), ahora, intentos=0)
        self.ritmo.hecho("perfil", ahora)  # …pero se abrió su perfil y su chat: pausa antes del siguiente
        self.freno.accion_ok()
        return Paso(True, comentario_id=c["id"])

    def _reponer_si_toca(self, cfg: dict, ahora: datetime) -> None:
        """Auditoría 29 nov #9: el panel quitó el modo de prueba quizá mientras este bot escribía en simulado. Al
        empezar el paso siguiente se repone otra vez: quien quedó «atendido» solo en prueba vuelve a la cola."""
        if not cfg.get("reponer_pendiente") or cfg["modo_prueba"]:
            return
        n = reglas.reponer_simulados(self.conn, ahora)
        config.guardar(self.conn, "reponer_pendiente", False)
        if n:
            with self.conn:
                self.conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('modo_prueba', ?, ?)",
                                  (f"{n} atendidos en prueba a mitad del cambio vuelven a la cola", iso(ahora)))

    def _reparar_a_medias(self, cfg: dict, ahora: datetime) -> None:
        """Comentarios que una versión anterior dejó a medias en «dm_enviado» o «dm_cerrado» (cierre del bot entre
        dos guardados, hallazgo 20): pasan al estado en el que debían quedar."""
        for f in self.conn.execute(
                "SELECT id FROM comentarios WHERE estado IN ('dm_enviado', 'dm_cerrado') ORDER BY comentado_en").fetchall():
            c = self._comentario(f["id"])
            if c["estado"] == "dm_enviado":
                self._estado(c["id"], self._tras_dm(c, cfg), ahora, intentos=0)
            else:
                self._estado(c["id"], self._tras_cerrado(c), ahora, intentos=0)
            log.info("Comentario %s: estaba a medias (%s), sigue donde debía.", c["id"], c["estado"])

    def _recuperar(self, c: sqlite3.Row, cfg: dict, ahora: datetime) -> Paso:
        """Corte en `dm_enviando`: si se ve el mensaje → dm_enviado; si no se puede asegurar → dudoso."""
        try:
            visto = self.pantallas.dm_ya_enviado(c["usuario"], user_id=id_tiktok(c["user_id"]))
        except AvisoTikTok as aviso:
            resultado = self.freno.aviso(aviso.clase, aviso.detalle, aviso.captura, ahora)
            if resultado.modo == "activo":
                # 1 dic: el aviso ya no para al bot. Si se dejara en «enviando», la vuelta siguiente abriría su chat
                # otra vez (y quizá otro aviso, sin fin). Nunca se reenvía a ciegas: queda «dudoso», como cuando no se
                # puede comprobar, y el siguiente espera su turno.
                with db.junto(self.conn):
                    if not cfg["modo_prueba"]:  # 1 dic (auditoría, §G): pudo salir → cuenta para ENTRE_PRIVADOS
                        self._apuntar_privado(c["user_id"], "(corte durante el envío: no se pudo confirmar)", ahora)
                    reglas.marcar_contactado(self.conn, c["user_id"], "dudoso", ahora, c["reel_id"])
                    self._estado(c["id"], self._tras_dm_dudoso(c, cfg), ahora, intentos=0,
                                 ultimo_error=f"aviso de TikTok al comprobar el envío ({aviso.clase}); no se pudo confirmar"[:500])
                self.ritmo.hecho("perfil", ahora)
            # Si para (captcha, sesión…), se queda en «enviando» y se comprueba cuando una persona lo reanude.
            return Paso(True, freno=resultado, comentario_id=c["id"])
        except Exception as e:  # noqa: BLE001
            visto = None
            log.warning("No se pudo comprobar el envío de %s: %s", c["id"], e)
        if visto is None and self.freno.sin_internet(f"recuperar {c['id']}: no se pudo abrir el chat", ahora):
            # D68: sin internet no se puede mirar el chat: se queda en «enviando» y se comprueba al volver la red
            # (antes acababa en «dudoso» para siempre). Nunca se reenvía a ciegas.
            return Paso(True, comentario_id=c["id"])
        self.ritmo.hecho("dm" if visto else "perfil", ahora)  # abrir el chat también es una acción: pausa normal
        with db.junto(self.conn):
            if visto:
                self._accion("dm", c, "simulado" if cfg["modo_prueba"] else "ok", ahora)
                if not cfg["modo_prueba"]:
                    self._apuntar_privado(c["user_id"], "(privado comprobado tras un corte)", ahora)
                self._dm_enviado(c, cfg, ahora)
            elif visto is False:
                # Auditoría 29 nov #7: el chat abre y no hay ningún mensaje nuestro que llegara (corte antes de escribir,
                # o TikTok no lo dejó pasar). Nunca se reenvía a ciegas: como un privado que no llegó (D47), se le
                # invita en público a escribir y, si escribe, recibe el enlace en esa conversación.
                reglas.marcar_contactado(self.conn, c["user_id"], NO_ENTREGADO, ahora, c["reel_id"])
                self._estado(c["id"], self._tras_cerrado(c), ahora, intentos=0,
                             ultimo_error="corte antes de enviar el privado: se le invita en público a escribir")
            else:
                # 1 dic (auditoría, §G): pudo salir, así que cuenta para el tope de 30 min (ENTRE_PRIVADOS), como el
                # «dudoso» de `_dm`. Sin esto, otro privado del bot (p. ej. de la bandeja) podía salir al momento.
                if not cfg["modo_prueba"]:
                    self._apuntar_privado(c["user_id"], "(corte durante el envío: no se pudo confirmar)", ahora)
                reglas.marcar_contactado(self.conn, c["user_id"], "dudoso", ahora, c["reel_id"])
                self._estado(c["id"], self._tras_dm_dudoso(c, cfg), ahora, intentos=0,
                             ultimo_error="corte durante el envío; no se pudo confirmar")
        return Paso(True, comentario_id=c["id"])

    # ------------------------------------------------------------ respuesta pública

    def _responder(self, c: sqlite3.Row, tipo: str, cfg: dict, ahora: datetime) -> Paso:
        cid = c["id"]
        origen = self._origen(c)  # resp_pendiente | alt_pendiente | rec_pendiente (también en un «dudoso»)
        if not self._hay_textos(tipo) and origen == "rec_pendiente":
            # Sin textos de recordatorio = recordatorios apagados (como en reglas._vuelve_a_comentar): se salta y el
            # bot sigue con los demás, en vez de quedarse parado en «falta configurar» (revisión 29 nov).
            self._estado(cid, "saltado_contactado", ahora)
            return Paso(True, comentario_id=cid)
        if not self._hay_textos(tipo):
            return Paso(False, problema=f"No hay textos activos de tipo '{tipo}': escríbelos en el panel.", comentario_id=cid)
        if c["estado"] == "dudoso":
            # 3 dic: pudo salir. Solo se publica si TikTok dice que el comentario no tiene ninguna respuesta.
            hecho = self._comprobar_dudosa(c, ahora)
            if hecho is not None:
                return hecho
            c = self._comentario(cid)  # ya es seguro que no salió: vuelve a su «pendiente»
        texto_id = None
        try:
            texto_id, texto = textos.preparar(self.conn, tipo, c["nombre"], c["reel_id"], self.rng)
            # Auditoría 29 nov #1: ANTES de pulsar publicar, como el privado (§6). Si el bot muere después de
            # publicar y antes del guardado final, al arrancar pasa a «dudoso» y no se publica otra vez a ciegas
            # (3 dic: `publica_de` dice qué respuesta era, para comprobarla y reintentarla si no salió).
            self._estado(cid, PUBLICANDO, ahora, publica_de=origen)
            resultado = self._publicar(c, texto, cfg)
        except AvisoTikTok as aviso:
            if getattr(aviso, "tras_enviar", False):
                self._respuesta_dudosa(c, tipo, texto_id, ahora, aviso.detalle or aviso.clase)
            else:
                self._sin_publicar(c)
            return self._por_aviso(cid, aviso, ahora)
        except (textos.SinTextos, textos.SinLanding) as e:
            self._sin_publicar(c)
            return Paso(False, problema=str(e), comentario_id=cid)
        except textos.NumeroEnPublico as e:  # D44: nunca se publica; el comentario se cierra sin respuesta
            self._rendirse_publica(self._comentario(cid), str(e), ahora)  # 3 dic: con su evento, no en silencio
            return Paso(True, comentario_id=cid)
        except Exception as e:  # noqa: BLE001
            if getattr(e, "tras_enviar", False):
                detalle = getattr(e, "detalle", None) or str(e) or type(e).__name__
                self._respuesta_dudosa(c, tipo, texto_id, ahora, detalle)
                freno = self.freno.error_tecnico(f"{cid}: {detalle}", getattr(e, "captura", None), ahora)
                return Paso(True, freno=freno, comentario_id=cid)
            self._sin_publicar(c)
            return self._por_error(cid, e, ahora)

        if c["resultado_contacto"] == "dudoso":
            # 3 dic: la respuesta pública de un privado que no se pudo confirmar. Que salga bien no demuestra que los
            # privados funcionen: no borra los errores seguidos de los envíos (si todos fallan, el dueño se entera).
            self.freno.lectura_ok()
        else:
            self.freno.accion_ok()
        if resultado == "no_disponible" and origen == "rec_pendiente":
            self._estado(cid, "saltado_no_disponible", ahora, ultimo_error="comentario no disponible al responder")
            return Paso(True, comentario_id=cid)
        if resultado == "no_disponible":  # el comentario ya no existe
            final = "completado" if tipo == "respuesta" else "saltado_no_disponible"
            self._estado(cid, final, ahora, ultimo_error="comentario no disponible al responder")
            return Paso(True, comentario_id=cid)

        accion = textos.ACCION_DE_TIPO[tipo]
        final = self._final_publica(c, tipo)
        # Juntos (hallazgo 20): si se guardaba la acción y el bot se cerraba antes del estado, el comentario seguía
        # «pendiente» y la respuesta se publicaba otra vez.
        with db.junto(self.conn):
            self._accion(accion, c, "simulado" if cfg["modo_prueba"] else "ok", ahora, texto_id)
            self._estado(cid, final, ahora)
        textos.marcar_usado(self.conn, texto_id)
        self.ritmo.hecho(accion, ahora)
        return Paso(True, comentario_id=cid)

    def _final_publica(self, c: sqlite3.Row, tipo: str) -> str:
        if self._origen(c) == "rec_pendiente":
            return "completado_recordatorio"
        if tipo == "respuesta":
            return "completado"
        return "completado_publica" if c["resultado_contacto"] == "publica" else "completado_cerrado"

    def _publicar(self, c: sqlite3.Row, texto: str, cfg: dict) -> str:
        """3 dic: publica la respuesta desde Studio. Si Studio no encuentra el comentario (o dice que ya no está) y ya
        pasó otras veces (`AL_REEL_TRAS` aplazos), se prueba desde la página del reel. Antes de eso, el «no lo
        encuentro» sube como fallo pasajero y la respuesta se aplaza (sin gastar intentos)."""
        cid = c["id"]
        try:
            resultado = self.pantallas.responder(c["reel_id"], cid, texto, simulado=cfg["modo_prueba"])
            if resultado != "no_disponible":
                return resultado
            motivo: Exception | None = None
        except AvisoTikTok:
            raise
        except Exception as e:  # noqa: BLE001
            if getattr(e, "tras_enviar", False) or not getattr(e, "no_encontrado", False):
                raise
            motivo = e
        en_reel = getattr(self.pantallas, "responder_en_reel", None)
        if en_reel is None:  # pantallas sin vía de reserva: como antes
            if motivo is None:
                return "no_disponible"
            raise motivo
        if c["aplazos"] < AL_REEL_TRAS:
            if motivo is not None:
                raise motivo
            err = ErrorPantalla(f"Studio no encuentra el comentario {cid} (¿borrado?): se comprueba más tarde")
            err.sin_enviar, err.no_encontrado = True, True
            raise err
        log.info("Comentario %s: Studio no lo encuentra (%s); se responde desde el reel", cid,
                 motivo or "dice que ya no está")
        return en_reel(c["reel_id"], cid, texto, simulado=cfg["modo_prueba"])

    def _comprobar_dudosa(self, c: sqlite3.Row, ahora: datetime) -> Paso | None:
        """3 dic: una respuesta pública «dudosa» (pudo salir). Solo lee en TikTok cuántas respuestas tiene el
        comentario: si 0, es seguro que no salió y se publica (devuelve None); si tiene alguna, se da por publicada y
        no se repite; si no se puede saber, se aplaza y, al final, queda para revisar a mano (con evento)."""
        cid = c["id"]
        try:
            n = self.pantallas.respuestas_del_comentario(c["reel_id"], cid)
            if n is None and c["aplazos"] >= AL_REEL_TRAS:
                n = self.pantallas.respuestas_del_comentario(c["reel_id"], cid, en_reel=True)
        except AvisoTikTok as aviso:
            aviso.sin_enviar = True  # solo se miró: no se publicó nada
            paso = self._por_aviso(cid, aviso, ahora)
            if paso.freno is None or paso.freno.modo == "activo":
                self.ritmo.hecho("perfil", ahora)  # `_por_aviso` no la apunta en un «dudoso»: se abrió Studio igual
            return paso
        except Exception as e:  # noqa: BLE001
            detalle = getattr(e, "detalle", None) or str(e) or type(e).__name__
            if self.freno.sin_internet(f"{cid}: {detalle}", ahora):
                return Paso(True, comentario_id=cid)
            self._aplazar_publica(c, f"no se pudo comprobar si la respuesta pública salió: {detalle}", ahora)
            return Paso(True, freno=self.freno.error_tecnico(f"{cid}: {detalle}", getattr(e, "captura", None), ahora),
                        comentario_id=cid)
        self.ritmo.hecho("perfil", ahora)  # se abrió Studio (o el reel): pausa normal antes de lo siguiente
        if n is None:
            self._aplazar_publica(c, "no se pudo comprobar si la respuesta pública salió (TikTok no enseña el "
                                     "comentario)", ahora)
            return Paso(True, comentario_id=cid)
        if n > 0:
            self._estado(cid, self._final_publica(c, self._tipo_publica(c)), ahora,
                         ultimo_error=f"TikTok ya muestra {n} respuesta(s) a este comentario: se da por publicada "
                                      "y no se repite")
            return Paso(True, comentario_id=cid)
        log.info("Comentario %s: la respuesta dudosa no salió (0 respuestas en TikTok); se publica", cid)
        self._estado(cid, self._origen(c), ahora)  # ya no es dudosa: si algo falla, sigue como una pendiente normal
        return None

    def _sin_publicar(self, c: sqlite3.Row) -> None:
        """El fallo llegó ANTES de pulsar publicar: la respuesta vuelve a su «pendiente» (se reintenta si toca)."""
        with db.junto(self.conn):
            self.conn.execute("UPDATE comentarios SET estado = ? WHERE id = ? AND estado = ?",
                              (c["estado"], c["id"], PUBLICANDO))

    def _respuestas_cortadas(self, ahora: datetime) -> None:
        """Auditoría 29 nov #1: el bot se cortó con una respuesta pública en «publicando» (pulsó publicar o estaba a
        punto). No se sabe si salió: queda «dudoso» para revisar y nunca se vuelve a publicar a ciegas."""
        with db.junto(self.conn):
            n = self.conn.execute(
                "UPDATE comentarios SET estado = 'dudoso', actualizado_en = ?, ultimo_error = "
                "'corte al publicar la respuesta pública: no se pudo comprobar si salió' WHERE estado = ?",
                (iso(ahora), PUBLICANDO)).rowcount
        if n:
            log.warning("%s respuesta(s) pública(s) cortada(s) al publicar: quedan para revisar, sin publicar otra vez", n)

    def _respuesta_dudosa(self, c: sqlite3.Row, tipo: str, texto_id: int | None, ahora: datetime, detalle: str) -> None:
        """Falló DESPUÉS de pulsar publicar: pudo salir. Nunca se vuelve a publicar a ciegas (auditoría 26 nov):
        queda «dudoso» para revisar y cuenta como acción para el ritmo, por si salió."""
        accion = textos.ACCION_DE_TIPO[tipo]
        with db.junto(self.conn):
            self._accion(accion, c, "dudoso", ahora, texto_id)
            self._estado(c["id"], "dudoso", ahora, ultimo_error=f"no se pudo comprobar la respuesta pública: {detalle}"[:500])
        self.ritmo.hecho(accion, ahora)

    # ------------------------------------------------------------ mensajes privados fuera de comentarios (§17)

    def _envios(self, ahora: datetime, esperas: list[datetime]) -> Paso | None:
        """Corte a mitad de un envío → dudoso (nunca se reenvía a ciegas). Después, el siguiente pendiente que ya
        toque: primero las respuestas en la conversación, luego seguimientos y bienvenidas."""
        with self.conn:
            # Pudo salir: cuenta para el tope de privados seguidos (ENTRE_PRIVADOS).
            self.conn.execute("INSERT INTO mensajes (user_id, de, texto, clase, creado_en) SELECT user_id, 'bot', "
                              "'(corte durante el envío)', tipo, ? FROM envios WHERE estado = 'enviando' AND tipo != ?",
                              (iso(ahora), PUBLICA_A_MANO))
            self.conn.execute("UPDATE envios SET estado = 'dudoso', ultimo_error = 'corte durante el envío', "
                              "actualizado_en = ? WHERE estado = 'enviando'", (iso(ahora),))
        filas = self.conn.execute(
            "SELECT * FROM envios WHERE estado = 'pendiente' AND listo_desde <= ? ORDER BY "
            "CASE tipo WHEN 'confirmar_numero' THEN 0 WHEN 'dm' THEN 1 WHEN 'pedir_numero' THEN 1 WHEN 'animo' THEN 1 "
            "WHEN 'seguimiento' THEN 2 ELSE 3 END, listo_desde, id", (iso(ahora),)).fetchall()
        # «Enviar mensaje privado ahora» (botón del Registro): lo pidió una persona para alguien concreto, así que
        # sale ya, sin esperar el turno del ritmo. Sí queda apuntado como acción, para que lo siguiente espere.
        manual = next((e for e in filas if e["tipo"] in (A_MANO, PUBLICA_A_MANO)), None)
        if manual is not None and manual["tipo"] == PUBLICA_A_MANO:
            return self._envio_a_salvo(manual, ahora, lambda: self._publica_a_mano(manual, ahora))
        if manual is not None:
            return self._envio_a_salvo(manual, ahora, lambda: self._envio(manual, "dm", ahora))
        for e in filas:
            accion = "chat" if e["tipo"] == "dm" else textos.ACCION_DE_TIPO.get(e["tipo"])
            if accion is None:  # 1 dic: un tipo que este bot no sabe mandar no puede quedarse en la cola para siempre
                self._envio_estado(e["id"], "error_final", ahora, ultimo_error=f"tipo de envío desconocido: {e['tipo']}")
                return Paso(True)
            decision = self.ritmo.puede(accion, ahora)
            if decision.ok:
                return self._envio_a_salvo(e, ahora, lambda: self._envio(e, accion, ahora))
            if decision.hasta:
                esperas.append(decision.hasta)
            if decision.motivo not in ("tope_dm_dia",):
                break  # pausa o tope general: nada más puede salir ahora
        return None

    def _publica_a_mano(self, e: sqlite3.Row, ahora: datetime) -> Paso:
        """Botón «Comentar en público ahora» (27 nov): una persona pidió contestar en público a este comentario.
        Sale ya, sin esperar el turno del ritmo (un clic = un comentario), y queda apuntado como acción para que
        lo siguiente espere. Texto según la persona: «escríbenos» si no le llegó el privado (D47, D35).
        Sin reintento automático, como el privado a mano (D51): si falla, el Registro lo dice."""
        cfg = config.leer_todo(self.conn)
        c = self._comentario(e["comentario_id"]) if e["comentario_id"] else None
        if c is None or c["ofensivo"]:
            self._envio_estado(e["id"], "cancelado", ahora,
                               ultimo_error="comentario ofensivo: nunca en público" if c else "no se encontró el comentario")
            return Paso(True)
        tipo = reglas.tipo_recordatorio(c["etapa"], c["resultado_contacto"])
        if not self._hay_textos(tipo):
            tipo = "respuesta_alt"
        try:
            texto_id, texto = textos.preparar(self.conn, tipo, c["nombre"], c["reel_id"], self.rng)
        except (textos.SinTextos, textos.SinLanding) as error:
            self._envio_estado(e["id"], "error_final", ahora, ultimo_error=str(error)[:300])
            return Paso(True)
        self._envio_estado(e["id"], "enviando", ahora)  # ANTES de pulsar publicar (§6)
        try:
            resultado = self.pantallas.responder(c["reel_id"], c["id"], texto, simulado=cfg["modo_prueba"])
        except AvisoTikTok as aviso:
            freno = self.freno.aviso(aviso.clase, aviso.detalle, aviso.captura, ahora)
            if freno.modo != "activo":  # para (captcha, sesión…): sale cuando una persona lo reanude
                if getattr(aviso, "sin_enviar", False):
                    self._envio_estado(e["id"], "pendiente", ahora)
                return Paso(True, freno=freno)
            # 1 dic: el bot sigue. Un pedido a mano no se reintenta solo (D51; si no, saldría ya otra vez, sin esperar
            # turno, y quizá con otro aviso): el Registro lo enseña y la persona decide si pulsa otra vez.
            nota = f"aviso de TikTok ({aviso.clase}): {aviso.detalle}"[:500]
            self._envio_estado(e["id"], "error_final" if getattr(aviso, "sin_enviar", False) else "dudoso", ahora,
                               ultimo_error=nota)
            self.ritmo.hecho("perfil", ahora)
            return Paso(True, freno=freno)
        except Exception as error:  # noqa: BLE001
            detalle = getattr(error, "detalle", None) or str(error) or type(error).__name__
            estado = "error_final" if getattr(error, "sin_enviar", False) else "dudoso"
            self._envio_estado(e["id"], estado, ahora, ultimo_error=detalle[:500])
            return Paso(True, freno=self.freno.error_tecnico(f"comentario a mano {c['id']}: {detalle}",
                                                            getattr(error, "captura", None), ahora))
        if resultado == "no_disponible":
            self._envio_estado(e["id"], "cancelado", ahora, ultimo_error="el comentario ya no está en TikTok")
            return Paso(True)
        accion = textos.ACCION_DE_TIPO[tipo]
        with db.junto(self.conn):
            self._accion(tipo, c, "simulado" if cfg["modo_prueba"] else "ok", ahora, texto_id)
            self._envio_estado(e["id"], "simulado" if cfg["modo_prueba"] else "enviado", ahora, ultimo_error=None)
        textos.marcar_usado(self.conn, texto_id)
        self.ritmo.hecho(accion, ahora)
        self.freno.accion_ok()
        return Paso(True, comentario_id=c["id"])

    def _intento_fallido(self, e: sqlite3.Row, nota: str, ahora: datetime) -> None:
        """Un envío que falló ANTES de pulsar enviar: se reintenta tras 10/30 min; al 3.er fallo queda en error_final.
        A mano no se reintenta solo: se ve en el Registro y la persona decide si pulsa otra vez."""
        intentos = e["intentos"] + 1
        if e["tipo"] == A_MANO or intentos >= INTENTOS_ENVIO:
            with db.junto(self.conn):
                self._envio_estado(e["id"], "error_final", ahora, intentos=intentos, ultimo_error=nota)
                # 1 dic: que no se pierda en silencio: queda en el registro para que una persona lo mande a mano.
                self.conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('error', ?, ?)",
                                  (f"No salió el mensaje «{e['tipo']}» a @{e['usuario']} tras {intentos} intento(s): "
                                   f"{nota}"[:500], iso(ahora)))
        else:
            listo = ahora + ESPERAS_REINTENTO[intentos - 1]
            self._envio_estado(e["id"], "pendiente", ahora, intentos=intentos, listo_desde=iso(listo), ultimo_error=nota)

    def _envio_estado(self, eid: int, estado: str, ahora: datetime, **extra) -> None:
        campos = "".join(f", {k} = ?" for k in extra)
        with db.junto(self.conn):
            self.conn.execute(f"UPDATE envios SET estado = ?, actualizado_en = ?{campos} WHERE id = ?",
                              (estado, iso(ahora), *extra.values(), eid))

    def _envio(self, e: sqlite3.Row, accion: str, ahora: datetime) -> Paso:
        cfg = config.leer_todo(self.conn)
        k = self.conn.execute("SELECT * FROM contactos WHERE user_id = ?", (e["user_id"],)).fetchone()
        tipo = e["tipo"]
        if k is None and tipo == A_MANO:
            self._envio_estado(e["id"], "cancelado", ahora, ultimo_error="no se encontró a la persona")
            return Paso(True)
        if k is None or (k["humano"] and tipo in ("dm", "pedir_numero", "animo")) or (
                tipo == "bienvenida" and (k["contactado"] or k["etapa"] != "A")) or (
                # Auditoría 26 nov: mientras este enlace esperaba su reintento, otro camino (su comentario) ya se lo dio.
                tipo == "dm" and k["contactado"] and k["resultado"] in reglas.CON_INFO):
            self._envio_estado(e["id"], "cancelado", ahora, ultimo_error="ya no hace falta")
            return Paso(True)
        if tipo != A_MANO and e["intentos"] >= INTENTOS_ENVIO:
            # Auditoría 1 dic: fila de antes del cambio (tenía un 4.º intento): ya agotó sus intentos.
            self._intento_fallido(dict(e, intentos=e["intentos"] - 1), e["ultimo_error"] or "sin detalle", ahora)
            return Paso(True)
        if tipo != A_MANO and not cfg["modo_prueba"]:
            hasta = self._privado_reciente(k["user_id"], ahora)
            if hasta is not None:
                # 1 dic (de raíz): el bot le acaba de escribir y no ha contestado: este espera (sin contar intento).
                self._envio_estado(e["id"], "pendiente", ahora, listo_desde=iso(hasta))
                return Paso(True)
        vendedor = None
        if tipo == "seguimiento":
            lead = self.conn.execute("SELECT vendedor FROM leads WHERE user_id = ? AND hablado_en IS NOT NULL "
                                     "ORDER BY id DESC LIMIT 1", (k["user_id"],)).fetchone()
            vendedor = lead["vendedor"] if lead else None
        try:
            texto_id, texto = textos.preparar(self.conn, "dm" if tipo == A_MANO else tipo, k["nombre"], k["reel_origen"],
                                              self.rng, vendedor=vendedor)
        except (textos.SinTextos, textos.SinLanding) as error:  # no frena al bot: este mensaje no sale y se avisa
            self._envio_estado(e["id"], "cancelado", ahora, ultimo_error=str(error)[:300])
            textos.apuntar_falta(self.conn, "dm" if tipo == A_MANO else tipo, f"@{k['usuario']}: {error}", iso(ahora))
            return Paso(True)

        self._envio_estado(e["id"], "enviando", ahora)  # ANTES de pulsar enviar (§6)
        try:
            try:
                resultado = self.pantallas.enviar_dm(k["usuario"], texto, simulado=cfg["modo_prueba"],
                                                     solo_si_nuevo=tipo in ("bienvenida", "dm", A_MANO),  # D36: una vez
                                                     user_id=id_tiktok(k["user_id"]))
            finally:
                self._apuntar_aceptacion(ahora)
        except AvisoTikTok as aviso:
            freno = self.freno.aviso(aviso.clase, aviso.detalle, aviso.captura, ahora)
            if freno.modo != "activo":  # para (captcha, sesión…): sale cuando una persona lo reanude, sin contar intento
                if getattr(aviso, "sin_enviar", False):
                    self._envio_estado(e["id"], "pendiente", ahora)
                return Paso(True, freno=freno)
            # 1 dic: el bot sigue. Si no se llegó a pulsar enviar, cuenta como un intento fallido y se reintenta con las
            # esperas de siempre (10/30 min; al 3.er fallo error_final). A mano no se reintenta solo (D51). Si ya se
            # había pulsado, se queda en «enviando» y la vuelta siguiente lo deja «dudoso» (nunca se reenvía a ciegas).
            if getattr(aviso, "sin_enviar", False):
                self._intento_fallido(e, f"aviso de TikTok ({aviso.clase}): {aviso.detalle}"[:500], ahora)
            self.ritmo.hecho("perfil", ahora)
            return Paso(True, freno=freno)
        except Exception as error:  # noqa: BLE001
            detalle = getattr(error, "detalle", None) or str(error) or type(error).__name__
            if self.freno.sin_internet(f"envío {e['id']}: {detalle}", ahora):
                # D68: sin internet no es un fallo de este mensaje: no cuenta intento (tampoco a mano) y sale al volver
                # la conexión. Si ya se había pulsado enviar, se queda en «enviando» como siempre (nunca a ciegas).
                if getattr(error, "sin_enviar", False):
                    self._envio_estado(e["id"], "pendiente", ahora)
                return Paso(True)
            if getattr(error, "sin_enviar", False):
                if "esa cuenta no existe" in detalle:  # 3 dic: reintentar a los 10/30 min no la hace aparecer
                    self._envio_estado(e["id"], "error_final", ahora, ultimo_error=detalle[:500])
                else:
                    self._intento_fallido(e, detalle[:500], ahora)
            # si falló tras pulsar enviar, se queda en «enviando» y la próxima vuelta lo deja en dudoso
            if isinstance(error, ChatSinConfirmar) and getattr(error, "sin_enviar", False):
                # 30 nov: no se escribió nada. Se reintenta como siempre, pero no cuenta para el freno.
                with self.conn:
                    self.conn.execute("INSERT INTO eventos (tipo, detalle, captura, creado_en) VALUES (?, ?, ?, ?)",
                                      (CHAT_SIN_CONFIRMAR, f"envío {e['id']}: {detalle}"[:500], error.captura,
                                       iso(ahora)))
                return Paso(True)
            freno = self.freno.error_tecnico(f"envío {e['id']}: {detalle}", getattr(error, "captura", None), ahora)
            return Paso(True, freno=freno)

        self.freno.accion_ok()
        # TikTok contestó 7195: como «no llegó». El de una bienvenida (primer privado a quien no escribió, auditoría
        # 29 nov #6) queda en el registro y la persona no queda atendida. 1 dic: ya no pausa los privados.
        bloqueado = resultado == "bloqueado"
        rechazada = bloqueado and tipo == "bienvenida"
        if resultado == "bloqueado":
            resultado = "dudoso"
        if resultado in ("cerrado", "ya_hablado"):
            with db.junto(self.conn):
                self._envio_estado(e["id"], "cerrado" if resultado == "cerrado" else "cancelado", ahora,
                                   ultimo_error="mensajes cerrados" if resultado == "cerrado" else
                                   ("ya tenía el enlace en el chat" if tipo == A_MANO else "ya habíamos hablado"))
                if resultado == "ya_hablado":
                    reglas.marcar_contactado(self.conn, k["user_id"], "ya_hablado", ahora)
            return Paso(True)
        seguidor = tipo == "bienvenida"
        # «simulado» (modo de prueba): no le llegó nada; al pasar a real se repone (reglas.reponer_simulados).
        final = "dudoso" if resultado == "dudoso" else ("simulado" if cfg["modo_prueba"] else "enviado")
        with db.junto(self.conn):  # todo junto (hallazgo 20)
            self.conn.execute(
                "INSERT INTO acciones (tipo, texto_id, resultado, hecho_en, seguidor, duracion_ms) VALUES (?, ?, ?, ?, ?, ?)",
                (accion, texto_id, "dudoso" if resultado == "dudoso" else ("simulado" if cfg["modo_prueba"] else "ok"),
                 iso(ahora), int(seguidor), self._ms()))
            # «rechazado»: TikTok no lo dejó pasar (7195), no le llegó: no cuenta para ENTRE_PRIVADOS.
            self.conn.execute("INSERT INTO mensajes (user_id, de, texto, clase, creado_en) VALUES (?, 'bot', ?, ?, ?)",
                              (k["user_id"], texto, SIMULADO if cfg["modo_prueba"] else (RECHAZADO if bloqueado else tipo),
                               iso(ahora)))
            # Auditoría 28 nov: si salió bien tras reintentos, fuera la nota del error anterior (seguía en el Registro).
            self._envio_estado(e["id"], final, ahora, **({} if final == "dudoso" else {"ultimo_error": None}))
            if tipo in ("dm", A_MANO, "bienvenida") and final != "dudoso":
                reglas.marcar_contactado(self.conn, k["user_id"], "bienvenida" if tipo == "bienvenida" else "dm_enviado",
                                         ahora)
            elif rechazada:  # en el mismo grupo que su «dudoso» (#15)
                self.conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('privado_rechazado', ?, ?)",
                                  (f"TikTok no dejó pasar la bienvenida a @{k['usuario']} (código 7195)", iso(ahora)))
            elif tipo in ("dm", "bienvenida"):  # como antes: el «dudoso» de estos cuenta como enviado (D46)
                reglas.marcar_contactado(self.conn, k["user_id"], "dm_enviado" if tipo == "dm" else "bienvenida", ahora)
        textos.marcar_usado(self.conn, texto_id)
        self.ritmo.hecho(accion, ahora)
        return Paso(True)

    # ------------------------------------------------------------ avisos y errores

    def _por_aviso(self, cid: str, aviso: AvisoTikTok, ahora: datetime) -> Paso:
        """Un aviso de TikTok en mitad de la acción de un comentario.
        Si para al bot (captcha, verificación, sesión, cuenta de empresa): el comentario se queda donde estaba, sin
        contar intento, y sigue cuando una persona lo reanude (si fue ANTES de pulsar enviar, vuelve a la cola).
        1 dic: los demás avisos ya no paran al bot. La acción cortada cuenta como un intento fallido
        (`_intento_comentario`): se reintenta con las esperas de siempre (10/30 min); un privado que no sale tras
        `intentos_dm_antes_de_publica` intentos pasa a la respuesta pública de privados cerrados, y una respuesta
        pública que sigue fallando acaba en `error_final`. Así no se pierde ni se queda atascado, y no se repite sin fin. Si ya se había pulsado enviar, lo resuelve la
        recuperación (nunca se reenvía a ciegas) o ya quedó «dudoso». La siguiente acción espera su turno normal."""
        resultado = self.freno.aviso(aviso.clase, aviso.detalle, aviso.captura, ahora)
        c = self._comentario(cid)
        sin_enviar = getattr(aviso, "sin_enviar", False)
        if resultado.modo != "activo":
            if sin_enviar and c["estado"] == "dm_enviando":
                self._estado(cid, "en_cola", ahora)
            return Paso(True, freno=resultado, comentario_id=cid)
        if c["estado"] in ("en_cola", "error", *PENDIENTES_PUBLICAS) or (c["estado"] == "dm_enviando" and sin_enviar) \
                or (self._dudosa_publica(c) and sin_enviar):
            # 3 dic: en una respuesta pública el aviso es pasajero: se aplaza sin gastar intentos.
            self._intento_comentario(c, f"aviso de TikTok ({aviso.clase}): {aviso.detalle}"[:500], ahora, pasajero=True)
        if c["estado"] != "dudoso":  # la respuesta dudosa ya apuntó su acción en el ritmo
            self.ritmo.hecho("perfil", ahora)
        return Paso(True, freno=resultado, comentario_id=cid)

    def _por_error(self, cid: str, error: Exception, ahora: datetime) -> Paso:
        c = self._comentario(cid)
        detalle = getattr(error, "detalle", None) or str(error) or type(error).__name__
        captura = getattr(error, "captura", None)
        if self.freno.sin_internet(f"{cid}: {detalle}", ahora):
            # D68: sin internet no es culpa de este comentario: se queda donde estaba, sin contar intento. Si falló
            # antes de pulsar enviar, vuelve a la cola; si fue después, lo resuelve la recuperación (sin reenviar).
            if c["estado"] == "dm_enviando" and getattr(error, "sin_enviar", False):
                self._estado(cid, "en_cola", ahora)
            return Paso(True, comentario_id=cid)
        # En dm_enviando lo resuelve la recuperación (sin reenviar), salvo que el fallo fuera ANTES de pulsar
        # enviar (no se abrió el chat, no se pudo escribir…): entonces seguro que no salió y se reintenta.
        if c["estado"] != "dm_enviando" or getattr(error, "sin_enviar", False):
            self._intento_comentario(c, detalle[:500], ahora, pasajero=self._pasajero(error, detalle))
        else:
            self.ritmo.hecho("perfil", ahora)  # auditoría 1 dic: la recuperación espera su turno, no al momento
        freno = self.freno.error_tecnico(f"{cid}: {detalle}", captura, ahora)
        return Paso(True, freno=freno, comentario_id=cid)

    def _intento_comentario(self, c: sqlite3.Row, nota: str, ahora: datetime, pasajero: bool = False) -> None:
        """Un intento fallido de la acción de un comentario (aviso de TikTok o error), ANTES de pulsar enviar.
        - Respuesta pública pendiente: se reintenta (10/30 min) y, al 3.er fallo, `error_final` (no se puede
          hacer más; el bot sigue con los demás).
        - Mensaje privado: 1 dic (decisión del usuario), tras `intentos_dm_antes_de_publica` intentos (3 como mucho)
          ya no se insiste: se le contesta en público con el texto de privados cerrados («mándame mensaje y te paso la
          info», D47), con su propio cupo, ritmo y reintentos. Mientras, espera en `error` y los de detrás siguen."""
        cid = c["id"]
        intentos = c["intentos"] + 1
        if c["estado"] in PENDIENTES_PUBLICAS or self._dudosa_publica(c):
            # solo se reintenta la respuesta (el recordatorio también: si no, se perdía)
            if pasajero:
                # 3 dic: Studio aún no lo enseña, la página no carga, se cerró Chrome, aviso que no para: no es culpa
                # de la respuesta. Se aplaza con espera creciente y no gasta intentos.
                self._aplazar_publica(c, nota, ahora)
                return
            # 1 dic (decisión del usuario): la respuesta pública también se intenta 3 veces como mucho (antes 4).
            if intentos >= INTENTOS_PUBLICA:
                self._rendirse_publica(c, f"falló {intentos} veces: {nota}", ahora, intentos=intentos)
            else:
                self._estado(cid, c["estado"], ahora, intentos=intentos, ultimo_error=nota)
            return
        if intentos >= self._intentos_dm():
            self._privado_a_publica(c, intentos, nota, ahora)
        else:
            self._estado(cid, "error", ahora, intentos=intentos, ultimo_error=nota)  # vuelve a la cola (paso 2)

    # ------------------------------------------------------------ respuesta pública: aplazos y rendición (3 dic)

    @staticmethod
    def _origen(c: sqlite3.Row) -> str | None:
        """Qué respuesta pública toca: el «pendiente» del comentario o, si está «dudoso»/publicando, el guardado."""
        return c["publica_de"] if c["estado"] in ("dudoso", PUBLICANDO) else c["estado"]

    @staticmethod
    def _dudosa_publica(c: sqlite3.Row) -> bool:
        return c["estado"] == "dudoso" and bool(c["publica_de"])

    def _tipo_publica(self, c: sqlite3.Row) -> str:
        origen = self._origen(c)
        if origen == "rec_pendiente":
            return reglas.tipo_recordatorio(c["etapa"], c["resultado_contacto"])
        return "respuesta" if origen == "resp_pendiente" else "respuesta_alt"

    def _se_puede_comprobar(self) -> bool:
        """¿Estas pantallas saben contar las respuestas de un comentario? Sin eso, un «dudoso» nunca se reintenta."""
        return callable(getattr(self.pantallas, "respuestas_del_comentario", None))

    @staticmethod
    def _listo_publica(c: sqlite3.Row, ahora: datetime) -> bool:
        """¿Ya pasó la espera? La más larga de: reintento por intentos (10/30/90 min), aplazo (15 min … 12 h) y, en
        una dudosa, el margen para que TikTok tenga al día su número de respuestas."""
        esperas = []
        if c["intentos"]:
            esperas.append(ESPERAS_REINTENTO[min(c["intentos"], MAX_REINTENTOS) - 1])
        if c["aplazos"]:
            esperas.append(ESPERAS_APLAZO[min(c["aplazos"], MAX_APLAZOS) - 1])
        if c["estado"] == "dudoso":
            esperas.append(ESPERA_COMPROBAR)
        return not esperas or ahora >= _fecha(c["actualizado_en"]) + max(esperas)

    @staticmethod
    def _pasajero(error: Exception, detalle: str) -> bool:
        return bool(getattr(error, "no_encontrado", False) or _PASAJERO.search(detalle or ""))

    @staticmethod
    def _texto_espera(espera: timedelta) -> str:
        minutos = int(espera.total_seconds() // 60)
        return f"{minutos} min" if minutos < 60 else f"{minutos // 60} h"

    def _aplazar_publica(self, c: sqlite3.Row, nota: str, ahora: datetime) -> None:
        aplazos = c["aplazos"] + 1
        if aplazos > MAX_APLAZOS:
            total = self._texto_espera(sum(ESPERAS_APLAZO, timedelta()))
            self._rendirse_publica(c, f"{nota} (reintentada durante {total})", ahora)
            return
        espera = self._texto_espera(ESPERAS_APLAZO[aplazos - 1])
        self._estado(c["id"], c["estado"], ahora, aplazos=aplazos,
                     ultimo_error=f"{nota} · respuesta pública aplazada, se reintenta en {espera}"[:500])
        log.info("Comentario %s: respuesta pública aplazada %s (%s)", c["id"], espera, nota)

    def _rendirse_publica(self, c: sqlite3.Row, motivo: str, ahora: datetime, **extra) -> None:
        """3 dic: ya no se puede hacer más con esta respuesta pública. Nunca en silencio: queda un evento en el
        registro (Administración, «Error del bot») con lo que tiene que hacer el dueño."""
        cid, usuario = c["id"], c["usuario"]
        if c["estado"] == "dudoso":  # no se pudo comprobar si salió: nunca se publica a ciegas
            estado = "dudoso"
            detalle = (f"@{usuario}: no se pudo comprobar si salió la respuesta pública a su comentario {cid} "
                       f"({motivo}). Míralo en TikTok y, si no está, pulsa «Comentar en público ahora» en el Registro.")
        else:
            estado = "error_final"
            detalle = (f"@{usuario}: su comentario {cid} se queda sin respuesta pública ({motivo}). Contéstale a "
                       "mano con «Comentar en público ahora» en el Registro.")
        with db.junto(self.conn):
            self._estado(cid, estado, ahora, publica_de=None, ultimo_error=f"sin respuesta pública: {motivo}"[:500],
                         **extra)
            self.conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('error', ?, ?)",
                              (detalle[:500], iso(ahora)))
        log.warning(detalle)

    def _privado_reciente(self, user_id: str, ahora: datetime) -> datetime | None:
        return reglas.privado_reciente(self.conn, user_id, ahora)

    def _apuntar_privado(self, user_id: str, texto: str, ahora: datetime) -> None:
        """Un privado a quien comentó que salió (o pudo salir): cuenta para ENTRE_PRIVADOS."""
        self.conn.execute("INSERT INTO mensajes (user_id, de, texto, clase, creado_en) VALUES (?, 'bot', ?, 'dm', ?)",
                          (user_id, texto, iso(ahora)))

    def _ya_hablado(self, c: sqlite3.Row, ahora: datetime) -> Paso:
        hay = self._hay_textos("recordatorio") and not c["ofensivo"]
        with db.junto(self.conn):
            self._accion("perfil", c, "ya_hablado", ahora)
            reglas.marcar_contactado(self.conn, c["user_id"], "ya_hablado", ahora, c["reel_id"])
            self._estado(c["id"], "rec_pendiente" if hay else "completado", ahora, intentos=0)
        self.ritmo.hecho("perfil", ahora)
        return Paso(True, comentario_id=c["id"])

    def _intentos_dm(self) -> int:
        try:
            n = int(config.leer(self.conn, "intentos_dm_antes_de_publica"))
        except (TypeError, ValueError, config.ErrorConfig):
            n = config.DEFAULTS["intentos_dm_antes_de_publica"]
        return min(max(n, INTENTOS_DM[0]), INTENTOS_DM[1])

    def _privado_a_publica(self, c: sqlite3.Row, intentos: int, nota: str, ahora: datetime) -> None:
        """1 dic (decisión del usuario): el privado no salió tras sus intentos. Como con los privados cerrados (D47):
        queda atendida (una sola vez, aunque comente más), se le contesta en público «escríbenos» y, si escribe, recibe
        el enlace en esa conversación. Nada se reenvía: aquí nunca se llegó a pulsar enviar."""
        motivo = f"el privado falló {intentos} {'vez' if intentos == 1 else 'veces'}: {nota}"
        with db.junto(self.conn):
            reglas.marcar_contactado(self.conn, c["user_id"], NO_ENTREGADO, ahora, c["reel_id"])
            self._estado(c["id"], self._tras_cerrado(c), ahora, intentos=0,
                         ultimo_error=f"{motivo}; se le invita en público a escribir"[:500])
            self.conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('privado_no_llego', ?, ?)",
                              (f"@{c['usuario']}: {motivo}. Se le contesta en público"[:500], iso(ahora)))
        log.warning("@%s: %s. Se le contestará en público", c["usuario"], motivo)

    # ------------------------------------------------------------ ID estable

    def _unificar_contacto(self, c: sqlite3.Row, perfil: InfoPerfil) -> sqlite3.Row:
        """Si el perfil da el ID interno estable, la persona pasa a guardarse con ese ID (§5).
        Así, si cambia de @usuario, se sigue sabiendo que ya fue atendida."""
        viejo = c["user_id"]
        with self.conn:
            if perfil.nombre:
                self.conn.execute("UPDATE contactos SET nombre = ? WHERE user_id = ?", (perfil.nombre, viejo))
            nuevo = perfil.user_id
            if nuevo and nuevo != viejo:
                # Todo lo de las dos fichas se junta (atendida, etapa, número, leads…): auditoría 26 nov.
                reglas.unir_contactos(self.conn, viejo, nuevo)
                self.conn.execute("UPDATE contactos SET usuario = ?, nombre = COALESCE(?, nombre) WHERE user_id = ?",
                                  (c["usuario"], perfil.nombre, nuevo))
        return self._comentario(c["id"])
