"""Actividad completa del bot en un .csv (1 dic, petición del usuario): si el cliente tiene un problema, descarga
este archivo desde Registro y soporte ve dónde está el cuello de botella.

Una sola línea de tiempo, de lo más reciente a lo más antiguo, con:
- `estado`: foto del momento de la descarga (modo, nivel, cola por estado, envíos por estado, ajustes de ritmo).
- `accion`: cada acción en TikTok (privado, respuesta, lectura…), con resultado y duración.
- `evento`: arranques, avisos de TikTok, errores, sin internet, cambios de nivel, alertas…
- `comentario`: cada comentario de los últimos días con su estado, intentos y último error.
- `envio`: privados de la bandeja (respuestas en la conversación, seguimiento, bienvenida).

No lleva contraseñas ni claves (se saltan los ajustes con nombres de secreto), ni teléfonos de leads, ni el texto de
los mensajes privados de la gente.
"""

from __future__ import annotations

import csv
import io
import re
import sqlite3
from datetime import datetime, timedelta

COLUMNAS = ("momento", "origen", "tipo", "resultado", "usuario", "comentario_id", "reel_id", "intentos",
            "duracion_ms", "detalle")
_SECRETO = re.compile(r"clave|contrase|password|secret|token|webhook|smtp|correo|telefono", re.I)


def _celda(valor) -> str:
    """Como en registro.csv (#31): sin saltos de línea y sin que Excel lo lea como fórmula."""
    texto = "" if valor is None else str(valor)
    texto = texto.replace("\r", " ").replace("\n", " ")
    # 1 dic (auditoría): también el tabulador, como _FORMULA de app.py (Excel/LibreOffice lo saltan y leen la fórmula).
    return "'" + texto if texto[:1] in ("=", "+", "-", "@", "\t") else texto


def _tabla(conn: sqlite3.Connection, nombre: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (nombre,)).fetchone() is not None


def _columnas(conn: sqlite3.Connection, tabla: str) -> set[str]:
    return {f[1] for f in conn.execute(f"PRAGMA table_info({tabla})")}


def filas(conn: sqlite3.Connection, ahora: datetime, dias: int = 7) -> list[tuple]:
    desde = (ahora - timedelta(days=dias)).isoformat()
    salida: list[tuple] = []
    momento = ahora.isoformat()

    # ---- foto del estado actual
    e = conn.execute("SELECT * FROM estado_bot WHERE id = 1").fetchone()
    if e is not None:
        e = dict(e)
        salida.append((momento, "estado", "bot", e.get("modo"), "", "", "", "", "",
                       f"nivel={e.get('nivel_ritmo')} · hasta={e.get('frenado_hasta') or '-'} · "
                       f"último latido={e.get('ultimo_latido')} · {e.get('mensaje') or ''}"))
    for estado, n in conn.execute("SELECT estado, COUNT(*) FROM comentarios GROUP BY estado ORDER BY estado"):
        salida.append((momento, "estado", "cola_comentarios", estado, "", "", "", n, "", ""))
    if _tabla(conn, "envios"):
        for estado, n in conn.execute("SELECT estado, COUNT(*) FROM envios GROUP BY estado ORDER BY estado"):
            salida.append((momento, "estado", "cola_envios", estado, "", "", "", n, "", ""))
    for clave, valor in conn.execute("SELECT clave, valor FROM config ORDER BY clave"):
        if not _SECRETO.search(clave):
            salida.append((momento, "estado", "ajuste", clave, "", "", "", "", "", valor))

    # ---- línea de tiempo
    tiempo: list[tuple] = []
    usuario_de = ("LEFT JOIN comentarios c ON c.id = a.comentario_id LEFT JOIN contactos k ON k.user_id = c.user_id")
    for a in conn.execute(
            f"SELECT a.*, k.usuario AS usuario FROM acciones a {usuario_de} WHERE a.hecho_en >= ? ORDER BY a.hecho_en",
            (desde,)):
        tiempo.append((a["hecho_en"], "accion", a["tipo"], a["resultado"], a["usuario"] or "", a["comentario_id"] or "",
                       a["reel_id"] or "", "", a["duracion_ms"] if a["duracion_ms"] is not None else "", ""))
    for v in conn.execute("SELECT * FROM eventos WHERE creado_en >= ? ORDER BY creado_en", (desde,)):
        detalle = v["detalle"] or ""
        if v["captura"]:
            detalle += f" · captura: {v['captura']}"
        tiempo.append((v["creado_en"], "evento", v["tipo"], "", "", "", "", "", "", detalle))
    for c in conn.execute(
            "SELECT c.*, k.usuario AS usuario FROM comentarios c LEFT JOIN contactos k ON k.user_id = c.user_id "
            "WHERE c.actualizado_en >= ? OR c.detectado_en >= ? ORDER BY c.actualizado_en", (desde, desde)):
        tiempo.append((c["actualizado_en"], "comentario", "estado", c["estado"], c["usuario"] or "", c["id"],
                       c["reel_id"], c["intentos"], "",
                       f"comentado {c['comentado_en']} · detectado {c['detectado_en']}"
                       + (f" · último error: {c['ultimo_error']}" if c["ultimo_error"] else "")))
    if _tabla(conn, "envios"):
        con_comentario = "comentario_id" in _columnas(conn, "envios")
        for s in conn.execute("SELECT * FROM envios WHERE actualizado_en >= ? ORDER BY actualizado_en", (desde,)):
            tiempo.append((s["actualizado_en"], "envio", s["tipo"], s["estado"], s["usuario"],
                           (s["comentario_id"] or "") if con_comentario else "", "", s["intentos"], "",
                           f"creado {s['creado_en']} · listo desde {s['listo_desde']}"
                           + (f" · último error: {s['ultimo_error']}" if s["ultimo_error"] else "")))
    tiempo.sort(key=lambda f: f[0] or "", reverse=True)
    return salida + tiempo


def generar(conn: sqlite3.Connection, ahora: datetime, dias: int = 7) -> str:
    """CSV con BOM (Excel lo abre con acentos) y todas las celdas entre comillas (#31)."""
    texto = io.StringIO()
    w = csv.writer(texto, quoting=csv.QUOTE_ALL)
    w.writerow(COLUMNAS)
    for fila in filas(conn, ahora, dias):
        w.writerow([_celda(x) for x in fila])
    return "﻿" + texto.getvalue()
