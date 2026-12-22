"""Escritura de resultados (GeoTIFF float32 con nodata y metadatos de trazabilidad)."""
import json

import numpy as np
from osgeo import gdal

NODATA = -9999.0


def escribir(ruta, array, gt, wkt, descripcion="", metadatos=None):
    """GeoTIFF comprimido y teselado; NaN -> NODATA. Guarda en los metadatos qué se calculó y con qué versión."""
    from . import __version__
    alto, ancho = array.shape
    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(ruta, ancho, alto, 1, gdal.GDT_Float32,
                    options=["COMPRESS=DEFLATE", "PREDICTOR=3", "TILED=YES", "BIGTIFF=IF_SAFER"])
    ds.SetGeoTransform(gt)
    ds.SetProjection(wkt)
    b = ds.GetRasterBand(1)
    a = np.where(np.isfinite(array), array, NODATA).astype("float32")
    b.WriteArray(a)
    b.SetNoDataValue(NODATA)
    b.SetDescription(descripcion)
    meta = {"ILE_CORE_VERSION": __version__}
    for k, v in (metadatos or {}).items():
        meta[k] = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    ds.SetMetadata(meta)
    if np.isfinite(array).any():  # GDAL falla al calcular estadísticas de un ráster sin datos
        b.ComputeStatistics(False)
    ds.FlushCache()
    ds = None
    return ruta


def escribir_multibanda(ruta, arrays, gt, wkt, descripcion, nombres_bandas, metadatos=None):
    """GeoTIFF de varias bandas (composiciones RGB)."""
    from . import __version__
    alto, ancho = arrays[0].shape
    ds = gdal.GetDriverByName("GTiff").Create(ruta, ancho, alto, len(arrays), gdal.GDT_Float32,
                                              options=["COMPRESS=DEFLATE", "PREDICTOR=3", "TILED=YES", "INTERLEAVE=BAND"])
    ds.SetGeoTransform(gt)
    ds.SetProjection(wkt)
    for i, (a, n) in enumerate(zip(arrays, nombres_bandas), 1):
        b = ds.GetRasterBand(i)
        b.WriteArray(np.where(np.isfinite(a), a, NODATA).astype("float32"))
        b.SetNoDataValue(NODATA)
        b.SetDescription(str(n))
    meta = {"ILE_CORE_VERSION": __version__, "descripcion": descripcion}
    for k, v in (metadatos or {}).items():
        meta[k] = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    ds.SetMetadata(meta)
    ds.FlushCache()
    ds = None
    return ruta


def percentiles(array, bajo=2, alto=98):
    """Tramo de visualización derivado del propio dato (nada de rangos fijos en el estilo)."""
    v = array[np.isfinite(array)]
    if v.size == 0:
        return None, None
    return float(np.percentile(v, bajo)), float(np.percentile(v, alto))


def robustos(array):
    """Mediana y desviación robusta (1,4826 · MAD) del dato: base del estilo de anomalías (z robusto), que no se deja
    arrastrar por los propios valores anómalos como la media y la desviación típica."""
    v = array[np.isfinite(array)]
    if v.size == 0:
        return None, None
    med = float(np.median(v))
    sigma = 1.4826 * float(np.median(np.abs(v - med)))
    if sigma <= 0:                                   # dato casi constante: se usa la desviación típica
        sigma = float(np.std(v))
    return med, (sigma if sigma > 0 else None)
