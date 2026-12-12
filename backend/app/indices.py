"""Lista de índices e erro de imagem (sem depender do rasterio, para o site de consulta)."""

INDICES = {
    "CC": {"nome": "Cobertura vegetal", "unidade": "%", "casas": 1},
    "ExG": {"nome": "Excesso de verde", "unidade": "", "casas": 3},
    "ExGR": {"nome": "ExG − ExR", "unidade": "", "casas": 3},
    "VARI": {"nome": "VARI", "unidade": "", "casas": 3},
    "GLI": {"nome": "GLI", "unidade": "", "casas": 3},
    "NGRDI": {"nome": "NGRDI", "unidade": "", "casas": 3},
    "MGRVI": {"nome": "MGRVI", "unidade": "", "casas": 3},
    "RGBVI": {"nome": "RGBVI", "unidade": "", "casas": 3},
    "ExGveg": {"nome": "ExG da planta", "unidade": "", "casas": 3},
    "TGI": {"nome": "TGI", "unidade": "", "casas": 3},
    "NGBDI": {"nome": "NGBDI", "unidade": "", "casas": 3},
    # cor da planta no espaço CIELab (só pixels de planta)
    "LAB_L": {"nome": "Claridade da planta (L*)", "unidade": "", "casas": 1},
    "LAB_A": {"nome": "Verde da planta (a*)", "unidade": "", "casas": 2, "inv": True},
    "LAB_B": {"nome": "Amarelo da planta (b*)", "unidade": "", "casas": 2},
    # sintomas de doença (estria vermelha, ferrugem...): cor do dossel, sem o solo entre as linhas
    "SINT": {"nome": "Sintoma avermelhado no dossel", "unidade": "%", "casas": 2, "inv": True},
    "ExR": {"nome": "Excesso de vermelho do dossel", "unidade": "", "casas": 3, "inv": True},
    "RCC": {"nome": "Fração do vermelho do dossel", "unidade": "", "casas": 4, "inv": True},
    "GRVI": {"nome": "GRVI do dossel", "unidade": "", "casas": 3},
    # plantas daninhas na parcela (ex.: grama-seda), separadas da cana pela posição na entrelinha, cor e textura
    "SOLO": {"nome": "Solo visível", "unidade": "%", "casas": 1, "inv": True},
    "MATO": {"nome": "Mato (plantas daninhas)", "unidade": "%", "casas": 1, "inv": True},
    # por parcela (não entram na grade)
    "FALHA": {"nome": "Falhas de plantio", "unidade": "%", "casas": 1, "parcela": True},
    "FALHA_MHA": {"nome": "Falhas por hectare", "unidade": "m/ha", "casas": 0, "parcela": True, "inv": True},
    "FALHA_N": {"nome": "Número de falhas por 100 m de linha", "unidade": "", "casas": 1, "parcela": True, "inv": True},
    "ESTANDE": {"nome": "Estande (linha com cana por hectare)", "unidade": "m/ha", "casas": 0, "parcela": True},
    "ALT": {"nome": "Altura de plantas", "unidade": "m", "casas": 2, "parcela": True},
    "ALT_P50": {"nome": "Altura mediana do dossel", "unidade": "m", "casas": 2, "parcela": True},
    "ALT_CV": {"nome": "Desuniformidade da altura (CV)", "unidade": "%", "casas": 1, "parcela": True, "inv": True},
    "CRESC": {"nome": "Crescimento em altura desde o voo anterior", "unidade": "cm/dia", "casas": 2, "parcela": True},
    "VOL": {"nome": "Volume do dossel (cobertura × altura)", "unidade": "m³/m²", "casas": 3, "parcela": True},
    # textura do dossel (matriz de coocorrência, GLCM), por parcela
    "TEX_CON": {"nome": "Textura: contraste", "unidade": "", "casas": 2, "parcela": True},
    "TEX_HOM": {"nome": "Textura: homogeneidade", "unidade": "", "casas": 3, "parcela": True},
    "TEX_ENT": {"nome": "Textura: entropia", "unidade": "bits", "casas": 2, "parcela": True},
    # multiespectrais (só quando o ortomosaico tem as bandas)
    "NDVI": {"nome": "NDVI", "unidade": "", "casas": 3},
    "NDRE": {"nome": "NDRE", "unidade": "", "casas": 3},
    "GNDVI": {"nome": "GNDVI", "unidade": "", "casas": 3},
}

# índices calculados pixel a pixel (média na parcela e na grade)
PIXEL_INDICES = [k for k, v in INDICES.items() if not v.get("parcela")]

# índices calculados só nos pixels do dossel (planta verde + sintoma): média ponderada pelo nº desses pixels
DOSSEL = ["SINT", "ExR", "RCC", "GRVI"]

# índices médios só dos pixels de planta: média ponderada pelo nº desses pixels (n × CC)
PLANTA = ["ExGveg", "LAB_L", "LAB_A", "LAB_B"]

# bandas padrão: vermelho, verde, azul nas bandas 1, 2 e 3; sem RedEdge e NIR
BANDAS_PADRAO = {"r": 1, "g": 2, "b": 3, "re": 0, "nir": 0}


class RasterError(Exception):
    pass
