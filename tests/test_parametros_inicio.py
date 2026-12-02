"""1 dic (decisión del usuario): el bot trabaja 24/7 exactamente con los parámetros de la pantalla Inicio.

Para cada velocidad que ofrece el panel y para los topes diarios se simulan 48 h de trabajo con una cola grande (reloj
falso, sin Chrome ni red: el `Ritmo` real y la base de datos de prueba; el «ejecutor» de aquí repite el orden del
de verdad: respuestas públicas pendientes primero, después el privado del siguiente comentario y, con el cupo general
lleno, mirar perfiles buscando a quien sigue la cuenta). Se comprueba que:
(a) la pausa media entre acciones es la que dice Inicio («Escribe cada ~X») y el ritmo con descansos el de `capacidad`;
(b) nunca se pasan los cupos por hora ni los topes por día (privados, respuestas públicas, extra de seguidores);
(c) «20 comentarios en ~X», «Máximo al día» y «Todas atendidas en ~X» salen de la misma cuenta que lo que hace el bot;
(d) el bot no se queda parado con cola y cupo: cada espera tiene su motivo y no dura más de lo necesario.
"""

import math
import random
from datetime import timedelta

import pytest

from bot import config, ritmo
from bot.ritmo import NIVELES, TIPOS_ACCION, TIPOS_RESPUESTA, iso
from conftest import AHORA  # 11:00 en Utah: el primer descanso diario cae ~15 h después

MOTIVOS = {"pausa", "descanso", "descanso_diario", "tope_hora", "tope_dia", "tope_dm", "tope_respuesta", "tope_respuesta_alt",
           "tope_dm_dia"}
VOLVER_A_MIRAR = timedelta(hours=12)  # como bot/ejecutor.py: a quien ya se miró el perfil no se le mira antes


class Simulacion:
    """Cola de `n` comentarios (una persona cada uno). `sigue` = fracción de personas que siguen la cuenta."""

    def __init__(self, conn, n, sigue=0.0, semilla=11):
        self.conn = conn
        self.cfg = config.leer_todo(conn)
        self.r = ritmo.Ritmo(conn, random.Random(semilla))
        azar = random.Random(semilla + 1)
        self.cola = [(i, azar.random() < sigue) for i in range(n)]
        self.pendientes: list[int] = []  # respuestas públicas por hacer (modo «todos»)
        self.mirados: dict[int, object] = {}
        self.acciones: list[tuple] = []  # (momento, tipo, seguidor)
        self.atendidos: list = []  # momento en que cada comentario quedó terminado
        self.esperas: list[tuple] = []  # (desde, hasta, motivo)
        self.justas = 0  # esperas por tope comprobadas

    def _hacer(self, tipo, t, seguidor=False, terminado=False):
        with self.conn:
            self.conn.execute("INSERT INTO acciones (tipo, resultado, hecho_en, seguidor) VALUES (?, 'ok', ?, ?)",
                              (tipo, iso(t), int(seguidor)))
        self.r.hecho(tipo, t)
        self.acciones.append((t, tipo, seguidor))
        if terminado:
            self.atendidos.append(t)

    def _dm(self, i, sigue, t, seguidor):
        todos = self.cfg["modo_publica"] == "todos"
        self._hacer("dm", t, seguidor, terminado=not todos)
        if todos:
            self.pendientes.append(i)

    def paso(self, t):
        """Una vuelta del ejecutor. Devuelve True si hizo algo; si no, la lista de esperas [(hasta, motivo)]."""
        esperas = []
        if (d := self.r.descansando(t)) is not None:
            return [(d.hasta, d.motivo)]
        modo = self.cfg["modo_publica"]
        if self.pendientes:
            tipo = "respuesta_alt" if modo == "solo_publicas" else "respuesta"
            d = self.r.puede(tipo, t)
            if d.ok:
                self.pendientes.pop(0)
                self._hacer(tipo, t, terminado=True)
                return True
            esperas.append((d.hasta, d.motivo))
        if self.cola:
            if modo == "solo_publicas":
                self.pendientes.append(self.cola.pop(0)[0])
                return True
            d = self.r.puede("dm", t)
            general, seg = self.r.cupo_dm(t, False), self.r.cupo_dm(t, True)
            if d.ok and general.ok:
                i, sigue = self.cola.pop(0)
                self._dm(i, sigue, t, seguidor=sigue and seg.ok)
                return True
            if d.ok and seg.ok:
                otro = next((x for x in self.cola if self.mirados.get(x[0], t - VOLVER_A_MIRAR * 2)
                             <= t - VOLVER_A_MIRAR), None)
                if otro:
                    if otro[1]:
                        self.cola.remove(otro)
                        self._dm(otro[0], True, t, seguidor=True)
                    else:
                        self.mirados[otro[0]] = t
                        self._hacer("perfil", t)
                    return True
                esperas.append((general.hasta, general.motivo))
            elif d.ok:
                esperas.append((min(general.hasta, seg.hasta), "tope_dm_dia"))
            else:
                esperas.append((d.hasta, d.motivo))
        return esperas

    def _espera_justa(self, t, hasta, motivo):
        """(d) Medio minuto antes de la hora que dio un tope, ese tope aún no dejaba: no espera más de lo necesario."""
        antes = hasta - timedelta(seconds=30)
        if not motivo.startswith("tope") or antes <= t or self.r.descansando(antes) is not None:
            return
        if self.r.proxima_accion and antes < self.r.proxima_accion:
            return
        if motivo == "tope_dm_dia":
            assert not (self.r.cupo_dm(antes, False).ok and self.r.cupo_dm(antes, True).ok), (t, hasta)
        else:
            tipo = motivo.removeprefix("tope_") if motivo.startswith("tope_respuesta") else "dm"
            assert not self.r.puede(tipo, antes).ok, (motivo, t, hasta)
        self.justas += 1

    def correr(self, horas, desde=AHORA):
        t, fin = desde, desde + timedelta(hours=horas)
        while t < fin and (self.cola or self.pendientes):
            hecho = self.paso(t)
            if hecho is True:
                continue
            # (d) con trabajo pendiente siempre hay un motivo y una hora a la que volver, siempre en el futuro
            assert hecho, f"sin nada que hacer ni a qué esperar a las {t}"
            hasta, motivo = min(hecho, key=lambda e: e[0])
            assert motivo in MOTIVOS, motivo
            assert hasta > t, (motivo, t, hasta)
            self._espera_justa(t, hasta, motivo)
            self.esperas.append((t, hasta, motivo))
            # La base guarda las horas al segundo (como el bot): se sigue al segundo entero siguiente.
            t = hasta if not hasta.microsecond else hasta.replace(microsecond=0) + timedelta(seconds=1)
        return self


def preparar(conn, nivel, modo="todos", tope=None, seguidores=None):
    config.guardar(conn, "nivel_ritmo", nivel)
    config.guardar(conn, "modo_publica", modo)
    if tope is not None:
        config.guardar(conn, "tope_dm_dia", tope)
    if seguidores is not None:
        config.guardar(conn, "tope_dm_seguidores_dia", seguidores)
    return config.leer_todo(conn)


def max_en_ventana(momentos, ventana):
    momentos = sorted(momentos)
    mejor, j = 0, 0
    for i, m in enumerate(momentos):
        while momentos[j] <= m - ventana:
            j += 1
        mejor = max(mejor, i - j + 1)
    return mejor


def huecos_normales(sim):
    """Huecos entre acciones seguidas en los que solo hubo la pausa normal (ni descansos ni topes)."""
    raros = [(a, b) for a, b, m in sim.esperas if m != "pausa"]
    momentos = [a for a, _, _ in sim.acciones]
    salida = []
    for a, b in zip(momentos, momentos[1:]):
        if not any(a <= x < b for x, _ in raros):
            salida.append((b - a).total_seconds())
    return salida


# ------------------------------------------------------------------ (a) «Escribe cada ~X»


@pytest.mark.parametrize("nivel", sorted(ritmo.VELOCIDADES))
def test_escribe_cada_coincide_con_la_pausa_media_del_bot(conn, nivel):
    cfg = preparar(conn, nivel, "todos", tope=250, seguidores=200)
    sim = Simulacion(conn, 2000).correr(24)
    huecos = huecos_normales(sim)
    assert len(huecos) > 60
    medido = sum(huecos) / len(huecos)
    nominal = 3600 / NIVELES[nivel][0]
    # Lo que dice Inicio, en texto, es esa pausa redondeada…
    assert ritmo.VELOCIDADES[nivel]["cada"] == ritmo.texto_duracion(nominal)
    # …y es lo que hace el bot (±12 % por el azar de ±50 % de cada pausa)
    assert medido == pytest.approx(ritmo.pausa_media_seg(cfg), rel=0.12)
    assert ritmo.pausa_media_seg(cfg) == pytest.approx(nominal, rel=0.01)
    # Con los descansos cortos (cada 12–20 acciones) el ritmo real es el de `capacidad` (el que usan los cálculos).
    descansos = sum((b - a).total_seconds() for a, b, m in sim.esperas if m == "descanso")
    largo = (sum(huecos) + descansos) / len(huecos)
    assert largo == pytest.approx(ritmo.capacidad(cfg)["seg_por_accion"], rel=0.15)


# ------------------------------------------------------------------ (b) topes por hora y por día


@pytest.mark.parametrize("nivel,tope,seguidores", [(1, 100, 100), (3, 100, 100), (3, 40, 0), (4, 150, 200),
                                                   (6, 250, 200), (6, 60, 50)])
@pytest.mark.parametrize("modo", ["todos", "solo_cerrados"])
def test_48h_nunca_pasan_los_topes(conn, nivel, tope, seguidores, modo):
    cfg = preparar(conn, nivel, modo, tope=tope, seguidores=seguidores)
    sim = Simulacion(conn, 1500, sigue=0.3).correr(48)
    por_hora, por_dia = NIVELES[nivel]
    hora, dia = timedelta(hours=1), timedelta(hours=24)

    def de(tipos, seguidor=None):
        return [t for t, tipo, s in sim.acciones if tipo in tipos and (seguidor is None or s == seguidor)]

    todas = de(TIPOS_ACCION)
    assert max_en_ventana(todas, hora) <= por_hora
    assert max_en_ventana(todas, dia) <= por_dia
    assert max_en_ventana(de(("dm",)), hora) <= max(1, math.floor(por_hora * cfg["tope_dm_hora"]))
    assert max_en_ventana(de(TIPOS_RESPUESTA), hora) <= max(1, math.floor(por_hora * cfg["tope_resp_hora"]))
    assert max_en_ventana(de(("dm",), False), dia) <= tope
    assert max_en_ventana(de(("dm",), True), dia) <= seguidores
    # Y llega a usar el cupo de privados que la velocidad permite (no se queda corto sin motivo).
    primeras = [t for t in de(("dm",)) if t < AHORA + dia]
    assert len(primeras) >= 0.85 * min(ritmo.capacidad(cfg)["privados_dia"], tope + seguidores * 0.3)
    # Descanso diario: ninguna acción dentro.
    for d in (AHORA, AHORA + dia, AHORA + 2 * dia):
        ini, fin = sim.r.descanso_diario(d)
        assert not [t for t in todas if ini <= t < fin]


# ------------------------------------------------------------------ (c) lo que promete Inicio


@pytest.mark.parametrize("nivel", sorted(ritmo.VELOCIDADES))
@pytest.mark.parametrize("modo", ["todos", "solo_cerrados", "solo_publicas"])
def test_20_comentarios_y_todas_atendidas_salen_de_la_misma_cuenta(conn, nivel, modo):
    cfg = preparar(conn, nivel, modo)  # máximos por defecto: 100 + 100
    cap = ritmo.capacidad(cfg)
    n = math.floor(cap["comentarios_dia"]) + 20  # un día lleno y 20 más: obliga a esperar al cupo del día siguiente
    sim = Simulacion(conn, n).correr(60)  # nadie sigue la cuenta: el cálculo de Inicio es el prudente
    assert len(sim.atendidos) == n

    # «20 comentarios en ~X» (lo que enseña Inicio en la tarjeta de velocidad)
    veinte = (sim.atendidos[19] - AHORA).total_seconds() / 3600
    assert veinte == pytest.approx(ritmo.estimar_horas(cfg, 20), rel=0.25)
    assert ritmo.resumen_velocidad(cfg)["veinte"] == ritmo.texto_duracion(ritmo.estimar_horas(cfg, 20) * 3600)

    # Comentarios en las primeras 24 h = `comentarios_dia` (lo que limita: el tope de privados, el del nivel o el ritmo)
    dia = [t for t in sim.atendidos if t < AHORA + timedelta(hours=24)]
    assert len(dia) == pytest.approx(cap["comentarios_dia"], rel=0.1)

    # «Todas atendidas en ~X» con esa cola
    total = (sim.atendidos[-1] - AHORA).total_seconds() / 3600
    assert total == pytest.approx(ritmo.estimar_horas(cfg, n), rel=0.12)


def test_maximo_al_dia_real_cuando_la_velocidad_no_llega(conn):
    """Nivel 1 con «todos»: 120 acciones al día = 60 privados + 60 respuestas. Inicio no puede prometer 300 + 100.
    1 dic: con los valores por defecto (nivel 4, 700 acciones al día) tampoco llega a 300 + 100: como mucho 350."""
    cfg = preparar(conn, 1, "todos")
    assert ritmo.resumen_velocidad(cfg)["privados_dia_real"] == 60
    sim = Simulacion(conn, 400, sigue=0.3).correr(24)
    assert len([1 for _, tipo, _ in sim.acciones if tipo == "dm"]) <= 60
    cfg = preparar(conn, 4, "todos")
    assert ritmo.resumen_velocidad(cfg)["privados_dia_real"] == 350  # 700 acciones / 2 por comentario
    cfg = preparar(conn, 5, "todos")
    assert ritmo.resumen_velocidad(cfg)["privados_dia_real"] == 0  # llega a 300 + 100: no hace falta aclarar nada


# ------------------------------------------------------------------ (d) nunca parado con cola y cupo


@pytest.mark.parametrize("nivel", sorted(ritmo.VELOCIDADES))
def test_no_se_queda_parado_con_cola_y_cupo(conn, nivel):
    cfg = preparar(conn, nivel, "todos")
    sim = Simulacion(conn, 1000, sigue=0.3).correr(30)
    media = 3600 / NIVELES[nivel][0]
    for desde, hasta, motivo in sim.esperas:
        espera = (hasta - desde).total_seconds()
        if motivo == "pausa":
            assert espera <= media * (1 + cfg["intervalo_variacion"]) + 1
    assert sim.justas > 0
    # Fuera de descansos y topes, el bot está trabajando: la suma de esperas «pausa» ≈ número de acciones × pausa media
    pausas = sum((b - a).total_seconds() for a, b, m in sim.esperas if m == "pausa")
    assert pausas <= len(sim.acciones) * media * 1.15


# ------------------------------------------------------------------ 1 dic: 300+ personas al día


@pytest.mark.parametrize("sigue", [0.0, 0.3])
def test_por_defecto_atiende_300_personas_al_dia_con_privado_y_publica(conn, sigue):
    """1 dic (decisión del usuario): con los valores por defecto (nivel 4, 300 privados + 100 a seguidores, 5 h de
    noche, 10 min cada 50 personas) y la cola llena, en 24 h el bot atiende al menos 300 personas en «todos» (privado
    + respuesta pública). Con parte de la gente siguiendo la cuenta llega hasta el tope del nivel (700 acciones = 350)."""
    cfg = preparar(conn, config.DEFAULTS["nivel_ritmo"], "todos")
    assert (cfg["tope_dm_dia"], cfg["descanso_diario_horas"]) == (300, 5)
    sim = Simulacion(conn, 1000, sigue=sigue).correr(24)
    dia = AHORA + timedelta(hours=24)
    privados = [t for t, tipo, _ in sim.acciones if tipo == "dm" and t < dia]
    publicas = [t for t, tipo, _ in sim.acciones if tipo == "respuesta" and t < dia]
    atendidas = [t for t in sim.atendidos if t < dia]
    assert len(privados) >= 300 and len(atendidas) >= 300 - 1  # la última pública puede caer justo después
    assert len(publicas) >= 300 - 1
    # el máximo de 300 es para quien NO sigue la cuenta; lo demás sale del cupo extra de seguidores
    assert len([t for t, tipo, s in sim.acciones if tipo == "dm" and not s]) <= 300
    if sigue:
        assert len(privados) == pytest.approx(350, abs=10)  # 700 acciones del nivel / 2 por persona


def test_por_defecto_descansa_5_h_seguidas_de_noche_y_10_min_cada_50_personas(conn):
    preparar(conn, config.DEFAULTS["nivel_ritmo"], "todos")
    sim = Simulacion(conn, 1000).correr(24)
    momentos = [t for t, _, _ in sim.acciones]
    ini, fin = sim.r.descanso_diario(AHORA)
    if fin <= AHORA:
        ini, fin = sim.r.descanso_diario(AHORA + timedelta(days=1))
    local = ini.astimezone(ritmo.ZONA)
    assert local.hour == 1 or (local.hour == 2 and local.minute == 0)
    assert fin - ini == timedelta(hours=5)
    assert not [t for t in momentos if ini <= t < fin]
    antes, despues = max(t for t in momentos if t < ini), min(t for t in momentos if t >= fin)
    assert despues - antes >= timedelta(hours=5)  # 5 h seguidas sin tocar TikTok
    assert [m for _, _, m in sim.esperas].count("descanso_diario") >= 1

    # descansos cortos: uno de 10 min por cada 50 personas (≈ 6 con 300 personas), no uno por cada 50 acciones (≈ 12)
    cortos = [(b - a).total_seconds() for a, b, m in sim.esperas if m == "descanso"]
    personas = len([1 for _, tipo, _ in sim.acciones if tipo == "dm"])
    assert len(cortos) == personas // 50
    assert all(c <= 600 for c in cortos) and sum(cortos) >= 600 * len(cortos) * 0.5
