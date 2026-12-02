"""Configuración (PLAN-OFICIAL §7.1) y secretos.

- Los valores viven en la tabla `config` de bot.db (clave → JSON). El panel los edita y el bot los
  lee en cada vuelta.
- `config.toml` (carpeta de datos) solo da valores INICIALES: se aplica a las claves que aún no
  existen en la base; después manda lo que se cambie desde el panel.
- Los secretos (SMTP, contraseña del panel) solo están en `.env` (carpeta de datos). Nunca se
  guardan en la base ni salen en los logs.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tomllib
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from platformdirs import user_data_dir

NOMBRE_APP = "BotTikTok"
# Permite usar otra carpeta de datos (tests, pruebas). Nunca apunta dentro del código.
VAR_CARPETA_DATOS = "BOT_TIKTOK_DATOS"
ZONA_HORARIA = "America/Denver"  # Utah

MODOS_PUBLICA = ("solo_cerrados", "todos", "solo_publicas")

DEFAULTS: dict[str, Any] = {
    "cuenta": "",  # cuenta propia (sin @); sus comentarios se saltan
    "nivel_ritmo": 4,  # 1 dic: «cada ~1,5 min» (300+ personas al día); el cliente la cambia en el panel
    "intervalo_variacion": 0.5,  # ±50 %
    "pausa_min_seg": 20,
    "descanso_cada": [50, 50],  # 1 dic: PERSONAS atendidas entre descansos cortos (ver ritmo.TIPOS_PERSONA)
    "descanso_duracion_min": [10, 10],  # 1 dic: descanso corto fijo de 10 min
    "descanso_diario_horas": 5,  # 1 dic: 5 h seguidas de noche
    "descanso_diario_inicio": ["01:00", "02:00"],  # hora de Utah, al azar en el rango (acaba hacia las 6–7 a. m.)
    "tope_dm_dia": 300,  # máximo de mensajes privados al día (ver ritmo.TOPES_DM_DIA)
    "tope_dm_seguidores_dia": 100,  # mensajes extra al día a quien sigue la cuenta (0 = apagado)
    "tope_dm_hora": 0.75,  # fracción del presupuesto por hora
    "tope_resp_hora": 0.75,
    "lectura_cada_min": [6, 12],
    # Lectura con actividad (D29): si hubo comentarios nuevos en los últimos `actividad_min` minutos o hay un
    # reel publicado hace menos de `reel_reciente_h` horas, se mira Studio más a menudo. Los mensajes siguen
    # con su ritmo de siempre: solo se ven antes los comentarios.
    "lectura_activa_min": [3, 5],
    "actividad_min": 30,
    "reel_reciente_h": 3,
    "repaso_reel_cada_h": 12,
    "reels_activos_dias": 30,
    "tope_lecturas_hora": 18,
    "velocidad_tecleo_ms": [60, 160],
    "caducidad_dias": 0,  # 0 = apagada
    "cola_alerta": 1000,
    "modo_publica": "todos",  # D43: el instructivo responde en público a cada comentario
    "inicio_desde": "",  # se rellena con la fecha de instalación (UTC) al crear la base
    "atender_historico": True,
    "landing": "",
    "utm": {"utm_source": "tiktok", "utm_medium": "dm", "utm_campaign": "bot"},
    "palabras_ofensivas": ["pendejo", "idiota", "imbécil", "estúpido", "cabrón", "puta", "mierda", "fuck", "bitch"],
    "cuentas_equipo": [],
    "emails_alerta": [],
    "niveles_altos_aceptados": False,
    "modo_prueba": True,
    "ritmo_1dic": True,  # marca: la instalación ya tiene el ritmo del 1 dic (ver `_ritmo_1dic`)
    # A4 (29 nov): informar al servidor central de soporte. Solo hace algo si la instalación está conectada (código de
    # alta en Administración › Salud). Interruptor solo para soporte.
    "telemetria": True,
    # Auditoría 29 nov #9: el panel quitó el modo de prueba; el bot repone lo simulado al empezar su paso siguiente
    # (recoge también lo que estaba haciendo en simulado en ese momento).
    "reponer_pendiente": False,
    "orden_pausa": False,
    "apagado": False,  # «Apagar el bot» en el panel: no abre Chrome ni escribe; sigue así tras reiniciar
    # 30 nov: la cuenta es de empresa (TikTok llevó al bot al Centro para empresas). Lo apunta el propio bot; con él,
    # chats y bandeja se abren con la escena de empresa (selectores.ESCENA_EMPRESA).
    "cuenta_empresa": False,
    # D28: el comentario fijado lo pone la persona a mano. Fijarlo abre la página del vídeo y TikTok saca un captcha.
    "fijado_auto": False,
    # §17 · instructivo del cliente
    # Auditoría 29 nov #5 (decisión del usuario): por orden de llegada, como en CLAUDE.md. «videos_recientes» (D42:
    # video más reciente primero y, dentro, más «me gusta») sigue disponible en Ajustes.
    "orden_cola": "llegada",
    "recordatorio_cada_dias": 1,  # D35: como mucho una respuesta pública por persona cada N días (0 = nunca)
    "leer_bandeja": True,  # D37
    "bandeja_cada_min": [4, 8],
    "max_respuestas_auto": 3,  # respuestas automáticas por persona sin número; después, a una persona
    # 1 dic (decisión del usuario): intentos del privado a quien comentó antes de contestarle en público «mándame
    # mensaje» (el texto de privados cerrados). 3 por defecto, 5 como máximo.
    "intentos_dm_antes_de_publica": 3,
    "palabras_humano": ["precio", "cuanto cuesta", "cuánto cuesta", "costo", "cuesta", "pagar", "pago", "tarjeta",
                        "reembolso", "devolucion", "devolución", "estafa", "fraude", "queja", "mentira", "no sirve",
                        "garantia", "garantía", "cuanto dura", "cuánto dura", "certificado", "horario", "requisitos"],
    "palabras_interes": ["me interesa", "interesado", "interesada", "quiero", "va que va", "claro que si",
                         "listo", "sale", "vamos", "dale", "me apunto", "estoy dentro"],
    "emails_leads": [],  # D38: vacío = a los correos de alertas
    "webhook_leads": "",  # D38: enlace para mandar cada lead a GoHighLevel u otro sistema
    "seguimiento_espera_h": 1,  # D39
    "bienvenida_seguidores": True,  # D40
    "seguidores_cada_min": [30, 60],
    "enlace_youtube": "",
}

ORDENES_COLA = ("videos_recientes", "llegada")


class ErrorConfig(ValueError):
    pass


# ---------------------------------------------------------------- rutas


def carpeta_datos(crear: bool = False) -> Path:
    """Carpeta de datos del sistema: Mac ~/Library/Application Support/BotTikTok,
    Windows %LOCALAPPDATA%\\BotTikTok. Ahí van bot.db, perfil/, capturas/, logs/, config.toml y .env."""
    propia = os.environ.get(VAR_CARPETA_DATOS)
    ruta = Path(propia) if propia else Path(user_data_dir(NOMBRE_APP, appauthor=False, roaming=False))
    if crear:
        ruta.mkdir(parents=True, exist_ok=True)
    return ruta


# ---------------------------------------------------------------- validación


# Auditoría 29 nov #17: el enlace de los leads solo puede ser https:// a una dirección de internet. Los tests con un
# servidor de prueba en 127.0.0.1 lo apagan.
WEBHOOK_SOLO_PUBLICO = True


def _ip(texto: str):
    """La dirección IP que es `texto` (también formas como «2130706433» o «0x7f.1»), o None si es un nombre."""
    import ipaddress
    import socket

    try:
        return ipaddress.ip_address(texto.strip("[]"))
    except ValueError:
        pass
    try:
        return ipaddress.IPv4Address(socket.inet_aton(texto))
    except (OSError, ValueError):
        return None


# 1 dic (auditoría panel): en el registro del cliente apareció el descanso «entre las 07:00 y la 01:00». Es el rango
# en el que EMPIEZA el descanso de 5 h, así que el descanso caía a cualquier hora del día (de 7 de la mañana en
# adelante) en vez de por la noche. Lo acordado es un descanso nocturno: el inicio tiene que estar entre las 20:00 y
# las 05:00 (hora de Utah) y el rango no puede pasar de 4 h.
DESCANSO_INICIO_NOCHE = (time(20, 0), time(5, 0))
DESCANSO_RANGO_MAX_H = 4


def motivo_descanso(desde: str, hasta: str) -> str | None:
    """None si el rango de inicio del descanso diario es razonable; si no, el motivo para el cliente."""
    try:
        h_ini, h_fin = time.fromisoformat(desde), time.fromisoformat(hasta)
    except (TypeError, ValueError):
        return "la hora del descanso diario no es válida."
    noche_desde, noche_hasta = DESCANSO_INICIO_NOCHE
    for h in (h_ini, h_fin):
        if noche_hasta < h < noche_desde:
            return (f"el descanso diario es de noche: tiene que empezar entre las {noche_desde:%H:%M} y las "
                    f"{noche_hasta:%H:%M} (pusiste {desde}–{hasta}).")
    minutos = (h_fin.hour * 60 + h_fin.minute) - (h_ini.hour * 60 + h_ini.minute)
    if minutos < 0:
        minutos += 24 * 60  # cruza la medianoche («de 23:00 a 01:00»)
    if minutos > DESCANSO_RANGO_MAX_H * 60:
        return (f"entre «Desde» y «Hasta» del descanso diario puede haber como mucho {DESCANSO_RANGO_MAX_H} h "
                f"(pusiste {desde}–{hasta}).")
    return None


def motivo_webhook(url: str, resolver: bool = False) -> str | None:
    """Por qué no vale `url` para mandar los leads (None si vale). Con `resolver`, además mira a qué direcciones apunta
    el nombre (justo antes de enviar: puede cambiar después de guardarlo)."""
    from urllib.parse import urlsplit

    if not WEBHOOK_SOLO_PUBLICO:
        return None if url.startswith(("https://", "http://")) else (
            "el enlace para mandar los leads tiene que empezar por https://")
    try:
        partes = urlsplit(url)
        host = partes.hostname
    except ValueError:
        host = None
    if partes.scheme != "https" or not host:
        return "el enlace para mandar los leads tiene que empezar por https:// (los teléfonos no pueden viajar sin cifrar)"
    interna = ("el enlace para mandar los leads apunta a una dirección interna de la computadora o de la red: "
               "pon el enlace de internet de tu sistema (GoHighLevel…)")
    if host.lower() == "localhost" or host.lower().endswith((".localhost", ".local")):
        return interna
    ip = _ip(host)
    direcciones = [ip] if ip else []
    if ip is None and resolver:
        import socket

        try:
            direcciones = [_ip(d[4][0]) for d in socket.getaddrinfo(host, partes.port or 443, proto=socket.IPPROTO_TCP)]
        except OSError:
            return None  # sin internet o nombre que no existe: el envío dirá «no se pudo conectar»
    if any(d is None or not d.is_global for d in direcciones):
        return interna
    return None


def validar(clave: str, valor: Any) -> Any:
    if clave not in DEFAULTS:
        raise ErrorConfig(f"Clave de configuración desconocida: {clave!r}")
    defecto = DEFAULTS[clave]
    if isinstance(defecto, bool):
        ok = isinstance(valor, bool)
    elif isinstance(defecto, float):
        ok = isinstance(valor, (int, float)) and not isinstance(valor, bool)
    elif isinstance(defecto, int):
        ok = isinstance(valor, int) and not isinstance(valor, bool)
    else:
        ok = isinstance(valor, type(defecto))
    if not ok:
        raise ErrorConfig(f"{clave!r}: se esperaba {type(defecto).__name__}, llegó {valor!r}")
    if clave == "modo_publica" and valor not in MODOS_PUBLICA:
        raise ErrorConfig(f"'modo_publica' debe ser uno de {MODOS_PUBLICA}, llegó {valor!r}")
    if clave == "orden_cola" and valor not in ORDENES_COLA:
        raise ErrorConfig(f"'orden_cola' debe ser uno de {ORDENES_COLA}, llegó {valor!r}")
    if clave == "webhook_leads" and valor and (motivo := motivo_webhook(valor)):
        raise ErrorConfig(motivo)
    if clave == "enlace_youtube" and valor and not valor.startswith(("https://", "http://")):
        raise ErrorConfig("el enlace de YouTube tiene que empezar por https://")
    if clave == "nivel_ritmo" and not 1 <= valor <= 6:
        raise ErrorConfig(f"'nivel_ritmo' debe estar entre 1 y 6, llegó {valor!r}")
    if clave in RANGOS and not RANGOS[clave][0] <= valor <= RANGOS[clave][1]:
        minimo, maximo = RANGOS[clave]
        raise ErrorConfig(f"{clave!r} tiene que estar entre {minimo} y {maximo}, llegó {valor!r}")
    return valor


# Auditoría 26 nov (hallazgo 14): números que el cliente escribe en Ajustes. Sin máximo, un número absurdo se
# guardaba y el bot dejaba de atender (fecha fuera de rango en cada vuelta). Mínimo y máximo razonables:
RANGOS: dict[str, tuple[int, int]] = {
    "caducidad_dias": (0, 3650),          # 0 = sin límite; como mucho 10 años
    "recordatorio_cada_dias": (0, 365),   # 0 = nunca
    "max_respuestas_auto": (0, 50),
    "intentos_dm_antes_de_publica": (1, 3),  # 1 dic (decisión del usuario): 3 como mucho
    "seguimiento_espera_h": (0, 720),     # como mucho 30 días
}


def leer_toml(ruta: Path) -> dict[str, Any]:
    if not ruta.is_file():
        return {}
    with ruta.open("rb") as f:
        valores = tomllib.load(f)
    for clave, valor in valores.items():
        validar(clave, valor)
    return valores


# ---------------------------------------------------------------- tabla config


def _ahora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def inicializar(conn: sqlite3.Connection, carpeta: Path) -> None:
    """Inserta los valores que falten: config.toml > defaults. No pisa lo ya guardado."""
    iniciales = dict(DEFAULTS)
    iniciales["inicio_desde"] = _ahora()
    iniciales.update(leer_toml(carpeta / "config.toml"))
    ahora = _ahora()
    _ritmo_1dic(conn, ahora)
    with conn:
        conn.executemany(
            "INSERT OR IGNORE INTO config (clave, valor, actualizado_en) VALUES (?, ?, ?)",
            [(c, json.dumps(v, ensure_ascii=False), ahora) for c, v in iniciales.items()],
        )
        # D29: el tope antiguo (12) cortaba la lectura rápida. Solo se cambia si sigue con el valor antiguo.
        conn.execute("UPDATE config SET valor = '18', actualizado_en = ? WHERE clave = 'tope_lecturas_hora' "
                     "AND valor = '12'", (ahora,))


# 1 dic (decisión del usuario, riesgo aceptado por el cliente): una instalación que ya existía pasa UNA vez al ritmo
# nuevo: 300+ personas al día, descanso nocturno de 5 h, 10 min cada 50 personas. No baja lo que el cliente ya tenga
# más alto (velocidad o máximo de privados).
RITMO_1DIC = {"descanso_cada": [50, 50], "descanso_duracion_min": [10, 10], "descanso_diario_horas": 5,
              "descanso_diario_inicio": ["01:00", "02:00"]}


def _ritmo_1dic(conn: sqlite3.Connection, ahora: str) -> None:
    hay_config = conn.execute("SELECT 1 FROM config LIMIT 1").fetchone() is not None
    marcada = conn.execute("SELECT 1 FROM config WHERE clave = 'ritmo_1dic'").fetchone() is not None
    if not hay_config or marcada:
        return  # instalación nueva (recibe los valores por defecto) o ya migrada
    actuales = {f[0]: json.loads(f[1]) for f in conn.execute("SELECT clave, valor FROM config")}
    nuevos = dict(RITMO_1DIC)
    nuevos["nivel_ritmo"] = max(int(actuales.get("nivel_ritmo", 0)), 4)
    nuevos["tope_dm_dia"] = max(int(actuales.get("tope_dm_dia", 0)), 300)
    nuevos["ritmo_1dic"] = True
    with conn:
        conn.executemany("INSERT OR REPLACE INTO config (clave, valor, actualizado_en) VALUES (?, ?, ?)",
                         [(c, json.dumps(v, ensure_ascii=False), ahora) for c, v in nuevos.items()])
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'estado_bot'").fetchone():
            conn.execute("UPDATE estado_bot SET nivel_ritmo = ? WHERE id = 1", (nuevos["nivel_ritmo"],))
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'eventos'").fetchone():
            conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('cambio_nivel', ?, ?)",
                         (f"Nivel {nuevos['nivel_ritmo']}: 1 dic, ritmo nuevo (máximo {nuevos['tope_dm_dia']} privados "
                          "al día, descanso nocturno de 5 h, 10 min cada 50 personas)", ahora))


def leer(conn: sqlite3.Connection, clave: str) -> Any:
    fila = conn.execute("SELECT valor FROM config WHERE clave = ?", (clave,)).fetchone()
    if fila is None:
        if clave in DEFAULTS:
            return DEFAULTS[clave]
        raise ErrorConfig(f"Clave de configuración desconocida: {clave!r}")
    return json.loads(fila[0])


def leer_todo(conn: sqlite3.Connection) -> dict[str, Any]:
    valores = dict(DEFAULTS)
    valores.update({f[0]: json.loads(f[1]) for f in conn.execute("SELECT clave, valor FROM config")})
    return valores


def guardar(conn: sqlite3.Connection, clave: str, valor: Any) -> None:
    validar(clave, valor)
    with conn:
        conn.execute(
            "INSERT INTO config (clave, valor, actualizado_en) VALUES (?, ?, ?) "
            "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor, actualizado_en = excluded.actualizado_en",
            (clave, json.dumps(valor, ensure_ascii=False), _ahora()),
        )


# ---------------------------------------------------------------- secretos


class Secretos:
    """Valores de `.env`. Se imprimen enmascarados para que nunca acaben en un log."""

    def __init__(self, valores: dict[str, str]):
        self._valores = {k: v for k, v in valores.items() if v}

    def get(self, clave: str, defecto: str | None = None) -> str | None:
        return self._valores.get(clave, defecto)

    def __contains__(self, clave: str) -> bool:
        return clave in self._valores

    def __repr__(self) -> str:
        return "Secretos(" + ", ".join(f"{k}=***" for k in sorted(self._valores)) + ")"

    __str__ = __repr__


def cargar_secretos() -> Secretos:
    ruta = carpeta_datos() / ".env"
    if not ruta.is_file():
        return Secretos({})
    return Secretos({k: v for k, v in dotenv_values(ruta, interpolate=False).items() if v is not None})


CLAVES_SECRETAS = ("SMTP_HOST", "SMTP_PUERTO", "SMTP_USUARIO", "SMTP_CONTRASENA", "SMTP_REMITENTE", "PANEL_CONTRASENA",
                   "SOPORTE_CLAVE", "PANEL_SESION", "CENTRAL_URL", "CENTRAL_CLAVE", "INSTALACION_ID")
# CENTRAL_URL / CENTRAL_CLAVE / INSTALACION_ID (29 nov, PLAN-PANEL-ADMIN A4): servidor central de soporte, la clave que
# dio al conectar esta instalación y el identificador de la instalación. Los pone el panel (Administración › Salud).
# PANEL_CONTRASENA y SOPORTE_CLAVE: solo el resumen (pbkdf2), nunca la clave (auditoría 26 nov, hallazgo 19; una
# PANEL_CONTRASENA antigua en claro se convierte al arrancar el panel). PANEL_SESION: clave al azar con la que el panel
# firma la sesión del navegador; se cambia al pulsar «Salir», y así se cierran todas las sesiones abiertas.


def resumen_clave(clave: str, sal: str | None = None) -> str:
    """«pbkdf2$sal$resumen» de una clave (la de soporte o la del panel): quien abra el .env no puede leer la clave."""
    import hashlib
    import secrets

    sal = sal or secrets.token_hex(16)
    return "pbkdf2$" + sal + "$" + hashlib.pbkdf2_hmac("sha256", clave.encode(), sal.encode(), 200_000).hex()


def es_resumen(valor: str | None) -> bool:
    partes = (valor or "").split("$")
    return len(partes) == 3 and partes[0] == "pbkdf2"


def clave_coincide(clave: str, guardada: str | None) -> bool:
    """¿`clave` es la que dio el resumen `guardada`? Acepta ñ y tildes (se compara en bytes)."""
    import hmac

    if not clave or not es_resumen(guardada):
        return False
    return hmac.compare_digest(resumen_clave(clave, guardada.split("$")[1]).encode(), guardada.encode())


def clave_soporte_correcta(clave: str) -> bool:
    return clave_coincide(clave, cargar_secretos().get("SOPORTE_CLAVE"))


def _valor_env(valor: str) -> str:
    """Entre comillas dobles y escapado: así una contraseña con #, espacios o comillas se lee igual."""
    return '"' + valor.replace("\\", "\\\\").replace('"', '\\"') + '"'


def guardar_secretos(cambios: dict[str, str]) -> None:
    """Escribe claves en `.env` (lo usa el panel: el cliente nunca edita el archivo a mano).
    Conserva comentarios y el resto de líneas; escritura atómica; en Mac/Linux, solo legible por el usuario."""
    desconocidas = set(cambios) - set(CLAVES_SECRETAS)
    if desconocidas:
        raise ValueError(f"Claves de .env desconocidas: {sorted(desconocidas)}")
    for clave, valor in cambios.items():
        if "\n" in valor or "\r" in valor:
            raise ValueError(f"{clave}: el valor no puede tener saltos de línea")
    ruta = carpeta_datos(crear=True) / ".env"
    lineas = ruta.read_text(encoding="utf-8").splitlines() if ruta.is_file() else []
    pendientes = dict(cambios)
    salida = []
    for linea in lineas:
        clave = linea.split("=", 1)[0].strip()
        if not linea.lstrip().startswith("#") and "=" in linea and clave in pendientes:
            salida.append(f"{clave}={_valor_env(pendientes.pop(clave))}")
        else:
            salida.append(linea)
    salida += [f"{k}={_valor_env(v)}" for k, v in pendientes.items()]
    temporal = ruta.with_name(".env.nuevo")
    temporal.write_text("\n".join(salida) + "\n", encoding="utf-8")
    if os.name != "nt":
        temporal.chmod(0o600)
    os.replace(temporal, ruta)
