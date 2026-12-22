"""ile_core — núcleo común de ILE (Índices Litológicos Espectrales).

Solo depende de GDAL (osgeo) y numpy, que vienen con cualquier QGIS: lo usan el plugin ILE Free y el programa ILE Pro.

Módulos:
    sensores   bandas, longitudes de onda y escalas de cada sensor
    lectura    abrir escenas (S2 L2A: SAFE.zip / SAFE / carpeta de TIF / COG en la nube; Landsat C2 L2 local o en la nube;
               ASTER L1T en la nube) en una malla común
    mascaras   nubes, sombras, agua, vegetación
    indices    evaluar las expresiones del catálogo de forma segura
    pca        análisis de componentes principales dirigido (técnica de Crósta)
    catalogo   cargar el catálogo (índices, ACP, RGB) y filtrarlo por sensor y nivel (free/pro)
    salida     escribir GeoTIFF con nodata y metadatos; estadísticas para los estilos
    contexto   relieve y geomorfología (Copernicus DEM), geología (Macrostrat, IGME, GLiM) e indicios (USGS MRDS)
    aster_l2   emisividad de superficie ASTER AST_05 (NASA LP DAAC, con cuenta de Earthdata) para las bandas térmicas
    validacion ¿caen los puntos conocidos en valores altos? (AUC y p por permutación, Spearman, por clases)
"""
__version__ = "0.5.0"
