"""Auditoría 29 nov #3: «Iniciar sesión del bot» para el servicio del bot y lo vuelve a arrancar al terminar. Si la
persona cerraba la ventana (SIGHUP en Mac, CTRL_CLOSE en Windows) en vez de pulsar Enter, el `finally` no se
ejecutaba y el bot se quedaba parado (en Windows, con la tarea desactivada incluso tras reiniciar)."""

import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from bot import __main__ as principal
from bot import instalador, navegador

APP = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(sys.platform == "win32", reason="SIGHUP solo existe en Mac y Linux")
@pytest.mark.parametrize("senal", [signal.SIGHUP, signal.SIGTERM])
def test_cerrar_la_ventana_de_iniciar_sesion_vuelve_a_arrancar_el_bot(tmp_path, senal):
    marca = tmp_path / "marcas.txt"
    hijo = textwrap.dedent(f"""
        import sys, time, pathlib
        sys.path.insert(0, {str(APP)!r})
        from bot import instalador, navegador
        import bot.__main__ as m
        marca = pathlib.Path({str(marca)!r})
        instalador.servicio_instalado = lambda n: True
        instalador.parar = lambda n: marca.open("a").write("parado\\n")
        instalador.arrancar = lambda n: marca.open("a").write("arrancado\\n")
        def sesion(espera_perfil_s=0):
            marca.open("a").write("sesion\\n")
            time.sleep(60)  # la persona está iniciando sesión
        navegador.iniciar_sesion = sesion
        sys.exit(m.main(["iniciar-sesion"]))
    """)
    env = dict(os.environ, BOT_TIKTOK_DATOS=str(tmp_path / "datos"))
    p = subprocess.Popen([sys.executable, "-c", hijo], cwd=str(APP), env=env)
    limite = time.monotonic() + 30
    while "sesion" not in (marca.read_text() if marca.exists() else ""):
        assert time.monotonic() < limite and p.poll() is None
        time.sleep(0.1)
    p.send_signal(senal)  # lo que manda macOS al cerrar la ventana de Terminal
    p.wait(timeout=30)
    assert marca.read_text().split() == ["parado", "sesion", "arrancado"]


class Kernel32Falso:
    def __init__(self):
        self.manejadores = []

    def SetConsoleCtrlHandler(self, manejador, anadir):  # noqa: N802 — nombre de la API de Windows
        self.manejadores.append((manejador, anadir))
        return 1


def test_en_windows_cerrar_la_consola_vuelve_a_activar_la_tarea():
    """En Windows no hay SIGHUP: al cerrar la consola llega CTRL_CLOSE_EVENT a un hilo aparte y el proceso muere a los
    pocos segundos. El manejador hace él mismo la vuelta atrás (una sola vez) y avisa de que lo atendió."""
    k32, hechas = Kernel32Falso(), []
    principal._al_cerrar_la_consola(lambda: hechas.append("arrancar"), kernel32=k32)
    manejador, anadir = k32.manejadores[0]
    assert anadir
    assert manejador(principal.CTRL_CLOSE_EVENT) == 1
    assert manejador(principal.CTRL_CLOSE_EVENT) == 1
    assert hechas == ["arrancar"]  # solo una vez aunque llegue dos veces
    assert manejador(0) == 0  # Ctrl+C: lo atiende Python (KeyboardInterrupt → finally)


def test_iniciar_sesion_registra_el_manejador_de_consola_en_windows(monkeypatch):
    llamadas, registrado = [], []
    monkeypatch.setattr(principal.sys, "platform", "win32")
    monkeypatch.setattr(principal, "_al_cerrar_la_consola", lambda accion, kernel32=None: registrado.append(accion))
    monkeypatch.setattr(instalador, "servicio_instalado", lambda n: True)
    monkeypatch.setattr(instalador, "parar", lambda n: llamadas.append("parar"))
    monkeypatch.setattr(instalador, "arrancar", lambda n: llamadas.append("arrancar"))
    monkeypatch.setattr(navegador, "iniciar_sesion", lambda espera_perfil_s=0: None)
    assert principal.main(["iniciar-sesion"]) == 0
    assert len(registrado) == 1 and llamadas == ["parar", "arrancar"]  # y con Enter, una sola vez


@pytest.mark.skipif(sys.platform == "win32", reason="el Chrome falso es un script de /bin/sh")
def test_interrumpir_iniciar_sesion_cierra_el_chrome_de_la_sesion(tmp_path, monkeypatch):
    """Si llega SystemExit mientras la persona inicia sesión, ese Chrome se cierra bien (guarda las cookies y suelta
    el perfil para que el bot pueda abrirlo)."""
    falso = tmp_path / "chrome"
    falso.write_text("#!/bin/sh\nexec sleep 60\n")  # hace de Chrome (la ruta del .venv lleva espacios)
    falso.chmod(0o755)
    monkeypatch.setattr(navegador, "ruta_chrome", lambda: falso)
    monkeypatch.setattr(navegador, "carpeta_perfil", lambda: tmp_path / "perfil")
    monkeypatch.setattr(navegador, "archivo_pid", lambda: tmp_path / "sesion.pid")
    monkeypatch.setattr(navegador, "_traer_al_frente", lambda: None)
    procesos = []
    popen = subprocess.Popen
    monkeypatch.setattr(navegador.subprocess if hasattr(navegador, "subprocess") else subprocess, "Popen",
                        lambda *a, **k: procesos.append(popen(*a, **k)) or procesos[-1])
    vueltas = []

    def dormir(s):
        vueltas.append(s)
        if len(vueltas) == 3:
            raise SystemExit(129)  # ventana cerrada

    monkeypatch.setattr("time.sleep", dormir)
    with pytest.raises(SystemExit):
        navegador.iniciar_sesion()
    assert procesos and procesos[0].poll() is not None
    assert not (tmp_path / "sesion.pid").exists()


# ---------------------------------------------------------------- el vigilante del panel vuelve a activar el bot


@pytest.fixture
def servicio(monkeypatch):
    estado = {"instalado": True, "desactivado": True, "sesion": False, "arrancados": 0}
    monkeypatch.setattr(instalador, "servicio_instalado", lambda n: estado["instalado"])
    monkeypatch.setattr(instalador, "servicio_parado", lambda n: estado["desactivado"])
    monkeypatch.setattr(navegador, "ventana_sesion_abierta", lambda: estado["sesion"])
    monkeypatch.setattr(instalador, "arrancar", lambda n: estado.update(arrancados=estado["arrancados"] + 1))
    return estado


def test_el_vigilante_reactiva_el_bot_parado_sin_sesion_abierta(servicio):
    vigia = instalador.VigiaServicio()
    assert vigia.revisar() is False  # una vuelta sola puede ser un «actualizar» o un cambio de cuenta en marcha
    assert vigia.revisar() is True and servicio["arrancados"] == 1
    servicio["desactivado"] = False
    assert vigia.revisar() is False and servicio["arrancados"] == 1


def test_el_vigilante_no_toca_el_bot_mientras_alguien_inicia_sesion(servicio):
    servicio["sesion"] = True
    vigia = instalador.VigiaServicio()
    for _ in range(5):
        assert vigia.revisar() is False
    assert servicio["arrancados"] == 0


def test_el_vigilante_no_hace_nada_sin_servicio_instalado(servicio):
    servicio["instalado"] = False
    vigia = instalador.VigiaServicio()
    assert not vigia.revisar() and not vigia.revisar() and servicio["arrancados"] == 0


def test_tarea_de_windows_desactivada_se_lee_del_xml(monkeypatch):
    xml = """<?xml version="1.0" encoding="UTF-16"?><Task><Triggers><LogonTrigger><Enabled>true</Enabled>
    </LogonTrigger></Triggers><Settings><Enabled>false</Enabled><Hidden>true</Hidden></Settings></Task>"""
    monkeypatch.setattr(instalador.sys, "platform", "win32")
    monkeypatch.setattr(instalador, "_schtasks", lambda *a, **k: subprocess.CompletedProcess(a, 0, xml, ""))
    assert instalador.servicio_parado("bot") is True
    activa = xml.replace("<Settings><Enabled>false</Enabled>", "<Settings><Enabled>true</Enabled>")
    monkeypatch.setattr(instalador, "_schtasks", lambda *a, **k: subprocess.CompletedProcess(a, 0, activa, ""))
    assert instalador.servicio_parado("bot") is False
    sin_campo = xml.replace("<Enabled>false</Enabled>", "")  # sin <Enabled> en Settings: activa
    monkeypatch.setattr(instalador, "_schtasks", lambda *a, **k: subprocess.CompletedProcess(a, 0, sin_campo, ""))
    assert instalador.servicio_parado("bot") is False


def test_servicio_de_mac_descargado_cuenta_como_parado(monkeypatch):
    monkeypatch.setattr(instalador.sys, "platform", "darwin")
    monkeypatch.setattr(instalador.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 113, "", ""))
    assert instalador.servicio_parado("bot") is True
    monkeypatch.setattr(instalador.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""))
    assert instalador.servicio_parado("bot") is False


def test_el_panel_apunta_en_el_registro_cuando_reactiva_el_bot(conn):
    from panel import app as panel

    class Vigia:
        def revisar(self):
            return True

    panel._revisar_servicio_bot(conn, Vigia())
    assert conn.execute("SELECT COUNT(*) FROM eventos WHERE tipo = 'bot_reactivado'").fetchone()[0] == 1
