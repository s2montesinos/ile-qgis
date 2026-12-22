"""Validación de un índice con puntos conocidos (indicios, labores, muestras con ley): ¿caen en valores altos más de lo
que caerían al azar?

    auc_frente_fondo   AUC de los puntos frente a todos los píxeles válidos de la zona (0,5 = azar; 1 = siempre en lo más
                       alto; < 0,5 = caen en valores BAJOS) y p por permutación (mismo número de píxeles al azar).
    spearman           correlación de rangos entre el índice y un valor medido en los puntos (ley, ppm), p por permutación.
    intervalo_auc      intervalo de confianza del 95 % del AUC por remuestreo (bootstrap) de los puntos.
    por_bloques        lo mismo pero remuestreando BLOQUES del terreno (~1 km), no puntos: los puntos conocidos suelen ir
                       agrupados (un campo de pegmatitas, un distrito) y no son independientes; el intervalo por bloques es
                       el honesto. Además, en cuántos bloques se cumple la relación por separado (consistencia espacial).
    curva_exito        curva de tasa de éxito (success-rate curve): el área ordenada de mayor a menor valor del índice
                       frente a la fracción de puntos conocidos que deja dentro. Su área bajo la curva es el mismo AUC; da
                       además cuánto se captura en el 10 o el 20 % más alto del área, que es lo que decide en campo.
    veredicto          frase para el usuario.

Solo numpy: lo usan el plugin (QGIS) y ILE Pro. Los puntos que caen en el mismo píxel cuentan una vez (no son independientes).
"""
import numpy as np

PERMUTACIONES = 999
MAX_FONDO = 200_000


def _auc(valores, fondo_ordenado):
    """Probabilidad de que un punto supere a un píxel del fondo (empates a la mitad)."""
    menor = np.searchsorted(fondo_ordenado, valores, side="left")
    menor_igual = np.searchsorted(fondo_ordenado, valores, side="right")
    return float(np.mean((menor + menor_igual) / 2.0) / fondo_ordenado.size)


def auc_frente_fondo(valores_puntos, fondo, permutaciones=PERMUTACIONES, semilla=0):
    """valores_puntos: el índice en los puntos (NaN se descartan); fondo: todos los valores válidos de la zona.

    Devuelve {n, auc, percentil_medio, p_altos, p_bajos}: p_altos contrasta «caen en valores altos», p_bajos lo contrario.
    """
    v = np.asarray(valores_puntos, dtype="float64")
    v = v[np.isfinite(v)]
    f = np.asarray(fondo, dtype="float64").ravel()
    f = f[np.isfinite(f)]
    rng = np.random.default_rng(semilla)
    if f.size > MAX_FONDO:
        f = rng.choice(f, MAX_FONDO, replace=False)
    if v.size == 0 or f.size < 10:
        return {"n": int(v.size), "auc": None, "percentil_medio": None, "p_altos": None, "p_bajos": None}
    fo = np.sort(f)
    auc = _auc(v, fo)
    azar = np.array([_auc(rng.choice(f, v.size, replace=False), fo) for _ in range(permutaciones)])
    return {"n": int(v.size), "auc": auc, "percentil_medio": 100.0 * auc,
            "p_altos": float((np.sum(azar >= auc) + 1) / (permutaciones + 1)),
            "p_bajos": float((np.sum(azar <= auc) + 1) / (permutaciones + 1))}


def intervalo_auc(valores_puntos, fondo, n=1000, semilla=0, nivel=0.95):
    """Intervalo de confianza del AUC remuestreando los puntos (con reposición). Devuelve (inferior, superior) o None."""
    v = np.asarray(valores_puntos, dtype="float64")
    v = v[np.isfinite(v)]
    f = np.asarray(fondo, dtype="float64").ravel()
    f = f[np.isfinite(f)]
    if v.size < 5 or f.size < 10:
        return None
    rng = np.random.default_rng(semilla)
    if f.size > MAX_FONDO:
        f = rng.choice(f, MAX_FONDO, replace=False)
    fo = np.sort(f)
    a = np.array([_auc(rng.choice(v, v.size, replace=True), fo) for _ in range(n)])
    q = (1 - nivel) / 2
    return float(np.quantile(a, q)), float(np.quantile(a, 1 - q))


def por_bloques(raster, filas, cols, tam_bloque_px, n=1000, semilla=0, nivel=0.95, minimo_puntos=3):
    """Validación espacial por bloques cuadrados de tam_bloque_px píxeles.

    - Intervalo por bloques: se remuestrean los BLOQUES con puntos (con reposición) y se calcula el AUC de todos sus puntos
      frente al fondo de la escena: tiene en cuenta que los puntos vecinos no son independientes.
    - Consistencia: AUC de los puntos de cada bloque (con al menos «minimo_puntos») frente al fondo de SU bloque; cuántos
      bloques salen por encima de 0,5. Si la relación solo existe en un rincón, se ve aquí.
    Devuelve {bloques, ic: (inf, sup) | None, auc_bloques: [...], a_favor, evaluables} o None si hay menos de 3 bloques."""
    a = np.asarray(raster, dtype="float64")
    f = np.asarray(filas, dtype=int)
    c = np.asarray(cols, dtype=int)
    ok = (f >= 0) & (f < a.shape[0]) & (c >= 0) & (c < a.shape[1])
    f, c = f[ok], c[ok]
    v = a[f, c]
    bueno = np.isfinite(v)
    f, c, v = f[bueno], c[bueno], v[bueno]
    tam = max(1, int(tam_bloque_px))
    ids = (f // tam) * (a.shape[1] // tam + 1) + (c // tam)
    unicos = np.unique(ids)
    if unicos.size < 3:
        return None
    rng = np.random.default_rng(semilla)
    fondo = a[np.isfinite(a)]
    if fondo.size > MAX_FONDO:
        fondo = rng.choice(fondo, MAX_FONDO, replace=False)
    fo = np.sort(fondo)
    por_id = {u: v[ids == u] for u in unicos}
    muestras = []
    for _ in range(n):
        elegidos = rng.choice(unicos, unicos.size, replace=True)
        muestras.append(_auc(np.concatenate([por_id[u] for u in elegidos]), fo))
    q = (1 - nivel) / 2
    ic = (float(np.quantile(muestras, q)), float(np.quantile(muestras, 1 - q)))
    # Consistencia: cada bloque frente a su propio fondo
    auc_b = []
    for u in unicos:
        vb = por_id[u]
        if vb.size < minimo_puntos:
            continue
        bf, bc = divmod(int(u), a.shape[1] // tam + 1)
        trozo = a[bf * tam:(bf + 1) * tam, bc * tam:(bc + 1) * tam]
        tf = trozo[np.isfinite(trozo)]
        if tf.size >= 10:
            auc_b.append(_auc(vb, np.sort(tf)))
    return {"bloques": int(unicos.size), "ic": ic, "auc_bloques": auc_b,
            "a_favor": int(sum(x > 0.5 for x in auc_b)), "evaluables": len(auc_b)}


MARCAS_AREA = (5, 10, 20)            # % del área más alta en los que se da cuánto se captura
MARCAS_CAPTURA = (50, 80)            # % de puntos para los que se da cuánta área hace falta
MAX_PASOS_CURVA = 500


def curva_exito(valores_puntos, fondo, semilla=0):
    """Curva de tasa de éxito: se ordena el área de mayor a menor valor y, para cada fracción del área, qué fracción de los
    puntos conocidos queda dentro. Para cada punto, «area_punto» es la fracción del fondo con valor mayor que el suyo (los
    empates cuentan la mitad, como en el AUC); la curva es la distribución acumulada de esas áreas. Su área bajo la curva es
    exactamente 1 − media(area_punto) = el AUC de auc_frente_fondo (con el mismo fondo y la misma semilla).

    Devuelve None si no hay puntos o fondo, o {n, auc, area: [...], capturados: [...] (escalones, 0-1),
    capturados_en: {5: f, 10: f, 20: f} (fracción de puntos en ese % del área más alta),
    area_para: {50: f, 80: f} (fracción del área que hace falta para capturar ese % de puntos)}."""
    v = np.asarray(valores_puntos, dtype="float64")
    v = v[np.isfinite(v)]
    f = np.asarray(fondo, dtype="float64").ravel()
    f = f[np.isfinite(f)]
    if v.size == 0 or f.size < 10:
        return None
    rng = np.random.default_rng(semilla)
    if f.size > MAX_FONDO:                       # el mismo submuestreo que auc_frente_fondo (primera extracción, misma semilla)
        f = rng.choice(f, MAX_FONDO, replace=False)
    fo = np.sort(f)
    debajo = (np.searchsorted(fo, v, side="left") + np.searchsorted(fo, v, side="right")) / 2.0 / fo.size
    area_punto = np.sort(1.0 - debajo)
    n = area_punto.size
    if n <= MAX_PASOS_CURVA:                     # escalones exactos: (0,0), (a1, 1/n), ..., (1, 1)
        x = np.concatenate([[0.0], np.repeat(area_punto, 2), [1.0]])
        y = np.concatenate([[0.0, 0.0], np.repeat(np.arange(1, n + 1) / n, 2)])[:x.size]
    else:                                        # muchos puntos: rejilla fija
        x = np.linspace(0.0, 1.0, MAX_PASOS_CURVA + 1)
        y = np.searchsorted(area_punto, x, side="right") / n
    return {"n": int(n), "auc": float(1.0 - area_punto.mean()),
            "area": [round(float(a), 5) for a in x], "capturados": [round(float(c), 5) for c in y],
            "capturados_en": {m: float(np.mean(area_punto <= m / 100.0)) for m in MARCAS_AREA},
            "area_para": {m: float(area_punto[max(0, int(np.ceil(m / 100.0 * n)) - 1)]) for m in MARCAS_CAPTURA}}


def _rangos(x):
    orden = np.argsort(x, kind="mergesort")
    r = np.empty(x.size, dtype="float64")
    r[orden] = np.arange(x.size)
    # empates: rango medio
    _, inv, cuenta = np.unique(x, return_inverse=True, return_counts=True)
    suma = np.bincount(inv, weights=r)
    return (suma / cuenta)[inv]


def spearman(indice, medido, permutaciones=PERMUTACIONES, semilla=0):
    """Correlación de rangos entre el índice y un valor medido en los mismos puntos. Devuelve {n, rho, p}."""
    a, b = np.asarray(indice, dtype="float64"), np.asarray(medido, dtype="float64")
    ok = np.isfinite(a) & np.isfinite(b)
    a, b = a[ok], b[ok]
    if a.size < 5:
        return {"n": int(a.size), "rho": None, "p": None}
    ra, rb = _rangos(a), _rangos(b)
    rho = float(np.corrcoef(ra, rb)[0, 1])
    rng = np.random.default_rng(semilla)
    azar = np.array([np.corrcoef(ra, rng.permutation(rb))[0, 1] for _ in range(permutaciones)])
    p = float((np.sum(np.abs(azar) >= abs(rho)) + 1) / (permutaciones + 1))
    return {"n": int(a.size), "rho": rho, "p": p}


def concentracion_por_clase(valores_puntos, clases_raster, nombres, minimo_puntos=3):
    """Capa categórica (p. ej. geomorfología): en qué clases caen los puntos más (o menos) de lo que ocupan en la zona.

    Devuelve una frase con las clases sobre y subrepresentadas (razón = % de puntos / % de superficie).
    """
    v = np.asarray(valores_puntos, dtype="float64")
    v = v[np.isfinite(v)].astype(int)
    a = np.asarray(clases_raster, dtype="float64")
    a = a[np.isfinite(a)].astype(int)
    if v.size == 0 or a.size == 0:
        return "sin puntos con dato"
    partes = []
    for c, nombre in sorted(nombres.items()):
        sup = np.mean(a == c)
        pts = np.mean(v == c)
        n = int(np.sum(v == c))
        if sup > 0 and n >= minimo_puntos and pts / sup >= 1.5:
            partes.append(f"{nombre} ×{pts / sup:.1f} ({n} puntos en el {100 * sup:.0f} % de la zona)")
    pocos = [nombres[c] for c in sorted(nombres) if np.mean(a == c) >= 0.15 and np.mean(v == c) / np.mean(a == c) <= 0.5]
    texto = ("los puntos se concentran en: " + "; ".join(partes)) if partes else "sin concentración clara en ninguna forma"
    if pocos:
        texto += f"; escasean en: {', '.join(pocos)}"
    if v.size < 15:
        texto += f"; solo {v.size} puntos: orientativo"
    return texto


def explicado_por_relieve(auc_indice, auc_control, tolerancia=0.9):
    """True si un control (elevación, pendiente...) separa los puntos casi tan bien como el índice (>= 90 % de su
    separación respecto al azar): entonces el índice puede estar midiendo el relieve y no la mineralogía."""
    if auc_indice is None or auc_control is None:
        return False
    return abs(auc_control - 0.5) >= tolerancia * abs(auc_indice - 0.5)


def veredicto(res_auc, res_rho=None, alfa=0.05, control=False, ic=None, bloques=None):
    """Lectura en una frase (sin exagerar: un AUC de 0,6 es una tendencia, no un detector). Con el intervalo por bloques, si
    cruza 0,5 se dice: la relación no es robusta a la agrupación espacial de los puntos."""
    partes = []
    auc = res_auc.get("auc")
    if auc is None:
        partes.append("sin puntos con dato")
    elif res_auc["p_altos"] < alfa:
        fuerza = "fuerte" if auc >= 0.8 else "clara" if auc >= 0.7 else "débil"
        partes.append(f"los puntos caen en valores ALTOS (relación {fuerza}, AUC {auc:.2f})")
    elif res_auc["p_bajos"] < alfa:
        partes.append(f"los puntos caen en valores BAJOS (relación inversa, AUC {auc:.2f})"
                      + ("" if control else ": mirar el índice al revés"))
    else:
        partes.append(f"no se distingue del azar (AUC {auc:.2f})")
    if ic:
        partes.append(f"IC 95 % {ic[0]:.2f}-{ic[1]:.2f}")
    if bloques and bloques.get("ic"):
        bi, bs = bloques["ic"]
        robusto = (bi > 0.5) or (bs < 0.5)
        txt = f"por bloques {bi:.2f}-{bs:.2f}"
        if bloques["evaluables"]:
            txt += f", a favor en {bloques['a_favor']} de {bloques['evaluables']} bloques"
        partes.append(txt + ("" if robusto else ": NO robusto a la agrupación espacial de los puntos"))
    # Sin correlación calculable (rho NaN: valores medidos constantes o pocos) no se dice nada (ausente no es cero; antes
    # salía «+nan (significativa)»)
    if res_rho and res_rho.get("rho") is not None and np.isfinite(res_rho["rho"]):
        r = res_rho["rho"]
        sig = "significativa" if res_rho["p"] < alfa else "no significativa"
        partes.append(f"correlación con el valor medido {r:+.2f} ({sig})")
    if res_auc.get("n", 0) and res_auc["n"] < 15:
        partes.append(f"solo {res_auc['n']} puntos: tomar con cautela")
    return "; ".join(partes)
