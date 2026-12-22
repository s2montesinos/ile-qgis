"""Datos mundiales sin conexión: litología GLiM e indicios minerales del USGS (MRDS), descargados UNA vez de su fuente oficial
y convertidos en el equipo. Después, «Contexto de la zona» y «Análisis completo» los usan sin conexión y sin elegir la carpeta
.gdb (como ILE Pro, que los lleva integrados).

Se guardan en la carpeta del perfil de QGIS (<perfil>\\ile_free\\datos_mundiales): sobreviven a las actualizaciones del
complemento. Para pruebas o para compartir una carpeta, la variable de entorno ILE_DATOS_MUNDIALES manda sobre todo.
"""
import os
import time

from qgis.core import (QgsApplication, QgsProcessingAlgorithm, QgsProcessingException, QgsProcessingOutputFolder,
                       QgsProcessingParameterBoolean, QgsProcessingParameterEnum, QgsProcessingParameterFile, QgsSettings)

from .i18n import tr
from .ile_core import mundial

AJUSTE = "ILE/datos_mundiales"
AJUSTE_ZIP_GLIM = "ILE/glim_zip"          # .zip oficial de GLiM conservado: «Contexto de la zona» recorta por polígonos
GLIM_TIF, MRDS_NPZ = "glim_30s.tif", "mrds.npz"


def carpeta():
    """Carpeta de los datos mundiales: ILE_DATOS_MUNDIALES > la elegida (ajustes) > <perfil de QGIS>\\ile_free\\datos_mundiales."""
    return (os.environ.get("ILE_DATOS_MUNDIALES") or QgsSettings().value(AJUSTE, "")
            or os.path.join(QgsApplication.qgisSettingsDirPath(), "ile_free", "datos_mundiales"))


def ruta_glim():
    p = os.path.join(carpeta(), GLIM_TIF)
    return p if os.path.exists(p) else None


def ruta_mrds():
    p = os.path.join(carpeta(), MRDS_NPZ)
    return p if os.path.exists(p) else None


def estado():
    """Texto corto: qué hay instalado (para la ayuda y el registro)."""
    partes = []
    for nombre, ruta in ((tr("litología GLiM"), ruta_glim()), (tr("indicios del USGS (MRDS)"), ruta_mrds())):
        partes.append(f"{nombre}: " + (f"{os.path.getsize(ruta) / 1e6:.0f} MB, {time.strftime('%d-%m-%Y', time.localtime(os.path.getmtime(ruta)))}"
                                       if ruta else tr("no descargado")))
    return "; ".join(partes)


class ILEDatosMundiales(QgsProcessingAlgorithm):
    MRDS, GLIM, GDB, ZIP, CONSERVAR, CARPETA_OUT = "MRDS", "GLIM", "GLIM_GDB", "GLIM_ZIP", "CONSERVAR_ZIP", "CARPETA"
    ORIGENES = ("no", "descargar", "gdb", "zip")

    def name(self):
        return "ile_datos_mundiales"

    def displayName(self):
        return tr("Datos mundiales sin conexión: GLiM y USGS MRDS (descarga única)")

    def group(self):
        return tr("Índices litológicos")

    def groupId(self):
        return "indices"

    def icon(self):
        from .algoritmos import icono
        return icono()

    def shortHelpString(self):
        return tr("<p>Descarga <b>una sola vez</b> los dos datos mundiales que usa «Contexto de la zona» y los convierte en este "
                  "equipo. Después se usan <b>sin conexión</b> y sin elegir ninguna carpeta:</p><ul>"
                  "<li><b>Indicios minerales del USGS (MRDS)</b>: el fichero compacto oficial "
                  "(<code>mrdata.usgs.gov/mrds/mrds-trim.zip</code>, 11 MB; 304.632 minas, prospectos e indicios con sus "
                  "materias primas en códigos del USGS: AU, CU, LI...). Queda en unos 9 MB.</li>"
                  "<li><b>Litología mundial GLiM</b> (Hartmann y Moosdorf 2012; Mapa Litológico del Mundo, CCGM 2015): el fichero "
                  "oficial que enlaza la Universität Hamburg (1,1 GB) o la .gdb / el .zip que ya tengas. Se convierte a una malla "
                  "de 30″ (unos 1 km) con las 16 clases: 20 MB. Tarda unos minutos. Para zonas pequeñas, la .gdb da más detalle "
                  "(polígonos): puedes seguir indicándola en «Contexto de la zona».</li></ul>"
                  "<p>Se guardan en la carpeta del perfil de QGIS (<code>ile_free\\datos_mundiales</code>) y sobreviven a las "
                  "actualizaciones del complemento. Estado actual: {estado}.</p>").format(estado=estado())

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterBoolean(
            self.MRDS, tr("Indicios minerales del USGS (MRDS): descargar de mrdata.usgs.gov (11 MB)"), True))
        self.addParameter(QgsProcessingParameterEnum(
            self.GLIM, tr("Litología mundial GLiM"), defaultValue=1,
            options=[tr("No"), tr("Descargar de la fuente oficial (1,1 GB; Universität Hamburg / CCGM)"),
                     tr("Convertir la carpeta LiMW_GIS 2015.gdb que ya tengo"), tr("Convertir el .zip de GLiM que ya tengo")]))
        self.addParameter(QgsProcessingParameterFile(self.GDB, tr("Carpeta LiMW_GIS 2015.gdb (si ya la tienes)"),
                                                     behavior=QgsProcessingParameterFile.Folder, optional=True))
        self.addParameter(QgsProcessingParameterFile(self.ZIP, tr("… o el .zip descargado (LiMW_GIS 2015.gdb.zip)"),
                                                     optional=True, fileFilter="Zip (*.zip *.ZIP)"))
        self.addParameter(QgsProcessingParameterBoolean(
            self.CONSERVAR, tr("Conservar el .zip descargado de GLiM (1,1 GB) para el recorte detallado por polígonos"), False))
        self.addOutput(QgsProcessingOutputFolder(self.CARPETA_OUT, tr("Carpeta de los datos mundiales")))

    def checkParameterValues(self, parameters, context):
        origen = self.ORIGENES[self.parameterAsEnum(parameters, self.GLIM, context)]
        if origen == "gdb" and not os.path.isdir(self.parameterAsFile(parameters, self.GDB, context) or ""):
            return False, tr("Indica la carpeta LiMW_GIS 2015.gdb.")
        if origen == "zip" and not os.path.isfile(self.parameterAsFile(parameters, self.ZIP, context) or ""):
            return False, tr("Indica el .zip de GLiM.")
        if origen == "no" and not self.parameterAsBool(parameters, self.MRDS, context):
            return False, tr("No hay nada que descargar: marca el MRDS o elige un origen para GLiM.")
        return super().checkParameterValues(parameters, context)

    def processAlgorithm(self, parameters, context, feedback):
        destino = carpeta()
        os.makedirs(destino, exist_ok=True)
        feedback.pushInfo(tr("Carpeta de los datos mundiales: {c}").format(c=destino))
        origen = self.ORIGENES[self.parameterAsEnum(parameters, self.GLIM, context)]
        hacer_mrds = self.parameterAsBool(parameters, self.MRDS, context)
        tramos = (hacer_mrds and 1) + (origen != "no" and (3 if origen == "descargar" else 2))
        hecho = [0]

        def avance(fraccion):
            feedback.setProgress(100.0 * (hecho[0] + min(max(fraccion, 0.0), 1.0)) / max(tramos, 1))

        def bytes_(leidos, total):
            avance(leidos / total if total else 0.0)

        if hacer_mrds:
            t = time.time()
            zp = os.path.join(destino, "mrds-trim.zip")
            feedback.pushInfo(tr("MRDS: descargando {u}…").format(u=mundial.MRDS_TRIM_URL))
            try:
                n_bytes = mundial.descargar(mundial.MRDS_TRIM_URL, zp, progreso=bytes_, cancelado=feedback.isCanceled)
                feedback.pushInfo(tr("  {mb:.1f} MB descargados; convirtiendo…").format(mb=n_bytes / 1e6))
                n = mundial.construir_mrds_codigos(zp, os.path.join(destino, MRDS_NPZ))
            except InterruptedError:
                raise QgsProcessingException(tr("Cancelado."))
            except (OSError, ValueError) as e:
                raise QgsProcessingException(tr("No se pudo descargar o convertir el MRDS del USGS: {e}").format(e=e))
            finally:
                if os.path.exists(zp):
                    os.remove(zp)
            feedback.pushInfo(tr("  MRDS listo: {n} indicios ({t:.0f} s).").format(n=n, t=time.time() - t))
            hecho[0] += 1
            avance(0)

        if origen != "no":
            t = time.time()
            borrar = None
            if origen == "descargar":
                fuente = os.path.join(destino, "LiMW_GIS 2015.gdb.zip")
                feedback.pushInfo(tr("GLiM: descargando el fichero oficial (1,1 GB; enlace de {p})…").format(p=mundial.GLIM_PAGINA))
                try:
                    mundial.descargar(mundial.GLIM_URL, fuente, progreso=bytes_, cancelado=feedback.isCanceled)
                except InterruptedError:
                    raise QgsProcessingException(tr("Cancelado."))
                except OSError as e:
                    raise QgsProcessingException(tr("No se pudo descargar GLiM: {e}").format(e=e))
                hecho[0] += 1
                if not self.parameterAsBool(parameters, self.CONSERVAR, context):
                    borrar = fuente
            else:
                fuente = self.parameterAsFile(parameters, self.GDB if origen == "gdb" else self.ZIP, context)
            feedback.pushInfo(tr("GLiM: convirtiendo {f} a una malla de 30″ (unos minutos)…").format(f=fuente))
            try:
                mundial.construir_glim(fuente, os.path.join(destino, GLIM_TIF),
                                       progreso=lambda p, _t: avance(p / 100.0), cancelado=feedback.isCanceled)
            except InterruptedError:
                raise QgsProcessingException(tr("Cancelado."))
            except (OSError, RuntimeError) as e:
                raise QgsProcessingException(tr("No se pudo convertir GLiM: {e}").format(e=e))
            finally:
                if borrar and os.path.exists(borrar):
                    os.remove(borrar)
            if origen == "descargar" and not borrar:
                QgsSettings().setValue(AJUSTE_ZIP_GLIM, fuente)      # «Contexto de la zona» lo usa para el detalle
                feedback.pushInfo(tr("  El .zip se conserva en {f}: «Contexto de la zona» lo usa para el recorte por "
                                     "polígonos.").format(f=fuente))
            feedback.pushInfo(tr("  GLiM listo ({t:.0f} s).").format(t=time.time() - t))
        feedback.setProgress(100)
        feedback.pushInfo(tr("Listo. {estado}").format(estado=estado()))
        return {self.CARPETA_OUT: destino}

    def createInstance(self):
        return ILEDatosMundiales()
