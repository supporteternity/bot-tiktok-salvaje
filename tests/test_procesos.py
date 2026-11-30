"""Auditoría #32: en Windows, las órdenes de consola (schtasks, tasklist, taskkill, powershell) que lanzan el panel y
el bot (con pythonw.exe, sin consola) abrían una ventana negra cada vez. Se lanzan con CREATE_NO_WINDOW.
El Chrome de «Iniciar sesión» sí tiene que verse."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from bot import config, cuenta, instalador, navegador, vigilante

APP = Path(__file__).resolve().parents[1]
CREATE_NO_WINDOW = 0x08000000  # valor de subprocess.CREATE_NO_WINDOW (en Mac no existe la constante)


class _Proceso:
    pid = 4321

    def poll(self):
        return 0  # ya cerrado: iniciar_sesion no se queda esperando


@pytest.fixture
def windows(monkeypatch):
    """sys.platform = "win32" y subprocess.run / Popen falsos que apuntan cómo los llaman (no se ejecuta nada)."""
    llamadas = []

    def run(args, **k):
        llamadas.append((args, k))
        salida = "chrome.exe  123 Console" if args[0] == "tasklist" else ""
        return subprocess.CompletedProcess(args, 0, salida if k.get("text") else salida.encode(), "")

    def popen(args, **k):
        llamadas.append((args, k))
        return _Proceso()

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(subprocess, "Popen", popen)
    return llamadas


def test_sin_ventana_solo_en_windows(monkeypatch):
    from bot import procesos

    monkeypatch.setattr(sys, "platform", "win32")
    assert procesos.sin_ventana() == {"creationflags": CREATE_NO_WINDOW}
    for otro in ("darwin", "linux"):
        monkeypatch.setattr(sys, "platform", otro)
        assert procesos.sin_ventana() == {}


def test_ordenes_de_windows_desde_el_panel_y_el_bot_sin_ventana_negra(windows, monkeypatch, tmp_path):
    monkeypatch.setenv(config.VAR_CARPETA_DATOS, str(tmp_path / "datos"))  # nunca la carpeta de datos de verdad
    # Sin la variable, servicio_instalado ni pregunta a schtasks: se le quita solo durante esa llamada.
    with monkeypatch.context() as m:
        m.delenv(config.VAR_CARPETA_DATOS)
        instalador.servicio_instalado("bot")
    assert config.carpeta_datos() == tmp_path / "datos"
    instalador._schtasks("/Query", "/TN", "BotTikTok-bot")
    instalador.parar("bot")
    instalador.arrancar("bot")
    instalador.cerrar_chrome_del_bot(Path("C:/Users/Begoña/AppData/Local/BotTikTok/perfil"))
    navegador._pid_vivo(123)
    navegador.archivo_pid().write_text("123", encoding="utf-8")
    assert navegador.cerrar_ventana_sesion()
    vigilante.cerrar_procesos_del_bot(espera_s=0)
    abierta = iter([False, True])
    monkeypatch.setattr(navegador, "ventana_sesion_abierta", lambda: next(abierta))
    assert cuenta.conectar()  # ya lo hacía (proceso aparte de «Iniciar sesión», sin consola)

    ordenes = [args[0] for args, _ in windows]
    assert {"schtasks", "powershell", "tasklist", "taskkill"} <= set(ordenes)
    for args, k in windows:
        assert k.get("creationflags", 0) & CREATE_NO_WINDOW, args


def test_el_chrome_de_iniciar_sesion_si_se_ve(windows, monkeypatch, tmp_path):
    monkeypatch.setattr(navegador, "ruta_chrome", lambda: Path("C:/Program Files/Google/Chrome/Application/chrome.exe"))
    monkeypatch.setattr(navegador, "carpeta_perfil", lambda: tmp_path / "perfil")
    monkeypatch.setattr(navegador, "_perfil_en_uso", lambda _p: False)
    navegador.iniciar_sesion()
    [(args, k)] = windows
    assert args[0].endswith("chrome.exe") and "creationflags" not in k


# Órdenes que solo existen en Mac (no abren ventanas) y las que tienen que verse a propósito.
SOLO_MAC = {"launchctl", "pkill", "pgrep", "osascript", "caffeinate"}
A_LA_VISTA = {("navegador.py", "iniciar_sesion"),  # el Chrome para iniciar sesión
              ("instalador.py", "instalar_chrome"),  # descarga de Chrome en la ventana del instalador (se ve el avance)
              ("cuenta.py", "conectar")}  # ya pone CREATE_NO_WINDOW a mano, junto a CREATE_NEW_PROCESS_GROUP


def _llamadas_a_subprocess(ruta: Path):
    arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    for funcion in ast.walk(arbol):
        if not isinstance(funcion, ast.FunctionDef):
            continue
        for nodo in ast.walk(funcion):
            if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute) and nodo.func.attr in ("run", "Popen") \
                    and isinstance(nodo.func.value, ast.Name) and nodo.func.value.id == "subprocess":
                yield funcion.name, nodo


def test_ninguna_orden_nueva_se_olvida_de_sin_ventana():
    """Toda llamada a subprocess.run / Popen en bot/ y panel/ lleva **procesos.sin_ventana(), salvo las de solo Mac
    y las que tienen que verse. Así una orden nueva no vuelve a abrir ventanas negras en Windows."""
    vistas = 0
    for ruta in [*(APP / "bot").rglob("*.py"), *(APP / "panel").rglob("*.py")]:
        for funcion, nodo in _llamadas_a_subprocess(ruta):
            vistas += 1
            primera = nodo.args[0].elts[0] if nodo.args and isinstance(nodo.args[0], ast.List) else None
            if isinstance(primera, ast.Constant) and primera.value in SOLO_MAC:
                continue
            if (ruta.name, funcion) in A_LA_VISTA:
                continue
            con_ayuda = any(k.arg is None and "sin_ventana" in ast.unparse(k.value) for k in nodo.keywords)
            assert con_ayuda, f"{ruta.relative_to(APP)}:{nodo.lineno} ({funcion}) sin **procesos.sin_ventana()"
    assert vistas >= 15  # se están mirando de verdad
