"""Definición de sensores: bandas, centro (µm), resolución nativa y cómo pasar de número digital a reflectancia."""

# Sentinel-2 MSI. Reflectancia L2A = (DN + BOA_ADD_OFFSET) / BOA_QUANTIFICATION_VALUE.
# Desde la línea base 04.00 (25-01-2022) el offset es -1000; antes era 0.
SENTINEL2 = {
    "nombre": "Sentinel-2 L2A",
    "bandas": {
        "B01": (0.443, 60), "B02": (0.490, 10), "B03": (0.560, 10), "B04": (0.665, 10), "B05": (0.705, 20),
        "B06": (0.740, 20), "B07": (0.783, 20), "B08": (0.842, 10), "B8A": (0.865, 20), "B09": (0.945, 60),
        "B11": (1.610, 20), "B12": (2.190, 20),
    },
    "cuantificacion": 10000.0,
    "offset_desde_2022": -1000.0,
    "fecha_cambio_offset": "2022-01-25",
    # Claves de los recursos COG de Earth Search (AWS) para cada banda
    "earthsearch": {"B01": "coastal", "B02": "blue", "B03": "green", "B04": "red", "B05": "rededge1", "B06": "rededge2",
                    "B07": "rededge3", "B08": "nir", "B8A": "nir08", "B09": "nir09", "B11": "swir16", "B12": "swir22",
                    "SCL": "scl"},
}

# Clases de la capa SCL de Sentinel-2 L2A
SCL = {0: "sin dato", 1: "saturado o defectuoso", 2: "zona oscura", 3: "sombra de nube", 4: "vegetación",
       5: "suelo desnudo", 6: "agua", 7: "sin clasificar", 8: "nube prob. media", 9: "nube prob. alta",
       10: "cirro", 11: "nieve"}
SCL_VALIDO_POR_DEFECTO = (4, 5, 7)

# Landsat 8/9 OLI Collection 2 Level-2. Reflectancia = DN * 0.0000275 - 0.2
LANDSAT_C2L2 = {
    "nombre": "Landsat 8/9 C2 L2",
    "bandas": {"B1": (0.443, 30), "B2": (0.482, 30), "B3": (0.561, 30), "B4": (0.655, 30), "B5": (0.865, 30),
               "B6": (1.609, 30), "B7": (2.201, 30)},
    "escala": 0.0000275,
    "offset": -0.2,
    # Bits de QA_PIXEL que invalidan el píxel: 0 relleno, 1 nube dilatada, 2 cirro, 3 nube, 4 sombra, 5 nieve
    "qa_bits_invalidos": (0, 1, 2, 3, 4, 5),
    "qa_bit_agua": 7,
}

# Landsat 4-5 TM y 7 ETM+ Collection 2 Level-2 (archivo 1984-2013; mismas escalas y QA_PIXEL que OLI).
# Es el sensor con el que se definieron los cocientes y el ACP clásicos (Sabins 1999, Loughlin 1991).
# Landsat 7 tiene franjas sin dato desde el fallo del SLC (31-05-2003): la mediana de varias fechas las rellena.
LANDSAT_TM = {
    "nombre": "Landsat 4-5 TM / 7 ETM+ C2 L2",
    "bandas": {"B1": (0.485, 30), "B2": (0.560, 30), "B3": (0.660, 30), "B4": (0.830, 30), "B5": (1.650, 30),
               "B7": (2.215, 30)},
    "escala": 0.0000275,
    "offset": -0.2,
    "qa_bits_invalidos": (0, 1, 3, 4, 5),
    "qa_bit_agua": 7,
}

# ASTER L1T (Terra). Número digital -> radiancia: L = (DN - 1) · UCC (por banda y ganancia; ASTER User Handbook v2).
# VNIR/SWIR -> reflectancia TOA: ρ = π · L · d² / (ESUN · cos θz). TIR: se trabaja en radiancia (los índices son cocientes).
# El SWIR (bandas 4-9) dejó de funcionar en abril de 2008: solo el archivo 2000-2008 tiene SWIR útil.
ASTER = {
    "nombre": "ASTER L1T",
    "bandas": {"B01": (0.556, 15), "B02": (0.661, 15), "B3N": (0.807, 15), "B04": (1.656, 30), "B05": (2.167, 30),
               "B06": (2.209, 30), "B07": (2.262, 30), "B08": (2.336, 30), "B09": (2.400, 30),
               "B10": (8.291, 90), "B11": (8.634, 90), "B12": (9.075, 90), "B13": (10.657, 90), "B14": (11.318, 90)},
    "ucc": {"B01": {"HGH": 0.676, "NOR": 1.688, "LO1": 2.25}, "B02": {"HGH": 0.708, "NOR": 1.415, "LO1": 1.89},
            "B3N": {"HGH": 0.423, "NOR": 0.862, "LO1": 1.15}, "B04": {"HGH": 0.1087, "NOR": 0.2174, "LO1": 0.290, "LO2": 0.290},
            "B05": {"HGH": 0.0348, "NOR": 0.0696, "LO1": 0.0925, "LO2": 0.409}, "B06": {"HGH": 0.0313, "NOR": 0.0625, "LO1": 0.0830, "LO2": 0.390},
            "B07": {"HGH": 0.0299, "NOR": 0.0597, "LO1": 0.0795, "LO2": 0.332}, "B08": {"HGH": 0.0209, "NOR": 0.0417, "LO1": 0.0556, "LO2": 0.245},
            "B09": {"HGH": 0.0159, "NOR": 0.0318, "LO1": 0.0424, "LO2": 0.265},
            "B10": {"NOR": 6.822e-3}, "B11": {"NOR": 6.780e-3}, "B12": {"NOR": 6.590e-3}, "B13": {"NOR": 5.693e-3}, "B14": {"NOR": 5.225e-3}},
    "esun": {"B01": 1848, "B02": 1549, "B3N": 1114, "B04": 225.4, "B05": 86.63, "B06": 81.85, "B07": 74.85, "B08": 66.49, "B09": 59.85},
    # Recursos COG en Planetary Computer (aster-l1t): asset -> bandas que contiene, en orden
    "assets": {"VNIR": ["B01", "B02", "B3N"], "SWIR": ["B04", "B05", "B06", "B07", "B08", "B09"],
               "TIR": ["B10", "B11", "B12", "B13", "B14"]},
}

# Equivalencias de numeración usadas en la tabla ILE_Resumen.xlsx (número de banda → nombre interno)
NUMERACION = {
    "sentinel2": {"1": "B01", "2": "B02", "3": "B03", "4": "B04", "5": "B05", "6": "B06", "7": "B07", "8": "B08",
                  "8A": "B8A", "9": "B09", "11": "B11", "12": "B12"},
    "landsat_oli": {str(i): f"B{i}" for i in range(1, 8)},
    "landsat_tm": {"1": "B1", "2": "B2", "3": "B3", "4": "B4", "5": "B5", "7": "B7"},
    "aster": {"1": "B01", "2": "B02", "3N": "B3N", **{str(i): f"B{i:02d}" for i in range(4, 15)}},
}

SENSORES = {"sentinel2": SENTINEL2, "landsat_oli": LANDSAT_C2L2, "landsat_tm": LANDSAT_TM, "aster": ASTER}

# Composición en color natural (o falso color si no hay azul) para el fondo de los mapas
COLOR_NATURAL = {"sentinel2": ("B04", "B03", "B02"), "landsat_oli": ("B4", "B3", "B2"), "landsat_tm": ("B3", "B2", "B1"),
                 "aster": ("B3N", "B02", "B01")}
