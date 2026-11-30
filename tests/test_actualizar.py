import sqlite3

import pytest

from bot import actualizar, config, db


@pytest.fixture
def sin_servicios(monkeypatch):
    llamadas = []
    monkeypatch.setattr(actualizar, "_parar_servicios", lambda: llamadas.append("parar"))
    monkeypatch.setattr(actualizar, "_registrar_aqui", lambda: llamadas.append("registrar"))
    monkeypatch.setattr(actualizar, "_arrancar_servicios", lambda: llamadas.append("arrancar"))
    monkeypatch.setattr(actualizar.instalador, "hay_chrome", lambda: True)
    return llamadas


# ---------------------------------------------------------------- auditoría 26 nov (hallazgo 9)
# Una actualización que falla a medias no puede dejar el bot apagado (en Windows, tareas desactivadas para siempre)
# sin que nadie se entere: lo que falle antes de parar no para nada, y lo que falle después vuelve a arrancar.


def test_sin_internet_para_descargar_chrome_no_para_nada(conn, sin_servicios, monkeypatch):
    import subprocess

    def sin_red():
        raise subprocess.CalledProcessError(1, ["playwright", "install"])

    monkeypatch.setattr(actualizar.instalador, "hay_chrome", lambda: False)
    monkeypatch.setattr(actualizar.instalador, "instalar_chrome", sin_red)
    assert actualizar.actualizar() == 1
    assert sin_servicios == []  # el bot sigue funcionando con la versión que había


def test_si_falla_la_base_se_deja_como_estaba_y_vuelve_a_arrancar_la_version_anterior(conn, sin_servicios, monkeypatch):
    config.guardar(conn, "landing", "https://antes.com")
    conn.close()

    def migracion_a_medias():
        c = db.conectar()
        config.guardar(c, "landing", "https://a-medias.com")  # una parte se aplicó…
        c.close()
        raise sqlite3.OperationalError("disk I/O error")  # …y otra no

    monkeypatch.setattr(actualizar.db, "preparar", migracion_a_medias)
    assert actualizar.actualizar() == 1
    assert sin_servicios == ["parar", "arrancar"]
    c = db.conectar()
    assert config.leer(c, "landing") == "https://antes.com"  # la base, como antes de actualizar
    c.close()


def test_si_falla_el_arranque_automatico_vuelve_a_arrancar(conn, sin_servicios, monkeypatch):
    def falla():
        sin_servicios.append("registrar")
        raise OSError("launchctl: Input/output error")

    monkeypatch.setattr(actualizar, "_registrar_aqui", falla)
    assert actualizar.actualizar() == 1
    assert sin_servicios == ["parar", "registrar", "arrancar"]


def test_restaurar_que_falla_tambien_vuelve_a_arrancar(conn, sin_servicios, monkeypatch):
    copia = actualizar.copia_seguridad()

    def falla():
        sin_servicios.append("registrar")
        raise OSError("schtasks: acceso denegado")

    monkeypatch.setattr(actualizar, "_registrar_aqui", falla)
    assert actualizar.restaurar(copia) == 1
    assert sin_servicios == ["parar", "registrar", "arrancar"]


def test_actualizar_copia_la_base_para_migra_y_registra(conn, sin_servicios):
    config.guardar(conn, "landing", "https://antes.com")
    assert actualizar.actualizar() == 0
    copias = list((config.carpeta_datos() / "copias").glob("bot-*-actualizar.db"))
    assert len(copias) == 1
    with sqlite3.connect(copias[0]) as c:
        assert c.execute("SELECT valor FROM config WHERE clave='landing'").fetchone()[0] == '"https://antes.com"'
    assert sin_servicios == ["parar", "registrar"]


def test_restaurar_devuelve_la_base_y_guarda_la_que_habia(conn, sin_servicios):
    config.guardar(conn, "landing", "https://antes.com")
    copia = actualizar.copia_seguridad()
    config.guardar(conn, "landing", "https://despues.com")
    conn.close()
    assert actualizar.restaurar(copia) == 0
    c = db.conectar()
    assert config.leer(c, "landing") == "https://antes.com"
    c.close()
    assert list((config.carpeta_datos() / "copias").glob("bot-*-antes-de-restaurar.db"))


def test_restaurar_copia_inexistente(conn, sin_servicios, tmp_path):
    assert actualizar.restaurar(tmp_path / "no.db") == 1
    assert sin_servicios == []


# ---------------------------------------------------------------- auditoría 29 nov #2
# Si un ALTER fallaba a mitad de la migración, la transacción quedaba abierta y la conexión sin cerrar: la vuelta
# atrás (copiar la copia de seguridad encima) esperaba el bloqueo para siempre y nunca volvía a arrancar nada.


def _base_v2_que_fallara_en_la_migracion_3():
    """Base «antigua» (v2, como una instalación del 25 nov) en la que la migración 3 fallará a mitad: la columna
    `contactos.origen` ya existe."""
    conn = sqlite3.connect(db.ruta_db())
    for i in range(2):
        conn.executescript(f"BEGIN;{db.MIGRACIONES[i]}PRAGMA user_version={i + 1};COMMIT;")
    conn.execute("INSERT INTO reels (id, url) VALUES ('r1', 'u')")
    conn.execute("ALTER TABLE contactos ADD COLUMN origen TEXT")
    conn.commit()
    conn.close()


def test_migracion_que_falla_no_deja_la_base_bloqueada(tmp_path, monkeypatch):
    monkeypatch.setenv(config.VAR_CARPETA_DATOS, str(tmp_path / "datos"))
    config.carpeta_datos(crear=True)
    _base_v2_que_fallara_en_la_migracion_3()
    with pytest.raises(sqlite3.OperationalError):
        db.preparar()
    otra = sqlite3.connect(db.ruta_db(), timeout=0.5)
    with otra:  # sin la transacción colgada, otra conexión puede escribir enseguida
        otra.execute("INSERT INTO reels (id, url) VALUES ('r2', 'u')")
    assert otra.execute("PRAGMA user_version").fetchone()[0] == 2  # la migración 3 no se quedó a medias
    otra.close()


def test_actualizar_con_migracion_que_falla_restaura_y_vuelve_a_arrancar(tmp_path, monkeypatch, sin_servicios):
    import threading

    monkeypatch.setenv(config.VAR_CARPETA_DATOS, str(tmp_path / "datos"))
    config.carpeta_datos(crear=True)
    _base_v2_que_fallara_en_la_migracion_3()
    resultado = []
    hilo = threading.Thread(target=lambda: resultado.append(actualizar.actualizar()), daemon=True)
    hilo.start()
    hilo.join(timeout=30)
    assert not hilo.is_alive(), "actualizar se quedó colgado en la vuelta atrás"
    assert resultado == [1] and sin_servicios == ["parar", "arrancar"]
    c = sqlite3.connect(db.ruta_db())
    assert c.execute("PRAGMA user_version").fetchone()[0] == 2 and c.execute("SELECT id FROM reels").fetchall() == [("r1",)]
    c.close()


def test_la_copia_de_la_base_tiene_tiempo_maximo(tmp_path, monkeypatch):
    """Si otro proceso no suelta la base, la copia acaba con un error en vez de esperar para siempre."""
    origen, destino = tmp_path / "a.db", tmp_path / "b.db"
    for ruta in (origen, destino):
        c = sqlite3.connect(ruta)
        c.execute("CREATE TABLE t (x)")
        c.commit()
        c.close()
    bloqueo = sqlite3.connect(destino)
    bloqueo.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(TimeoutError):
            actualizar._copiar_sqlite(origen, destino, maximo=1)
    finally:
        bloqueo.rollback()
        bloqueo.close()


def test_si_tampoco_se_puede_restaurar_la_copia_vuelve_a_arrancar(conn, sin_servicios, monkeypatch):
    conn.close()

    def falla_la_base():
        raise sqlite3.OperationalError("disk I/O error")

    def copia_que_no_puede(origen, destino, maximo=actualizar.COPIA_MAXIMO):
        if destino == db.ruta_db():
            raise TimeoutError("la base de datos sigue ocupada")
        original(origen, destino)

    original = actualizar._copiar_sqlite
    monkeypatch.setattr(actualizar.db, "preparar", falla_la_base)
    monkeypatch.setattr(actualizar, "_copiar_sqlite", copia_que_no_puede)
    assert actualizar.actualizar() == 1
    assert sin_servicios == ["parar", "arrancar"]


def test_actualizar_para_el_bot_antes_de_copiar_la_base(conn, sin_servicios, monkeypatch):
    """Auditoría 29 nov #14: la copia se hacía ANTES de parar el bot. Lo que el bot escribiera entre la copia y la
    parada (p. ej. un privado enviado) se perdía al volver atrás, y la versión anterior lo volvía a mandar."""
    original = actualizar.copia_seguridad
    monkeypatch.setattr(actualizar, "copia_seguridad",
                        lambda *a, **k: sin_servicios.append("copiar") or original(*a, **k))
    assert actualizar.actualizar() == 0
    assert sin_servicios[:2] == ["parar", "copiar"]


def test_si_no_se_puede_hacer_la_copia_vuelve_a_arrancar_sin_tocar_la_base(conn, sin_servicios, monkeypatch):
    def sin_sitio(*a, **k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(actualizar, "copia_seguridad", sin_sitio)
    migrada = []
    monkeypatch.setattr(actualizar.db, "preparar", lambda: migrada.append(1))
    assert actualizar.actualizar() == 1
    assert sin_servicios == ["parar", "arrancar"] and migrada == []
