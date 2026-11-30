# -*- coding: utf-8 -*-
"""
Centro Logístico de Simulação Meteorológica
Copyright (c) 1995-2026, Instituto de Controle do Espaço Aéreo

test_nwc_desenho
testes unitários do desenho dos frames (paleta única para todos os backends)

2026.nov  mlabru  initial version (Linux/Python), unificação de test_ofl_desenho e
                  dos testes de desenho de test_unt_backend_comum
"""
# < matplotlib backend >-----------------------------------------------------------------
# força um backend não-interativo antes que o nwc_desenho importe
# matplotlib.pyplot, evitando falha em ambiente sem display (headless/CI)

import matplotlib
matplotlib.use("Agg")

# < imports >----------------------------------------------------------------------------

# python library
import pathlib

# numPy
import numpy as np

# matplotlib
import matplotlib.pyplot as plt

# cartopy
import cartopy.crs as ccrs

# pytest
import pytest

# model
import cls_common.nowcast.nwc_backend_comum as obc
import cls_common.nowcast.nwc_desenho as ode
import cls_common.nowcast.nwc_mapa as om

# < fixtures >---------------------------------------------------------------------------

@pytest.fixture(autouse=True, scope="module")
def _cache_mapa_temporario(tmp_path_factory):
    # os testes que plotam não podem gravar o cache de feições (nwc_mapa) no HOME
    # do usuário: aponta para um diretório temporário do módulo
    lmp = pytest.MonkeyPatch()
    lmp.setenv(om.CS_VARIAVEL_CACHE, str(tmp_path_factory.mktemp("cls_mapa")))
    yield
    lmp.undo()

# -------------------------------------------------------------------------------------
@pytest.fixture
def ft_radar():
    # (latitude, longitude, altitude, raio do mapa em km)
    return obc.GeometriaRadar(-30.0, -52.0, 200.0, 240.0)

# < esconde_valores_baixos >-------------------------------------------------------------

def test_esconde_valores_baixos_nao_altera_o_original():
    lnp = np.array([[5., 10., 40.]])

    lnp_exibido = ode.esconde_valores_baixos(lnp)

    assert np.isnan(lnp_exibido[0, 0])
    assert [10., 40.] == lnp_exibido[0, 1:].tolist()
    assert 5. == lnp[0, 0]

# < desenha_campo >----------------------------------------------------------------------

def test_desenha_campo_usa_paleta_e_escala_fixas(ft_radar):
    lt_caixa = obc.calcula_caixa_geografica(ft_radar)
    lfigura = plt.figure()
    leixo = plt.axes(projection=ccrs.PlateCarree())

    try:
        ode.desenha_campo(leixo, np.full((4, 4), 50.0), lt_caixa, "t")

        limagem = leixo.get_images()[0]
        assert ode.CS_PALETA_CORES == limagem.get_cmap().name
        assert (ode.CF_DBZ_MIN_EXIBIDO, ode.CF_DBZ_MAX_EXIBIDO) == limagem.get_clim()
        assert "t" == leixo.get_title()

    finally:
        plt.close(lfigura)

# < salva_um_frame / salva_frames_da_previsao >------------------------------------------

def test_salva_um_frame_grava_o_png(ft_radar, tmp_path):
    lpth_png = tmp_path / "frame.png"

    ode.salva_um_frame(np.full((10, 10), 30.0), ft_radar, "um frame", str(lpth_png))

    assert lpth_png.exists()
    assert lpth_png.read_bytes().startswith(b"\x89PNG")
    # a figura é liberada depois de gravada
    assert [] == plt.get_fignums()

# -------------------------------------------------------------------------------------
def test_salva_frames_grava_um_png_por_passo(ft_radar, tmp_path, monkeypatch):
    lnp_previsao = np.full((2, 10, 10), 30.0)
    ls_prefixo = str(tmp_path / "nowcast")
    llst_titulos = []

    lf_desenha_original = ode.desenha_campo

    def _desenha(fax, fnp, ft_caixa, fs_titulo):
        llst_titulos.append(fs_titulo)
        lf_desenha_original(fax, fnp, ft_caixa, fs_titulo)

    monkeypatch.setattr(ode, "desenha_campo", _desenha)

    ode.salva_frames_da_previsao(lnp_previsao, ft_radar, "teste", 10, ls_prefixo)

    assert pathlib.Path(f"{ls_prefixo}_01.png").exists()
    assert pathlib.Path(f"{ls_prefixo}_02.png").exists()
    assert ["Nowcast +10 min (Raio 240km) [teste]",
            "Nowcast +20 min (Raio 240km) [teste]"] == llst_titulos

# -------------------------------------------------------------------------------------
def test_salva_frames_desenha_cada_passo_no_seu_arquivo(ft_radar, tmp_path, monkeypatch):
    # o passo N (posição N-1 do array) vai para <prefixo>_NN.png
    lnp_previsao = np.stack([np.full((4, 4), 20.0), np.full((4, 4), 40.0)])
    llst_chamadas = []

    def _salva(fnp, ft_rad, fs_titulo, fs_png):
        llst_chamadas.append((float(fnp[0, 0]), pathlib.Path(fs_png).name))

    monkeypatch.setattr(ode, "salva_um_frame", _salva)

    ode.salva_frames_da_previsao(lnp_previsao, ft_radar, "x", 10, str(tmp_path / "p"))

    assert [(20.0, "p_01.png"), (40.0, "p_02.png")] == llst_chamadas

# < separação cálculo / desenho >--------------------------------------------------------

def test_backend_comum_nao_desenha():
    # o desenho é responsabilidade de quem chama o backend (paleta única): as
    # peças comuns dos backends não importam matplotlib/cartopy nem o desenho
    lpth_nowcast = pathlib.Path(ode.__file__).parent
    llst_imports = []

    for ls_linha in (lpth_nowcast / "nwc_backend_comum.py").read_text().splitlines():
        if ls_linha.startswith(("import ", "from ")):
            llst_imports.append(ls_linha)

    ls_imports = "\n".join(llst_imports)

    for ls_proibido in ("matplotlib", "cartopy", "nwc_desenho", "nwc_mapa",
                        "pysteps.visualization"):
        assert ls_proibido not in ls_imports, ls_proibido

# < the end >----------------------------------------------------------------------------
