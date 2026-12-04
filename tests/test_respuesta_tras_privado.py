"""3 dic (prioridad del cliente): a TODA persona a la que se le manda el privado se le contesta en su mismo comentario
(modo «todos»; los ofensivos, nunca en público).

Visto en el registro del cliente (administracion-2.csv): el privado salía, pero la respuesta pública se perdía:
- «No se encontró en Studio el comentario 7713765065165619998» 3 veces (2 dic 02:13, 02:33 y 03:35) → `error_final`;
  igual 7714045568020103988 (02:28, 02:40, 03:12). Otros, una vez («TikTok lo envía, pero la página no lo muestra»).
- «Fallo antes de publicar la respuesta…: Page.goto: Timeout 20000ms» y «Target page, context or browser has been
  closed»: también gastaban uno de los 3 intentos.
- Una respuesta «dudosa» (pudo salir; también la cortada al reiniciar el bot) no se reintentaba nunca.
- Un privado «dudoso» tras un corte dejaba el comentario en «dudoso»: su respuesta pública no salía.

Ahora: los fallos pasajeros se aplazan con espera creciente sin gastar intentos; si Studio sigue sin encontrar el
comentario se responde desde el reel; una dudosa solo se reintenta si TikTok confirma que el comentario no tiene
ninguna respuesta (nunca dos veces); y si al final no se puede, queda un evento claro en el registro.
"""

import json
import random
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest

from bot import config, db, ejecutor
from bot.freno import Freno
from bot.pantallas import AvisoTikTok, ErrorPantalla, InfoPerfil
from bot.pantallas.reel import leer_api_comentarios
from bot.ritmo import iso
from conftest import AHORA, meter_comentario
from test_estados import PantallasFalsas, RitmoLibre

RESPUESTA = "¡Te escribí!"
ALT = "Síguenos y escríbenos ACADEMIA"


class Matado(BaseException):
    """El proceso muere (kill, apagón, Chrome cerrado → NavegadorCerrado): ningún `except Exception` lo atrapa."""


class PantallasConStudio(PantallasFalsas):
    """Studio y reel simulados. `studio` / `reel`: lo que pasa en cada llamada, en orden (vacío = «ok»):
    "ok" | "no_disponible" | una excepción | ("publica_y", excepción) = se publica y luego falla."""

    def __init__(self):
        super().__init__()
        self.studio: list = []
        self.reel: list = []
        self.cuentas: list = []  # resultados de respuestas_del_comentario (vacío = lo que hay de verdad)
        self.publicadas: dict[str, int] = {}  # respuestas que de verdad hay en TikTok por comentario
        self.llamadas_studio = 0
        self.llamadas_reel = 0
        self.miradas: list = []

    def _hacer(self, cola, cid, texto, simulado):
        r = cola.pop(0) if cola else "ok"
        if isinstance(r, tuple):
            _, error = r
            self.respuestas.append((cid, texto, simulado))
            self.publicadas[cid] = self.publicadas.get(cid, 0) + 1
            raise error
        if isinstance(r, BaseException):
            raise r
        if r == "ok":
            self.respuestas.append((cid, texto, simulado))
            self.publicadas[cid] = self.publicadas.get(cid, 0) + 1
        return r

    def responder(self, reel_id, comentario_id, texto, simulado):
        self.llamadas_studio += 1
        return self._hacer(self.studio, comentario_id, texto, simulado)

    def responder_en_reel(self, reel_id, comentario_id, texto, simulado):
        self.llamadas_reel += 1
        return self._hacer(self.reel, comentario_id, texto, simulado)

    def respuestas_del_comentario(self, reel_id, comentario_id, en_reel=False):
        self.miradas.append((comentario_id, en_reel))
        if self.cuentas:
            r = self.cuentas.pop(0)
            if isinstance(r, BaseException):
                raise r
            return r
        return self.publicadas.get(comentario_id, 0)


def sin_enviar(error):
    error.sin_enviar = True
    return error


def no_encontrado(detalle="No se encontró en Studio el comentario c1"):
    e = sin_enviar(ErrorPantalla(detalle))
    e.no_encontrado = True
    return e


def tras_enviar(error):
    error.tras_enviar = True
    return error


TIMEOUT = "Fallo antes de publicar la respuesta al comentario c1: Page.goto: Timeout 20000ms exceeded."
CERRADO = ("Fallo antes de publicar la respuesta al comentario c1: Page.wait_for_timeout: Target page, context or "
           "browser has been closed")


@pytest.fixture
def bot(conn):
    config.guardar(conn, "modo_prueba", False)
    config.guardar(conn, "landing", "https://academia.com")
    config.guardar(conn, "modo_publica", "todos")
    with conn:
        for tipo, txt in [("dm", "Hola {nombre}, mira {landing}"), ("respuesta", RESPUESTA), ("respuesta_alt", ALT)]:
            conn.execute("INSERT INTO textos (tipo, contenido) VALUES (?, ?)", (tipo, txt))
    p, r = PantallasConStudio(), RitmoLibre()
    return conn, p, r, ejecutor.Ejecutor(conn, p, r, Freno(conn), random.Random(0))


def fila(conn, cid="c1"):
    return conn.execute("SELECT * FROM comentarios WHERE id = ?", (cid,)).fetchone()


def eventos_error(conn):
    return [d for (d,) in conn.execute("SELECT detalle FROM eventos WHERE tipo = 'error' ORDER BY id")]


def correr(ej, horas, desde=AHORA, cada=timedelta(minutes=5)):
    """El bot da vueltas durante `horas` (cada 5 min, todo lo que pueda en cada momento)."""
    t = desde
    while t <= desde + timedelta(hours=horas):
        for _ in range(20):
            if not ej.paso(t).trabajo:
                break
        t += cada
    return t


def privado_enviado(conn, p, ej):
    meter_comentario(conn, "c1", "ana")
    ej.paso(AHORA)
    assert len(p.envios) == 1 and fila(conn)["estado"] == "resp_pendiente"


# ---------------------------------------------------------------- Studio no encuentra el comentario


def test_studio_no_lo_encuentra_3_veces_ya_no_lo_deja_sin_respuesta_y_responde_desde_el_reel(bot):
    """Caso 7713765065165619998 del CSV: antes, 3 «No se encontró en Studio» seguidos = error_final y sin respuesta."""
    conn, p, r, ej = bot
    privado_enviado(conn, p, ej)
    p.studio = [no_encontrado() for _ in range(10)]
    ej.paso(AHORA)
    f = fila(conn)
    assert f["estado"] == "resp_pendiente" and f["intentos"] == 0 and f["aplazos"] == 1
    assert "aplazada" in f["ultimo_error"]
    # El bot se reinicia: lo pendiente sigue ahí.
    ej = ejecutor.Ejecutor(conn, p, r, Freno(conn), random.Random(0))
    correr(ej, 3)
    f = fila(conn)
    assert f["estado"] == "completado" and f["ultimo_error"] is None
    assert p.llamadas_studio == ejecutor.AL_REEL_TRAS + 1  # Studio 3 veces y, a la 3.ª, desde el reel
    assert p.llamadas_reel == 1 and p.respuestas == [("c1", RESPUESTA, False)]
    assert p.envios and len(p.envios) == 1  # el privado nunca se repite
    assert eventos_error(conn) and not any("sin respuesta pública" in e for e in eventos_error(conn))


def test_studio_dice_que_ya_no_esta_se_confirma_en_el_reel_antes_de_darlo_por_borrado(bot):
    conn, p, r, ej = bot
    privado_enviado(conn, p, ej)
    p.studio = ["no_disponible"] * 5
    p.reel = ["no_disponible"]
    correr(ej, 3)
    f = fila(conn)
    assert f["estado"] == "completado" and "no disponible" in f["ultimo_error"]
    assert p.llamadas_studio == ejecutor.AL_REEL_TRAS + 1 and p.llamadas_reel == 1 and p.respuestas == []


def test_si_tampoco_el_reel_lo_encuentra_se_sigue_aplazando(bot):
    conn, p, r, ej = bot
    privado_enviado(conn, p, ej)
    p.studio = [no_encontrado() for _ in range(4)]
    fallo_reel = sin_enviar(ErrorPantalla("No se encontró el comentario c1 en el reel tras 40 cargas"))
    fallo_reel.no_encontrado = True
    p.reel = [fallo_reel]
    correr(ej, 6)
    f = fila(conn)
    assert f["estado"] == "completado" and f["intentos"] == 0 and f["aplazos"] == 3
    assert p.llamadas_studio == 4 and p.llamadas_reel == 2 and len(p.respuestas) == 1


# ---------------------------------------------------------------- fallos pasajeros de la página


@pytest.mark.parametrize("detalle", [TIMEOUT, CERRADO, "Page.evaluate: Execution context was destroyed",
                                     "No carga la lista de comentarios de TikTok Studio"])
def test_fallos_pasajeros_no_gastan_los_3_intentos(bot, detalle):
    conn, p, r, ej = bot
    privado_enviado(conn, p, ej)
    p.studio = [sin_enviar(ErrorPantalla(detalle)) for _ in range(5)]  # 5 fallos seguidos: antes, error_final al 3.º
    correr(ej, 12)
    f = fila(conn)
    assert f["estado"] == "completado" and f["intentos"] == 0 and f["aplazos"] == 5
    assert p.respuestas == [("c1", RESPUESTA, False)] and p.llamadas_reel == 0


def test_la_espera_entre_aplazos_crece(bot):
    conn, p, r, ej = bot
    privado_enviado(conn, p, ej)
    p.studio = [sin_enviar(ErrorPantalla(TIMEOUT)) for _ in range(3)]
    ej.paso(AHORA)  # 1.º fallo → 15 min
    ej.paso(AHORA + timedelta(minutes=14))
    assert p.llamadas_studio == 1
    ej.paso(AHORA + timedelta(minutes=15))  # 2.º fallo → 30 min
    ej.paso(AHORA + timedelta(minutes=44))
    assert p.llamadas_studio == 2
    ej.paso(AHORA + timedelta(minutes=45))  # 3.º fallo → 1 h
    ej.paso(AHORA + timedelta(minutes=104))
    assert p.llamadas_studio == 3
    ej.paso(AHORA + timedelta(minutes=105))
    assert fila(conn)["estado"] == "completado"


def test_aviso_de_tiktok_que_no_para_aplaza_sin_gastar_intentos(bot):
    conn, p, r, ej = bot
    privado_enviado(conn, p, ej)
    p.studio = [sin_enviar(AvisoTikTok("demasiado_rapido", "Vas muy rápido")) for _ in range(4)]
    ej.paso(AHORA)
    f = fila(conn)
    assert f["estado"] == "resp_pendiente" and f["intentos"] == 0 and f["aplazos"] == 1
    assert conn.execute("SELECT modo FROM estado_bot").fetchone()[0] == "activo"
    correr(ej, 10)
    assert fila(conn)["estado"] == "completado" and len(p.respuestas) == 1


def test_captcha_en_la_respuesta_no_cuenta_ni_aplaza(bot):
    conn, p, r, ej = bot
    privado_enviado(conn, p, ej)
    p.studio = [sin_enviar(AvisoTikTok("captcha"))]
    ej.paso(AHORA)
    f = fila(conn)
    assert f["estado"] == "resp_pendiente" and f["intentos"] == 0 and f["aplazos"] == 0
    assert conn.execute("SELECT modo FROM estado_bot").fetchone()[0] == "parado_revision"


def test_sin_internet_no_cuenta_ni_aplaza(conn):
    config.guardar(conn, "modo_prueba", False)
    config.guardar(conn, "landing", "https://academia.com")
    config.guardar(conn, "modo_publica", "todos")
    with conn:
        conn.execute("INSERT INTO textos (tipo, contenido) VALUES ('respuesta', ?)", (RESPUESTA,))
    p = PantallasConStudio()
    p.studio = [sin_enviar(ErrorPantalla(TIMEOUT))]
    ej = ejecutor.Ejecutor(conn, p, RitmoLibre(), Freno(conn, hay_internet=lambda: False), random.Random(0))
    meter_comentario(conn, "c1", "ana", estado="resp_pendiente")
    ej.paso(AHORA)
    f = fila(conn)
    assert f["estado"] == "resp_pendiente" and f["intentos"] == 0 and f["aplazos"] == 0


# ---------------------------------------------------------------- rendirse: nunca en silencio


def test_si_falla_mas_de_un_dia_queda_un_evento_para_el_dueno(bot):
    conn, p, r, ej = bot
    privado_enviado(conn, p, ej)
    p.studio = [sin_enviar(ErrorPantalla(TIMEOUT)) for _ in range(30)]
    correr(ej, 40, cada=timedelta(minutes=15))
    f = fila(conn)
    assert f["estado"] == "error_final" and f["intentos"] == 0
    assert p.llamadas_studio == ejecutor.MAX_APLAZOS + 1 and p.respuestas == []
    avisos = [e for e in eventos_error(conn) if "se queda sin respuesta pública" in e]
    assert len(avisos) == 1 and "@ana" in avisos[0] and "Comentar en público ahora" in avisos[0]


def test_tres_fallos_de_verdad_acaban_en_error_final_con_evento(bot):
    conn, p, r, ej = bot
    privado_enviado(conn, p, ej)
    p.studio = [sin_enviar(ErrorPantalla("No aparece «Responder» en el comentario c1")) for _ in range(5)]
    correr(ej, 4)
    f = fila(conn)
    assert f["estado"] == "error_final" and f["intentos"] == ejecutor.INTENTOS_PUBLICA
    assert p.llamadas_studio == 3
    assert any("se queda sin respuesta pública" in e and "c1" in e for e in eventos_error(conn))


def test_ofensivo_sigue_sin_respuesta_publica(bot):
    conn, p, r, ej = bot
    meter_comentario(conn, "c1", "ana")
    with conn:
        conn.execute("UPDATE comentarios SET ofensivo = 1")
    correr(ej, 1)
    assert fila(conn)["estado"] == "completado" and p.respuestas == [] and len(p.envios) == 1


# ---------------------------------------------------------------- «dudosa»: solo si es seguro que no salió


def test_dudosa_que_si_salio_no_se_publica_otra_vez(bot):
    conn, p, r, ej = bot
    privado_enviado(conn, p, ej)
    p.studio = [("publica_y", tras_enviar(ErrorPantalla("No se pudo confirmar la respuesta al comentario c1")))]
    ej.paso(AHORA)
    assert fila(conn)["estado"] == "dudoso" and fila(conn)["publica_de"] == "resp_pendiente"
    correr(ej, 0.4)
    assert p.miradas == []  # se deja tiempo a TikTok para tener el número al día
    correr(ej, 24)
    f = fila(conn)
    assert p.miradas == [("c1", False)] and len(p.respuestas) == 1
    assert f["estado"] == "completado" and "se da por publicada" in f["ultimo_error"] and f["publica_de"] is None


def test_dudosa_que_no_salio_se_publica_una_vez(bot):
    conn, p, r, ej = bot
    privado_enviado(conn, p, ej)
    # TikTok la rechazó, pero el bot no pudo saberlo: queda «dudosa» sin estar publicada.
    p.studio = [tras_enviar(AvisoTikTok("demasiado_rapido", "Vas muy rápido"))]
    ej.paso(AHORA)
    assert fila(conn)["estado"] == "dudoso" and p.publicadas == {}
    correr(ej, 24)
    assert fila(conn)["estado"] == "completado" and p.publicadas == {"c1": 1}
    assert len(p.miradas) == 1


def test_dudosa_que_no_se_puede_comprobar_nunca_se_publica_y_queda_un_evento(bot):
    conn, p, r, ej = bot
    privado_enviado(conn, p, ej)
    p.studio = [tras_enviar(ErrorPantalla("No se pudo confirmar la respuesta al comentario c1"))]
    ej.paso(AHORA)
    p.cuentas = [None] * 50
    correr(ej, 48, cada=timedelta(minutes=15))
    f = fila(conn)
    assert f["estado"] == "dudoso" and f["publica_de"] is None  # ya no se vuelve a mirar
    assert p.llamadas_studio == 1  # nunca se publicó a ciegas
    assert ("c1", True) in p.miradas  # tras varios intentos en Studio, también se mira en el reel
    avisos = [e for e in eventos_error(conn) if "no se pudo comprobar si salió" in e]
    assert len(avisos) == 1 and "Comentar en público ahora" in avisos[0]
    n = len(p.miradas)
    correr(ej, 24, desde=AHORA + timedelta(days=3))
    assert len(p.miradas) == n


@pytest.mark.parametrize("publicada", [True, False])
def test_corte_del_bot_al_publicar_se_comprueba_y_nunca_sale_dos_veces(bot, publicada):
    """Reinicio, apagado desde el panel o Chrome cerrado (NavegadorCerrado) con la respuesta «publicando»."""
    conn, p, r, ej = bot
    privado_enviado(conn, p, ej)
    p.studio = [("publica_y", Matado()) if publicada else Matado()]
    with pytest.raises(Matado):
        ej.paso(AHORA)
    assert fila(conn)["estado"] == "resp_enviando"
    nuevo = ejecutor.Ejecutor(conn, p, r, Freno(conn), random.Random(0))  # el bot arranca otra vez
    nuevo.paso(AHORA + timedelta(minutes=1))
    assert fila(conn)["estado"] == "dudoso" and fila(conn)["publica_de"] == "resp_pendiente"
    correr(nuevo, 24)
    assert p.publicadas == {"c1": 1} and fila(conn)["estado"] == "completado"


def test_dudosa_de_respuesta_alternativa_conserva_su_texto(bot):
    conn, p, r, ej = bot
    p.perfiles["ana"] = InfoPerfil(existe=True, puede_mensaje=False)
    meter_comentario(conn, "c1", "ana")
    ej.paso(AHORA)
    assert fila(conn)["estado"] == "alt_pendiente"
    p.studio = [tras_enviar(ErrorPantalla("No se pudo confirmar la respuesta al comentario c1"))]
    ej.paso(AHORA)
    assert fila(conn)["publica_de"] == "alt_pendiente"
    correr(ej, 24)
    # La primera no llegó a salir (0 respuestas en TikTok): se publica, con su texto «escríbenos», una sola vez.
    assert fila(conn)["estado"] == "completado_cerrado" and [t for _, t, _ in p.respuestas] == [ALT]
    assert p.publicadas == {"c1": 1} and p.llamadas_studio == 2


# ---------------------------------------------------------------- privado dudoso tras un corte


@pytest.mark.parametrize("comprobar", ["no_se_sabe", "aviso"])
def test_privado_dudoso_tras_un_corte_tambien_lleva_su_respuesta_publica(bot, comprobar):
    conn, p, r, ej = bot
    meter_comentario(conn, "c1", "ana", estado="dm_enviando")
    if comprobar == "aviso":
        def con_aviso(usuario, user_id=None):
            raise AvisoTikTok("desconocido", "Ventana rara")
        p.dm_ya_enviado = con_aviso
    else:
        p.ya_enviado = None
    correr(ej, 1)
    assert p.envios == []  # el privado nunca se reenvía a ciegas
    assert fila(conn)["estado"] == "completado" and p.respuestas == [("c1", RESPUESTA, False)]
    assert conn.execute("SELECT resultado FROM contactos WHERE usuario = 'ana'").fetchone()[0] == "dudoso"


def test_privado_dudoso_sin_modo_todos_sigue_dudoso(bot):
    conn, p, r, ej = bot
    config.guardar(conn, "modo_publica", "solo_cerrados")
    meter_comentario(conn, "c1", "ana", estado="dm_enviando")
    p.ya_enviado = None
    correr(ej, 1)
    assert fila(conn)["estado"] == "dudoso" and p.respuestas == []


# ---------------------------------------------------------------- base de datos y API


def test_migracion_marca_las_dudosas_de_respuesta_publica_que_ya_habia(tmp_path):
    ruta = tmp_path / "vieja.db"
    c = sqlite3.connect(ruta)
    for i, migracion in enumerate(db.MIGRACIONES[:-1]):
        c.executescript(f"BEGIN;{migracion}PRAGMA user_version={i + 1};COMMIT;")
    t = iso(AHORA)
    c.executescript(f"""
        INSERT INTO reels (id, url) VALUES ('r1', 'u');
        INSERT INTO contactos (user_id, usuario, resultado) VALUES ('u1', 'ana', 'dm_enviado'), ('u2', 'bea', 'dm_cerrado'),
                                                                   ('u3', 'eva', 'dudoso');
        INSERT INTO comentarios (id, reel_id, user_id, comentado_en, detectado_en, estado, ultimo_error, actualizado_en)
        VALUES ('a', 'r1', 'u1', '{t}', '{t}', 'dudoso', 'no se pudo comprobar la respuesta pública: x', '{t}'),
               ('b', 'r1', 'u2', '{t}', '{t}', 'dudoso',
                'corte al publicar la respuesta pública: no se pudo comprobar si salió', '{t}'),
               ('c', 'r1', 'u3', '{t}', '{t}', 'dudoso', 'corte durante el envío; no se pudo confirmar', '{t}');
        INSERT INTO acciones (tipo, comentario_id, resultado, hecho_en) VALUES ('respuesta', 'a', 'dudoso', '{t}');
    """)
    c.close()
    conn = db.conectar(ruta)
    db.migrar(conn)
    de = dict(conn.execute("SELECT id, publica_de FROM comentarios").fetchall())
    assert de == {"a": "resp_pendiente", "b": "alt_pendiente", "c": None}  # «c» es un privado dudoso
    assert conn.execute("SELECT aplazos FROM comentarios WHERE id = 'a'").fetchone()[0] == 0


def test_la_api_de_studio_trae_cuantas_respuestas_tiene_cada_comentario():
    datos = json.loads((Path(__file__).parent / "fixtures" / "studio_commentsV2.json").read_text())
    leidos, _ = leer_api_comentarios(datos)
    assert leidos and all(c.respuestas == 0 for c in leidos)
    datos["comments"][0]["replyCount"] = 2
    del datos["comments"][1]["replyCount"]
    leidos, _ = leer_api_comentarios(datos)
    assert leidos[0].respuestas == 2 and leidos[1].respuestas is None


# ---------------------------------------------------------------- con un navegador de verdad (TikTok simulado)


@pytest.fixture
def tt(conn):
    from bot import instalador, navegador
    from bot.pantallas.tiktok import PantallasTikTok
    from falso_tiktok import Comentario, FalsoTikTok, Persona

    if not instalador.hay_chrome():
        pytest.skip("Chrome no está instalado")
    falso = FalsoTikTok(personas={"ana": Persona("ana", "111", "Ana López")})
    falso.reels["r1"] = [Comentario(f"c{i}", f"user{i}", f"comentario número {i}") for i in range(25)]
    config.guardar(conn, "velocidad_tecleo_ms", [1, 3])
    nav = navegador.Navegador(visible=False).abrir()
    falso.instalar(nav.contexto)
    try:
        yield PantallasTikTok(nav, conn, random.Random(1), carga_ms=5_000, elemento_ms=2_000, verificar_ms=2_000,
                              asentar_ms=100), falso
    finally:
        nav.cerrar()


def test_reel_responde_colgando_del_comentario(tt, conn):
    pantallas, falso = tt
    meter_comentario(conn, "c20", "user20", reel="r1", texto="comentario número 20")
    assert pantallas.responder_en_reel("r1", "c20", "Gracias", simulado=False) == "ok"
    assert falso.publicados == [{"reel": "r1", "texto": "Gracias", "responde": True}]


def test_sin_numero_de_respuestas_en_la_api_no_se_puede_comprobar(tt, conn):
    """Si la API no trae el número de respuestas, `None`: el ejecutor nunca publica una dudosa a ciegas."""
    pantallas, falso = tt
    meter_comentario(conn, "c20", "user20", reel="r1", texto="comentario número 20")
    assert pantallas.respuestas_del_comentario("r1", "c20") is None
    assert pantallas.respuestas_del_comentario("r1", "c20", en_reel=True) is None
    assert falso.publicados == []
