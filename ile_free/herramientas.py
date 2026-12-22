"""Herramientas para interpretar los ILE: contexto de la zona (relieve, geomorfología, geología e indicios minerales) y
validación con puntos conocidos."""
import csv
import json
import os

import numpy as np
from osgeo import gdal
from qgis.core import (QgsCoordinateTransform, QgsFeature, QgsFeatureSink, QgsField, QgsFields, QgsPointXY,
                       QgsProcessing, QgsProcessingContext, QgsProcessingException, QgsProcessingOutputMultipleLayers,
                       QgsProcessingParameterBoolean, QgsProcessingParameterEnum, QgsProcessingParameterExtent,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFeatureSource, QgsProcessingParameterField,
                       QgsProcessingParameterFile, QgsProcessingParameterFileDestination, QgsSettings,
                       QgsProcessingParameterFolderDestination, QgsProcessingParameterMultipleLayers,
                       QgsProcessingParameterString, QgsProcessingUtils, QgsWkbTypes)
from qgis.PyQt.QtCore import QMetaType

# Tipos de campo compatibles con Qt5 y Qt6 (QGIS 4): en PyQt6 los tipos cuelgan de QMetaType.Type (en PyQt5 también).
# QgsField acepta QMetaType.Type desde QGIS 3.38; es lo que reemplaza a QVariant.Type, que desaparece en PyQt6.
_MT = getattr(QMetaType, "Type", QMetaType)
TIPO_TEXTO, TIPO_ENTERO, TIPO_REAL = _MT.QString, _MT.Int, _MT.Double

from . import datos_mundiales
from .algoritmos import _Base
from .estilo import EstiloAlCargar
from .i18n import tr, tr_nucleo
from .ile_core import contexto, lectura, mundial, salida, validacion

FICHAS_RELIEVE = {
    "elevacion": (tr("Elevación"), "relieve", "relieve",
                  tr('Altitud del terreno (Copernicus DEM GLO-30, 30 m).'),
                  tr('Úsala como CONTROL: si las anomalías de un índice siguen la altitud, pueden deberse al relieve (exposición, cubierta, humedad) y no a la mineralogía. La herramienta de validación lo compara.')),
    "pendiente": (tr("Pendiente (grados)"), "relieve", "pendiente",
                  tr('Inclinación del terreno.'),
                  tr('Laderas fuertes: roca más fresca y menos suelo; zonas llanas: coberteras, aluviales y corazas.')),
    "tpi": (tr('Posición topográfica (crestas y vaguadas)'), "relieve", "tpi",
            tr('Elevación respecto a la media del entorno (300 m).'),
            tr('Positivo (marrón) = crestas y resaltes, a menudo rocas resistentes (cuarcitas, diques, filones, corazas); negativo (azul) = vaguadas y depresiones.')),
    "sombreado": (tr('Sombreado multidireccional'), "sombreado", None,
                  tr('Relieve iluminado desde cuatro direcciones (225°, 270°, 315° y 360°) y combinado.'),
                  tr('Realza lineamientos, diques, fracturas y contactos sin el sesgo de una sola iluminación. Se superpone en modo «multiplicar» sobre la geología o los índices.')),
    "geomorfologia": (tr('Geomorfología (formas del relieve)'), "clases", None,
                      tr('Forma del relieve de cada píxel (geomorfones: llano, cumbre, cresta, hombro, espolón, ladera, hondonada, pie de ladera, valle, depresión), mirando hasta 600 m en 8 direcciones (Jasiewicz y Stepinski, 2013).'),
                      tr('Crestas, cumbres y espolones suelen ser roca resistente o fresca (filones, diques, cuarcitas, corazas); llanos, valles y pies de ladera, coberteras y aluviales donde la señal mineral es de lo transportado.')),
}
REF_DEM = tr('Copernicus DEM GLO-30 (© DLR e.V. 2010-2014 y © Airbus Defence and Space GmbH 2014-2018, distribuido por ESA)')


class ILEContexto(_Base):
    """Relieve, geomorfología, geología e indicios minerales de la zona, para cruzar con los ILE."""
    GEOLOGIA, INDICIOS, GLIM = "GEOLOGIA", "INDICIOS", "GLIM"
    AJUSTE_GLIM = "ILE/glim_gdb"
    RES_CONTEXTO = [30.0, 60.0, 90.0]

    def name(self):
        return "ile_contexto"

    def displayName(self):
        return tr('Contexto de la zona: relieve, geología e indicios minerales')

    def shortHelpString(self):
        return (tr('<p>Trae el contexto de la zona de estudio para ver si los resultados de los ILE tienen sentido:</p><ul><li><b>Relieve</b> del Copernicus DEM GLO-30 (30 m, abierto, solo se lee la zona): elevación, pendiente, sombreado multidireccional (lineamientos, diques, fracturas) y posición topográfica (crestas y vaguadas).</li><li><b>Geomorfología</b>: forma del relieve de cada píxel (llano, cumbre, cresta, ladera, valle...; geomorfones, Jasiewicz y Stepinski 2013), calculada aquí mismo con el DEM: vale en cualquier parte del mundo.</li><li><b>Mapa geológico</b> de Macrostrat (mundial, CC-BY 4.0; integra mapas nacionales y continentales) y, en España, el <b>MAGNA 50</b> del IGME (litologías, contactos y fallas), más la <b>lista de unidades</b> de la zona con su litología, edad y fuente.</li><li><b>Litología mundial GLiM</b> (Hartmann y Moosdorf 2012; 16 clases: sedimentarias, carbonatadas, metamórficas, plutónicas y volcánicas ácidas, intermedias y básicas...) en la zona, con el % de cada clase. Con <i>Datos mundiales sin conexión</i> (descarga única) se usa sin conexión y sin elegir nada, en su malla de 30″ (unos 1 km); si indicas la carpeta LiMW_GIS 2015.gdb, se recorta por polígonos (más detalle en zonas pequeñas) y el complemento la recuerda.</li><li><b>Indicios minerales conocidos</b> del USGS (MRDS: minas, prospectos e indicios de todo el mundo, con sus materias primas). Con la descarga única, sin conexión; si no, del servicio WFS del USGS. Sirven de puntos para <i>Validar ILE con puntos conocidos</i>. Ojo: MRDS es muy denso en EE. UU. y disperso en el resto, y no se actualiza desde 2011.</li></ul><p>Las capas de relieve llevan la marca de «control»: en la validación, se avisa cuando el relieve explica los puntos tan bien como un índice.</p>'))

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.CAPA_AOI, tr('Zona de estudio: capa de polígonos'), [QgsProcessing.TypeVectorPolygon], optional=True))
        self.addParameter(QgsProcessingParameterExtent(self.EXTENSION, tr('… o rectángulo de la zona de estudio'), optional=True))
        self.addParameter(QgsProcessingParameterEnum(self.RES, tr('Resolución del relieve'),
                                                     options=["30 m (nativa)", "60 m", "90 m"], defaultValue=0))
        self.addParameter(QgsProcessingParameterBoolean(
            self.GEOLOGIA, tr('Añadir el mapa geológico (Macrostrat; MAGNA del IGME en España) y la lista de unidades'), True))
        self.addParameter(QgsProcessingParameterBoolean(
            self.INDICIOS, tr('Añadir los indicios minerales conocidos (USGS MRDS) de la zona y alrededores'), True))
        self.addParameter(QgsProcessingParameterFile(
            self.GLIM, tr('Mapa litológico mundial GLiM: carpeta LiMW_GIS 2015.gdb para recortar por polígonos (opcional; sin ella se usa el GLiM descargado una vez)'),
            behavior=QgsProcessingParameterFile.Folder, optional=True,
            defaultValue=QgsSettings().value(self.AJUSTE_GLIM, "") or None))
        self.addParameter(QgsProcessingParameterFolderDestination(self.SALIDA, tr('Carpeta de resultados')))
        self.addOutput(QgsProcessingOutputMultipleLayers(self.CAPAS, tr('Capas generadas')))

    def checkParameterValues(self, parameters, context):
        if not parameters.get(self.CAPA_AOI) and not parameters.get(self.EXTENSION):
            return False, tr('Indica la zona de estudio: una capa de polígonos o un rectángulo.')
        return super().checkParameterValues(parameters, context)

    def processAlgorithm(self, parameters, context, feedback):
        aoi, poligono = self._aoi(parameters, context)
        if not aoi:
            raise QgsProcessingException(tr('Indica la zona de estudio: una capa de polígonos o un rectángulo.'))
        resultados = self.calcular_contexto(
            aoi, poligono, self.RES_CONTEXTO[self.parameterAsEnum(parameters, self.RES, context)],
            self.parameterAsBool(parameters, self.GEOLOGIA, context), self.parameterAsBool(parameters, self.INDICIOS, context),
            self.parameterAsFile(parameters, self.GLIM, context), self.parameterAsString(parameters, self.SALIDA, context),
            feedback)
        self._cargar(resultados, context)
        feedback.pushInfo(tr('Para cruzar con los ILE: pon el grupo de contexto debajo del de índices, o usa «Validar ILE con puntos conocidos» incluyendo la elevación, la pendiente y la geomorfología como control.'))
        return {self.CAPAS: [r["ruta"] for r in resultados]}

    def calcular_contexto(self, aoi, poligono, res, geologia, indicios_usgs, ruta_glim, carpeta, feedback, progreso=(0, 100)):
        """Relieve, geomorfología, geología, litología GLiM e indicios del USGS de la zona. Devuelve los resultados (sin
        cargarlos). progreso: tramo de la barra que le toca (lo usa «Análisis completo»)."""
        p0, p1 = progreso

        def avance(p):
            feedback.setProgress(p0 + (p1 - p0) * p / 100.0)
        os.makedirs(carpeta, exist_ok=True)
        epsg = lectura.utm_de(aoi)
        feedback.pushInfo(tr('Relieve: Copernicus DEM GLO-30 a {a0:.0f} m (EPSG:{a1})').format(a0=res, a1=epsg))
        try:
            z, gt, wkt, teselas = contexto.dem(aoi, epsg, res, poligono)
        except (OSError, RuntimeError, ValueError) as e:
            raise QgsProcessingException(tr('No se pudo leer el Copernicus DEM: {a0}').format(a0=e))
        avance(30)
        pendiente, sombreado, tpi = contexto.derivados(z, res)
        formas = contexto.geomorfones(z, res).astype("float32")
        formas[formas == 0] = np.nan
        feedback.pushInfo(tr('  Teselas: {a0}. Elevación {a1:.0f}–{a2:.0f} m; pendiente mediana {a3:.1f}°').format(a0=', '.join(teselas), a1=np.nanmin(z), a2=np.nanmax(z), a3=np.nanmedian(pendiente)))
        n_formas = np.bincount(np.nan_to_num(formas, nan=0).astype(int).ravel(), minlength=11)
        reparto = ", ".join(f"{tr_nucleo(nombre)} {100 * n_formas[v] / max(1, n_formas[1:].sum()):.0f} %"
                            for v, nombre, _ in contexto.GEOMORFONES if n_formas[v] / max(1, n_formas[1:].sum()) >= 0.05)
        feedback.pushInfo(tr("  Geomorfología: {r}").format(r=reparto))
        grupo = tr("ILE · Contexto · relieve y geología")
        clases = [(v, tr_nucleo(nombre), color) for v, nombre, color in contexto.GEOMORFONES]
        resultados = []
        for orden, (clave, arr) in zip((10, 6, 5, 4, 3), (("sombreado", sombreado), ("geomorfologia", formas), ("tpi", tpi),
                                                          ("pendiente", pendiente), ("elevacion", z))):
            nombre, tipo, paleta, que_mide, lectura_ = FICHAS_RELIEVE[clave]
            ruta = os.path.join(carpeta, f"ILE_contexto_{clave}.tif")
            lo, hi = salida.percentiles(arr)
            if clave == "tpi" and lo is not None:            # rampa divergente centrada en 0
                m = max(abs(lo), abs(hi))
                lo, hi = -m, m
            meta = {"control": "relieve", "capa": clave, "que_mide": que_mide, "lectura": lectura_, "referencia": REF_DEM,
                    "teselas": teselas}
            if clave == "geomorfologia":
                meta["clases"] = {str(v): n for v, n, _ in clases}
            salida.escribir(ruta, arr, gt, wkt, nombre, meta)
            resultados.append({"ruta": ruta, "nombre": nombre, "tipo": tipo, "estilo": paleta, "p2": lo, "p98": hi,
                               "familia": tr("Relieve (control)"), "que_mide": que_mide, "lectura": lectura_,
                               "referencia": REF_DEM + (tr("; Jasiewicz y Stepinski (2013)") if clave == "geomorfologia" else ""),
                               "clases": clases if clave == "geomorfologia" else None,
                               "orden": orden, "grupo": grupo, "visible": clave == "sombreado"})
        avance(50)

        hay_glim = bool(ruta_glim) and os.path.isdir(ruta_glim)
        zip_glim = QgsSettings().value(datos_mundiales.AJUSTE_ZIP_GLIM, "") or ""
        if not hay_glim and zip_glim and os.path.isfile(zip_glim):      # .zip oficial conservado con la descarga única
            ruta_glim, hay_glim = mundial.ruta_gdb(zip_glim), True
        glim_integrado = datos_mundiales.ruta_glim()
        espana = contexto.en_espana(aoi)
        if hay_glim:
            if os.path.isdir(ruta_glim):
                QgsSettings().setValue(self.AJUSTE_GLIM, ruta_glim)
            try:
                reparto = contexto.glim(ruta_glim, aoi, os.path.join(carpeta, "ILE_contexto_litologia_glim.gpkg"), poligono)
                feedback.pushInfo(tr('Litología GLiM: ') + ", ".join(f"{k} {v:g} %" for k, v in reparto.items()))
                resultados.append({"ruta": os.path.join(carpeta, "ILE_contexto_litologia_glim.gpkg") + "|layername=litologia_glim",
                                   "nombre": tr("Litología (GLiM)"), "tipo": "litologia", "orden": 9, "grupo": grupo,
                                   "visible": not espana, "familia": tr("Geología"),
                                   "que_mide": tr('Litología de primer nivel del mapa litológico mundial GLiM, recortada a la zona.'),
                                   "lectura": tr('Reparto en la zona: ') + ", ".join(f"{k} {v:g} %" for k, v in reparto.items()),
                                   "referencia": contexto.GLIM_REF})
            except (OSError, RuntimeError) as e:
                feedback.pushInfo(tr('No se pudo leer GLiM: {a0}').format(a0=e))
        elif glim_integrado:
            # GLiM integrado (malla mundial de 30″ descargada una vez): sin conexión y sin elegir la .gdb
            clases = mundial.glim_malla(glim_integrado, gt, epsg, z.shape)
            valido = np.isfinite(z) & (clases > 0)
            reparto = mundial.reparto(clases, valido)
            lit = clases.astype("float32")
            lit[~valido] = np.nan
            ruta_lit = os.path.join(carpeta, "ILE_contexto_litologia_glim.tif")
            texto_rep = ", ".join(f"{k} {v:g} %" for k, v in reparto.items())
            salida.escribir(ruta_lit, lit, gt, wkt, tr("Litología (GLiM)"),
                            {"capa": "litologia_glim", "control": "litologia", "referencia": contexto.GLIM_REF,
                             "clases": {str(v): n for v, n, _ in mundial.clases_glim()}, "reparto": reparto,
                             "resolucion": tr('30 segundos de arco (unos 1 km), integrada')})
            feedback.pushInfo(tr("Litología GLiM (integrada, sin conexión; malla de 30″, unos 1 km): {r}").format(r=texto_rep))
            if (z.shape[0] * abs(gt[5]) < 5000) or (z.shape[1] * gt[1] < 5000):
                feedback.pushInfo(tr("  La zona mide menos de 5 km: la malla de GLiM (1 km) es gruesa para ella; con la "
                                     ".gdb (opcional) se recorta por polígonos."))
            resultados.append({"ruta": ruta_lit, "nombre": tr("Litología (GLiM)"), "tipo": "clases",
                               "clases": mundial.clases_glim(), "orden": 9, "grupo": grupo, "visible": not espana,
                               "familia": tr("Geología"),
                               "que_mide": tr("Litología de primer nivel del mapa litológico mundial GLiM (16 clases), en su "
                                              "malla de 30″ (unos 1 km) descargada una vez."),
                               "lectura": tr("Reparto en la zona: {r}").format(r=texto_rep),
                               "referencia": contexto.GLIM_REF})
        elif ruta_glim:
            feedback.pushInfo(tr('No encuentro GLiM en {a0}').format(a0=ruta_glim))
        else:
            feedback.pushInfo(tr("Sin litología GLiM: descárgala una vez con «Datos mundiales sin conexión» (o indica la "
                                 "carpeta LiMW_GIS 2015.gdb)."))
        if geologia:
            web = []
            if espana:
                web.append((contexto.uri_igme_magna(), "wms", tr('Geología MAGNA 50 (IGME)'), True, 0.85,
                            tr('Mapa Geológico de España 1:50.000 (MAGNA), IGME: litologías en color, contactos y fallas.')))
            glim_cargado = any(r.get("ruta", "").split("|")[0].endswith(("litologia_glim.gpkg", "litologia_glim.tif"))
                               for r in resultados)
            web.append((contexto.uri_macrostrat(), "wms", tr('Geología (Macrostrat, CC-BY 4.0)'), not espana and not glim_cargado, 0.8,
                        tr('Mapa geológico mundial integrado de Macrostrat (macrostrat.org), CC-BY 4.0. Escala variable: de continental a regional según la zona.')))
            resultados[0]["capas_web"] = web               # se añaden justo debajo del sombreado
            feedback.pushInfo(tr('Geología: unidades de Macrostrat en la zona…'))
            try:
                unidades, fuentes = contexto.unidades(aoi, 5, poligono)
                zmax = contexto.zoom_macrostrat(unidades)          # sin mapas regionales: teselas hasta z8, ampliadas
                web[-1] = (contexto.uri_macrostrat(zmax),) + web[-1][1:]
                if zmax < 14:
                    feedback.pushInfo(tr('  Macrostrat solo tiene mapas continentales en esta zona: se muestran ampliados.'))
                ruta_csv = os.path.join(carpeta, "ILE_contexto_unidades_geologicas.csv")
                with open(ruta_csv, "w", newline="", encoding="utf-8-sig") as f:
                    w = csv.writer(f, delimiter=";")
                    w.writerow(["unidad", "litologia", "edad", "escala", "frecuencia_pct", "fuente"])
                    for u in unidades:
                        w.writerow([u["nombre"], u["litologia"], u["edad"], u["escala"], u["frecuencia_pct"],
                                    fuentes.get(u["fuente"], "")])
                for u in unidades:
                    feedback.pushInfo(tr("  [{e}] {n} · {l} · {a} ({p} % de la zona)").format(
                        e=u["escala"], n=u["nombre"], l=u["litologia"], a=u["edad"], p=f"{u['frecuencia_pct']:g}"))
                for sid, ref in fuentes.items():
                    feedback.pushInfo(tr("  Fuente {s}: {r}").format(s=sid, r=ref))
                resultados.append({"ruta": ruta_csv, "nombre": tr('Unidades geológicas de la zona (Macrostrat)'), "tipo": "tabla",
                                   "orden": 0, "grupo": grupo})
            except OSError as e:
                feedback.pushInfo(tr('  No se pudo consultar Macrostrat: {a0}').format(a0=e))
            # Versión ligera del marco geológico de ILE Pro: las unidades de Macrostrat en las 12 clases litológicas de ILE
            try:
                ruta_cl, reparto_cl, z_cl = clases_litologicas(aoi, poligono, os.path.join(carpeta, "ILE_contexto_clases_ile.gpkg"))
                if ruta_cl:
                    texto_cl = ", ".join(f"{n} {v:g} %" for n, v in reparto_cl)
                    feedback.pushInfo(tr("Clases litológicas ILE (Macrostrat, zoom {z}): {r}").format(z=z_cl, r=texto_cl))
                    resultados.append({"ruta": ruta_cl + "|layername=clases_ile", "nombre": tr("Clases litológicas ILE (Macrostrat)"),
                                       "tipo": "clases_ile", "orden": 8, "grupo": grupo, "visible": False, "familia": tr("Geología"),
                                       "que_mide": tr("Unidades del mapa geológico de Macrostrat agrupadas en las 12 clases "
                                                      "litológicas de ILE (granitoides, cinturones supracorticales, carbonatadas…), "
                                                      "con su edad."),
                                       "lectura": tr("Reparto en la zona: ") + texto_cl,
                                       "referencia": "Peters, S.E., Husson, J.M., Czaplewski, J. (2018). Macrostrat: a platform "
                                                     "for geological data integration and deep-time Earth crust research. G3 19, "
                                                     "1393-1409 (CC-BY 4.0)."})
            except (OSError, RuntimeError) as e:
                feedback.pushInfo(tr("  Sin clases litológicas ILE: {e}").format(e=e))
        avance(75)

        if indicios_usgs:
            o, s, e, n = aoi
            m = max(0.05, 0.25 * max(e - o, n - s))      # también los de alrededor: dan contexto metalogenético
            try:
                caja = (o - m, s - m, e + m, n + m)
                npz = datos_mundiales.ruta_mrds()
                if npz:
                    indicios = mundial.indicios(npz, caja)
                    feedback.pushInfo(tr("Indicios del USGS desde el MRDS integrado (sin conexión)."))
                    if mundial.formato_materias(npz) != "codigos":
                        feedback.pushInfo(tr("  Ojo: este MRDS integrado tiene las materias por nombre (Gold...), no por "
                                             "código (AU...): vuelve a descargarlo con «Datos mundiales sin conexión»."))
                else:
                    indicios = contexto.indicios_mrds(caja)
                feedback.pushInfo(tr('Indicios minerales del USGS (MRDS) en la zona y {a0:.2f}° alrededor: {a1}').format(a0=m, a1=len(indicios)))
                materias = {}
                for x in indicios:
                    for c in x["materias"].split(", "):
                        if c:
                            materias[c] = materias.get(c, 0) + 1
                if materias:
                    feedback.pushInfo(tr('  Materias primas: ') + ", ".join(f"{c} ({k})" for c, k in
                                                                         sorted(materias.items(), key=lambda kv: -kv[1])))
                if indicios:
                    # Marca de la UE (Reglamento (UE) 2024/1252, anexos I y II): estratégica, fundamental o nada
                    from .ile_core import materias_ue
                    n_e = n_f = 0
                    for x in indicios:
                        mk = materias_ue.de_texto(x.get("materias", ""))
                        x["ue_2024_1252"] = (tr("estratégica") if mk["estrategicas"] else tr("fundamental")
                                             if mk["fundamentales"] else "")
                        n_e += bool(mk["estrategicas"])
                        n_f += bool(mk["fundamentales"])
                    feedback.pushInfo(tr('  Con alguna materia prima estratégica de la UE (Reglamento (UE) 2024/1252, anexo I): '
                                         '{e}; con alguna fundamental (anexo II): {f}. Campo «ue_2024_1252».').format(e=n_e, f=n_f))
                    ruta_ind = contexto.escribir_geojson_puntos(os.path.join(carpeta, "ILE_contexto_indicios_mrds.geojson"),
                                                                indicios)
                    resultados.append({"ruta": ruta_ind, "nombre": tr('Indicios minerales (USGS MRDS)'), "tipo": "indicios",
                                       "orden": 20, "grupo": grupo, "visible": True,
                                       "que_mide": tr('Minas, prospectos e indicios del Mineral Resources Data System del USGS.'),
                                       "lectura": tr('Etiqueta: nombre (materias primas, códigos MRDS). Úsalos como puntos en «Validar ILE con puntos conocidos», filtrando por materia prima.') + " " + tr('El campo «ue_2024_1252» dice si alguna de sus materias es estratégica o fundamental para la UE (Reglamento (UE) 2024/1252, anexos I y II; correspondencia con el MRDS hecha por ILE).'),
                                       "referencia": tr('U.S. Geological Survey (2005, sin actualizar desde 2011) Mineral Resources Data System (MRDS). Dominio público.')})
            except (OSError, ValueError) as e:
                feedback.pushInfo(tr('  No se pudo consultar el MRDS del USGS: {a0}').format(a0=e))
        avance(90)
        return resultados

    def createInstance(self):
        return ILEContexto()


class ILEValidar(_Base):
    """¿Caen los puntos conocidos (indicios, labores, muestras) en valores altos del índice más de lo esperable al azar?"""
    CAPAS_IN, PUNTOS, CAMPO, MATERIA, TABLA = "CAPAS_ILE", "PUNTOS", "CAMPO_VALOR", "MATERIA", "TABLA"
    CURVA = "CURVA_EXITO"

    def name(self):
        return "ile_validar"

    def displayName(self):
        return tr('Validar ILE con puntos conocidos')

    def shortHelpString(self):
        return (tr('<p>Comprueba si los <b>puntos conocidos</b> (indicios, labores, sondeos o muestras con ley) caen en valores altos de cada índice más de lo que caerían al azar.</p><ul><li><b>AUC</b>: probabilidad de que un punto tenga un valor mayor que un píxel cualquiera de la zona. 0,5 = azar; 0,7 = relación clara; por debajo de 0,5 los puntos caen en valores BAJOS (el índice se lee al revés).</li><li><b>p</b>: por permutación (999 sorteos de tantos píxeles al azar como puntos). p &lt; 0,05 = no es casualidad.</li><li>Con un <b>campo numérico</b> (ley, ppm): además, la correlación de rangos (Spearman) entre el índice y el valor medido.</li><li><b>Materia prima</b>: con los indicios del USGS (capa de <i>Contexto de la zona</i>), escribe los códigos a validar (p. ej. <code>AU</code> o <code>LI, SN, TA</code>) y solo se usan esos.</li><li><b>Control del relieve</b>: si incluyes las capas de <i>Contexto de la zona</i> (elevación, pendiente, posición topográfica), cada índice se compara con ellas y se avisa cuando el relieve explica los puntos igual o mejor: entonces el índice puede estar midiendo el relieve y no la mineralogía. Con la <b>geomorfología</b> se indica en qué formas del relieve se concentran los puntos.</li><li><b>Curva de tasa de éxito</b> (columnas <i>exito_10pc</i> y <i>exito_20pc</i> y, si la pides, la figura en PNG): ordena el área de mayor a menor valor de cada capa y dice qué parte de los puntos queda dentro. Su área bajo la curva es el mismo AUC; lo que decide en campo es cuánto se captura en el 10 o el 20 % más alto del área (al azar, el 10 y el 20 %).</li></ul><p>Los puntos que caen en el mismo píxel cuentan una vez. Con menos de 15 puntos el resultado es orientativo. Un índice que valida en una zona no tiene por qué validar en otra.</p>'))

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterMultipleLayers(self.CAPAS_IN, tr('Capas de ILE (y de contexto) a validar'),
                                                               QgsProcessing.TypeRaster))
        self.addParameter(QgsProcessingParameterFeatureSource(self.PUNTOS, tr('Puntos conocidos (indicios, labores, muestras)'),
                                                              [QgsProcessing.TypeVectorAnyGeometry]))
        self.addParameter(QgsProcessingParameterField(self.CAMPO, tr('Campo con el valor medido (ley, ppm; opcional)'),
                                                      parentLayerParameterName=self.PUNTOS,
                                                      type=QgsProcessingParameterField.Numeric, optional=True))
        self.addParameter(QgsProcessingParameterString(
            self.MATERIA, tr('Solo puntos de estas materias primas (códigos del USGS separados por comas: AU, CU, LI…; opcional)'),
            optional=True))
        self.addParameter(QgsProcessingParameterFeatureSink(self.TABLA, tr('Resultado de la validación'), QgsProcessing.TypeVector))
        self.addParameter(QgsProcessingParameterFileDestination(
            self.CURVA, tr('Curva de tasa de éxito (PNG; opcional)'), "PNG (*.png)", optional=True, createByDefault=False))

    def _puntos(self, fuente, campo, materias, feedback):
        nombres = [f.name() for f in fuente.fields()]
        campo_mat = next((c for c in ("materias", "code_list", "commod1", "commodity") if c in nombres), None)
        if materias and not campo_mat:
            raise QgsProcessingException(tr('La capa de puntos no tiene un campo de materias primas (materias / code_list): deja vacío el filtro o usa los indicios del USGS.'))
        puntos = []
        for f in fuente.getFeatures():
            if not f.hasGeometry():
                continue
            if materias:
                propias = {x.strip().upper() for x in str(f[campo_mat] or "").replace(";", ",").split(",")}
                if not propias & materias:
                    continue
            g = f.geometry()
            p = g.asPoint() if g.type() == QgsWkbTypes.PointGeometry and not g.isMultipart() else g.centroid().asPoint()
            v = f[campo] if campo else None
            try:
                v = float(v)
            except (TypeError, ValueError):
                v = np.nan
            puntos.append((QgsPointXY(p), v))
        return puntos

    def processAlgorithm(self, parameters, context, feedback):
        capas = self.parameterAsLayerList(parameters, self.CAPAS_IN, context)
        fuente = self.parameterAsSource(parameters, self.PUNTOS, context)
        campo = self.parameterAsString(parameters, self.CAMPO, context)
        materias = {x.strip().upper() for x in self.parameterAsString(parameters, self.MATERIA, context).split(",") if x.strip()}
        if not capas or fuente is None:
            raise QgsProcessingException(tr('Indica las capas a validar y la capa de puntos.'))
        filas, formas = self.validar(capas, fuente, campo, materias, context, feedback)
        campos = self.campos_tabla()
        sink, dest = self.parameterAsSink(parameters, self.TABLA, context, campos, QgsWkbTypes.NoGeometry,
                                          fuente.sourceCrs())
        for f in self.filas_tabla(filas, formas, campos, feedback):
            sink.addFeature(f, QgsFeatureSink.FastInsert)
        salida_ = {self.TABLA: dest}
        ruta_curva = self.parameterAsFileOutput(parameters, self.CURVA, context)
        if ruta_curva:
            hecha = figura_curvas_exito(ruta_curva, filas)
            if hecha:
                feedback.pushInfo(tr('Curva de tasa de éxito: {r}').format(r=hecha))
                salida_[self.CURVA] = hecha
        return salida_

    def validar(self, capas, fuente, campo, materias, context, feedback):
        """AUC, p, IC, bloques y Spearman de cada capa; concentración por clase en las categóricas. Devuelve (filas, formas)
        ya con el control del relieve resuelto en cada fila («relieve»: la mejor capa de relieve significativa)."""
        puntos = self._puntos(fuente, campo, materias, feedback)
        if not puntos:
            raise QgsProcessingException(tr("No quedan puntos de {m}.").format(m=", ".join(sorted(materias))) if materias
                                         else tr("No quedan puntos."))
        feedback.pushInfo(tr("{n} puntos").format(n=len(puntos))
                          + (tr(" de {m}").format(m=", ".join(sorted(materias))) if materias else "")
                          + (tr(" con el campo «{c}»").format(c=campo) if campo else "")
                          + tr("; {n} capas").format(n=len(capas)))

        filas, formas = [], []
        for k, capa in enumerate(capas):
            if feedback.isCanceled():
                break
            ds = gdal.Open(capa.source())
            if ds is None or ds.RasterCount != 1:
                feedback.pushInfo(tr('  Se omite «{a0}»: solo se validan capas de una banda (no las RGB).').format(a0=capa.name()))
                continue
            b = ds.GetRasterBand(1)
            a = b.ReadAsArray().astype("float64")
            nd = b.GetNoDataValue()
            gt = ds.GetGeoTransform()
            meta = ds.GetMetadata()
            ds = None
            if nd is not None:
                a[a == nd] = np.nan
            transf = QgsCoordinateTransform(fuente.sourceCrs(), capa.crs(), context.transformContext())
            por_pixel = {}
            for p, v in puntos:
                q = transf.transform(p)
                col, fila = int((q.x() - gt[0]) / gt[1]), int((q.y() - gt[3]) / gt[5])
                if 0 <= fila < a.shape[0] and 0 <= col < a.shape[1] and np.isfinite(a[fila, col]):
                    por_pixel.setdefault((fila, col), []).append(v)
            valores = np.array([a[px] for px in por_pixel])
            if "clases" in meta:            # capa categórica (geomorfología, litología GLiM): concentración por clase
                etiqueta = (tr("zonación de alteración") if meta.get("tipo_capa") == "zonacion"
                            else tr("control (litología)") if meta.get("control") == "litologia"
                            else tr("control (geomorfología)"))
                formas.append((capa.name(), json.loads(meta["clases"]), valores, a, etiqueta))
                continue
            medidos = np.array([np.nanmean(vs) if np.isfinite(vs).any() else np.nan for vs in por_pixel.values()])
            r_auc = validacion.auc_frente_fondo(valores, a)
            r_rho = validacion.spearman(valores, medidos) if campo else None
            # Intervalo de confianza (remuestreando puntos) y validación espacial por bloques de ~1 km (los puntos conocidos
            # suelen ir agrupados y no son independientes: el intervalo por bloques es el honesto)
            ic = validacion.intervalo_auc(valores, a)
            paso_m = abs(gt[1]) * (111320.0 if abs(gt[1]) < 0.1 else 1.0)      # grados → metros si la capa es geográfica
            pix = list(por_pixel)
            bl = (validacion.por_bloques(a, [q[0] for q in pix], [q[1] for q in pix], max(3, round(1000 / paso_m)))
                  if len(pix) >= 5 else None)
            filas.append({"capa": capa.name(), "control": meta.get("control") == "relieve", "auc": r_auc, "rho": r_rho,
                          "ic": ic, "bloques": bl, "objetivo": meta.get("objetivo"),
                          "curva": validacion.curva_exito(valores, a)})
            feedback.setProgress(int(100 * (k + 1) / len(capas)))

        # Control del relieve: el mejor contraste que da el relieve, para comparar cada índice con él
        sig = lambda r: r["auc"]["auc"] is not None and min(r["auc"]["p_altos"], r["auc"]["p_bajos"]) < 0.05
        controles = [r for r in filas if r["control"] and sig(r)]
        mejor_control = max(controles, key=lambda r: abs(r["auc"]["auc"] - 0.5), default=None)
        filas.sort(key=lambda r: -abs((r["auc"]["auc"] if r["auc"]["auc"] is not None else 0.5) - 0.5))
        for r in filas:
            r["veredicto"] = tr_nucleo(validacion.veredicto(r["auc"], r["rho"], control=r["control"], ic=r["ic"],
                                                            bloques=r["bloques"]))
            if (not r["control"] and mejor_control is not None
                    and validacion.explicado_por_relieve(r["auc"]["auc"], mejor_control["auc"]["auc"])):
                r["veredicto"] += (tr('; OJO: «{a0}» (relieve) separa casi igual o mejor (AUC {a1:.2f}): puede estar midiendo el relieve').format(a0=mejor_control['capa'], a1=mejor_control['auc']['auc']))
                r["relieve"] = mejor_control["capa"]
        return filas, formas

    @staticmethod
    def campos_tabla():
        campos = QgsFields()
        for nombre, tipo in [("capa", TIPO_TEXTO), ("tipo", TIPO_TEXTO), ("n_pixeles", TIPO_ENTERO),
                             ("auc", TIPO_REAL), ("percentil_medio", TIPO_REAL), ("p_altos", TIPO_REAL),
                             ("p_bajos", TIPO_REAL), ("rho", TIPO_REAL), ("p_rho", TIPO_REAL),
                             ("ic95_inf", TIPO_REAL), ("ic95_sup", TIPO_REAL), ("bloques_inf", TIPO_REAL),
                             ("bloques_sup", TIPO_REAL), ("bloques_a_favor", TIPO_TEXTO),
                             ("exito_10pc", TIPO_REAL), ("exito_20pc", TIPO_REAL),
                             ("veredicto", TIPO_TEXTO)]:
            campos.append(QgsField(nombre, tipo))
        return campos

    @staticmethod
    def filas_tabla(filas, formas, campos, feedback):
        """Entidades de la tabla de resultados (y el resumen en el registro)."""
        salida_ = []
        feedback.pushInfo(tr('\nResultado (de más a menos separación):'))
        for r in filas:
            texto = r["veredicto"]
            f = QgsFeature(campos)
            ra, rr = r["auc"], r["rho"] or {}
            ic, bl = r["ic"] or (None, None), r["bloques"] or {}
            bic = bl.get("ic") or (None, None)
            tipo = (tr("control (relieve)") if r["control"] else tr("objetivo") if r.get("objetivo") else tr("índice"))
            cu = (r.get("curva") or {}).get("capturados_en") or {}
            f.setAttributes([r["capa"], tipo, ra["n"],
                             ra["auc"], ra["percentil_medio"], ra["p_altos"], ra["p_bajos"], rr.get("rho"), rr.get("p"),
                             ic[0], ic[1], bic[0], bic[1],
                             f"{bl['a_favor']} de {bl['evaluables']}" if bl.get("evaluables") else None,
                             100 * cu[10] if 10 in cu else None, 100 * cu[20] if 20 in cu else None, texto])
            salida_.append(f)
            feedback.pushInfo(f"  {r['capa']}: {texto}")
        for nombre, clases, valores, a, etiqueta in formas:
            texto = validacion.concentracion_por_clase(valores, a, {int(k): v for k, v in clases.items()})
            f = QgsFeature(campos)
            f.setAttributes([nombre, etiqueta, int(valores.size), None, None, None, None, None, None,
                             None, None, None, None, None, None, None, texto])
            salida_.append(f)
            feedback.pushInfo(f"  {nombre}: {texto}")
        return salida_

    def createInstance(self):
        return ILEValidar()


def figura_curvas_exito(ruta, filas, titulo="", max_capas=6):
    """PNG con las curvas de tasa de éxito de la validación: % del área ordenada de mayor a menor valor frente a % de
    puntos conocidos capturados (su área bajo la curva es el AUC). Los índices y objetivos de más a menos AUC (hasta
    max_capas) y el control de relieve que más separa, en gris discontinuo; la diagonal es el azar. Usa el matplotlib que trae
    QGIS; si no está, no hay figura (la tabla trae igualmente las columnas exito_10pc y exito_20pc). Devuelve la ruta o None."""
    con = [r for r in filas if r.get("curva")]
    if not con:
        return None
    try:
        import matplotlib
        matplotlib.use("Agg")
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
    except ImportError:
        return None
    indices = sorted((r for r in con if not r["control"]), key=lambda r: -r["curva"]["auc"])[:max_capas]
    controles = sorted((r for r in con if r["control"]), key=lambda r: -abs(r["curva"]["auc"] - 0.5))[:1]
    fig = Figure(figsize=(9.0, 4.6), dpi=150)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    colores = ["#002060", "#C00000", "#00B0F0", "#2E7D32", "#8E24AA", "#EF6C00"]
    ax.plot([0, 100], [0, 100], color="#999999", ls=":", lw=1.0, label=tr("Azar"))
    for x in (10, 20):
        ax.axvline(x, color="#CCCCCC", lw=0.8, zorder=0)
    from .i18n import idioma
    coma = lambda v: f"{v:.2f}".replace(".", ",") if idioma() == "es" else f"{v:.2f}"
    for k, r in enumerate(indices):
        c = r["curva"]
        ax.plot([100 * v for v in c["area"]], [100 * v for v in c["capturados"]], color=colores[k % len(colores)],
                lw=2.0 if k == 0 else 1.3, label=f"{r['capa'][:42]} (AUC {coma(c['auc'])})")
    for r in controles:
        c = r["curva"]
        ax.plot([100 * v for v in c["area"]], [100 * v for v in c["capturados"]], color="#7F7F7F", ls="--", lw=1.2,
                label=tr("{capa} (control; AUC {auc})").format(capa=r["capa"][:30], auc=coma(c["auc"])))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.set_xlabel(tr("Área ordenada de mayor a menor valor (%)"))
    ax.set_ylabel(tr("Puntos conocidos capturados (%)"))
    ax.set_title(titulo or tr("Curva de tasa de éxito"), color="#002060", fontweight="bold")
    ax.grid(alpha=0.25)
    ax.legend(fontsize=7, loc="upper left", bbox_to_anchor=(1.02, 1.0), frameon=False)
    fig.tight_layout()
    fig.savefig(ruta)
    return ruta


def clases_litologicas(aoi, poligono, ruta):
    """GPKG (EPSG:4326) con las unidades de Macrostrat de la zona en las clases litológicas de ILE (ile_core.litologia, el
    mismo clasificador que el marco geológico de ILE Pro). Devuelve (ruta, [(nombre de clase, % de la zona)], zoom) o
    (None, [], None) si no hay unidades."""
    from osgeo import ogr, osr
    from qgis.core import QgsApplication
    from .ile_core import litologia as lit
    lit.CARPETA_CACHE = os.path.join(QgsApplication.qgisSettingsDirPath(), "ile_free", "macrostrat")
    unidades, _, z = lit.macrostrat(tuple(aoi))
    if not unidades:
        return None, [], z
    zona = ogr.CreateGeometryFromWkt(poligono) if poligono else None
    if os.path.exists(ruta):
        ogr.GetDriverByName("GPKG").DeleteDataSource(ruta)
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(ruta)
    srs = osr.SpatialReference(); srs.ImportFromEPSG(4326)
    capa = ds.CreateLayer("clases_ile", srs, ogr.wkbMultiPolygon)
    for n, tp in (("clase", ogr.OFTString), ("nombre", ogr.OFTString), ("metamorfizada", ogr.OFTInteger),
                  ("edad_ma", ogr.OFTReal), ("era", ogr.OFTString), ("unidad", ogr.OFTString), ("litologia", ogr.OFTString)):
        capa.CreateField(ogr.FieldDefn(n, tp))
    areas = {}
    for p, g in unidades:
        if zona is not None:
            g = g.Intersection(zona)
            if g is None or g.IsEmpty():
                continue
        clase, metam = lit.clasificar(p)
        if clase is None:
            continue
        f = ogr.Feature(capa.GetLayerDefn())
        f.SetField("clase", clase); f.SetField("nombre", tr_nucleo(lit.nombre(clase))); f.SetField("metamorfizada", int(bool(metam)))
        edad = p.get("best_age_bottom")
        if edad is not None:
            f.SetField("edad_ma", float(edad)); f.SetField("era", tr_nucleo(lit.era(edad) or ""))
        f.SetField("unidad", str(p.get("name") or "")); f.SetField("litologia", str(p.get("lith") or ""))
        g = ogr.ForceToMultiPolygon(g)
        f.SetGeometry(g)
        capa.CreateFeature(f)
        areas[clase] = areas.get(clase, 0.0) + g.GetArea()
    ds = None
    total = sum(areas.values()) or 1.0
    reparto = [(tr_nucleo(lit.nombre(c)), round(100 * a / total, 1)) for c, a in sorted(areas.items(), key=lambda kv: -kv[1])]
    return ruta, reparto, z
