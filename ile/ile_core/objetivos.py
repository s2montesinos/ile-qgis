"""Objetivos de exploración: combinación con signo de las anomalías (z robusto) de varios índices del catálogo.

Cada objetivo del catálogo (sección «objetivos») lista sus componentes: para cada uno, los índices que lo pueden representar
(el primero que tenga el satélite) y el signo. La puntuación es la media de signo · z de los componentes disponibles, con un
filtro de mediana 3 × 3 (quita píxeles sueltos), y solo se calcula si hay al menos «minimo» componentes (con uno solo sería el
propio índice). La puntuación combinada es, en cada píxel, el objetivo más alto.

    z = (valor - mediana) / desviación robusta (1,4826 · MAD), en la zona: lo mismo que el estilo «Anomalías».

Es un mapa para mirar y validar, no una lista de blancos. Solo numpy (lo que trae QGIS).
"""
import warnings

import numpy as np

from . import salida


def disponibles(catalogo, ids_presentes, nivel="free"):
    """Objetivos del nivel que se pueden calcular con los índices presentes. Devuelve [(objetivo, [(id, signo)])] y la
    lista de los que no llegan al mínimo [(objetivo, [(id, signo)])]."""
    niveles = {"free": ("free",), "pro": ("free", "pro")}[nivel]
    ok, cortos = [], []
    for o in catalogo.get("objetivos", []):
        if o.get("nivel", "free") not in niveles:
            continue
        usados = []
        for comp in o["componentes"]:
            elegido = next((i for i in comp["ids"] if i in ids_presentes), None)
            if elegido:
                usados.append((elegido, float(comp.get("signo", 1))))
        (ok if len(usados) >= int(o.get("minimo", 2)) else cortos).append((o, usados))
    return ok, cortos


def z_robusto(x, mediana=None, sigma=None):
    """Anomalía robusta de un índice (NaN donde no hay dato). Si no se dan mediana y sigma, se calculan en el propio dato."""
    if mediana is None or sigma is None:
        mediana, sigma = salida.robustos(x)
    if sigma is None:
        return np.full(np.shape(x), np.nan, "float32")
    return ((np.asarray(x, "float64") - mediana) / sigma).astype("float32")


def mediana_3x3(a, filas_por_bloque=512):
    """Filtro de mediana 3 × 3 que ignora los NaN (los píxeles sin dato siguen sin dato). Por bloques de filas, para no
    multiplicar la memoria por 9 en zonas grandes."""
    a = np.asarray(a, "float32")
    alto, ancho = a.shape
    p = np.pad(a, 1, constant_values=np.nan)
    out = np.full(a.shape, np.nan, "float32")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)          # ventanas sin ningún dato
        for f0 in range(0, alto, filas_por_bloque):
            f1 = min(alto, f0 + filas_por_bloque)
            pila = np.stack([p[f0 + df:f1 + df, dc:dc + ancho] for df in range(3) for dc in range(3)])
            out[f0:f1] = np.nanmedian(pila, axis=0)
    out[~np.isfinite(a)] = np.nan
    return out


def puntuacion(z_por_id, usados, filtro=True):
    """Media de signo · z de los componentes (NaN si ninguno tiene dato en el píxel), con el filtro de mediana 3 × 3."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        p = np.nanmean(np.stack([s * z_por_id[i] for i, s in usados]), axis=0).astype("float32")
    return mediana_3x3(p) if filtro else p


def combinada(puntuaciones):
    """Objetivo más alto en cada píxel (NaN donde ninguno tiene dato)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmax(np.stack(list(puntuaciones)), axis=0).astype("float32")
