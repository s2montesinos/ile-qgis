"""Análisis de componentes principales dirigido (técnica de Crósta, «feature-oriented PCA»).

Se hace el ACP de 4 bandas elegidas para que el mineral buscado tenga un contraste fuerte entre dos de ellas (la banda donde
refleja y la banda donde absorbe). La componente que carga esas dos bandas con signos opuestos y mayor contraste es la que
lo realza; se orienta para que el mineral salga en valores ALTOS. Se calcula solo con los píxeles válidos (tras nubes,
vegetación y agua), así que el resultado depende de la zona: es un realce relativo, no una medida absoluta.

Crósta A.P. y Moore J.McM. (1989); Loughlin W.P. (1991) Principal component analysis for alteration mapping, PE&RS 57.
"""
import numpy as np

from . import sensores as S

MIN_PIXELES = 200


def crosta(datos, bandas, brillante, oscura):
    """ACP dirigido. datos: dict banda -> array (NaN = sin dato); bandas: 4 nombres internos; brillante/oscura: bandas clave.

    Devuelve (imagen float32 con NaN fuera de los píxeles válidos, info) con info = {componente (1..n), varianza_pct,
    cargas {banda: carga}, opuestas (bool: si las bandas clave tienen signo opuesto)}.
    """
    X = np.stack([datos[b] for b in bandas], axis=-1)
    ok = np.all(np.isfinite(X), axis=-1)
    v = X[ok].astype("float64")
    if v.shape[0] < MIN_PIXELES:
        raise ValueError(f"Pocos píxeles válidos para el ACP ({v.shape[0]}); amplía la zona o revisa las máscaras.")
    media = v.mean(axis=0)
    valores, vectores = np.linalg.eigh(np.cov(v - media, rowvar=False))
    orden = np.argsort(valores)[::-1]
    valores, vectores = valores[orden], vectores[:, orden]
    ib, io = bandas.index(brillante), bandas.index(oscura)
    contraste = vectores[ib] - vectores[io]
    opuestas = np.sign(vectores[ib]) != np.sign(vectores[io])
    # Componente con signos opuestos en las bandas clave y mayor contraste; si ninguna los tiene, la de mayor contraste
    candidatas = np.where(opuestas)[0] if opuestas.any() else np.arange(len(bandas))
    k = int(candidatas[np.argmax(np.abs(contraste[candidatas]))])
    signo = 1.0 if vectores[ib, k] > vectores[io, k] else -1.0     # el mineral en valores altos
    img = np.full(ok.shape, np.nan, dtype="float32")
    img[ok] = ((v - media) @ vectores[:, k] * signo).astype("float32")
    info = {"componente": k + 1, "varianza_pct": round(float(100 * valores[k] / valores.sum()), 2),
            "cargas": {b: round(float(signo * vectores[i, k]), 3) for i, b in enumerate(bandas)},
            "opuestas": bool(opuestas[k])}
    return img, info


def bandas_internas(numeros, sensor):
    """Números de banda del catálogo ("4", "8A", "3N") -> nombres internos del sensor."""
    return [S.NUMERACION[sensor][n] for n in numeros]
