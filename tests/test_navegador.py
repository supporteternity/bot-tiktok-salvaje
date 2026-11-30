"""Prueba con Chrome real (sin ventana) y un perfil temporal: abrir, capturar, cerrar y que el perfil persista."""

from pathlib import Path

import pytest

from bot import instalador as instalador_bot
from bot import config, navegador

hay_chrome = instalador_bot.hay_chrome()  # Mac, Windows (Program Files / LOCALAPPDATA) y Linux
pytestmark = pytest.mark.skipif(not hay_chrome, reason="Chrome no está instalado")


@pytest.fixture
def datos(tmp_path, monkeypatch):
    carpeta = tmp_path / "datos con espacios"
    monkeypatch.setenv(config.VAR_CARPETA_DATOS, str(carpeta))
    return carpeta


def test_perfil_persiste_entre_aperturas_y_captura(datos):
    cookie = {"name": "prueba_a3", "value": "sigo-dentro", "domain": "example.com", "path": "/",
              "expires": 4102444800, "secure": True, "sameSite": "Lax"}

    with navegador.Navegador(visible=False) as nav:
        nav.contexto.add_cookies([cookie])
        nav.pagina.set_content("<h1>Hola</h1>")
        png, html = nav.captura("prueba a3")
        assert png.is_file() and png.parent == datos / "capturas"
        assert "Hola" in html.read_text(encoding="utf-8")

    assert (datos / "perfil").is_dir()

    with navegador.Navegador(visible=False) as nav:
        nombres = {c["name"]: c["value"] for c in nav.contexto.cookies("https://example.com")}
        assert nombres.get("prueba_a3") == "sigo-dentro"


def test_perfil_ocupado_da_error_claro(datos):
    """Caso real: el bot tiene Chrome abierto y alguien lanza otro proceso con el mismo perfil."""
    import os
    import subprocess
    import sys

    codigo = (
        "from bot import navegador\n"
        "try:\n"
        "    navegador.Navegador(visible=False).abrir()\n"
        "except navegador.PerfilOcupado:\n"
        "    print('OCUPADO')\n"
    )
    raiz = Path(__file__).resolve().parents[1]
    with navegador.Navegador(visible=False):
        r = subprocess.run([sys.executable, "-c", codigo], cwd=raiz, env={**os.environ},
                           capture_output=True, text=True, timeout=120)
    assert "OCUPADO" in r.stdout, r.stdout + r.stderr


def test_esperar_termina_cuando_no_quedan_pestanas(datos):
    """En Mac cerrar la ventana no cierra Chrome: basta con que no quede ninguna pestaña."""
    with navegador.Navegador(visible=False) as nav:
        extra = nav.contexto.new_page()
        nav.pagina.close()
        extra.close()
        nav.esperar_a_que_cierren()  # no se queda colgado


def test_ventana_minimizada_y_el_bot_sigue_funcionando(datos):
    """Ventana real (se minimiza al instante): queda minimizada y se puede navegar, teclear y capturar."""
    with navegador.Navegador(visible=True, minimizada=True) as nav:
        cdp = nav.contexto.new_cdp_session(nav.pagina)
        ventana = cdp.send("Browser.getWindowForTarget")["windowId"]
        estado = lambda: cdp.send("Browser.getWindowBounds", {"windowId": ventana})["bounds"]["windowState"]  # noqa: E731
        assert estado() == "minimized"
        nav.pagina.set_content('<div contenteditable id="e" style="height:40px"></div>')
        nav.pagina.click("#e")
        nav.pagina.keyboard.type("hola 👋")
        assert nav.pagina.inner_text("#e") == "hola 👋"
        png, _ = nav.captura("minimizada")
        assert png.stat().st_size > 0
        assert estado() == "minimized"


def test_sin_ventana_no_intenta_minimizar(datos):
    with navegador.Navegador(visible=False, minimizada=True) as nav:
        nav.pagina.set_content("<p>ok</p>")
        assert nav.pagina.inner_text("p") == "ok"


def test_perfil_libre_si_el_candado_es_de_un_proceso_que_ya_no_existe(tmp_path):
    import os

    from bot import navegador

    assert navegador._perfil_en_uso(tmp_path) is False
    os.symlink("equipo-999999", tmp_path / "SingletonLock")
    assert navegador._perfil_en_uso(tmp_path) is False
    (tmp_path / "SingletonLock").unlink()
    os.symlink(f"equipo-{os.getpid()}", tmp_path / "SingletonLock")
    assert navegador._perfil_en_uso(tmp_path) is True


def test_ventana_de_sesion_con_pid_viejo_cuenta_como_cerrada(datos):
    import os

    assert navegador.ventana_sesion_abierta() is False
    navegador.archivo_pid().write_text("999999")
    assert navegador.ventana_sesion_abierta() is False and navegador.cerrar_ventana_sesion() is False
    navegador.archivo_pid().write_text(str(os.getpid()))
    assert navegador.ventana_sesion_abierta() is True
    navegador.archivo_pid().unlink()


def test_chrome_del_bot_sin_sonido():
    """D65: al abrir un vídeo (fijar el comentario) no debe sonar nada en la computadora del cliente."""
    assert "--mute-audio" in navegador.ARGS_CHROME


def test_borra_las_capturas_de_mas_de_30_dias(datos):
    import os
    from datetime import datetime, timedelta

    carpeta = datos / "capturas"
    carpeta.mkdir(parents=True)
    ahora = datetime(2026, 11, 28, 12, 0)
    for nombre, dias in [("vieja.png", 31), ("vieja.html", 31), ("nueva.png", 29), ("otra-cosa.txt", 90)]:
        ruta = carpeta / nombre
        ruta.write_text("x")
        t = (ahora - timedelta(days=dias)).timestamp()
        os.utime(ruta, (t, t))
    assert sorted(navegador.limpiar_capturas(ahora)) == ["vieja.html", "vieja.png"]
    assert sorted(a.name for a in carpeta.iterdir()) == ["nueva.png", "otra-cosa.txt"]


def test_sin_carpeta_de_capturas_no_falla(datos):
    assert navegador.limpiar_capturas() == []


def test_captura_de_un_chat_no_guarda_los_mensajes_ni_los_nombres(datos):
    """Auditoría 29 nov #13: una captura de error dentro de un chat (PNG + HTML) podía llevar el teléfono de un lead y
    se adjuntaba al correo de alerta. En las páginas de mensajes, la captura sale con los mensajes y nombres borrosos
    y el HTML no se guarda."""
    chat = ('<div data-e2e="dm-new-conversation-nickname">Ana López</div>'
            '<div data-e2e="dm-new-chat-item"><p data-e2e="dm-new-message-text">mi número es 801 555 1234</p></div>')
    with navegador.Navegador(visible=False) as nav:
        nav.pagina.route("https://www.tiktok.com/**", lambda ruta: ruta.fulfill(body=chat, content_type="text/html"))
        nav.pagina.goto("https://www.tiktok.com/messages?lang=es")
        png, html = nav.captura("aviso-chat")
        assert png.is_file()
        texto = html.read_text(encoding="utf-8")
        assert "801 555 1234" not in texto and "Ana López" not in texto
        # después de capturar, la página vuelve a estar como estaba (el bot sigue usándola)
        assert nav.pagina.evaluate("document.querySelectorAll('style[data-bot-privado]').length") == 0
