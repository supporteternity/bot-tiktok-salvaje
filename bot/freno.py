"""Freno (PLAN-OFICIAL §7.3). Ante la duda, parar; nunca resolver nada solo.

| Situación                                        | Qué hace                                         |
|--------------------------------------------------|--------------------------------------------------|
| Aviso (demasiado rápido, restringido)            | baja 1 nivel, espera 24 h                        |
| Ventana o aviso que el bot no conoce             | parado_revision (auditoría 29 nov #29)           |
| 2.º aviso en 7 días                              | baja otro nivel, espera 48 h                     |
| 3.er aviso en 7 días                             | parado_revision (no vuelve solo)                 |
| Captcha o verificación                           | parado_revision inmediato                        |
| Sesión cerrada                                   | sesion_cerrada                                   |
| 5 errores técnicos seguidos                      | pausa 30 min; la 3.ª pausa en 24 h → revisión    |
| Error y no hay internet (D68)                    | sin_internet: no cuenta como error; sigue solo   |

"Esperar" = ninguna acción ni lectura en TikTok (lo hace cumplir el bucle).
Cada caso devuelve una `Alerta` para el email (la envía alertas.py, tarea F2).
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from bot import config, ritmo
from bot import redaccion as r
from bot.ritmo import _fecha, iso

AVISOS_DE_RITMO = ("demasiado_rapido", "restringido")
AVISOS_DE_PERSONA = ("captcha", "verificacion")
ERRORES_SEGUIDOS = 5
PAUSA_ERRORES = timedelta(minutes=30)
PAUSAS_ERRORES_PARA_REVISION = 3
ESPERAS = {1: timedelta(hours=24), 2: timedelta(hours=48)}
# D68: sin internet, se vuelve a mirar cada minuto; si el corte duró al menos esto, al volver se avisa por correo.
ESPERA_RED = timedelta(minutes=1)
AVISAR_CORTE_DESDE = timedelta(minutes=30)
MENSAJE_SIN_INTERNET = "Sin internet: sigue solo cuando vuelva la conexión"
# Modos en que el bot no toca TikTok hasta que pase algo (una espera, una persona, internet). «Apagar» y «Encender»
# no los borran: si no, apagar y encender saltaría un freno de TikTok o un captcha sin resolver (revisión 29 nov).
MODOS_PARADO = ("frenado", "parado_revision", "sesion_cerrada", "sin_internet")


@dataclass(frozen=True)
class Alerta:
    tipo: str  # frenado | necesita_persona
    asunto: str
    cuerpo: str
    captura: str | None = None


@dataclass(frozen=True)
class Resultado:
    modo: str  # activo | frenado | parado_revision | sesion_cerrada
    hasta: datetime | None = None
    alerta: Alerta | None = None


PASOS_REVISION = (
    "Qué tienes que hacer:\n"
    "1. Ve a la computadora donde corre el bot y abre la ventana de Chrome del bot "
    "(está minimizada, en el Dock o en la barra de tareas).\n"
    "2. Resuelve tú lo que pide TikTok.\n"
    "3. Abre «Panel del bot» y pulsa «Reanudar»."
)
PASOS_SESION = (
    "Qué tienes que hacer:\n"
    "1. En la computadora del bot, abre «Iniciar sesión del bot» (está en el Escritorio).\n"
    "2. Entra a TikTok una sola vez, con el código QR desde la app del celular. "
    "Si TikTok dice que hay demasiados intentos, espera unas horas y no insistas.\n"
    "3. Cierra esa ventana, abre «Panel del bot» y pulsa «Reanudar»."
)


def _con_captura(captura: str | None) -> str:
    return "\n\nVa adjunta una captura de lo que se veía en la pantalla." if captura else ""


class Freno:
    def __init__(self, conn: sqlite3.Connection, hay_internet: Callable[[], bool] | None = None):
        self.conn = conn
        # D68: cómo saber si hay internet (bot.red.hay_internet en el bot de verdad). None = no se mira (pruebas y
        # panel): todo error cuenta como antes.
        self.hay_internet = hay_internet
        self.errores_seguidos = 0
        # ¿Alguno de los errores seguidos fue al actuar (privado, respuesta)? Entonces una lectura buena no basta
        # para darlos por arreglados: solo un envío bueno (27 nov).
        self.error_al_actuar = False

    # ------------------------------------------------------------ guardar

    def _evento(self, tipo: str, detalle: str, captura: str | None, ahora: datetime) -> None:
        self.conn.execute(
            "INSERT INTO eventos (tipo, detalle, captura, creado_en) VALUES (?, ?, ?, ?)",
            (tipo, detalle, captura, iso(ahora)),
        )

    def _poner_modo(self, modo: str, hasta: datetime | None, mensaje: str) -> None:
        self.conn.execute(
            "UPDATE estado_bot SET modo = ?, frenado_hasta = ?, mensaje = ? WHERE id = 1",
            (modo, iso(hasta) if hasta else None, mensaje),
        )

    def _contar(self, tipo: str, desde: datetime) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) FROM eventos WHERE tipo = ? AND creado_en > ?", (tipo, iso(desde))
        ).fetchone()[0]

    # ------------------------------------------------------------ casos

    def aviso(self, clase: str, detalle: str, captura: str | None, ahora: datetime) -> Resultado:
        """`clase`: demasiado_rapido | restringido | desconocido | captcha | verificacion | sesion_cerrada |
        cuenta_empresa."""
        with self.conn:
            if clase == "cuenta_empresa":
                # Auditoría 28 nov: no es un aviso de ritmo (no baja el nivel ni cuenta para los 3 en 7 días).
                # 30 nov: el bot ya trabaja con cuentas de empresa (escena de empresa, ver pantallas/tiktok.py). Este
                # aviso solo llega si ni así TikTok deja abrir el chat: se para en vez de fallar mensaje tras mensaje.
                self._evento("cuenta_empresa", detalle, captura, ahora)
                self._poner_modo("parado_revision", None,
                                 "Parado: TikTok no deja abrir los mensajes de la cuenta de empresa fuera del Centro para empresas")
                return Resultado("parado_revision", None, Alerta(
                    "necesita_persona",
                    r.asunto(r.TE_NECESITA, "Te necesita: TikTok no deja al bot escribir mensajes con la cuenta de empresa"),
                    "La cuenta es de empresa y el bot abre los mensajes privados por la vía para cuentas de empresa. "
                    "Esta vez TikTok no lo dejó: llevó al bot al «Centro para empresas», donde el bot no escribe. "
                    "Para no hacer nada a ciegas, el bot se paró y no repetirá ningún mensaje.\n\n"
                    "Qué tienes que hacer:\n"
                    "1. Escribe a soporte y reenvíales este correo (lleva la captura que necesitan).\n"
                    "2. No pulses «Reanudar» hasta que soporte te lo diga: el bot se volvería a parar en el primer "
                    f"mensaje privado.{_con_captura(captura)}{r.tecnico(detalle)}", captura))

            if clase == "aviso_chat":
                # D67 (decisión del usuario, 28 nov): aviso desconocido bajo un privado. Puede ser sobre nuestra cuenta:
                # se para hasta que una persona lo mire. No baja el nivel ni cuenta como aviso de ritmo (puede ser
                # solo sobre la otra persona); si era de ritmo, la persona puede esperar antes de reanudar.
                self._evento("aviso_chat", detalle, captura, ahora)
                self._poner_modo("parado_revision", None, "Parado: TikTok puso un aviso que el bot no conoce")
                return Resultado("parado_revision", None, Alerta(
                    "necesita_persona",
                    r.asunto(r.TE_NECESITA, "Te necesita: TikTok puso un aviso que el bot no conoce"),
                    "Debajo de un mensaje privado del bot, TikTok mostró un aviso que el bot no conoce. Puede ser sobre "
                    "la persona (por ejemplo, que no recibe mensajes) o sobre tu cuenta (por ejemplo, un bloqueo "
                    "temporal). Para cuidar la cuenta, el bot se paró y no sigue hasta que alguien lo mire.\n\n"
                    "Qué tienes que hacer:\n"
                    "1. Mira la captura que va con este correo y lee el aviso.\n"
                    "2. Si habla de la otra persona (no puede recibir mensajes, privacidad…), abre «Panel del bot» y "
                    "pulsa «Reanudar».\n"
                    "3. Si habla de tu cuenta (bloqueo, límite, normas…), no reanudes: espera un día y escribe a soporte "
                    f"con este correo.{_con_captura(captura)}{r.tecnico(detalle)}", captura))

            if clase == "desconocido":
                # Auditoría 29 nov #29 (decisión del usuario): ante una ventana de TikTok que el bot no conoce, se para y
                # avisa a una persona («ante un aviso, se para»). Antes frenaba 24 h y seguía solo. No baja el nivel ni
                # cuenta como aviso de ritmo: puede ser una ventana normal que TikTok estrenó.
                self._evento("aviso_desconocido", detalle, captura, ahora)
                self._poner_modo("parado_revision", None, "Parado: TikTok enseñó una ventana que el bot no conoce")
                return Resultado("parado_revision", None, Alerta(
                    "necesita_persona",
                    r.asunto(r.TE_NECESITA, "Te necesita: TikTok enseñó una ventana que el bot no conoce"),
                    "TikTok enseñó una ventana o un aviso que el bot no conoce. Para cuidar la cuenta, el bot se paró y "
                    "no sigue hasta que alguien lo mire.\n\n"
                    "Qué tienes que hacer:\n"
                    "1. Mira la captura que va con este correo.\n"
                    "2. Si es una ventana normal de TikTok (novedades, cookies, una encuesta…), abre «Panel del bot» y "
                    "pulsa «Reanudar».\n"
                    "3. Si habla de tu cuenta (bloqueo, límite, normas…), no reanudes: espera un día y escribe a soporte "
                    f"con este correo.{_con_captura(captura)}{r.tecnico(detalle)}", captura))

            if clase == "sesion_cerrada":
                self._evento("sesion_cerrada", detalle, captura, ahora)
                self._poner_modo("sesion_cerrada", None, "Sesión de TikTok cerrada: hay que iniciarla a mano")
                return Resultado("sesion_cerrada", None, Alerta(
                    "necesita_persona", r.asunto(r.TE_NECESITA, "Te necesita: vuelve a iniciar sesión en TikTok"),
                    "TikTok cerró la sesión del bot y el bot se paró. No hará nada hasta que vuelvas a entrar.\n\n"
                    f"{PASOS_SESION}{_con_captura(captura)}{r.tecnico(detalle)}", captura))

            if clase in AVISOS_DE_PERSONA:
                self._evento("captcha", f"{clase}: {detalle}", captura, ahora)
                self._poner_modo("parado_revision", None, f"Parado: TikTok pide {clase}")
                return Resultado("parado_revision", None, Alerta(
                    "necesita_persona",
                    r.asunto(r.TE_NECESITA, "Te necesita: TikTok pide " + ("un captcha" if clase == "captcha" else "verificar la cuenta")),
                    f"TikTok pidió {r.aviso(clase)} y el bot se paró. No lo resuelve solo: lo tiene que hacer una persona.\n\n"
                    f"{PASOS_REVISION}{_con_captura(captura)}{r.tecnico(detalle)}", captura))

            # aviso de ritmo (o desconocido)
            self._evento("aviso_tiktok", f"{clase}: {detalle}", captura, ahora)
            avisos_7d = self._contar("aviso_tiktok", ahora - timedelta(days=7))
            self.conn.execute("UPDATE estado_bot SET frenos_7d = ? WHERE id = 1", (avisos_7d,))

            if avisos_7d >= 3:
                self._poner_modo("parado_revision", None, f"Parado: {avisos_7d} avisos de TikTok en 7 días")
                return Resultado("parado_revision", None, Alerta(
                    "necesita_persona", r.asunto(r.TE_NECESITA, f"Te necesita: TikTok avisó {avisos_7d} veces esta semana"),
                    f"TikTok mostró avisos {avisos_7d} veces en los últimos 7 días (el último: {r.aviso(clase)}). "
                    "Para cuidar la cuenta, el bot se paró y no vuelve solo.\n\n"
                    "Qué tienes que hacer:\n"
                    "1. Habla con soporte antes de reanudar: puede que haya que bajar el ritmo o esperar unos días.\n"
                    "2. Cuando lo decidan, abre «Panel del bot» y pulsa «Reanudar»."
                    f"{_con_captura(captura)}{r.tecnico(detalle)}", captura))

        nivel = config.leer(self.conn, "nivel_ritmo")
        if nivel > 1:
            ritmo.cambiar_nivel(self.conn, nivel - 1, ahora, f"aviso de TikTok ({clase})")
        hasta = ahora + ESPERAS[avisos_7d]
        with self.conn:
            # «nivel previo» sirve para deshacerlo si soporte ve que fue una falsa alarma.
            self._evento("freno", f"{clase}: espera hasta {iso(hasta)} · nivel previo {nivel}", captura, ahora)
            self._poner_modo("frenado", hasta, f"TikTok mostró {r.aviso(clase)}")
        return Resultado("frenado", hasta, Alerta(
            "frenado", r.asunto(r.SOLO_AVISO, f"Frenado por TikTok, vuelve solo {r.cuando(hasta, ahora, con_zona=False)}"),
            f"TikTok mostró {r.aviso(clase)}. Para cuidar la cuenta, el bot baja el ritmo al nivel {max(1, nivel - 1)} "
            f"y no hará nada en TikTok hasta {r.cuando(hasta, ahora)}. Después sigue solo.\n\n"
            f"No tienes que hacer nada.{r.tecnico(detalle)}",
            captura))

    def error_tecnico(self, detalle: str, captura: str | None, ahora: datetime,
                      al_actuar: bool = True) -> Resultado | None:
        """Un error que no es de TikTok (selector, red...). None si aún no toca frenar.
        `al_actuar=False`: fallo al leer o al cargar una página fuera de un envío (p. ej. la red tardó más de 20 s).
        D68: si en ese momento no hay internet, no cuenta (ver `sin_internet`)."""
        if self.sin_internet(detalle, ahora):
            return None
        self.errores_seguidos += 1
        self.error_al_actuar |= al_actuar
        with self.conn:
            self._evento("error", detalle, captura, ahora)
        if self.errores_seguidos < ERRORES_SEGUIDOS:
            return None
        self.errores_seguidos, self.error_al_actuar = 0, False
        with self.conn:
            self._evento("pausa_errores", detalle, captura, ahora)
            pausas = self._contar("pausa_errores", ahora - timedelta(hours=24))
            if pausas >= PAUSAS_ERRORES_PARA_REVISION:
                self._poner_modo("parado_revision", None, "Parado: errores técnicos repetidos")
                return Resultado("parado_revision", None, Alerta(
                    "necesita_persona", r.asunto(r.TE_NECESITA, "Te necesita: falla una y otra vez, avisa a soporte"),
                    f"El bot falló muchas veces en las últimas 24 horas ({pausas} pausas por errores) y se paró. "
                    "Puede que TikTok haya cambiado su página.\n\n"
                    "Qué tienes que hacer:\n"
                    "1. Avisa a soporte y reenvíales este correo.\n"
                    "2. No pulses «Reanudar» hasta que soporte te lo diga."
                    f"{_con_captura(captura)}{r.tecnico(detalle)}", captura))
            hasta = ahora + PAUSA_ERRORES
            self._poner_modo("frenado", hasta, "Pausa de 30 min por errores seguidos")
        return Resultado("frenado", hasta, Alerta(
            "frenado", r.asunto(r.SOLO_AVISO, f"Pausa de 30 min por errores · vuelve solo a las {r.hora(hasta)}"),
            f"El bot falló {ERRORES_SEGUIDOS} veces seguidas, así que descansa 30 minutos y lo vuelve a intentar "
            f"{r.cuando(hasta, ahora)}.\n\n"
            "No tienes que hacer nada. Si te llegan varios correos como este el mismo día, avisa a soporte."
            f"{r.tecnico(detalle)}", captura))

    def sin_internet(self, detalle: str, ahora: datetime) -> bool:
        """D68 (idea de taktik-bot: «red perdida» es un motivo propio, no un fallo de la página). Tras un fallo, ¿es
        porque no hay internet? Entonces no cuenta como error técnico (antes, un corte de 2 h acababa en «parado,
        avisa a soporte»): el bot pasa a `sin_internet`, no toca TikTok, mira cada minuto y sigue solo al volver.
        Sin correo al empezar (sin internet no saldría): se avisa al volver si duró `AVISAR_CORTE_DESDE` o más."""
        if self.hay_internet is None or self.hay_internet():
            return False
        actual = self.conn.execute("SELECT modo FROM estado_bot WHERE id = 1").fetchone()[0]
        if actual in ("frenado", "parado_revision", "sesion_cerrada"):
            return True  # no cuenta, pero un freno o una parada para una persona mandan más que el corte de red
        with self.conn:
            if actual != "sin_internet":
                self._evento("sin_internet", detalle[:500], None, ahora)
            self._poner_modo("sin_internet", ahora + ESPERA_RED, MENSAJE_SIN_INTERNET)
        return True

    def _vuelve_internet(self, ahora: datetime) -> Resultado:
        inicio = self.conn.execute("SELECT MAX(creado_en) FROM eventos WHERE tipo = 'sin_internet'").fetchone()[0]
        desde = _fecha(inicio) if inicio else ahora
        segundos = max(0.0, (ahora - desde).total_seconds())
        with self.conn:
            self._evento("internet_vuelve", f"sin internet {r.duracion(segundos)}", None, ahora)
            self._poner_modo("activo", None, "Activo")
        self.errores_seguidos, self.error_al_actuar = 0, False
        if ahora - desde < AVISAR_CORTE_DESDE:
            return Resultado("activo")
        return Resultado("activo", None, Alerta(
            "frenado", r.asunto(r.SOLO_AVISO, f"Estuvo {r.duracion(segundos)} sin internet: ya sigue solo"),
            f"La computadora del bot se quedó sin internet desde las {r.hora(desde)} hasta las {r.hora(ahora)} (Utah). "
            "Mientras tanto el bot no hizo nada en TikTok: los comentarios esperaron en la cola y ahora los atiende.\n\n"
            "No tienes que hacer nada. Si pasa a menudo, revisa el wifi de la computadora y que no se duerma."))

    def accion_ok(self) -> None:
        self.errores_seguidos, self.error_al_actuar = 0, False

    def lectura_ok(self) -> None:
        """Una lectura de TikTok salió bien: los cortes de red sueltos de antes ya no cuentan como «seguidos»
        (visto el 26–27 nov: páginas que tardan más de 20 s de vez en cuando). Si alguno de esos errores fue al
        enviar un privado o una respuesta, siguen contando: leer bien no arregla un envío que falla."""
        if not self.error_al_actuar:
            self.errores_seguidos = 0

    # ------------------------------------------------------------ estado

    def estado(self, ahora: datetime) -> Resultado:
        """Modo actual. Si la espera de un freno ya pasó, vuelve a `activo` (y lo apunta)."""
        e = self.conn.execute("SELECT modo, frenado_hasta FROM estado_bot WHERE id = 1").fetchone()
        if e["modo"] == "frenado" and e["frenado_hasta"] and ahora >= _fecha(e["frenado_hasta"]):
            with self.conn:
                self._evento("reanudar", "fin de la espera del freno", None, ahora)
                self._poner_modo("activo", None, "Activo")
            return Resultado("activo")
        if e["modo"] == "sin_internet" and (not e["frenado_hasta"] or ahora >= _fecha(e["frenado_hasta"])):
            if self.hay_internet is not None and not self.hay_internet():
                hasta = ahora + ESPERA_RED
                with self.conn:
                    self._poner_modo("sin_internet", hasta, MENSAJE_SIN_INTERNET)
                return Resultado("sin_internet", hasta)
            return self._vuelve_internet(ahora)
        hasta = _fecha(e["frenado_hasta"]) if e["frenado_hasta"] else None
        return Resultado(e["modo"], hasta)

    def quitar_falsa_alarma(self, ahora: datetime) -> bool:
        """Soporte (con su clave, desde el panel) vio que el último freno fue una falsa alarma: TikTok no avisó
        de nada. Deshace ese freno: vuelve a trabajar, al nivel de antes, y el aviso deja de contar para
        «3 avisos en 7 días». Solo vale con el bot en `frenado` (un captcha o una revisión no se quitan así)."""
        if self.conn.execute("SELECT modo FROM estado_bot WHERE id = 1").fetchone()[0] != "frenado":
            return False
        origen = self.conn.execute("SELECT tipo FROM eventos WHERE tipo IN ('freno', 'pausa_errores') "
                                   "ORDER BY id DESC LIMIT 1").fetchone()
        if origen is None or origen[0] != "freno":
            return False  # es una pausa por errores (vuelve sola): no hay aviso de TikTok que deshacer (revisión 29 nov)
        aviso = self.conn.execute("SELECT id FROM eventos WHERE tipo = 'aviso_tiktok' ORDER BY id DESC LIMIT 1").fetchone()
        freno = self.conn.execute("SELECT detalle FROM eventos WHERE tipo = 'freno' ORDER BY id DESC LIMIT 1").fetchone()
        previo = re.search(r"nivel previo (\d+)", freno[0]) if freno else None
        with self.conn:
            if aviso:
                self.conn.execute("UPDATE eventos SET tipo = 'aviso_falso' WHERE id = ?", (aviso[0],))
            avisos_7d = self._contar("aviso_tiktok", ahora - timedelta(days=7))
            self.conn.execute("UPDATE estado_bot SET frenos_7d = ? WHERE id = 1", (avisos_7d,))
            self._evento("reanudar", "soporte quitó el freno: falsa alarma", None, ahora)
            self._poner_modo("activo", None, "Activo")
        if previo and int(previo.group(1)) != config.leer(self.conn, "nivel_ritmo"):
            ritmo.cambiar_nivel(self.conn, int(previo.group(1)), ahora, "falsa alarma: vuelve al nivel de antes")
        self.errores_seguidos, self.error_al_actuar = 0, False
        return True

    def reanudar_manual(self, ahora: datetime) -> None:
        """Una persona pulsa «Reanudar» en el panel (tras resolver captcha, sesión, etc.)."""
        with self.conn:
            self._evento("reanudar", "reanudado a mano desde el panel", None, ahora)
            self._poner_modo("activo", None, "Activo")
        self.errores_seguidos, self.error_al_actuar = 0, False
