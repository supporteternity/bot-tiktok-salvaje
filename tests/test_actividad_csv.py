"""Actividad completa en .csv (1 dic): estado, acciones, eventos, comentarios y envíos en una línea de tiempo."""

import csv
import io
from datetime import timedelta

from bot import config
from panel import actividad_csv
from tests.conftest import AHORA, iso, meter_comentario


def _leer(texto: str) -> list[dict]:
    assert texto.startswith("﻿")
    return list(csv.DictReader(io.StringIO(texto[1:])))


def test_trae_estado_acciones_eventos_y_comentarios(conn):
    cid = meter_comentario(conn, "c1", "ana", hace_min=30)
    with conn:
        conn.execute("UPDATE comentarios SET intentos = 2, ultimo_error = 'chat no abre' WHERE id = ?", (cid,))
        conn.execute("INSERT INTO acciones (tipo, comentario_id, reel_id, resultado, hecho_en, duracion_ms) "
                     "VALUES ('dm', ?, 'r1', 'error', ?, 4200)", (cid, iso(AHORA - timedelta(minutes=5))))
        conn.execute("INSERT INTO eventos (tipo, detalle, captura, creado_en) VALUES "
                     "('aviso_tiktok', 'demasiado_rapido: Aviso', 'x.png', ?)", (iso(AHORA - timedelta(minutes=4)),))
    filas = _leer(actividad_csv.generar(conn, AHORA))
    origenes = {f["origen"] for f in filas}
    assert {"estado", "accion", "evento", "comentario"} <= origenes
    accion = next(f for f in filas if f["origen"] == "accion")
    assert accion["usuario"] == "ana" and accion["duracion_ms"] == "4200" and accion["resultado"] == "error"
    evento = next(f for f in filas if f["origen"] == "evento" and f["tipo"] == "aviso_tiktok")
    assert "captura: x.png" in evento["detalle"]
    comentario = next(f for f in filas if f["origen"] == "comentario")
    assert comentario["intentos"] == "2" and "chat no abre" in comentario["detalle"]
    assert any(f["tipo"] == "cola_comentarios" and f["resultado"] == "en_cola" for f in filas)
    # la línea de tiempo va de lo más reciente a lo más antiguo, después de la foto del estado
    tiempo = [f["momento"] for f in filas if f["origen"] != "estado"]
    assert tiempo == sorted(tiempo, reverse=True)


def test_no_lleva_secretos_ni_actividad_vieja(conn):
    config.guardar(conn, "webhook_leads", "https://secreto.example/x")
    with conn:
        conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('arranque', 'viejo', ?)",
                     (iso(AHORA - timedelta(days=30)),))
    texto = actividad_csv.generar(conn, AHORA, dias=7)
    assert "secreto.example" not in texto and "viejo" not in texto


def test_celdas_que_parecen_formulas_no_se_ejecutan_en_excel(conn):
    with conn:
        conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('error', '=HYPERLINK(1)', ?)", (iso(AHORA),))
    assert "'=HYPERLINK(1)" in actividad_csv.generar(conn, AHORA)


def test_el_panel_descarga_la_actividad_desde_registro(conn):
    from fastapi.testclient import TestClient

    from panel.app import crear_app

    (config.carpeta_datos() / ".env").write_text("PANEL_CONTRASENA=clave-panel\n", encoding="utf-8")
    meter_comentario(conn, "c1", "ana")
    c = TestClient(crear_app(), base_url="http://127.0.0.1")
    assert c.get("/actividad.csv", follow_redirects=False).status_code == 303  # sin entrar, no
    c.post("/entrar", data={"contrasena": "clave-panel"}, follow_redirects=False)
    assert "/actividad.csv" in c.get("/registro").text
    r = c.get("/actividad.csv")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert r.headers["content-disposition"].endswith('.csv"')
    filas = _leer(r.text)
    assert filas[0].keys() >= {"momento", "origen", "tipo", "detalle"}
