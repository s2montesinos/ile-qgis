"""Emisividad de superficie de ASTER (AST_05 v004, LP DAAC) en lugar de la radiancia L1T para las bandas térmicas 10-14.

Por qué: los índices térmicos (cuarzo QI, sílice, carbonatos CI, máficas MI; Ninomiya y Fu, 2002-2005) se definieron
sobre emisividad. Con radiancia en el sensor también se calculan (son cocientes), pero la temperatura y la atmósfera
entran en ellos; la emisividad AST_05 ya las ha separado (algoritmo TES, Gillespie et al., 1998).

Cómo: cada escena L1T de Planetary Computer (AST_L1T_003<sello>_...) tiene su gránulo AST_05 con el MISMO sello de
14 cifras (fecha y hora de adquisición; comprobado en Goldfield). Se busca en el CMR de la NASA (sin cuenta), y sus
cinco GeoTIFF (_SRE_TIR_B10.tif … _B14.tif, UInt16, emisividad × 1000, 0 = sin dato, unos 1,2 MB cada uno) se descargan
con un token de NASA Earthdata (la descarga sí exige cuenta) a una carpeta de caché: la segunda vez no se pide nada.

Todo o nada: si a alguna de las escenas elegidas le falta su AST_05 (o falla la descarga), se deja la radiancia en
TODAS, para no mezclar en la mediana fechas en emisividad con fechas en radiancia.

Uso:
    token = pedir_token(usuario, clave)                 # o un token ya obtenido (no se imprime nunca)
    termico, motivo, detalle = sustituir_termico(escenas, carpeta_cache, token)
    motor.calcular(..., termico=termico)                # termico = None si se queda la radiancia (motivo dice por qué)
"""
import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

CMR = "https://cmr.earthdata.nasa.gov/search/granules.json"
URS = "https://urs.earthdata.nasa.gov/api/users/find_or_create_token"
BANDAS = ("B10", "B11", "B12", "B13", "B14")
ESCALA = 0.001                         # emisividad = DN × 0,001 (0 = sin dato, el mismo nodata que lee lectura.leer)
AGENTE = "ILE-ile_core"
FUENTE = "emisividad de superficie ASTER AST_05 v004 (NASA LP DAAC, algoritmo TES)"
REFERENCIA = ("Gillespie A., Rokugawa S., Matsunaga T., Cothern J.S., Hook S., Kahle A.B. (1998) A temperature and "
              "emissivity separation algorithm for ASTER images. IEEE Trans. Geosci. Remote Sens. 36(4), 1113-1126. "
              "Datos: NASA/METI/AIST/Japan Spacesystems and U.S./Japan ASTER Science Team, AST_05 v004, NASA LP DAAC.")


class SinCuenta(PermissionError):
    """La NASA no acepta la cuenta o el token (o no se ha dado ninguno)."""


def sello(id_l1t):
    """Las 14 cifras de fecha y hora de una escena L1T (AST_L1T_003MMDDAAAAhhmmss_...), o None."""
    m = re.search(r"AST_L1T_003(\d{14})", id_l1t or "")
    return m.group(1) if m else None


def _json(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": AGENTE})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def buscar(id_l1t, timeout=60):
    """Gránulo AST_05 de una escena L1T: {"granulo": nombre, "urls": {"B10": url, ...}} o None si no hay."""
    s = sello(id_l1t)
    if not s:
        return None
    q = urllib.parse.urlencode({"short_name": "AST_05", "version": "004", "page_size": 5,
                                "readable_granule_name": f"AST_05_004{s}*",
                                "options[readable_granule_name][pattern]": "true"})
    for e in _json(f"{CMR}?{q}", timeout).get("feed", {}).get("entry", []):
        urls = {}
        for l in e.get("links", []):
            m = re.search(r"_SRE_TIR_(B1[0-4])\.tif$", l.get("href", ""))
            if m and l["href"].startswith("https://"):
                urls[m.group(1)] = l["href"]
        if all(b in urls for b in BANDAS):
            return {"granulo": e.get("title", ""), "urls": urls}
    return None


def pedir_token(usuario, clave, timeout=60):
    """Token de NASA Earthdata con usuario y contraseña (la API devuelve el vigente o crea uno; duran 60 días)."""
    auth = base64.b64encode(f"{usuario}:{clave}".encode()).decode()
    req = urllib.request.Request(URS, method="POST", headers={"Authorization": f"Basic {auth}", "User-Agent": AGENTE})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)["access_token"]
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise SinCuenta("NASA Earthdata no acepta ese usuario y contraseña (si la cuenta es nueva, confirma antes el "
                            "correo de alta de la NASA).") from None
        raise


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def descargar(url, carpeta, token, timeout=120):
    """Descarga un fichero protegido de LP DAAC a la caché (lo ya descargado se reutiliza). La redirección final (URL
    firmada de S3) se sigue SIN la cabecera de autorización."""
    os.makedirs(carpeta, exist_ok=True)
    destino = os.path.join(carpeta, os.path.basename(urllib.parse.urlparse(url).path))
    if os.path.exists(destino) and os.path.getsize(destino) > 0:
        return destino
    if not token:
        raise SinCuenta("hace falta una cuenta de NASA Earthdata para descargar la emisividad AST_05")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "User-Agent": AGENTE})
    try:
        resp = urllib.request.build_opener(_SinRedireccion).open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise SinCuenta(f"NASA Earthdata no autoriza la descarga (HTTP {e.code}): revisa la cuenta o el token.") from None
        if e.code not in (301, 302, 303, 307, 308):
            raise
        resp = urllib.request.urlopen(urllib.request.Request(e.headers["Location"], headers={"User-Agent": AGENTE}),
                                      timeout=timeout)
    tmp = destino + ".parcial"
    with resp, open(tmp, "wb") as f:
        while True:
            bloque = resp.read(1 << 20)
            if not bloque:
                break
            f.write(bloque)
    os.replace(tmp, destino)
    return destino


def sustituir_termico(escenas, carpeta, token, timeout=120):
    """Cambia las bandas 10-14 de las escenas ASTER por su emisividad AST_05 (todas o ninguna).

    Devuelve (termico, motivo, detalle):
      termico  {"fuente", "referencia", "granulos"} para motor.calcular(termico=…), o None si se queda la radiancia;
      motivo   None si se cambió; si no, "sin_termico" (ninguna escena ASTER con térmico), "catalogo" (no se pudo
               consultar el CMR), "sin_granulo" (a una escena le falta su AST_05), "cuenta" (la NASA no acepta la cuenta o
               el token) o "descarga" (falló la descarga);
      detalle  texto del error o id de la escena (para el mensaje, que escribe quien llama en su idioma).
    Las escenas solo se tocan si están todas: si algo falla, quedan como estaban."""
    aster = [e for e in escenas if e.sensor == "aster" and any(b in e.bandas for b in BANDAS)]
    if not aster:
        return None, "sin_termico", ""
    encontrados = []
    for e in aster:
        try:
            g = buscar(e.id, timeout=timeout)
        except (OSError, ValueError) as err:
            return None, "catalogo", str(err)
        if g is None:
            return None, "sin_granulo", e.id
        encontrados.append((e, g))
    nuevas = []
    try:
        for e, g in encontrados:
            nuevas.append({b: (descargar(g["urls"][b], carpeta, token, timeout), ESCALA, 0.0) for b in BANDAS})
    except SinCuenta as err:
        return None, "cuenta", str(err)
    except (OSError, ValueError) as err:
        return None, "descarga", str(err)
    for (e, g), bandas in zip(encontrados, nuevas):
        e.bandas.update(bandas)
    return {"fuente": FUENTE, "referencia": REFERENCIA, "granulos": [g["granulo"] for _, g in encontrados]}, None, ""
