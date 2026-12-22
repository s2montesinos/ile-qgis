"""Zonación de la alteración hidrotermal con el SWIR de ASTER (o un hiperespectral llevado a sus bandas), por reglas físicas.

En cada píxel se mira qué absorción del SWIR destaca más sobre el resto de la zona, con tres índices del catálogo que miden
la profundidad relativa de una absorción respecto a sus hombros (Rowan y Mars, 2003):

    argilica_avanzada  (4+6)/5   absorción hacia 2,17 µm  -> alunita, caolinita, pirofilita (argílica avanzada)
    aloh_contenido     (5+7)/6   absorción Al-OH de 2,20 µm -> sericita, moscovita, illita (fílica)
    propilitica        (7+9)/8   absorción de 2,33 µm      -> clorita, epidota, calcita (propilítica)

Regla: el píxel recibe la zona cuya absorción tiene la anomalía (z robusto, mediana 3 × 3) más alta, si esa anomalía pasa
del umbral (1,5 por defecto, el mismo que el estilo «Anomalías»); si ninguna lo pasa, queda «sin alteración destacada».
Los umbrales salen de la propia escena (z), no de cifras fijas: la idea es la de los operadores lógicos de Mars y Rowan
(2006), que separan argílica y fílica por las absorciones de 2,17 y 2,20 µm, sin copiar sus umbrales (calibrados en Cuprite).

Límites que se dicen al usuario (AVISO):
- La alteración POTÁSICA no se ve en el SWIR: el feldespato potásico no tiene absorciones diagnósticas ahí y las de la
  biotita son débiles y caen donde las de la clorita. Un núcleo «sin alteración destacada» rodeado de fílica puede ser
  potásica o roca fresca: con estas bandas no se distingue.
- La caolinita tiene un doblete (2,165 y 2,205 µm) que también ahonda la banda 6: argílica y fílica se mezclan en el
  borde entre ambas. La silicificación se mira aparte, con el índice de cuarzo del térmico (90 m).
- El SWIR de ASTER solo tiene datos útiles de 2000 a abril de 2008.

Solo numpy (lo que trae QGIS).
"""
import numpy as np

from . import objetivos as O

IDS = {1: "argilica_avanzada", 2: "aloh_contenido", 3: "propilitica"}
CLASES = [
    (1, "Argílica avanzada (alunita, caolinita, pirofilita; 2,17 µm)", "#C2185B"),
    (2, "Fílica (sericita, moscovita, illita; 2,20 µm)", "#F9A825"),
    (3, "Propilítica (clorita, epidota, calcita; 2,33 µm)", "#2E7D32"),
]
SIN_ZONA, SIN_DATO = 0, 255
UMBRAL_Z = 1.5
AVISO = ("La alteración potásica (feldespato potásico, biotita) no se ve en el SWIR: un núcleo sin alteración destacada "
         "rodeado de fílica puede ser potásica o roca fresca. La silicificación se mira con el índice de cuarzo del térmico.")
REFERENCIA = "Rowan y Mars (2003); Mars y Rowan (2006)"


def posible(ids_presentes):
    """True si están los tres índices de la zonación."""
    return all(i in ids_presentes for i in IDS.values())


def zonificar(z_por_id, umbral=UMBRAL_Z, filtro=True):
    """z_por_id: {id del catálogo: z robusto} con al menos los tres de IDS (misma forma).

    Devuelve (zonas, reparto): zonas uint8 (0 = sin alteración destacada, 1-3 = CLASES, 255 = sin dato en alguno de los
    tres) y reparto {clase: fracción de los píxeles con dato} (las cuatro clases, también la 0)."""
    pila = []
    for k in sorted(IDS):
        z = np.asarray(z_por_id[IDS[k]], dtype="float32")
        pila.append(O.mediana_3x3(z) if filtro else z)
    pila = np.stack(pila)
    valido = np.all(np.isfinite(pila), axis=0)
    llena = np.where(np.isfinite(pila), pila, -np.inf)
    ganadora = (np.argmax(llena, axis=0) + 1).astype("uint8")
    maximo = np.max(llena, axis=0)
    zonas = np.where(maximo >= umbral, ganadora, SIN_ZONA).astype("uint8")
    zonas[~valido] = SIN_DATO
    n = int(valido.sum())
    reparto = {k: (float(np.count_nonzero(zonas[valido] == k)) / n if n else None) for k in (SIN_ZONA, 1, 2, 3)}
    return zonas, reparto


def nombres():
    """{valor: nombre} de las zonas (sin la 0 ni la 255), para estilos y para la validación por clases."""
    return {v: n for v, n, _ in CLASES}
