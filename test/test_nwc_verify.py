# -*- coding: utf-8 -*-
"""
Centro Logístico de Simulação Meteorológica
Copyright (c) 1995-2026, Instituto de Controle do Espaço Aéreo

test_nwc_verify
testes unitários de nwc_verify (POD/FAR/CSI/frequency bias, MAE/bias, exclusão
dos pixels fora da cobertura, passo previsto do target, limiar de chuva dos
backends, FSS mascarado pela cobertura e seus termos somados, verifica_lead)

2026.nov  mlabru  initial version (Linux/Python), unificação de test_ofl_verify e
                  test_unt_verify
"""
# < imports >----------------------------------------------------------------------------

# python library
import json

# numPy
import numpy as np

# pytest
import pytest

# model
import cls_common.nowcast.nwc_verify as ov

# < helpers >----------------------------------------------------------------------------

def _campo(fl_eco, fn=4):
    """
    campo fn x fn em -32 dBZ (sem eco), com 40 dBZ nas posições fl_eco.
    """
    lnp = np.full((fn, fn), -32.0)
    for lt in fl_eco:
        lnp[lt] = 40.0
    return lnp

# -------------------------------------------------------------------------------------
def _campo_com_nucleo(fi_linha, fi_coluna, fi_lado=40, fi_nucleo=6):
    """
    campo fi_lado x fi_lado em -32 dBZ, com um núcleo quadrado de 45 dBZ.
    """
    lnp = np.full((fi_lado, fi_lado), -32.0, dtype=np.float32)
    lnp[fi_linha:fi_linha + fi_nucleo, fi_coluna:fi_coluna + fi_nucleo] = 45.0
    return lnp

# < calcula_passo_do_target >------------------------------------------------------------

def test_calcula_passo_do_target():
    assert 1 == ov.calcula_passo_do_target(1000, 1600, 10)
    assert 2 == ov.calcula_passo_do_target(1000, 2190, 10)
    # nunca menor que 1
    assert 1 == ov.calcula_passo_do_target(1000, 1000, 10)

# < auxiliares >-------------------------------------------------------------------------

def test_chave_limiar_e_janela_em_pixels():
    assert "20" == ov.chave_limiar(20.0)
    assert "36.5" == ov.chave_limiar(36.5)
    # grade de 1 km/pixel: a escala em km é o lado em pixels; nunca menor que 1
    assert 11 == ov.janela_em_pixels(11)
    assert 1 == ov.janela_em_pixels(0.2)

# < calcula_metricas >-------------------------------------------------------------------

def test_calcula_metricas_contagem_e_razoes():
    # obs: eco em (0,0) e (0,1); prev: eco em (0,1) e (1,1)
    ldct = ov.calcula_metricas(_campo([(0, 1), (1, 1)]), _campo([(0, 0), (0, 1)]))
    ld = ldct["limiares"]["36"]

    assert (1, 1, 1) == (ld["hits"], ld["misses"], ld["false_alarms"])
    assert 0.5 == ld["pod"]
    assert 0.5 == ld["far"]
    assert 1.0 / 3.0 == ld["csi"]
    # (acertos + falsos) / (acertos + perdas) = 2 / 2
    assert 1.0 == ld["freq_bias"]
    assert 16 == ldct["pixels"]

# -------------------------------------------------------------------------------------
def test_calcula_metricas_freq_bias_mede_a_area_prevista():
    # obs: 1 pixel de eco; prev: o mesmo pixel + 2 falsos alarmes -> 3 / 1
    ldct = ov.calcula_metricas(_campo([(0, 0), (1, 1), (2, 2)]), _campo([(0, 0)]))

    assert 3.0 == ldct["limiares"]["36"]["freq_bias"]

    # sem evento observado: indefinido
    ldct = ov.calcula_metricas(_campo([(0, 0)]), _campo([]))
    assert ldct["limiares"]["36"]["freq_bias"] is None

# -------------------------------------------------------------------------------------
def test_calcula_metricas_ignora_pixels_fora_da_cobertura():
    lnp_obs = _campo([(0, 0)])
    lnp_obs[3, :] = np.nan
    # falso alarme só na linha fora da cobertura -> não conta
    lnp_prev = _campo([(0, 0), (3, 0)])

    ld = ov.calcula_metricas(lnp_prev, lnp_obs)["limiares"]["36"]

    assert (1, 0, 0) == (ld["hits"], ld["misses"], ld["false_alarms"])
    assert 1.0 == ld["csi"]

# -------------------------------------------------------------------------------------
def test_calcula_metricas_sem_evento_retorna_none_e_trata_menos_inf():
    # previsão R=0 convertida em dBZ vira -inf; obs sem eco
    lnp_prev = np.full((3, 3), -np.inf)
    ldct = ov.calcula_metricas(lnp_prev, np.full((3, 3), -32.0))

    assert ldct["limiares"]["20"]["pod"] is None
    assert ldct["limiares"]["20"]["csi"] is None
    assert ldct["mae_dbz"] is None
    assert -32.0 == ldct["max_prev"]
    # FSS sem evento em nenhum dos dois campos: indefinido
    assert ldct["fss"]["20"]["1"] is None

# -------------------------------------------------------------------------------------
def test_calcula_metricas_mae_e_bias_so_sobre_eco():
    lnp_obs = _campo([(0, 0)])
    lnp_prev = lnp_obs.copy()
    lnp_prev[0, 0] = 30.0

    ldct = ov.calcula_metricas(lnp_prev, lnp_obs)

    assert 1 == ldct["pixels_eco"]
    assert 10.0 == ldct["mae_dbz"]
    assert -10.0 == ldct["bias_dbz"]

# -------------------------------------------------------------------------------------
def test_calcula_metricas_mae_eco_perdido_custa_ate_o_limiar_de_eco():
    # eco de 40 dBZ observado, previsão sem eco (-32): erro = 40 - 10, não 72
    ldct = ov.calcula_metricas(_campo([]), _campo([(0, 0)]))

    assert 30.0 == ldct["mae_dbz"]
    assert -30.0 == ldct["bias_dbz"]

# < limiar de chuva dos backends >-------------------------------------------------------

@pytest.mark.parametrize("ff_limiar, ft_esperado", [(None, (20.0, 30.0, 36.0, 40.0)),
                                                    (-32.0, (20.0, 30.0, 36.0, 40.0)),
                                                    (20.0, (20.0, 30.0, 36.0, 40.0)),
                                                    (25.0, (30.0, 36.0, 40.0)),
                                                    (36.0, (36.0, 40.0)),
                                                    (40.0, (40.0,)),
                                                    (45.0, (45.0,))])
def test_limiares_verificaveis(ff_limiar, ft_esperado):
    assert ft_esperado == ov.limiares_verificaveis(ff_limiar)

# -------------------------------------------------------------------------------------
def test_limiar_de_eco():
    assert ov.CF_ECHO_DBZ == ov.limiar_de_eco(None)
    assert ov.CF_ECHO_DBZ == ov.limiar_de_eco(-32.0)
    assert 36.0 == ov.limiar_de_eco(36.0)

# -------------------------------------------------------------------------------------
def test_aplica_limiar_na_persistencia():
    lnp = np.array([[40.0, 30.0, np.nan]])

    # sem limiar, ou limiar no "sem eco": o próprio campo
    assert lnp is ov.aplica_limiar_na_persistencia(lnp, None)
    assert lnp is ov.aplica_limiar_na_persistencia(lnp, -32.0)

    # abaixo do limiar vira NaN; o original não muda
    lnp_limitado = ov.aplica_limiar_na_persistencia(lnp, 36.0)
    assert np.array_equal([[40.0, np.nan, np.nan]], lnp_limitado, equal_nan=True)
    assert 30.0 == lnp[0, 1]

# -------------------------------------------------------------------------------------
def test_persistencia_recebe_o_limiar_dos_backends():
    # observado = eco fraco (25 dBZ) em toda a área + núcleo de 45 dBZ;
    # backend com limiar 36 prevê só o núcleo, igual à persistência limitada
    lnp_obs = np.full((5, 5), 25.0)
    lnp_obs[2, 2] = 45.0
    lnp_prev = np.full((1, 5, 5), -np.inf)
    lnp_prev[0, 2, 2] = 45.0

    ldct = ov.verifica_previsoes({"opencv": lnp_prev}, lnp_obs, lnp_obs, 1, 36.0)

    for ldct_m in (ldct["backends"]["opencv"], ldct["persistencia"]):
        assert ["36", "40"] == list(ldct_m["limiares"])
        assert 1.0 == ldct_m["limiares"]["36"]["csi"]
        # o FSS segue os mesmos limiares verificáveis
        assert ["36", "40"] == list(ldct_m["fss"])
        assert ["36", "40"] == list(ldct_m["fss_somas"])
        # o eco fraco (< limiar) não conta como erro: só o núcleo é "eco"
        assert 1 == ldct_m["pixels_eco"]
        assert 0.0 == ldct_m["mae_dbz"]

    # o máximo observado continua o do CAPPI bruto
    assert 45.0 == ldct["persistencia"]["max_obs"]

# -------------------------------------------------------------------------------------
def test_limiar_desligado_e_igual_a_sem_limiar():
    lrng = np.random.default_rng(3)
    lnp_obs = lrng.uniform(-32, 50, size=(12, 12))
    lnp_obs[0, :] = np.nan
    lnp_ult = lrng.uniform(-32, 50, size=(12, 12))
    lnp_prev = lrng.uniform(-32, 50, size=(2, 12, 12))

    ldct_sem = ov.verifica_previsoes({"x": lnp_prev}, lnp_ult, lnp_obs, 1)
    ldct_m32 = ov.verifica_previsoes({"x": lnp_prev}, lnp_ult, lnp_obs, 1, -32.0)

    assert ldct_sem == ldct_m32

# < verifica_previsoes / formata_resumo / grava_json >-----------------------------------

def test_verifica_previsoes_por_backend_mais_persistencia(tmp_path):
    lnp_obs = _campo([(1, 1)])
    lnp_zf = np.stack([_campo([(1, 1)]), _campo([(2, 2)])])

    ldct = ov.verifica_previsoes({"opencv": lnp_zf, "curto": lnp_zf[:1]}, _campo([(0, 0)]),
                                 lnp_obs, 2)

    # passo 2 previu (2,2) -> erro; "curto" não alcança o passo 2 -> omitido
    assert 0.0 == ldct["backends"]["opencv"]["limiares"]["36"]["csi"]
    assert "curto" not in ldct["backends"]
    assert 0.0 == ldct["persistencia"]["limiares"]["36"]["csi"]
    assert 2 == len(ov.formata_resumo(ldct))

    ov.grava_json(ldct, tmp_path / "v.json")
    ldct_lido = json.loads((tmp_path / "v.json").read_text())
    assert 2 == ldct_lido["lead"]
    # FSS no topo de cada avaliado, não mais em limiares.<lim>.fss
    assert "fss" in ldct_lido["backends"]["opencv"]
    assert "fss_somas" in ldct_lido["persistencia"]

# -------------------------------------------------------------------------------------
def test_formata_resumo_termina_com_fss30_em_11_km():
    lnp = _campo_com_nucleo(10, 10)

    ldct = ov.verifica_previsoes({"rainnet": np.stack([lnp])}, lnp, lnp, 1)
    llst_linhas = ov.formata_resumo(ldct)

    # backends primeiro, persistência por último
    assert llst_linhas[0].startswith("rainnet")
    assert llst_linhas[1].startswith("persistencia")

    for ls_linha in llst_linhas:
        assert "+1p CSI20=1.00 CSI30=1.00 CSI36=1.00" in ls_linha
        assert ls_linha.endswith("FSS30@11=1.00")

    # FSS indefinido (sem eco): "-"
    lnp_vazio = np.full((8, 8), -32.0)
    ldct = ov.verifica_previsoes({}, lnp_vazio, lnp_vazio, 1)
    assert ov.formata_resumo(ldct)[0].endswith("FSS30@11=-")

# < calcula_fss >------------------------------------------------------------------------

def test_calcula_fss_campo_identico_vale_1():
    lnp = _campo_com_nucleo(10, 10)

    for li_janela in (1, 5, 11):
        assert ov.calcula_fss(lnp, lnp, 30.0, li_janela) == pytest.approx(1.0)

# -------------------------------------------------------------------------------------
def test_calcula_fss_disjunto_em_escala_1_vale_0_e_melhora_com_a_escala():
    lnp_prev = _campo_com_nucleo(5, 5)
    lnp_obs = _campo_com_nucleo(5, 13)

    assert ov.calcula_fss(lnp_prev, lnp_obs, 30.0, 1) == pytest.approx(0.0)
    assert ov.calcula_fss(lnp_prev, lnp_obs, 30.0, 15) > ov.calcula_fss(lnp_prev, lnp_obs, 30.0, 5)

# -------------------------------------------------------------------------------------
def test_calcula_fss_deslocado_melhora_com_a_escala_sem_chegar_a_1():
    lnp_obs = np.full((30, 30), -32.0)
    lnp_obs[10:14, 10:14] = 45.0

    # deslocada 2 pixels: ruim pixel a pixel, melhor numa escala maior
    lnp_prev = np.roll(lnp_obs, 2, axis=1)
    lf_fss_1 = ov.calcula_fss(lnp_prev, lnp_obs, 36.0, 1)
    lf_fss_11 = ov.calcula_fss(lnp_prev, lnp_obs, 36.0, 11)

    assert lf_fss_1 < lf_fss_11 < 1.0

# -------------------------------------------------------------------------------------
def test_calcula_fss_sem_evento_retorna_none_e_ignora_fora_da_cobertura():
    lnp = np.full((20, 20), -32.0, dtype=np.float32)
    assert ov.calcula_fss(lnp, lnp, 30.0, 5) is None

    # eco previsto só fora da cobertura: não conta
    lnp_obs = lnp.copy()
    lnp_obs[:, :10] = np.nan
    lnp_prev = lnp.copy()
    lnp_prev[:, :10] = 50.0
    assert ov.calcula_fss(lnp_prev, lnp_obs, 30.0, 3) is None

# -------------------------------------------------------------------------------------
def test_calcula_fss_fracao_mascarada_pela_cobertura():
    # evento em toda a área coberta, previsto igual: com a fração contada só nos
    # pixels cobertos, toda janela vale 1 (inclusive junto da borda do radar), e
    # referencia = soma(1²) + soma(1²) = 2 x pixels cobertos. Sem a máscara, as
    # janelas da borda seriam diluídas pelos pixels sem dado (< 2 x cobertos)
    lnp_obs = np.full((12, 12), 45.0)
    lnp_obs[:, 6:] = np.nan
    lnp_prev = np.full((12, 12), 45.0)

    ldct_somas = ov.calcula_somas_fss(lnp_prev, lnp_obs, 30.0, 5)

    assert 0.0 == pytest.approx(ldct_somas["erro"])
    assert 2.0 * 12 * 6 == pytest.approx(ldct_somas["referencia"])

# -------------------------------------------------------------------------------------
def test_fss_das_somas():
    assert 0.75 == ov.fss_das_somas(1.0, 4.0)
    assert ov.fss_das_somas(0.0, 0.0) is None

# < FSS em calcula_metricas >------------------------------------------------------------

def test_calcula_metricas_fss_em_todos_os_limiares_e_escalas_impares():
    lnp = _campo_com_nucleo(10, 10)
    ldct = ov.calcula_metricas(lnp, lnp)

    assert {"20", "30", "36", "40"} == set(ldct["fss"])
    assert {"20", "30", "36", "40"} == set(ldct["fss_somas"])

    for ls_limiar in ("20", "30", "36"):
        assert ["1", "5", "11", "21"] == list(ldct["fss"][ls_limiar])
        # o FSS fica no topo, não mais em limiares.<lim>.fss
        assert "fss" not in ldct["limiares"][ls_limiar]
        for lf_fss in ldct["fss"][ls_limiar].values():
            assert lf_fss == pytest.approx(1.0)

    assert ldct["limiares"]["30"]["freq_bias"] == pytest.approx(1.0)

# -------------------------------------------------------------------------------------
def test_calcula_metricas_fss_somas_reproduzem_o_fss():
    lnp_obs = np.full((40, 40), -32.0, dtype=np.float32)
    lnp_prev = lnp_obs.copy()
    lnp_obs[10:20, 10:20] = 40.0
    lnp_prev[14:24, 12:22] = 40.0

    ldct = ov.calcula_metricas(lnp_prev, lnp_obs)

    for ls_escala in ("1", "5", "11", "21"):
        ldct_somas = ldct["fss_somas"]["30"][ls_escala]
        assert ldct["fss"]["30"][ls_escala] == pytest.approx(
            1.0 - ldct_somas["erro"] / ldct_somas["referencia"])
        assert ldct["fss"]["30"][ls_escala] == pytest.approx(
            ov.calcula_fss(lnp_prev, lnp_obs, 30.0, ov.janela_em_pixels(int(ls_escala))))

# -------------------------------------------------------------------------------------
def test_calcula_metricas_fss_ignora_eventos_fora_da_cobertura():
    lnp_obs_dbz = np.full((20, 20), -32.0)
    lnp_obs_dbz[:, :10] = np.nan            # metade fora da cobertura
    lnp_obs_dbz[5:8, 12:15] = 45.0

    lnp_prev_dbz = np.full((20, 20), -32.0)
    lnp_prev_dbz[5:8, 12:15] = 45.0
    lnp_prev_dbz[5:8, 2:5] = 45.0           # eco previsto fora da cobertura

    ldct = ov.calcula_metricas(lnp_prev_dbz, lnp_obs_dbz)

    for lf_fss in ldct["fss"]["36"].values():
        assert lf_fss == pytest.approx(1.0)

# -------------------------------------------------------------------------------------
def test_fss_de_le_o_formato_novo_e_o_antigo():
    # formato unificado: no topo
    assert 0.7 == ov.fss_de({"fss": {"30": {"11": 0.7}}}, "30", "11")

    # formato antigo do ofl_verify: limiares.<lim>.fss.<esc>
    assert 0.6 == ov.fss_de({"limiares": {"30": {"fss": {"11": 0.6}}}}, "30", "11")

    # o novo tem precedência; ausente nos dois -> None
    ldct_ambos = {"fss": {"30": {"11": 0.7}}, "limiares": {"30": {"fss": {"11": 0.6}}}}
    assert 0.7 == ov.fss_de(ldct_ambos, "30", "11")
    assert ov.fss_de({"limiares": {"30": {}}}, "30", "11") is None
    assert ov.fss_de({}, "36", "5") is None

# < verifica_lead >----------------------------------------------------------------------

def test_verifica_lead_alem_do_horizonte():
    lnp = np.stack([_campo_com_nucleo(10, 10)] * 2)

    assert ov.verifica_lead(lnp, lnp[0], 3) is None
    assert ov.verifica_lead(lnp, lnp[0], 2)["fss"]["30"]["1"] == pytest.approx(1.0)

# -------------------------------------------------------------------------------------
def test_verifica_lead_avalia_o_passo_pedido():
    lnp_obs = _campo([(1, 1)])
    lnp_prev = np.stack([_campo([(1, 1)]), _campo([(2, 2)])])

    assert 1.0 == ov.verifica_lead(lnp_prev, lnp_obs, 1)["limiares"]["36"]["csi"]
    assert 0.0 == ov.verifica_lead(lnp_prev, lnp_obs, 2)["limiares"]["36"]["csi"]

# < the end >----------------------------------------------------------------------------
