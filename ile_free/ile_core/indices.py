"""Evaluación segura de las expresiones de índices del catálogo.

Las expresiones usan la numeración de la tabla ILE_Resumen.xlsx: "11/12", "(4+6)/5", "12/8 + 3/4", "(11*11)/(10*12)".
Los números se traducen a bandas del sensor (p. ej. "8A" -> B8A en Sentinel-2, "3N" -> B3N en ASTER). Solo se admiten números, + - * / y paréntesis:
nada de eval libre.
"""
import ast
import re

import numpy as np

from . import sensores as S

_TOKEN = re.compile(r"8A|3N|\d+")  # 8A = B8A de Sentinel-2; 3N = banda 3 nadir de ASTER
_PERMITIDOS = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.Name, ast.Load)


def bandas_de(expresion, sensor):
    """Bandas (nombres internos) que usa una expresión."""
    num = S.NUMERACION[sensor]
    out = []
    for t in _TOKEN.findall(expresion):
        if t not in num:
            raise KeyError(f"La banda '{t}' de '{expresion}' no existe en {sensor}")
        if num[t] not in out:
            out.append(num[t])
    return out


def compilar(expresion, sensor):
    """Traduce la expresión a un árbol AST seguro con nombres de banda. Devuelve (código, bandas)."""
    num = S.NUMERACION[sensor]
    texto = _TOKEN.sub(lambda m: num[m.group(0)], expresion.replace(" ", ""))
    arbol = ast.parse(texto, mode="eval")
    for nodo in ast.walk(arbol):
        if not isinstance(nodo, _PERMITIDOS):
            raise ValueError(f"Expresión no permitida: '{expresion}' ({type(nodo).__name__})")
    return compile(arbol, "<indice>", "eval"), bandas_de(expresion, sensor)


def evaluar(expresion, sensor, datos):
    """Calcula el índice sobre un dict banda -> array (reflectancia). Divisiones por cero -> NaN."""
    codigo, bandas = compilar(expresion, sensor)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = eval(codigo, {"__builtins__": {}}, {b: datos[b].astype("float32") for b in bandas})
    r = np.asarray(r, dtype="float32")
    r[~np.isfinite(r)] = np.nan
    return r


def normalizado(a, b):
    """(a - b) / (a + b) con NaN donde no se puede."""
    with np.errstate(divide="ignore", invalid="ignore"):
        r = (a - b) / (a + b)
    r[~np.isfinite(r)] = np.nan
    return r.astype("float32")
