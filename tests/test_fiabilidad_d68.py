"""D68: las tres mejoras de fiabilidad de ANALISIS-REPO.

1. «Sin internet» no cuenta como error del bot (antes, un corte largo acababa en «parado, avisa a soporte»).
2. Vigilante de cuelgues: si el bot se queda sin avanzar 10 min, apunta dónde, cierra su Chrome y sale (el servicio
   lo reabre); 3 veces en 24 h → correo a soporte.
3. El mismo fallo 5 veces en 24 h → correo a soporte con la frase del fallo y la captura.
"""

import random
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta

import pytest

from bot import alertas, bucle, config, db, ejecutor, freno, red, vigilante
from bot.freno import Freno
from bot.pantallas import ErrorPantalla
from bot.ritmo import iso
from conftest import AHORA, meter_comentario
from test_alertas import correo  # noqa: F401 — fixture del correo falso
from test_panel import cliente  # noqa: F401 — fixture del panel con sesión iniciada
from test_bucle import DetectorFalso, PantallasBucle
from test_estados import PantallasFalsas, RitmoLibre


class Red:
    """Internet que se puede «desenchufar» en la prueba."""

    def __init__(self, hay=True):
        self.hay, self.preguntas = hay, 0

    def __call__(self):
        self.preguntas += 1
        return self.hay


def modo(conn):
    return conn.execute("SELECT modo, frenado_hasta, mensaje FROM estado_bot WHERE id = 1").fetchone()


def eventos(conn, tipo):
    return conn.execute("SELECT * FROM eventos WHERE tipo = ? ORDER BY id", (tipo,)).fetchall()


def poner_textos(conn):
    config.guardar(conn, "modo_prueba", False)
    config.guardar(conn, "landing", "https://academia.com")
    with conn:
        for tipo, txt in [("dm", "Hola {nombre}, mira {landing}"), ("respuesta", "¡Te escribí!"),
                          ("respuesta_alt", "Escríbenos ACADEMIA")]:
            conn.execute("INSERT INTO textos (tipo, contenido) VALUES (?, ?)", (tipo, txt))


# =========================================================================== 1. sin internet


def test_hay_internet_basta_con_que_responda_uno():
    intentos = []

    class Conexion:
        def close(self):
            pass

    def conectar(destino, timeout):
        intentos.append(destino)
        if destino[0] == "1.1.1.1":
            raise OSError("sin ruta")
        return Conexion()

    assert red.hay_internet(conectar=conectar) is True
    assert intentos == [("1.1.1.1", 443), ("8.8.8.8", 53)]  # no hace falta preguntar a TikTok


def test_sin_ninguna_respuesta_no_hay_internet():
    def conectar(destino, timeout):
        raise OSError("sin red")

    assert red.hay_internet(conectar=conectar) is False


def test_sin_internet_los_errores_no_cuentan_ni_paran_al_bot(conn):
    """El fallo real que había: 5 errores → pausa 30 min, y a la 3.ª pausa en 24 h → «parado, avisa a soporte»,
    aunque la culpa fuera del wifi. Ahora, 3 horas de corte no paran nada."""
    f = Freno(conn, Red(hay=False))
    t = AHORA
    for _ in range(180):  # un error por minuto durante 3 horas
        assert f.error_tecnico("bucle: Error: Page.goto: net::ERR_INTERNET_DISCONNECTED", None, t) is None
        t += timedelta(minutes=1)
    assert modo(conn)["modo"] == "sin_internet"
    assert eventos(conn, "pausa_errores") == [] and eventos(conn, "error") == []
    assert len(eventos(conn, "sin_internet")) == 1  # se apunta una vez, al empezar el corte
    assert f.errores_seguidos == 0


def test_sin_internet_no_borra_una_parada_que_espera_a_una_persona(conn):
    f = Freno(conn, Red(hay=False))
    f.aviso("captcha", "puzle", None, AHORA)
    assert f.error_tecnico("net::ERR_INTERNET_DISCONNECTED", None, AHORA) is None
    assert modo(conn)["modo"] == "parado_revision"


def test_con_internet_los_errores_cuentan_como_siempre(conn):
    f = Freno(conn, Red(hay=True))
    for i in range(freno.ERRORES_SEGUIDOS):
        r = f.error_tecnico("No aparece el botón «Mensaje»", None, AHORA + timedelta(seconds=i))
    # 1 dic: cuentan, pero ya no pausan: el 5.º seguido solo trae un correo informativo y el bot sigue activo.
    assert r is not None and r.modo == "activo" and r.alerta.tipo == "aviso"
    assert modo(conn)["modo"] == "activo"
    assert len(eventos(conn, "error")) == freno.ERRORES_SEGUIDOS


def test_sin_comprobador_de_internet_todo_sigue_como_antes(conn):
    f = Freno(conn)  # panel y pruebas antiguas: no se mira la red
    assert f.sin_internet("x", AHORA) is False
    f.error_tecnico("x", None, AHORA)
    assert f.errores_seguidos == 1


def test_mira_cada_minuto_y_vuelve_solo_sin_correo_si_el_corte_fue_corto(conn):
    internet = Red(hay=False)
    f = Freno(conn, internet)
    f.error_tecnico("bucle: net::ERR_NAME_NOT_RESOLVED", None, AHORA)
    assert f.estado(AHORA + timedelta(seconds=30)).modo == "sin_internet"  # aún no toca volver a mirar
    r = f.estado(AHORA + timedelta(minutes=2))
    assert r.modo == "sin_internet" and r.hasta == AHORA + timedelta(minutes=3)
    internet.hay = True
    r = f.estado(AHORA + timedelta(minutes=10))
    assert r.modo == "activo" and r.alerta is None
    assert modo(conn)["modo"] == "activo"
    assert "10 min" in eventos(conn, "internet_vuelve")[0]["detalle"]


def test_si_el_corte_fue_largo_al_volver_avisa_que_ya_sigue_solo(conn):
    internet = Red(hay=False)
    f = Freno(conn, internet)
    f.error_tecnico("bucle: net::ERR_INTERNET_DISCONNECTED", None, AHORA)
    internet.hay = True
    r = f.estado(AHORA + timedelta(minutes=45))
    assert r.modo == "activo"
    assert r.alerta.tipo == "frenado" and "45 min sin internet" in r.alerta.asunto
    assert "No tienes que hacer nada" in r.alerta.cuerpo


def test_sin_internet_antes_de_pulsar_enviar_vuelve_a_la_cola_sin_contar_intento(conn):
    poner_textos(conn)
    internet = Red(hay=False)
    p = PantallasFalsas()
    ej = ejecutor.Ejecutor(conn, p, RitmoLibre(), Freno(conn, internet), random.Random(0))
    meter_comentario(conn, "c1", "ana")
    fallo = ErrorPantalla("No carga el perfil de @ana")
    fallo.sin_enviar = True
    p.fallo_en, p.fallo = "envio", fallo
    ej.paso(AHORA)
    fila = conn.execute("SELECT estado, intentos FROM comentarios WHERE id = 'c1'").fetchone()
    assert (fila["estado"], fila["intentos"]) == ("en_cola", 0)
    assert modo(conn)["modo"] == "sin_internet"
    # Vuelve internet: se le escribe una sola vez.
    internet.hay, p.fallo_en = True, None
    for _ in range(10):
        if not ej.paso(AHORA + timedelta(minutes=5)).trabajo:
            break
    assert [u for u, *_ in p.envios] == ["ana"]


def test_sin_internet_despues_de_pulsar_enviar_no_se_reenvia_a_ciegas(conn):
    poner_textos(conn)
    p = PantallasFalsas()
    ej = ejecutor.Ejecutor(conn, p, RitmoLibre(), Freno(conn, Red(hay=False)), random.Random(0))
    meter_comentario(conn, "c1", "ana")
    p.fallo_en, p.fallo = "envio", ErrorPantalla("Fallo al comprobar el envío a @ana")  # ya se pulsó enviar
    ej.paso(AHORA)
    fila = conn.execute("SELECT estado, intentos FROM comentarios WHERE id = 'c1'").fetchone()
    assert (fila["estado"], fila["intentos"]) == ("dm_enviando", 0)  # lo resolverá la recuperación, sin reenviar
    assert p.envios == []


@pytest.fixture
def bu(conn, monkeypatch):
    enviadas = []
    monkeypatch.setattr(alertas, "enviar_alerta", lambda c, a, ahora: enviadas.append(a) or True)
    poner_textos(conn)
    internet = Red(hay=True)
    b = bucle.Bucle(conn, PantallasBucle(), DetectorFalso(), random.Random(3), hay_internet=internet)
    b.internet, b.alertas_enviadas = internet, enviadas
    return b


def test_bucle_sin_internet_no_toca_tiktok_y_sigue_solo_al_volver(bu, conn):
    meter_comentario(conn, "c1", "ana")
    bu.internet.hay = False
    bu.detector.aviso = RuntimeError("Page.goto: net::ERR_INTERNET_DISCONNECTED at https://www.tiktok.com/tiktokstudio/comment")
    t = AHORA
    for _ in range(30):  # media hora de vueltas sin internet
        espera = bu.vuelta(t)
        assert 0 < espera <= bucle.ESPERA_MAX
        t += timedelta(seconds=espera)
    assert modo(conn)["modo"] == "sin_internet"
    assert bu.pantallas.envios == []  # no escribió a nadie
    assert eventos(conn, "pausa_errores") == [] and bu.alertas_enviadas == []
    # Vuelve internet: sigue solo y atiende a la persona.
    bu.internet.hay, bu.detector.aviso = True, None
    for _ in range(40):
        t += timedelta(seconds=bu.vuelta(t))
    assert modo(conn)["modo"] == "activo"
    assert [u for u, *_ in bu.pantallas.envios] == ["ana"]


def test_bucle_con_internet_un_fallo_sigue_contando(bu, conn):
    # 3 dic: un «Page.goto: Timeout» suelto ya es pasajero (no cuenta); un fallo de la página con internet, sí.
    bu.detector.aviso = RuntimeError("No aparece la lista de comentarios de Studio")
    bu.vuelta(AHORA)
    assert len(eventos(conn, "error")) == 1 and modo(conn)["modo"] != "sin_internet"


def test_panel_muestra_sin_internet(cliente, conn):  # noqa: F811
    with conn:
        conn.execute("UPDATE estado_bot SET modo = 'sin_internet', ultimo_latido = ? WHERE id = 1",
                     (iso(datetime.now(UTC)),))
    html = cliente.get("/").text
    assert "Sin internet" in html and "sigue solo en cuanto vuelva" in html and "Trabajando" not in html


# =========================================================================== 2. cuelgues


class Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_vigilante_detecta_diez_minutos_sin_toques():
    reloj = Reloj()
    v = vigilante.Vigilante(limite=600, reloj=reloj)
    reloj.t += 599
    assert not v.colgado()
    v.latido()
    reloj.t += 599
    assert not v.colgado()  # el toque reinició la cuenta
    reloj.t += 2
    assert v.colgado()


def test_vigilante_avisa_una_vez_con_donde_estaba_atascado():
    reloj, llamadas, listo = Reloj(), [], threading.Event()
    v = vigilante.Vigilante(limite=600, reloj=reloj)

    def dormir(_):
        reloj.t += 300  # cada vuelta del hilo pasan 5 min sin toques

    def al_colgarse(pila):
        llamadas.append(pila)
        listo.set()

    v.empezar(al_colgarse, cada=30, dormir=dormir)
    assert listo.wait(5)
    assert len(llamadas) == 1 and "File" in llamadas[0]  # la pila del hilo principal, para soporte


def test_vigilante_no_confunde_la_computadora_dormida_con_un_cuelgue():
    """En Windows el reloj sigue contando con la computadora dormida: al despertar no hay que reiniciar."""
    reloj, llamadas, vueltas, parar = Reloj(), [], [], threading.Event()
    v = vigilante.Vigilante(limite=600, reloj=reloj)

    def dormir(_):
        vueltas.append(1)
        if len(vueltas) == 1:
            reloj.t += 3600  # una hora dormida
        elif len(vueltas) > 3:
            parar.set()
            threading.Event().wait()  # el hilo se queda aquí (es daemon)
        else:
            reloj.t += 30

    v.empezar(llamadas.append, cada=30, dormir=dormir)
    assert parar.wait(5)
    assert llamadas == []


def test_dormir_y_cada_vuelta_dan_toques(bu, conn):
    vigilante.VIGILANTE._ultimo = 0
    bucle.dormir(conn, 1, esperar=lambda s: None)
    assert vigilante.VIGILANTE._ultimo > 0
    vigilante.VIGILANTE._ultimo = 0
    bu.vuelta(AHORA)
    assert vigilante.VIGILANTE._ultimo > 0


def test_cada_paso_dentro_de_tiktok_da_un_toque(conn, monkeypatch):
    from bot.pantallas import tiktok, vigia

    monkeypatch.setattr(vigia, "revisar", lambda nav, cuenta: None)
    vigilante.VIGILANTE._ultimo = 0
    tiktok.PantallasTikTok(nav=object(), conn=conn)._revisar("academia")
    assert vigilante.VIGILANTE._ultimo > 0


def test_el_cuelgue_queda_apuntado_en_la_base(conn):
    vigilante.apuntar_cuelgue(db.ruta_db(), 11, 'File "bot/pantallas/chat.py", line 300', AHORA)
    e = eventos(conn, "reinicio_cuelgue")
    assert len(e) == 1 and "11 min" in e[0]["detalle"] and "chat.py" in e[0]["detalle"]


@pytest.mark.skipif(sys.platform == "win32", reason="en Windows se usa taskkill sobre el árbol del proceso")
def test_cerrar_procesos_del_bot_cierra_sus_hijos():
    hijo = subprocess.Popen(["sleep", "60"])
    try:
        vigilante.cerrar_procesos_del_bot(espera_s=3)
        assert hijo.wait(timeout=5) is not None
    finally:
        if hijo.poll() is None:
            hijo.kill()


@pytest.mark.skipif(sys.platform == "win32", reason="en Windows se usa taskkill sobre el árbol del proceso")
def test_un_bot_colgado_de_verdad_apunta_cierra_sus_hijos_y_sale(conn, tmp_path):
    """Proceso aparte que se «cuelga» (duerme sin dar toques) con un hijo abierto (como su Chrome)."""
    import os
    from pathlib import Path

    pid_hijo = tmp_path / "hijo.pid"
    guion = (
        "import subprocess, sys, time\n"
        "from bot import vigilante\n"
        f"hijo = subprocess.Popen(['sleep', '120']); open({str(pid_hijo)!r}, 'w').write(str(hijo.pid))\n"
        f"v = vigilante.VIGILANTE; v.limite = 1\n"
        f"v.empezar(vigilante.reiniciar_por_cuelgue({str(db.ruta_db())!r}), cada=0.2)\n"
        "time.sleep(60)  # colgado\n"
    )
    raiz = Path(__file__).resolve().parent.parent
    r = subprocess.run([sys.executable, "-c", guion], cwd=raiz, timeout=40,
                       env={**os.environ, "PYTHONPATH": str(raiz)})
    assert r.returncode == vigilante.CODIGO_SALIDA
    e = eventos(conn, "reinicio_cuelgue")
    assert len(e) == 1 and 'File "<string>", line 6' in e[0]["detalle"]  # dónde estaba atascado: time.sleep(60)
    hijo = int(pid_hijo.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(hijo, 0)


def test_tres_cuelgues_en_un_dia_avisan_a_soporte_una_vez(conn, correo):  # noqa: F811
    for minutos in (0, 60):
        vigilante.apuntar_cuelgue(db.ruta_db(), 10, "pila", AHORA - timedelta(minutes=minutos))
    assert alertas.revisar_cuelgues(conn, AHORA) is False and correo == []
    vigilante.apuntar_cuelgue(db.ruta_db(), 10, 'File "bot/pantallas/chat.py"', AHORA)
    assert alertas.revisar_cuelgues(conn, AHORA) is True
    assert "se trabó 3 veces" in correo[0]["Subject"] and "chat.py" in correo[0].get_content()
    assert alertas.revisar_cuelgues(conn, AHORA + timedelta(hours=2)) is False  # no se repite en el día


# =========================================================================== 3. fallos repetidos


def test_la_huella_junta_el_mismo_fallo_con_otra_persona():
    h = alertas.huella_fallo
    assert h("7712910479844688692: No se pudo confirmar que el chat abierto es el de @coralia.labs") == \
        h("envío 5: No se pudo confirmar que el chat abierto es el de @persona.dos")
    assert h("bucle: TimeoutError: Page.goto: Timeout 20000ms exceeded.\n\nCall log:\n"
             '  - navigating to "https://www.tiktok.com/messages", waiting until "domcontentloaded"') != \
        h("bucle: TimeoutError: Page.goto: Timeout 20000ms exceeded.\n\nCall log:\n"
          '  - navigating to "https://www.tiktok.com/tiktokstudio/comment", waiting until "domcontentloaded"')
    assert h("No aparece el botón «Mensaje» en el perfil de @ana") != h("No carga el perfil de @ana")
    assert h("bucle: ErrorPantalla: No carga la lista de comentarios de TikTok Studio") == \
        h("7712125736987853569: No carga la lista de comentarios de TikTok Studio")


def error(conn, detalle, minutos_antes=0, captura=None):
    with conn:
        conn.execute("INSERT INTO eventos (tipo, detalle, captura, creado_en) VALUES ('error', ?, ?, ?)",
                     (detalle, captura, iso(AHORA - timedelta(minutes=minutos_antes))))


def test_el_mismo_fallo_cinco_veces_avisa_a_soporte_con_la_captura(conn, correo, tmp_path):  # noqa: F811
    png = tmp_path / "error-chat.png"
    png.write_bytes(b"\x89PNG")
    error(conn, "7712125736987853561: No aparece el botón «Mensaje» en el perfil de @ana", 120)
    error(conn, "envío 4: No aparece el botón «Mensaje» en el perfil de @luis", 60)
    error(conn, "bucle: ErrorPantalla: No aparece el botón «Mensaje» en el perfil de @ivan", 50)
    error(conn, "7712125736987853562: No aparece el botón «Mensaje» en el perfil de @noa", 40)
    error(conn, "7712125736987853563: No carga el perfil de @eva", 30)  # otro fallo distinto: no suma
    assert alertas.revisar_fallos_repetidos(conn, AHORA) is False and correo == []
    error(conn, "7712125736987853564: No aparece el botón «Mensaje» en el perfil de @sara", 0, str(png))
    assert alertas.revisar_fallos_repetidos(conn, AHORA) is True
    msg = correo[0]
    assert "se repitió 5 veces" in msg["Subject"]
    cuerpo = msg.get_body(("plain",)).get_content()
    assert "«No aparece el botón «Mensaje» en el perfil de @sara»" in cuerpo and "reenvía este correo a soporte" in cuerpo
    assert [a.get_filename() for a in msg.iter_attachments()] == ["error-chat.png"]
    error(conn, "7712125736987853565: No aparece el botón «Mensaje» en el perfil de @teo", 0)
    assert alertas.revisar_fallos_repetidos(conn, AHORA + timedelta(minutes=5)) is False  # uno al día por fallo


def test_fallos_de_hace_mas_de_un_dia_no_cuentan(conn, correo):  # noqa: F811
    for minutos in (60 * 30, 60 * 26, 10):
        error(conn, f"c{minutos}: No se abrió el chat con @ana", minutos)
    assert alertas.revisar_fallos_repetidos(conn, AHORA) is False


def test_el_panel_lo_revisa_cada_minuto(conn, monkeypatch):
    llamadas = []
    monkeypatch.setattr(alertas, "revisar_fallos_repetidos", lambda c, a: llamadas.append("fallos"))
    monkeypatch.setattr(alertas, "revisar_cuelgues", lambda c, a: llamadas.append("cuelgues"))
    alertas.vigilar_una_vez(conn, AHORA)
    assert llamadas == ["fallos", "cuelgues"]


def test_1dic_al_volver_internet_lee_ya_aunque_la_lectura_fallida_apuntara_su_turno(bu, conn):
    """1 dic: una lectura que falla deja apuntado su turno (para no repetirla en bucle cerrado). Si falló por un corte
    de red, al volver internet no espera otro intervalo entero: lee en la primera vuelta activa."""
    correr_una = bu.vuelta(AHORA)  # primera lectura buena
    assert correr_una > 0 and len(bu.detector.lecturas) == 1
    t = AHORA + timedelta(minutes=15)
    bu.internet.hay = False
    bu.detector.aviso = RuntimeError("Page.goto: net::ERR_INTERNET_DISCONNECTED")
    bu.vuelta(t)
    assert modo(conn)["modo"] == "sin_internet"
    t += timedelta(minutes=1)
    bu.vuelta(t)  # sigue sin internet
    bu.internet.hay, bu.detector.aviso = True, None
    t += timedelta(minutes=1, seconds=1)
    bu.vuelta(t)
    assert modo(conn)["modo"] == "activo"
    assert len(bu.detector.lecturas) == 2 and bu.detector.lecturas[-1] == t
