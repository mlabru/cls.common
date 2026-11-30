# -*- coding: utf-8 -*-
"""
Centro Logístico de Simulação Meteorológica
Copyright (c) 1995-2026, Instituto de Controle do Espaço Aéreo

test_nwc_historico
testes do histórico de previsões de nwc_historico (guarda, lista, carrega e apaga as
vencidas/"do futuro")

2026.nov  mlabru  initial version (Linux/Python), unificação de test_ofl_historico e
                  test_unt_historico
"""
# < imports >----------------------------------------------------------------------------

# numPy
import numpy as np

# model
import cls_common.nowcast.nwc_historico as ofh

# < helpers >----------------------------------------------------------------------------

CI_T0 = 1_781_000_000

# um backend de cada projeto (oflow e u-net): o histórico não depende do nome
MLST_BACKENDS = ["opencv", "rainnet"]

def _referencia(fi_referencia: int) -> dict:
    return {"referencia": fi_referencia, "timestep_min": 10, "num_passos": 6,
            "backends": MLST_BACKENDS, "preset": "nwc250v2"}

# -------------------------------------------------------------------------------------
def _guarda(fpth_dir, fi_referencia: int, ff_valor: float=40.0) -> None:
    ldct_previsoes = {}
    for li_indice, ls_backend in enumerate(MLST_BACKENDS):
        lnp = np.full((6, 4, 4), ff_valor + li_indice, dtype=np.float32)
        lnp[:, 0, 0] = -np.inf
        ldct_previsoes[ls_backend] = lnp

    assert ofh.guarda_previsao(fpth_dir, _referencia(fi_referencia), ldct_previsoes)

# < testes >-----------------------------------------------------------------------------

def test_guarda_lista_e_carrega(tmp_path):
    _guarda(tmp_path, CI_T0 + 600, 41.0)
    _guarda(tmp_path, CI_T0, 40.0)

    llst = ofh.lista_previsoes(tmp_path)

    # da mais antiga para a mais nova
    assert [CI_T0, CI_T0 + 600] == [lt.referencia for lt in llst]
    assert "nwc250v2" == llst[0].dados_referencia["preset"]

    ldct = ofh.carrega_previsoes(llst[1])
    assert MLST_BACKENDS == sorted(ldct)
    for li_indice, ls_backend in enumerate(MLST_BACKENDS):
        assert (6, 4, 4) == ldct[ls_backend].shape
        assert 41.0 + li_indice == ldct[ls_backend][0, 1, 1]
        assert np.isneginf(ldct[ls_backend][0, 0, 0])
    # nenhum temporário sobra
    assert [] == list(tmp_path.glob(".*"))

# -------------------------------------------------------------------------------------
def test_sem_previsao_nao_guarda(tmp_path):
    assert not ofh.guarda_previsao(tmp_path / "h", _referencia(CI_T0), {})
    assert [] == ofh.lista_previsoes(tmp_path / "h")

# -------------------------------------------------------------------------------------
def test_entrada_incompleta_ou_ilegivel_e_ignorada(tmp_path):
    _guarda(tmp_path, CI_T0)
    # .json sem .npz (gravação interrompida) e .json corrompido
    (tmp_path / f"{CI_T0 + 600}.json").write_text("{}")
    (tmp_path / f"{CI_T0 + 1200}.json").write_text("{x")
    (tmp_path / f"{CI_T0 + 1200}.npz").write_bytes(b"")

    assert [CI_T0] == [lt.referencia for lt in ofh.lista_previsoes(tmp_path)]

# -------------------------------------------------------------------------------------
def test_tolerancia_do_lead_e_meio_passo():
    # metade do passo nominal de 600 s, a mesma nos dois projetos
    assert 300 == ofh.CI_TOLERANCIA_LEAD_SEGUNDOS

# -------------------------------------------------------------------------------------
def test_remove_previsoes_vencidas_e_do_futuro(tmp_path):
    # horizonte = 6 passos x 10 min = 3600 s
    for li in range(0, 9):
        _guarda(tmp_path, CI_T0 + li * 600)

    li_observado = CI_T0 + 8 * 600 - 600   # t7
    _guarda(tmp_path, CI_T0 + 20 * 600)    # "do futuro" (replay)

    li_removidas = ofh.remove_previsoes_vencidas(tmp_path, li_observado,
                                                 ofh.CI_TOLERANCIA_LEAD_SEGUNDOS)

    # fica quem ainda alcança t7 (t1..t7 -- t0 vai até t6) e nada depois de t7
    assert [CI_T0 + li * 600 for li in range(1, 8)] == \
        [lt.referencia for lt in ofh.lista_previsoes(tmp_path)]
    assert 3 == li_removidas
    assert not (tmp_path / f"{CI_T0}.npz").exists()

# -------------------------------------------------------------------------------------
def test_remove_previsoes_dentro_da_tolerancia_fica(tmp_path):
    # t0 vai até t6 (= CI_T0 + 3600); o volume observado 299 s depois ainda o alcança
    _guarda(tmp_path, CI_T0)
    li_fim = CI_T0 + 3600
    li_tol = ofh.CI_TOLERANCIA_LEAD_SEGUNDOS

    assert 0 == ofh.remove_previsoes_vencidas(tmp_path, li_fim + li_tol, li_tol)
    assert 1 == ofh.remove_previsoes_vencidas(tmp_path, li_fim + li_tol + 1, li_tol)
    assert [] == ofh.lista_previsoes(tmp_path)

# < the end >----------------------------------------------------------------------------
