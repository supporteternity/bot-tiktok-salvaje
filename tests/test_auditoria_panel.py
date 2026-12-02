"""Auditoría del panel (1 dic): descanso diario absurdo y celdas del CSV de actividad."""

from bot import config
from panel import actividad_csv
from test_panel import cliente  # noqa: F401 — fixture

BASE = {"modo_publica": "todos", "landing": "https://academia.com", "caducidad_dias": "0"}


def test_motivo_descanso():
    assert config.motivo_descanso("01:00", "02:00") is None  # lo acordado
    assert config.motivo_descanso("23:00", "01:00") is None  # cruza la medianoche
    assert config.motivo_descanso("07:00", "01:00")  # visto en el registro del cliente: 18 h de rango, de día
    assert config.motivo_descanso("12:00", "13:00")  # de día
    assert config.motivo_descanso("20:00", "04:00")  # 8 h de rango
    assert config.motivo_descanso("25:00", "01:00")  # hora no válida


def test_ajustes_rechaza_descanso_absurdo(cliente, conn):  # noqa: F811
    antes = config.leer(conn, "descanso_diario_inicio")
    r = cliente.post("/ajustes", data={**BASE, "descanso_desde": "07:00", "descanso_hasta": "01:00"})
    assert r.status_code == 400 and "descanso diario" in r.text
    assert config.leer(conn, "descanso_diario_inicio") == antes
    r = cliente.post("/ajustes", data={**BASE, "descanso_desde": "01:30", "descanso_hasta": "02:30"})
    assert r.status_code == 200
    assert config.leer(conn, "descanso_diario_inicio") == ["01:30", "02:30"]


def test_ajustes_avisa_de_descanso_guardado_absurdo(cliente, conn):  # noqa: F811
    config.guardar(conn, "descanso_diario_inicio", ["07:00", "01:00"])
    assert "Revisa el descanso diario" in cliente.get("/ajustes").text
    config.guardar(conn, "descanso_diario_inicio", ["01:00", "02:00"])
    assert "Revisa el descanso diario" not in cliente.get("/ajustes").text


def test_csv_actividad_neutraliza_tabulador():
    assert actividad_csv._celda("\t=HYPERLINK(\"http://x\")").startswith("'")
    assert actividad_csv._celda("=1+1") == "'=1+1"
    assert actividad_csv._celda("normal") == "normal"


def test_el_bot_no_usa_un_descanso_guardado_absurdo():
    """1 dic (auditoría): con 07:00–01:00 guardado, el bot usa el rango de siempre (01:00–02:00) hasta que lo corrijan."""
    from bot import ritmo
    assert ritmo._rango_descanso(["07:00", "01:00"]) == ["01:00", "02:00"]
    assert ritmo._rango_descanso(["23:00", "01:00"]) == ["23:00", "01:00"]
    assert ritmo._rango_descanso("roto") == ["01:00", "02:00"]
