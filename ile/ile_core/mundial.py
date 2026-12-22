"""Datos mundiales sin conexión: litología GLiM e indicios minerales del USGS (MRDS), construidos UNA vez en local desde sus
fuentes oficiales y consultados después por caja, sin internet. Lo usan ILE Free (descarga única opcional) e ILE Pro (los
lleva integrados en 40_DATOS\\mundial, hechos con 30_ILE_CORE\\datos_mundiales\\construir_datos_mundiales.py, que llama a
este módulo).

Fuentes oficiales (comprobadas el 06-11-2026; detalle en 10_ILE_FREE\\TANDA_FREE_0.11.md):
    MRDS_TRIM_URL  shapefile compacto del USGS (11 MB, 304.632 puntos): DEP_ID, SITE_NAME, DEV_STAT, URL y CODE_LIST (códigos
                   AU, CU, LI...: los mismos que da el WFS y que usa el filtro por materia prima). Lo usa ILE Free.
    MRDS_CSV_URL   CSV completo del USGS (25 MB). No trae code_list: las materias van por nombre (commod1-3: «Gold»). Es el
                   formato del mrds.npz que lleva ILE Pro.
    GLIM_URL       LiMW_GIS 2015.gdb.zip (1,1 GB), el enlace que da la página oficial de GLiM de la Universität Hamburg
                   («The original GIS data are downloadable using the link of CCGM.ORG»). Se lee DENTRO del zip (OpenFileGDB
                   admite /vsizip/): no hace falta descomprimirlo.

construir_mrds_codigos()  mrds-trim.zip  -> npz (materias = códigos del USGS)
construir_mrds_csv()      mrds-csv.zip   -> npz (materias = nombres; el formato de ILE Pro)
construir_glim()          .gdb (carpeta o el .zip tal cual) -> COG a 30″ en EPSG:4326 con paleta (clases 1..16 de
                          contexto.GLIM_CLASES; 0 = sin dato)
indicios()                indicios de un npz dentro de una caja, con el mismo formato que contexto.indicios_mrds()
glim_malla()              clase GLiM en cada píxel de una malla (geotransform, EPSG, forma), leída del COG
reparto()                 % de la superficie de cada clase GLiM en una malla de clases
descargar()               descarga con progreso, cancelación y comprobación del tamaño anunciado por el servidor

Solo GDAL y numpy (lo que trae QGIS).
"""
import csv
import io
import os
import urllib.request
import zipfile

import numpy as np
from osgeo import gdal, ogr

from . import contexto, lectura

MRDS_TRIM_URL = "https://mrdata.usgs.gov/mrds/mrds-trim.zip"
MRDS_CSV_URL = "https://mrdata.usgs.gov/mrds/mrds-csv.zip"
GLIM_URL = contexto.GLIM_URL
GLIM_PAGINA = "https://www.geo.uni-hamburg.de/en/geologie/forschung/aquatische-geochemie/glim.html"
MRDS_FICHA = "https://mrdata.usgs.gov/mrds/show-mrds.php?dep_id={}"       # patrón del campo URL del USGS (comprobado)
MRDS_REF = "U.S. Geological Survey (2005, sin actualizar desde 2011) Mineral Resources Data System (MRDS). Dominio público."
RES_GLIM = 1.0 / 120.0                                                    # 30″ (unos 1 km)


# ----------------------------------------------------------------------------------------------- descarga

def descargar(url, destino, progreso=None, cancelado=None, bloque=1 << 20, timeout=120):
    """Descarga url en destino (primero a destino.part; se renombra al terminar). Comprueba que llega el tamaño que anuncia
    el servidor. progreso(bytes_leidos, bytes_totales | None); cancelado() -> True corta la descarga (y borra el .part).
    Devuelve el tamaño en bytes."""
    progreso = progreso or (lambda *a: None)
    cancelado = cancelado or (lambda: False)
    os.makedirs(os.path.dirname(os.path.abspath(destino)), exist_ok=True)
    parcial = destino + ".part"
    req = urllib.request.Request(url, headers={"User-Agent": "ILE-QGIS"})
    leidos = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r, open(parcial, "wb") as f:
            total = r.headers.get("Content-Length")
            total = int(total) if total and total.isdigit() else None
            while True:
                if cancelado():
                    raise InterruptedError("Descarga cancelada.")
                trozo = r.read(bloque)
                if not trozo:
                    break
                f.write(trozo)
                leidos += len(trozo)
                progreso(leidos, total)
        if total is not None and leidos != total:
            raise OSError(f"Descarga incompleta de {url}: {leidos} de {total} bytes.")
    except BaseException:
        if os.path.exists(parcial):
            os.remove(parcial)
        raise
    if os.path.exists(destino):
        os.remove(destino)
    os.replace(parcial, destino)
    return leidos


# ----------------------------------------------------------------------------------------------- MRDS

def construir_mrds_codigos(zip_trim, destino_npz):
    """mrds-trim.zip (shapefile del USGS) -> npz con lon, lat, nombre, estado, materias (códigos separados por «, », como
    el WFS), id, url y materias_formato = 'codigos'. Devuelve el número de indicios."""
    ruta = zip_trim if zip_trim.startswith("/vsi") else f"/vsizip/{zip_trim}"
    ds = ogr.Open(ruta)
    if ds is None:
        raise OSError(f"No se puede abrir el MRDS compacto en {zip_trim}")
    capa = ds.GetLayer(0)
    defn = capa.GetLayerDefn()
    campos = {defn.GetFieldDefn(k).GetName().upper(): defn.GetFieldDefn(k).GetName() for k in range(defn.GetFieldCount())}
    faltan = {"DEP_ID", "SITE_NAME", "DEV_STAT", "CODE_LIST"} - set(campos)
    if faltan:
        raise ValueError(f"El shapefile del MRDS no tiene los campos {sorted(faltan)}: ¿es mrds-trim.zip?")
    lon, lat, nom, est, mat, ids, urls = [], [], [], [], [], [], []
    for f in capa:
        g = f.GetGeometryRef()
        if g is None:
            continue
        x, y = g.GetX(), g.GetY()
        if not (-180 <= x <= 180 and -90 <= y <= 90):
            continue
        txt = lambda c: (f.GetField(campos[c]) or "").strip() if c in campos else ""
        lon.append(x); lat.append(y); nom.append(txt("SITE_NAME")); est.append(txt("DEV_STAT"))
        mat.append(", ".join(c for c in txt("CODE_LIST").split() if c)); ids.append(txt("DEP_ID")); urls.append(txt("URL"))
    ds = None
    _guardar_npz(destino_npz, lon, lat, nom, est, mat, ids, urls=urls, formato="codigos")
    return len(lon)


def construir_mrds_csv(zip_csv, destino_npz, log=None):
    """mrds-csv.zip (CSV completo del USGS) -> npz con el formato que lleva ILE Pro (materias por nombre, de commod1-3,
    porque ese CSV no trae code_list). Devuelve el número de indicios. Es la lógica de construir_datos_mundiales.mrds()."""
    with zipfile.ZipFile(zip_csv) as z:
        nombre = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        texto = io.TextIOWrapper(z.open(nombre), encoding="utf-8", errors="replace")
        lector = csv.DictReader(texto)
        if log:
            log(f"campos MRDS: {lector.fieldnames[:40]}")
        lon, lat, nom, est, mat, ids = [], [], [], [], [], []
        for f in lector:
            try:
                x, y = float(f.get("longitude") or "nan"), float(f.get("latitude") or "nan")
            except ValueError:
                continue
            if not (-180 <= x <= 180 and -90 <= y <= 90):
                continue
            codigos = (f.get("code_list") or "").split()
            if not codigos:
                codigos = [c.strip() for k in ("commod1", "commod2", "commod3") for c in (f.get(k) or "").split(",") if c.strip()]
            lon.append(x); lat.append(y); nom.append((f.get("site_name") or "").strip())
            est.append((f.get("dev_stat") or "").strip()); mat.append(", ".join(dict.fromkeys(codigos)))
            ids.append((f.get("dep_id") or "").strip())
    _guardar_npz(destino_npz, lon, lat, nom, est, mat, ids)
    return len(lon)


def _guardar_npz(destino, lon, lat, nom, est, mat, ids, urls=None, formato=None):
    os.makedirs(os.path.dirname(os.path.abspath(destino)), exist_ok=True)
    arrays = dict(lon=np.array(lon, "float32"), lat=np.array(lat, "float32"), nombre=np.array(nom), estado=np.array(est),
                  materias=np.array(mat), id=np.array(ids))
    if urls is not None:
        arrays["url"] = np.array(urls)
    if formato:
        arrays["materias_formato"] = np.array(formato)
    np.savez_compressed(destino, **arrays)


_CACHE = {}


def _cargar(ruta_npz):
    clave = (os.path.abspath(ruta_npz), os.path.getmtime(ruta_npz))
    if clave not in _CACHE:
        with np.load(ruta_npz) as d:
            _CACHE.clear()
            _CACHE[clave] = {k: d[k] for k in d.files}
    return _CACHE[clave]


def formato_materias(ruta_npz):
    """'codigos' (AU, CU... como el WFS) o 'nombres' (Gold, Copper...: el npz de ILE Pro, hecho con el CSV)."""
    d = _cargar(ruta_npz)
    return str(d["materias_formato"]) if "materias_formato" in d else "nombres"


def indicios(ruta_npz, bbox_lonlat):
    """Indicios del npz dentro de la caja (oeste, sur, este, norte), con el formato de contexto.indicios_mrds():
    [{id, nombre, estado (en español), materias, lon, lat, url}]. Sin conexión."""
    d = _cargar(ruta_npz)
    o, s, e, n = bbox_lonlat
    m = (d["lon"] >= o) & (d["lon"] <= e) & (d["lat"] >= s) & (d["lat"] <= n)
    out = []
    for i in np.where(m)[0]:
        estado = str(d["estado"][i])
        dep = str(d["id"][i])
        url = str(d["url"][i]) if "url" in d else (MRDS_FICHA.format(dep) if dep else "")
        out.append({"id": dep, "nombre": str(d["nombre"][i]), "estado": contexto.ESTADO_MRDS.get(estado, estado),
                    "materias": str(d["materias"][i]), "lon": float(d["lon"][i]), "lat": float(d["lat"][i]), "url": url})
    return out


# ----------------------------------------------------------------------------------------------- GLiM

def ruta_gdb(ruta):
    """Ruta GDAL de la .gdb de GLiM: la carpeta tal cual o el .zip oficial leído por dentro (/vsizip/)."""
    if ruta.lower().endswith(".zip"):
        return f"/vsizip/{ruta}"
    return ruta


def construir_glim(origen, destino_tif, progreso=None, cancelado=None):
    """GLiM (carpeta LiMW_GIS 2015.gdb o el .zip oficial) -> COG a 30″ en EPSG:4326, Byte con las 16 clases (1..16 en el
    orden de contexto.GLIM_CLASES, 0 = sin dato), paleta y nombres de clase. Es la lógica de construir_datos_mundiales.glim():
    se rasteriza en la proyección de GLiM (Eckert IV, igual área) a 1 km y se pasa a 30″ por vecino más próximo.
    progreso(0-100, texto); cancelado() -> True corta (se borran los temporales). Devuelve destino_tif."""
    progreso = progreso or (lambda *a: None)
    cancelado = cancelado or (lambda: False)
    gdal.UseExceptions()
    gdal.SetConfigOption("OGR_ORGANIZE_POLYGONS", "SKIP")
    fuente = ruta_gdb(origen)
    ds = ogr.Open(fuente)
    if ds is None:
        raise OSError(f"No se puede abrir GLiM en {origen}")
    capa = ds.GetLayer(0)
    srs = capa.GetSpatialRef()
    x0, x1, y0, y1 = capa.GetExtent()
    nombre_capa = capa.GetName()
    ds = None
    caso = " ".join(f"WHEN '{k}' THEN {i}" for i, k in enumerate(contexto.GLIM_CLASES, 1))
    sql = f'SELECT CASE xx {caso} ELSE 0 END AS codigo, Shape FROM "{nombre_capa}"'
    carpeta = os.path.dirname(os.path.abspath(destino_tif))
    os.makedirs(carpeta, exist_ok=True)
    eck = os.path.join(carpeta, "glim_eck4_1km_tmp.tif")
    tmp = os.path.join(carpeta, "glim_30s_tmp.tif")

    def avisa(inicio, ancho, texto):
        def cb(pct, _msg, _data):
            progreso(inicio + ancho * pct, texto)
            return 0 if cancelado() else 1
        return cb
    try:
        gdal.Rasterize(eck, fuente, format="GTiff", outputType=gdal.GDT_Byte, xRes=1000, yRes=1000,
                       outputBounds=(x0, y0, x1, y1), outputSRS=srs.ExportToWkt(), SQLStatement=sql, SQLDialect="SQLITE",
                       attribute="codigo", noData=0, initValues=0,
                       creationOptions=["TILED=YES", "COMPRESS=DEFLATE", "BIGTIFF=YES"],
                       callback=avisa(0, 80, "Rasterizando GLiM (1,2 millones de polígonos) a 1 km"))
        if cancelado():
            raise InterruptedError("Cancelado.")
        gdal.Warp(tmp, eck, dstSRS="EPSG:4326", xRes=RES_GLIM, yRes=RES_GLIM, outputBounds=(-180, -90, 180, 90),
                  resampleAlg="near", srcNodata=0, dstNodata=0, creationOptions=["TILED=YES", "COMPRESS=DEFLATE", "BIGTIFF=YES"],
                  callback=avisa(80, 10, "GLiM a 30″ en EPSG:4326"))
        paleta = gdal.ColorTable()
        for i, (k, (nombre, color)) in enumerate(contexto.GLIM_CLASES.items(), 1):
            paleta.SetColorEntry(i, tuple(int(color[j:j + 2], 16) for j in (1, 3, 5)) + (255,))
        d = gdal.Open(tmp, gdal.GA_Update)
        d.GetRasterBand(1).SetRasterColorTable(paleta)
        d.GetRasterBand(1).SetMetadata({str(i): n for i, (n, _) in enumerate(contexto.GLIM_CLASES.values(), 1)})
        d = None
        if os.path.exists(destino_tif):
            os.remove(destino_tif)
        gdal.Translate(destino_tif, tmp, format="COG",
                       creationOptions=["COMPRESS=DEFLATE", "RESAMPLING=MODE", "OVERVIEWS=AUTO", "BIGTIFF=IF_SAFER"],
                       callback=avisa(90, 10, "Niveles de detalle (COG)"))
    finally:
        for f in (tmp, eck):
            if os.path.exists(f):
                os.remove(f)
    return destino_tif


def glim_malla(ruta_tif, gt, epsg, forma):
    """Clase GLiM (1..16; 0 = sin dato) en cada píxel de una malla, desde el COG a 30″ (vecino más próximo). Sin conexión."""
    alto, ancho = forma
    ds = gdal.Warp("", ruta_tif, format="MEM", dstSRS=lectura._srs(epsg).ExportToWkt(),
                   outputBounds=(gt[0], gt[3] + alto * gt[5], gt[0] + ancho * gt[1], gt[3]), width=ancho, height=alto,
                   resampleAlg="near", srcNodata=0, dstNodata=0)
    a = ds.GetRasterBand(1).ReadAsArray()
    ds = None
    return a


def reparto(clases, valido=None):
    """{nombre de la clase: % de la superficie} de una malla de clases GLiM (solo los píxeles válidos y con clase)."""
    c = np.asarray(clases)
    if valido is not None:
        c = c[np.asarray(valido, bool)]
    cuenta = np.bincount(c.ravel().astype("int64"), minlength=17)[1:17]
    total = max(int(cuenta.sum()), 1)
    nombres = [n for n, _ in contexto.GLIM_CLASES.values()]
    return dict(sorted(((nombres[i], round(100 * int(k) / total, 1)) for i, k in enumerate(cuenta) if k),
                       key=lambda kv: -kv[1]))


def clases_glim():
    """[(valor, nombre, color)] de las 16 clases en el orden del COG (para el estilo y la validación por clases)."""
    return [(i, n, c) for i, (n, c) in enumerate(contexto.GLIM_CLASES.values(), 1)]
