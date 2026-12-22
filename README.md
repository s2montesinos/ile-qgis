# ILE — Spectral Lithological Indices (QGIS plugin)

*Español más abajo.*

**ILE** is a QGIS plugin for geological and mineral‑exploration mapping with **free satellite imagery** — no scene downloads, no accounts. It computes **spectral lithological indices**, **directed principal components (Crósta technique)** and classic **RGB composites** from **Sentinel‑2**, **Landsat** (8/9 and the 4‑5/7 archive) and **ASTER**, and helps you interpret and validate them.

- **Reads only your study area** straight from the open archives and takes the per‑pixel median of up to 10 dates: Sentinel‑2 L2A (AWS Earth Search), Landsat 8/9 and 4‑5 TM / 7 ETM+ C2 L2 and ASTER L1T (Microsoft Planetary Computer). Or from a **downloaded scene** (`.SAFE.zip`, `.SAFE` folder, band folder, Landsat C2 L2 `.tar`/folder).
- **Correct reflectance**: Sentinel‑2 baseline‑04.00 offset (2022), ASTER per‑band gain calibration. **Masks** clouds, shadows, vegetation and water.
- **ASTER** adds 6 SWIR (2000–2008) and 5 thermal bands: Al‑OH (sericite/illite), kaolinite, alunite, Mg‑OH, carbonates, quartz, silica and mafic rocks (19 indices). Optional **AST_05 surface emissivity** for the thermal indices with a free NASA Earthdata account.
- **Ready‑to‑interpret maps**: each result loads grouped over a natural‑colour backdrop with two data‑driven styles (robust‑z anomalies and continuous) and family colours. Every layer states **what it measures and what it can NOT distinguish**.
- **One‑click full analysis**: indices + directed PCA + RGB + exploration targets + area context + validation, all at once.
- **Area context**: relief and geomorphology (Copernicus DEM GLO‑30), geological map (Macrostrat; MAGNA 50 from IGME in Spain), world lithology (GLiM) and USGS mineral occurrences (MRDS), with the EU strategic/critical raw‑materials flag (Regulation (EU) 2024/1252).
- **Validation with known points**: AUC and permutation p against chance, confidence interval, spatial block resampling, Spearman correlation with grade, commodity filter and a relief **control** (warns when the relief explains the points as well as the index), plus a success‑rate curve.
- **No external dependencies**: only GDAL and numpy, shipped with QGIS. English and Spanish interface.

## Requirements
QGIS **3.40 or newer**, including **QGIS 4.x (Qt6)**. No extra Python packages.

## Install
- **From the QGIS Official Plugin Repository** (recommended): *Plugins → Manage and Install Plugins → All*, search for **ILE**. Enable *“Show also experimental plugins”* while it is marked experimental.
- **From the ZIP**: download `ILE_<version>.zip` from the [Releases](https://github.com/s2montesinos/ile-qgis/releases) and use *Plugins → Manage and Install Plugins → Install from ZIP*.

After install you get the **ILE** menu and toolbar icon (main entry: *Full analysis (one click)*) and the **ILE** group in the *Processing Toolbox* (7 algorithms, usable in batch and in the Graphical Modeler).

## What each index measures (and what it cannot)
A multispectral index measures a **family of absorptions**, not a single mineral. Sentinel‑2 and Landsat have only two SWIR bands, so they do not separate kaolinite from dickite/montmorillonite, nor calcite from dolomite. ASTER separates groups. The full table (per satellite, with references and “what it can NOT distinguish”) is in the plugin help: *Plugins → ILE → “What each index can and cannot distinguish”*.

## License
GPL v3 or later (see `LICENSE` and `NOTICE`). "ILE" and "GEODIM" are trademarks of GEODIM. ILE Free (this plugin) is the open-source edition; **ILE Pro** is GEODIM's much more complete and advanced standalone **desktop application** for mineral exploration (commercial, not distributed here) — for projects, demos or licensing, **contact GEODIM**. © 2024–2026 Salomón Montesinos Melendo — [GEODIM](https://www.geodim.es).

---

## ILE — Índices Litológicos Espectrales (complemento de QGIS)

Complemento de QGIS para exploración geológica y minera con **imágenes gratuitas**, **sin descargar escenas ni crear cuentas**. Calcula **índices litológicos espectrales**, **componentes principales dirigidas (técnica de Crósta)** y **composiciones RGB** con **Sentinel‑2**, **Landsat** (8/9 y el archivo 4‑5/7) y **ASTER**, y ayuda a interpretarlos y validarlos.

- Lee **solo tu zona de estudio** de los archivos abiertos (mediana de hasta 10 fechas) o de una escena descargada.
- Reflectancia correcta (offset de Sentinel‑2, ganancia de ASTER), máscaras de nubes, sombras, vegetación y agua.
- **ASTER**: 19 índices con SWIR y térmico; emisividad **AST_05** opcional con cuenta gratuita de NASA Earthdata.
- **Análisis completo de un clic**: índices + ACP dirigida + RGB + objetivos de exploración + contexto + validación.
- **Contexto de la zona**: relieve y geomorfología (Copernicus DEM), geología (Macrostrat; MAGNA 50 del IGME en España), litología mundial (GLiM) e indicios del USGS (MRDS), con la marca de materias primas estratégicas/fundamentales de la UE (Reglamento (UE) 2024/1252).
- **Validación con puntos conocidos**: AUC y p por permutación, intervalo de confianza, bloques espaciales, correlación con la ley, filtro por materia prima y **control del relieve**, más la curva de tasa de éxito.
- **Honesto**: cada capa dice qué mide, cómo leerla y **qué no puede distinguir**.
- **Sin dependencias externas**: solo GDAL y numpy (los que trae QGIS). Interfaz en español e inglés.

**Requisitos:** QGIS **3.40 o posterior**, incluido **QGIS 4.x (Qt6)**.

**Instalación:** desde el **Repositorio oficial de complementos de QGIS** (busca *ILE*; activa “Mostrar también los complementos experimentales”), o *Complementos → Instalar a partir de ZIP* con `ILE_<versión>.zip`.

**Licencia:** GPL v3 o posterior (ver `LICENSE` y `NOTICE`). «ILE» y «GEODIM» son marcas de GEODIM. ILE Free (este complemento) es la edición de código abierto; **ILE Pro** es la aplicación de **escritorio** de GEODIM, mucho más completa y desarrollada, para exploración mineral (comercial, no se distribuye aquí): para proyectos, demos o licencias, **contacta con GEODIM**. © 2024–2026 Salomón Montesinos Melendo — [GEODIM](https://www.geodim.es).
