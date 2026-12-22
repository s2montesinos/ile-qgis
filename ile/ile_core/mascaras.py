"""Máscaras de cubierta: vegetación, agua y sombra/oscuridad. Devuelven True donde el píxel ES válido para geología."""
import warnings

import numpy as np

from . import sensores as S
from .indices import normalizado

# Umbrales por defecto (Sahel/zonas áridas). Ajustables desde la interfaz.
NDVI_MAX = 0.30      # por encima: vegetación que tapa la señal mineral
MNDWI_MAX = 0.0      # por encima: agua
ALBEDO_MIN = 0.03    # por debajo: sombra o píxel muy oscuro

# Bandas que usa cada máscara en cada sensor
BANDAS = {"sentinel2": {"verde": "B03", "rojo": "B04", "nir": "B08", "swir1": "B11"},
          "landsat_oli": {"verde": "B3", "rojo": "B4", "nir": "B5", "swir1": "B6"},
          "landsat_tm": {"verde": "B2", "rojo": "B3", "nir": "B4", "swir1": "B5"},
          "aster": {"verde": "B01", "rojo": "B02", "nir": "B3N", "swir1": "B04"}}


def necesarias(sensor, disponibles=None):
    """Bandas que pide la máscara de suelo desnudo (sin las que la escena no tenga, p. ej. el SWIR de ASTER después de 2008)."""
    return [b for b in BANDAS[sensor].values() if disponibles is None or b in disponibles]


def ndvi(datos, sensor):
    b = BANDAS[sensor]
    return normalizado(datos[b["nir"]], datos[b["rojo"]])


def mndwi(datos, sensor):
    """Agua: MNDWI (verde/SWIR1, Xu 2006); si no hay SWIR1 (ASTER desde 2008), NDWI verde/NIR (McFeeters 1996)."""
    b = BANDAS[sensor]
    if b["swir1"] in datos:
        return normalizado(datos[b["verde"]], datos[b["swir1"]])
    return normalizado(datos[b["verde"]], datos[b["nir"]])


def suelo_desnudo(datos, sensor, ndvi_max=NDVI_MAX, mndwi_max=MNDWI_MAX, albedo_min=ALBEDO_MIN):
    """Píxeles aptos para interpretar minerales: sin vegetación densa, sin agua y no en sombra."""
    valido = np.ones(next(iter(datos.values())).shape, dtype=bool)
    try:
        valido &= ~(ndvi(datos, sensor) > ndvi_max)
    except KeyError:
        pass
    try:
        valido &= ~(mndwi(datos, sensor) > mndwi_max)
    except KeyError:
        pass
    # Albedo solo con las bandas reflectivas (< 3 µm): el térmico de ASTER va en radiancia y lo falsearía
    reflectivas = [a for b, a in datos.items() if S.SENSORES[sensor]["bandas"].get(b, (0.0,))[0] < 3.0]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)   # píxeles sin ningún dato: NaN, se tratan como no válidos
        albedo = np.nanmean(np.stack(reflectivas), axis=0)
    valido &= ~(albedo < albedo_min)
    return valido
