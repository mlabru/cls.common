# -*- coding: utf-8 -*-
"""
Centro Logístico de Simulação Meteorológica
Copyright (c) 1995-2026, Instituto de Controle do Espaço Aéreo

test_nwc_makgif
testes unitários de cls_common.nowcast.nwc_makgif (decisão de gerar/regenerar GIF
por backend, GIF montado com persistência, --idade-minima e orquestração de
gera_gifs/main), com utl_gifs stubado via monkeypatch onde não importa a imagem

2026.nov  mlabru  initial version (Linux/Python), unificação de test_oflMakGIF e test_untMakGIF
"""
# < imports >----------------------------------------------------------------------------

# python library
import json
import os
import pathlib
import time
import types

# PIL
from PIL import Image

# pytest
import pytest

# model
import cls_common.nowcast.nwc_makgif as omg

# < fixtures >---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def idade_minima_restaurada(monkeypatch):
    """
    gera_gifs altera o global gi_idade_minima_frame: o monkeypatch o restaura ao
    fim de cada teste, para um teste não vazar a idade mínima no seguinte.
    """
    monkeypatch.setattr(omg, "gi_idade_minima_frame", omg.CI_IDADE_MINIMA_FRAME_SEGUNDOS)

# -------------------------------------------------------------------------------------
def _args(fpth_image, fpth_saida, fs_fname="nowcast.gif",
          ff_idade_minima=omg.CI_IDADE_MINIMA_FRAME_SEGUNDOS):
    """
    argumentos de gera_gifs (o que arg_parse devolveria).
    """
    return types.SimpleNamespace(image=str(fpth_image), saida=str(fpth_saida),
                                 fname=fs_fname, idade_minima=ff_idade_minima)

# -------------------------------------------------------------------------------------
def _png(fpth: pathlib.Path, ft_cor: tuple, ff_idade_s: float=60) -> None:
    """
    PNG pequeno real, com mtime ff_idade_s no passado (60 s: passa pela idade mínima).
    """
    fpth.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (100, 80), ft_cor).save(fpth)

    lf_antigo = time.time() - ff_idade_s
    os.utime(fpth, (lf_antigo, lf_antigo))

# -------------------------------------------------------------------------------------
def _referencia(fpth_base: pathlib.Path, flst_backends: list,
                flst_paineis: list=None) -> None:
    """
    grava o referencia.json do oflMain.py/untMain.py ("paineis" só no oflMain).
    """
    ldct_ref = {"radar": "CGU", "alcance": 250, "referencia": 1_781_000_000,
                "target": 1_781_000_600, "timestep_min": 10, "num_passos": 3,
                "backends": flst_backends}
    if flst_paineis is not None:
        ldct_ref["paineis"] = flst_paineis

    fpth_base.mkdir(parents=True, exist_ok=True)
    (fpth_base / omg.CS_ARQUIVO_REFERENCIA).write_text(json.dumps(ldct_ref))

# < gera_gif_do_diretorio >--------------------------------------------------------------

def test_gera_gif_do_diretorio_menos_de_3_frames_nao_gera_gif(monkeypatch):
    llst_cria_calls = []

    monkeypatch.setattr(omg.utg, "arquivos_estaveis", lambda *a, **k: ["a.png", "b.png"])
    monkeypatch.setattr(omg.utg, "precisa_regerar", lambda *a, **k: True)
    monkeypatch.setattr(omg.utg, "cria_gif", lambda *a, **k: llst_cria_calls.append(a))

    omg.gera_gif_do_diretorio(pathlib.Path("/fake/in"), pathlib.Path("/fake/out.gif"))

    assert 0 == len(llst_cria_calls)

# -------------------------------------------------------------------------------------
def test_gera_gif_do_diretorio_gif_ja_atualizado_nao_regenera(monkeypatch):
    llst_cria_calls = []

    monkeypatch.setattr(omg.utg, "arquivos_estaveis",
                        lambda *a, **k: ["a.png", "b.png", "c.png"])
    monkeypatch.setattr(omg.utg, "precisa_regerar", lambda *a, **k: False)
    monkeypatch.setattr(omg.utg, "cria_gif", lambda *a, **k: llst_cria_calls.append(a))

    omg.gera_gif_do_diretorio(pathlib.Path("/fake/in"), pathlib.Path("/fake/out.gif"))

    assert 0 == len(llst_cria_calls)

# -------------------------------------------------------------------------------------
def test_gera_gif_do_diretorio_gera_gif_quando_necessario(monkeypatch, tmp_path):
    llst_cria_calls = []

    monkeypatch.setattr(omg.utg, "arquivos_estaveis",
                        lambda *a, **k: ["a.png", "b.png", "c.png"])
    monkeypatch.setattr(omg.utg, "precisa_regerar", lambda *a, **k: True)

    def _falso_cria_gif(flst, fpth):
        llst_cria_calls.append(fpth)
        pathlib.Path(fpth).write_bytes(b"GIF89a")

    monkeypatch.setattr(omg.utg, "cria_gif", _falso_cria_gif)

    lpth_out = tmp_path / "sub" / "out.gif"
    omg.gera_gif_do_diretorio(tmp_path / "in", lpth_out)

    assert 1 == len(llst_cria_calls)
    # diretório de saída deve ter sido criado antes de gerar o GIF
    assert lpth_out.parent.is_dir()
    # gravado num temporário e renomeado para o destino (grava_gif_atomico)
    assert llst_cria_calls[0] != lpth_out
    assert b"GIF89a" == lpth_out.read_bytes()
    assert [lpth_out] == list(lpth_out.parent.iterdir())

# -------------------------------------------------------------------------------------
def test_gera_gif_do_diretorio_usa_a_idade_minima_em_vigor(monkeypatch):
    llst_idades = []

    def _falso_arquivos_estaveis(fs_pasta, fs_tipo, fi_idade):
        llst_idades.append(fi_idade)
        return []

    monkeypatch.setattr(omg.utg, "arquivos_estaveis", _falso_arquivos_estaveis)
    monkeypatch.setattr(omg, "gi_idade_minima_frame", 0)

    omg.gera_gif_do_diretorio(pathlib.Path("/fake/in"), pathlib.Path("/fake/out.gif"))

    assert [0] == llst_idades

# < gera_gifs — uso antigo (pasta plana, sem subdiretórios de backend) >-----------------

def test_gera_gifs_pasta_plana_gera_um_unico_gif(monkeypatch, tmp_path):
    lpth_image = tmp_path / "flat"
    lpth_image.mkdir()

    llst_calls = []
    monkeypatch.setattr(omg, "gera_gif_do_diretorio",
                        lambda fpth_in, fpth_out: llst_calls.append((fpth_in, fpth_out)))

    omg.gera_gifs(_args(lpth_image, tmp_path / "saida"))

    assert 1 == len(llst_calls)
    lpth_in, lpth_out = llst_calls[0]
    assert lpth_image == lpth_in
    assert (tmp_path / "saida" / "nowcast.gif") == lpth_out

# -------------------------------------------------------------------------------------
def test_gera_gifs_pasta_inexistente_nao_levanta(monkeypatch, tmp_path):
    llst_calls = []
    monkeypatch.setattr(omg, "gera_gif_do_diretorio",
                        lambda fpth_in, fpth_out: llst_calls.append((fpth_in, fpth_out)))

    omg.gera_gifs(_args(tmp_path / "nao-existe", tmp_path / "saida"))

    # uso antigo: mesmo sem a pasta existir, tenta gerar um único GIF
    assert 1 == len(llst_calls)

# < gera_gifs — uso novo (um subdiretório por backend) >---------------------------------

@pytest.mark.parametrize("ft_backends", [("pysteps", "opencv"),     # 25.oflow
                                         ("pytorch", "rainnet")])   # 25.u-net
def test_gera_gifs_gera_um_gif_por_backend(monkeypatch, tmp_path, ft_backends):
    lpth_base = tmp_path / "base"

    for ls_backend in ft_backends:
        lpth_backend = lpth_base / ls_backend
        lpth_backend.mkdir(parents=True)
        (lpth_backend / "nowcast_01.png").write_bytes(b"\x89PNG")

    llst_calls = []
    monkeypatch.setattr(omg, "gera_gif_do_diretorio",
                        lambda fpth_in, fpth_out: llst_calls.append((fpth_in, fpth_out)))

    omg.gera_gifs(_args(lpth_base, tmp_path / "saida"))

    assert 2 == len(llst_calls)

    ldct_out_by_backend = {fpth_in.name: fpth_out for fpth_in, fpth_out in llst_calls}
    for ls_backend in ft_backends:
        assert ((tmp_path / "saida" / f"nowcast_{ls_backend}.gif")
                == ldct_out_by_backend[ls_backend])

# -------------------------------------------------------------------------------------
def test_gera_gifs_falha_em_um_backend_nao_impede_os_demais(monkeypatch, tmp_path):
    lpth_base = tmp_path / "base"

    for ls_backend in ("pytorch", "rainnet"):
        lpth_backend = lpth_base / ls_backend
        lpth_backend.mkdir(parents=True)
        (lpth_backend / "nowcast_01.png").write_bytes(b"\x89PNG")

    llst_ok = []

    def _falso_gera_gif_do_diretorio(fpth_in, fpth_out):
        if "rainnet" == fpth_in.name:
            raise RuntimeError("falha simulada")
        llst_ok.append(fpth_in.name)

    monkeypatch.setattr(omg, "gera_gif_do_diretorio", _falso_gera_gif_do_diretorio)

    omg.gera_gifs(_args(lpth_base, tmp_path / "saida"))

    # pytorch concluiu apesar da falha em rainnet
    assert ["pytorch"] == llst_ok

# -------------------------------------------------------------------------------------
def test_gera_gifs_ignora_subdiretorios_sem_png(monkeypatch, tmp_path):
    lpth_base = tmp_path / "base"
    (lpth_base / "opencv").mkdir(parents=True)
    (lpth_base / "opencv" / "nowcast_01.png").write_bytes(b"\x89PNG")
    # subdiretório sem nenhum PNG -- não deve ser tratado como backend
    (lpth_base / "vazio").mkdir()

    llst_calls = []
    monkeypatch.setattr(omg, "gera_gif_do_diretorio",
                        lambda fpth_in, fpth_out: llst_calls.append(fpth_in.name))

    omg.gera_gifs(_args(lpth_base, tmp_path / "saida"))

    assert ["opencv"] == llst_calls

# < GIF montado (backends lado a lado) >-------------------------------------------------

def test_numero_do_passo():
    assert 3 == omg.numero_do_passo("/x/CGU_250_03.png")
    assert 12 == omg.numero_do_passo("nowcast_12.png")
    assert omg.numero_do_passo("/x/sem_numero.png") is None

# -------------------------------------------------------------------------------------
def test_texto_do_carimbo_com_referencia_em_utc():
    ldct_ref = {"radar": "CGU", "alcance": 250, "referencia": 1_781_000_000,
                "timestep_min": 10}

    # 1_781_000_000 = 2026-06-09 10:13:20 UTC; +20 min -> 10:33
    assert ("CGU 250 km | ref 2026-06-09 10:13 UTC | +20 min (10:33 UTC)"
            == omg.texto_do_carimbo(ldct_ref, 2))

# -------------------------------------------------------------------------------------
def test_texto_do_carimbo_sem_referencia_so_passo():
    assert "passo 04" == omg.texto_do_carimbo(None, 4)

# -------------------------------------------------------------------------------------
def test_ordena_backends_usa_referencia_e_senao_os_diretorios(tmp_path):
    llst_dirs = [tmp_path / "rainnet", tmp_path / "pytorch"]

    # sem referência: a ordem recebida (lista_diretorios_de_backend já ordena)
    assert ["rainnet", "pytorch"] == omg.ordena_backends(llst_dirs, None)
    assert ["pytorch", "smaat", "rainnet"] == omg.ordena_backends(
        llst_dirs, {"backends": ["pytorch", "smaat", "rainnet"]})

# -------------------------------------------------------------------------------------
def test_ordena_backends_prefere_paineis(tmp_path):
    ldct_ref = {"backends": ["opencv", "pysteps"],
                "paineis": ["persistencia", "opencv", "pysteps"]}

    assert ["persistencia", "opencv", "pysteps"] == omg.ordena_backends([], ldct_ref)

# -------------------------------------------------------------------------------------
def test_ordena_backends_paineis_vazio_cai_em_backends(tmp_path):
    ldct_ref = {"backends": ["pytorch", "rainnet"], "paineis": []}

    assert ["pytorch", "rainnet"] == omg.ordena_backends([], ldct_ref)

# -------------------------------------------------------------------------------------
def test_gera_gifs_persistencia_so_no_mosaico(monkeypatch, tmp_path):
    lpth_base = tmp_path / "base"
    _referencia(lpth_base, ["opencv"], flst_paineis=["persistencia", "opencv"])

    for ls_painel, lt_cor in (("persistencia", (0, 255, 0)), ("opencv", (0, 0, 255))):
        for li_passo in (1, 2, 3):
            _png(lpth_base / ls_painel / f"CGU_250_{li_passo:02d}.png", lt_cor)

    llst_calls = []
    monkeypatch.setattr(omg, "gera_gif_do_diretorio",
                        lambda fpth_in, fpth_out: llst_calls.append(fpth_in.name))

    omg.gera_gifs(_args(lpth_base, tmp_path / "saida", fs_fname="CGU_250_now.gif"))

    # sem CGU_250_now_persistencia.gif: o shell não tem slot para ele
    assert ["opencv"] == llst_calls

    # no mosaico, a persistência é o primeiro painel (verde)
    with Image.open(tmp_path / "saida" / "CGU_250_now_mosaico.gif") as limg:
        assert (2 * omg.CT_TAMANHO_PAINEL[0],
                omg.CI_ALTURA_CARIMBO + omg.CT_TAMANHO_PAINEL[1]) == limg.size

        limg_rgb = limg.convert("RGB")
        li_y = omg.CI_ALTURA_CARIMBO + omg.CT_TAMANHO_PAINEL[1] // 2
        assert limg_rgb.getpixel((omg.CT_TAMANHO_PAINEL[0] // 2, li_y))[1] > 200
        assert limg_rgb.getpixel((3 * omg.CT_TAMANHO_PAINEL[0] // 2, li_y))[2] > 200

# -------------------------------------------------------------------------------------
def test_gera_gif_montado_paineis_lado_a_lado_e_backend_ausente(tmp_path):
    lpth_base = tmp_path / "base"
    # smaat falhou: está na referência, mas sem frames
    _referencia(lpth_base, ["pytorch", "smaat", "rainnet"])

    for ls_backend, lt_cor in (("pytorch", (255, 0, 0)), ("rainnet", (0, 0, 255))):
        for li_passo in (1, 2, 3):
            _png(lpth_base / ls_backend / f"CGU_250_{li_passo:02d}.png", lt_cor)

    llst_dirs = omg.lista_diretorios_de_backend(lpth_base)
    lpth_gif = tmp_path / "saida" / "CGU_250_now_mosaico.gif"

    omg.gera_gif_montado(lpth_base, llst_dirs, lpth_gif)

    with Image.open(lpth_gif) as limg:
        assert 3 == limg.n_frames
        assert (3 * omg.CT_TAMANHO_PAINEL[0],
                omg.CI_ALTURA_CARIMBO + omg.CT_TAMANHO_PAINEL[1]) == limg.size

        # centro de cada painel: vermelho (pytorch), cinza (vazio), azul (rainnet)
        # (o frame pequeno não é ampliado: fica centrado no fundo preto)
        limg_rgb = limg.convert("RGB")
        li_y = omg.CI_ALTURA_CARIMBO + omg.CT_TAMANHO_PAINEL[1] // 2
        li_largura = omg.CT_TAMANHO_PAINEL[0]
        assert limg_rgb.getpixel((li_largura // 2, li_y))[0] > 200
        assert omg.CT_COR_PAINEL_VAZIO == limg_rgb.getpixel((li_largura + 5, li_y + 100))
        assert limg_rgb.getpixel((2 * li_largura + li_largura // 2, li_y))[2] > 200

# -------------------------------------------------------------------------------------
def test_gera_gif_montado_poucos_passos_nao_gera(tmp_path):
    lpth_base = tmp_path / "base"
    for li_passo in (1, 2):
        _png(lpth_base / "opencv" / f"nowcast_{li_passo:02d}.png", (0, 0, 255))

    lpth_gif = tmp_path / "saida" / "nowcast_mosaico.gif"
    omg.gera_gif_montado(lpth_base, omg.lista_diretorios_de_backend(lpth_base), lpth_gif)

    assert not lpth_gif.exists()

# -------------------------------------------------------------------------------------
def test_gera_gifs_por_backend_tambem_gera_o_montado(monkeypatch, tmp_path):
    lpth_base = tmp_path / "base"
    for li_passo in (1, 2, 3):
        _png(lpth_base / "rainnet" / f"nowcast_{li_passo:02d}.png", (0, 0, 255))

    monkeypatch.setattr(omg, "gera_gif_do_diretorio", lambda fpth_in, fpth_out: None)

    omg.gera_gifs(_args(lpth_base, tmp_path / "saida", fs_fname="CGU_250_now.gif"))

    # sem referencia.json: sai assim mesmo, só com o passo carimbado
    assert (tmp_path / "saida" / "CGU_250_now_mosaico.gif").exists()

# -------------------------------------------------------------------------------------
def test_gera_gif_montado_nao_deixa_temporario(tmp_path):
    lpth_base = tmp_path / "base"
    for li_passo in (1, 2, 3):
        _png(lpth_base / "opencv" / f"nowcast_{li_passo:02d}.png", (0, 0, 255))

    lpth_saida = tmp_path / "saida"
    omg.gera_gif_montado(lpth_base, omg.lista_diretorios_de_backend(lpth_base),
                         lpth_saida / "nowcast_mosaico.gif")

    assert ["nowcast_mosaico.gif"] == [p.name for p in lpth_saida.iterdir()]

# < grava_gif_atomico >------------------------------------------------------------------

def test_grava_gif_atomico_substitui_o_destino_sem_deixar_temporario(tmp_path):
    # subdiretório próprio: o conftest grava <tmp_path>/catalog.db
    lpth_dir = tmp_path / "gifs"
    lpth_dir.mkdir()
    lpth_gif = lpth_dir / "CGU_400_now_mosaico.gif"
    lpth_gif.write_bytes(b"antigo")

    llst_caminhos = []

    def _grava(fpth):
        llst_caminhos.append(fpth)
        fpth.write_bytes(b"novo")

    omg.grava_gif_atomico(lpth_gif, _grava)

    assert b"novo" == lpth_gif.read_bytes()
    assert llst_caminhos[0].parent == lpth_dir
    assert llst_caminhos[0].name.startswith(".")
    assert llst_caminhos[0].name.endswith(".gif")
    assert [lpth_gif] == list(lpth_dir.iterdir())

# -------------------------------------------------------------------------------------
def test_grava_gif_atomico_falha_mantem_destino_e_apaga_temporario(tmp_path):
    lpth_dir = tmp_path / "gifs"
    lpth_dir.mkdir()
    lpth_gif = lpth_dir / "CGU_400_now_mosaico.gif"
    lpth_gif.write_bytes(b"antigo")

    def _grava_e_falha(fpth):
        fpth.write_bytes(b"pela metade")
        raise OSError("disco cheio")

    with pytest.raises(OSError):
        omg.grava_gif_atomico(lpth_gif, _grava_e_falha)

    assert b"antigo" == lpth_gif.read_bytes()
    assert [lpth_gif] == list(lpth_dir.iterdir())

# < --idade-minima / arg_parse / main >--------------------------------------------------

def test_arg_parse_defaults():
    largs = omg.arg_parse([])

    assert "./" == largs.image
    assert "./" == largs.saida
    assert "nowcast.gif" == largs.fname
    assert omg.CI_IDADE_MINIMA_FRAME_SEGUNDOS == largs.idade_minima

# -------------------------------------------------------------------------------------
def test_arg_parse_idade_minima():
    largs = omg.arg_parse(["-i", "/in", "-s", "/out", "-f", "STI_250_now.gif",
                           "--idade-minima", "0"])

    assert "/in" == largs.image
    assert "/out" == largs.saida
    assert "STI_250_now.gif" == largs.fname
    assert 0 == largs.idade_minima

# -------------------------------------------------------------------------------------
def test_gera_gifs_aplica_a_idade_minima(monkeypatch, tmp_path):
    monkeypatch.setattr(omg, "gera_gif_do_diretorio", lambda fpth_in, fpth_out: None)

    omg.gera_gifs(_args(tmp_path / "nao-existe", tmp_path / "saida", ff_idade_minima=0))

    assert 0 == omg.gi_idade_minima_frame

# -------------------------------------------------------------------------------------
def _frames_recem_gravados(fpth_base: pathlib.Path) -> None:
    """
    3 passos de um backend gravados há 1 s (como logo após o untMain/oflMain terminar).
    """
    for li_passo in (1, 2, 3):
        _png(fpth_base / "rainnet" / f"STI_250_{li_passo:02d}.png", (0, 0, 255),
             ff_idade_s=1)

# -------------------------------------------------------------------------------------
def test_main_idade_minima_padrao_descarta_frames_recem_gravados(tmp_path):
    lpth_base = tmp_path / "base"
    lpth_saida = tmp_path / "saida"
    _frames_recem_gravados(lpth_base)

    assert 0 == omg.main(["-i", str(lpth_base), "-s", str(lpth_saida),
                          "-f", "STI_250_now.gif"])

    # com 3 s, os PNGs do último backend a terminar eram descartados (2026-11-04)
    assert not (lpth_saida / "STI_250_now_rainnet.gif").exists()
    assert not (lpth_saida / "STI_250_now_mosaico.gif").exists()

# -------------------------------------------------------------------------------------
def test_main_idade_minima_zero_usa_frames_recem_gravados(tmp_path):
    lpth_base = tmp_path / "base"
    lpth_saida = tmp_path / "saida"
    _frames_recem_gravados(lpth_base)

    assert 0 == omg.main(["-i", str(lpth_base), "-s", str(lpth_saida),
                          "-f", "STI_250_now.gif", "--idade-minima", "0"])

    assert (lpth_saida / "STI_250_now_rainnet.gif").is_file()
    assert (lpth_saida / "STI_250_now_mosaico.gif").is_file()

# < the end >----------------------------------------------------------------------------
