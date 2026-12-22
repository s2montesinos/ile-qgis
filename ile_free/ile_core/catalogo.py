"""Carga del catálogo de índices (catalogo_ile.json) y filtrado por sensor y nivel."""
import json
import os

RUTA_POR_DEFECTO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "catalogo_ile.json")

NIVELES = {"free": ("free",), "pro": ("free", "pro")}


def cargar(ruta=None):
    with open(ruta or RUTA_POR_DEFECTO, encoding="utf-8") as f:
        return json.load(f)


def indices(catalogo, sensor, nivel="free"):
    """Índices (cocientes) disponibles para un sensor y nivel de licencia."""
    return [i for i in catalogo["indices"] if sensor in i["expresion"] and i["nivel"] in NIVELES[nivel]]


def acps(catalogo, sensor, nivel="free"):
    """Componentes principales dirigidas (Crósta) disponibles para un sensor y nivel."""
    return [a for a in catalogo.get("acp", []) if sensor in a["bandas"] and a["nivel"] in NIVELES[nivel]]


def rgbs(catalogo, sensor, nivel="free"):
    return [r for r in catalogo["rgb"] if sensor in r and r["nivel"] in NIVELES[nivel]]


def por_id(catalogo, ident):
    for i in catalogo["indices"] + catalogo.get("acp", []) + catalogo["rgb"]:
        if i["id"] == ident:
            return i
    raise KeyError(ident)
