"""Actualizar con una base ya en uso a la versión que trabaja con cuentas de empresa (30 nov).

El cliente tiene la versión anterior instalada: base con config, textos y comentarios, sin la clave `cuenta_empresa`
(no existía) y el bot en «parado_revision» por el aviso antiguo `cuenta_empresa`. `actualizar` (sin parar ni arrancar
servicios) tiene que dejar la base usable: la clave nueva vale False, los datos siguen, «Reanudar» sale de la parada y
el panel abre Inicio, Ajustes y Administración con los eventos nuevos. 1 dic: la cuenta de empresa ya no para al bot,
así que al arrancar la versión nueva esa parada antigua se quita sola.
"""

import json
import sqlite3
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from bot import actualizar, config, db, freno
from panel.app import crear_app

CLAVE = "clave-panel"
AVISO_ANTIGUO = "Parado: los mensajes de la cuenta van al Centro para empresas"
CLAVES_NUEVAS = ("cuenta_empresa",)  # las que la versión anterior no tenía en config.DEFAULTS


def _base_vieja(ruta) -> None:
    """bot.db tal como la deja la versión anterior (mismo esquema, config sin las claves nuevas)."""
    c = sqlite3.connect(ruta)
    try:
        for i, migracion in enumerate(db.MIGRACIONES):
            c.executescript(f"BEGIN;{migracion}PRAGMA user_version={i + 1};COMMIT;")
        ahora = "2026-11-29T10:00:00+00:00"
        valores = {k: v for k, v in config.DEFAULTS.items() if k not in CLAVES_NUEVAS}
        valores.update(cuenta="academia", landing="https://salvaje.example", inicio_desde=ahora)
        with c:
            c.executemany("INSERT INTO config (clave, valor, actualizado_en) VALUES (?, ?, ?)",
                          [(k, json.dumps(v, ensure_ascii=False), ahora) for k, v in valores.items()])
            c.execute("INSERT INTO textos (tipo, contenido) VALUES ('dm', 'Hola {nombre}, mira {landing}')")
            c.execute("INSERT INTO reels (id, url) VALUES ('r1', 'https://www.tiktok.com/@academia/video/r1')")
            for i, usuario in enumerate(("ana", "luis", "pepe")):
                c.execute("INSERT INTO contactos (user_id, usuario) VALUES (?, ?)", (f"u:{usuario}", usuario))
                c.execute("INSERT INTO comentarios (id, reel_id, user_id, texto, comentado_en, detectado_en, estado, "
                          "actualizado_en) VALUES (?, 'r1', ?, 'info', ?, ?, 'en_cola', ?)",
                          (f"c{i}", f"u:{usuario}", ahora, ahora, ahora))
            # Lo que dejó el aviso antiguo: evento cuenta_empresa y el bot parado a la espera de una persona.
            c.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('cuenta_empresa', ?, ?)",
                      ("Al abrir el chat con @ana, TikTok llevó a https://www.tiktok.com/business", ahora))
            c.execute("INSERT INTO estado_bot (id, modo, nivel_ritmo, ultimo_latido, mensaje) "
                      "VALUES (1, 'parado_revision', 1, ?, ?)", (ahora, AVISO_ANTIGUO))
    finally:
        c.close()


@pytest.fixture
def base_vieja(tmp_path, monkeypatch):
    monkeypatch.setenv(config.VAR_CARPETA_DATOS, str(tmp_path / "datos"))
    _base_vieja(config.carpeta_datos(crear=True) / db.NOMBRE_DB)
    (config.carpeta_datos() / ".env").write_text(f"PANEL_CONTRASENA={CLAVE}\n", encoding="utf-8")


@pytest.fixture
def sin_servicios(monkeypatch):
    llamadas = []
    monkeypatch.setattr(actualizar, "_parar_servicios", lambda: llamadas.append("parar"))
    monkeypatch.setattr(actualizar, "_registrar_aqui", lambda: llamadas.append("registrar"))
    monkeypatch.setattr(actualizar, "_arrancar_servicios", lambda: llamadas.append("arrancar"))
    monkeypatch.setattr(actualizar.instalador, "hay_chrome", lambda: True)
    return llamadas


def test_la_base_vieja_no_tiene_la_clave_nueva(base_vieja):
    c = db.conectar()
    assert c.execute("SELECT COUNT(*) FROM config WHERE clave = 'cuenta_empresa'").fetchone()[0] == 0
    assert config.leer(c, "cuenta_empresa") is False  # aun sin migrar, se lee el valor por defecto
    c.close()


def test_actualizar_con_base_en_uso_y_parada_por_cuenta_de_empresa(base_vieja, sin_servicios):
    assert actualizar.actualizar() == 0
    assert sin_servicios == ["parar", "registrar"]
    assert len(list((config.carpeta_datos() / "copias").glob("bot-*-actualizar.db"))) == 1

    c = db.conectar()
    try:
        assert c.execute("PRAGMA user_version").fetchone()[0] == db.VERSION_ESQUEMA
        # La clave nueva queda sembrada a False y lo guardado por el cliente no se pisa.
        assert c.execute("SELECT valor FROM config WHERE clave = 'cuenta_empresa'").fetchone()[0] == "false"
        assert config.leer(c, "cuenta_empresa") is False
        todo = config.leer_todo(c)
        assert todo["cuenta"] == "academia" and todo["landing"] == "https://salvaje.example"
        assert todo["cuenta_empresa"] is False
        assert c.execute("SELECT COUNT(*) FROM comentarios").fetchone()[0] == 3
        assert c.execute("SELECT contenido FROM textos WHERE tipo = 'dm'").fetchone()[0] == "Hola {nombre}, mira {landing}"
        # Actualizar no toca el estado; 1 dic: es el bot, al arrancar (`quitar_frenos_viejos`), quien la quita.
        assert tuple(c.execute("SELECT modo, mensaje FROM estado_bot").fetchone()) == ("parado_revision", AVISO_ANTIGUO)

        # Lo que la versión nueva apunta al detectar la cuenta de empresa.
        momento = datetime.now(UTC).isoformat(timespec="seconds")
        with c:
            c.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('cuenta_empresa_detectada', ?, ?)",
                      ("TikTok llevó al Centro para empresas: se usa la vía de empresa", momento))
            c.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('bandeja_empresa', ?, ?)",
                      ("No se puede leer la bandeja", momento))
        config.guardar(c, "cuenta_empresa", True)
        assert config.leer(c, "cuenta_empresa") is True

        cliente = TestClient(crear_app(), base_url="http://127.0.0.1")
        assert cliente.post("/entrar", data={"contrasena": CLAVE}, follow_redirects=False).status_code == 303
        for ruta in ("/", "/ajustes", "/admin", "/admin?ver=tiktok", "/admin?ver=errores", "/admin?ver=salud"):
            assert cliente.get(ruta).status_code == 200, ruta
        tiktok = cliente.get("/admin?ver=tiktok").text
        assert "Cuenta de empresa detectada" in tiktok and "no se puede leer la bandeja" in tiktok
        assert "Cuenta de empresa detectada" in cliente.get("/admin").text

        # «Reanudar» (el freno, como hace el panel) saca al bot de la parada antigua.
        freno.Freno(c).reanudar_manual(datetime.now(UTC))
        assert c.execute("SELECT modo FROM estado_bot").fetchone()[0] == "activo"
    finally:
        c.close()


def test_reanudar_desde_el_panel_tras_actualizar(base_vieja, sin_servicios):
    assert actualizar.actualizar() == 0
    cliente = TestClient(crear_app(), base_url="http://127.0.0.1")
    assert cliente.post("/entrar", data={"contrasena": CLAVE}, follow_redirects=False).status_code == 303
    assert cliente.post("/reanudar", follow_redirects=False).status_code == 303
    c = db.conectar()
    assert c.execute("SELECT modo FROM estado_bot").fetchone()[0] == "activo"
    c.close()


def test_actualizar_dos_veces_no_cambia_nada(base_vieja, sin_servicios):
    """Si el cliente repite la actualización (o el panel y el bot migran a la vez) la clave no se duplica ni se pisa."""
    assert actualizar.actualizar() == 0
    c = db.conectar()
    config.guardar(c, "cuenta_empresa", True)  # el bot ya la detectó
    c.close()
    db.preparar().close()
    c = db.conectar()
    assert c.execute("SELECT COUNT(*) FROM config WHERE clave = 'cuenta_empresa'").fetchone()[0] == 1
    assert config.leer(c, "cuenta_empresa") is True
    c.close()


def test_1dic_al_arrancar_la_version_nueva_quita_la_parada_antigua_por_cuenta_de_empresa(base_vieja, sin_servicios):
    assert actualizar.actualizar() == 0
    c = db.conectar()
    try:
        f = freno.Freno(c)
        assert f.quitar_frenos_viejos(datetime.now(UTC)) is True  # lo que hace bucle.correr() al arrancar
        assert c.execute("SELECT modo FROM estado_bot").fetchone()[0] == "activo"
        assert f.quitar_frenos_viejos(datetime.now(UTC)) is False  # idempotente
    finally:
        c.close()
