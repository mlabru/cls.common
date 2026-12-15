# -*- coding: utf-8 -*-
"""
Centro Logístico de Simulação Meteorológica
Copyright (c) 1995-2026, Instituto de Controle do Espaço Aéreo

nwc_verify

verificação objetiva do nowcast contra o volume observado, comum a 25.oflow e
25.u-net: os dois projetos medem com o MESMO código, para que as notas sejam
comparáveis (o DL precisa vencer a extrapolação do oflow, e só dá para dizer isso com
a mesma régua). O "target" de cada sequência do 27.nowcast é sempre um volume
observado (nunca interpolado), então o passo previsto que cai no horário do target
pode ser comparado diretamente com ele.

métricas (só nos pixels cobertos pelo radar no target, i.e. não-NaN):
  - categóricas, por limiar (dBZ: 20, 30, 36, 40): POD, FAR, CSI e frequency bias (+ acertos, perdas
    e falsos alarmes). Um pixel é "evento" se tem dBZ >= limiar.
      POD  = acertos / (acertos + perdas)              (quanto do observado foi previsto)
      FAR  = falsos / (acertos + falsos)               (quanto do previsto era falso)
      CSI  = acertos / (acertos + perdas + falsos)     (nota geral, 1 = perfeito)
      bias = (acertos + falsos) / (acertos + perdas)   (1 = área de evento certa)
  - FSS (Fractions Skill Score, Roberts & Lean 2008), por limiar e escala: compara a
    FRAÇÃO de pixels com evento numa janela de N x N km, em vez de pixel a pixel. O
    CSI pune duas vezes um eco previsto um pouco fora do lugar (uma perda + um falso
    alarme); o FSS mostra a partir de que escala a previsão acerta. 1 = perfeito.
      FSS = 1 - soma((Fp - Fo)^2) / (soma(Fp^2) + soma(Fo^2))
    a fração de cada janela conta só os pixels cobertos (máscara da cobertura; perto
    da borda do radar a janela não é diluída pelos pixels sem dado) e as janelas têm
    lado ímpar, centradas no pixel. Os termos somados vão em "fss_somas", para o FSS
    agregado de várias janelas (somas antes da razão; untEval).
  - contínuas, nos pixels com eco (obs ou previsão >= limiar de eco): MAE e bias em
    dBZ, com os dois campos limitados por baixo ao limiar de eco. Sem esse limite, um
    eco perdido custaria >= 42 dBZ (contra o "sem eco" de -32) e o MAE mediria acerto
    de área, que já é o papel do CSI.

a persistência (último input repetido) é avaliada com as mesmas métricas, como
referência: um nowcast que não supera a persistência não agrega nada.

limiar de chuva (oflow): os backends de optical flow só veem os pixels >= limiar_dbz
(o resto é "sem chuva"). Para a comparação ser justa, a persistência recebe o mesmo
limiar, só são avaliados os limiares de CT_LIMIARES_DBZ >= limiar_dbz
(limiares_verificaveis) e o "eco" de MAE/bias começa em max(CF_ECHO_DBZ, limiar_dbz)
(limiar_de_eco). Sem limiar (None, o 25.u-net) = todos os limiares, persistência bruta.

ATENÇÃO: as chaves do JSON gravado ("lead", "backends", "persistencia", "limiares",
"csi", ...) são lidas por cls.test/tst_report.sh. Não renomear. "fss" e "fss_somas"
(no topo das métricas de cada avaliado) são lidas pelo untEval/untMonitor e pelo
oflResVerif.

2026.nov  mlabru  limiar de 40 dBZ (convecção forte) em CT_LIMIARES_DBZ -- chave nova,
                  as existentes não mudam

2026.nov  mlabru  movido para cls_common.nowcast e unificado (antes ofl_verify e
                  unt_verify, que já mediam o FSS de dois jeitos): FSS mascarado pela
                  cobertura (do unt_verify) em janelas ímpares 1/5/11/21 km (do
                  ofl_verify), em todos os limiares avaliados, no topo ("fss",
                  "fss_somas"; o ofl_verify gravava em limiares.<lim>.fss, o
                  unt_verify usava 1/5/10/20 km só em 30/36 dBZ); frequency bias e
                  verifica_lead() do unt_verify; limiar de chuva coerente
                  (limiares_verificaveis, limiar_de_eco, aplica_limiar_na_persistencia)
                  do ofl_verify.

2026.nov  mlabru  [ofl] verificação coerente com o limiar de chuva dos backends.

2026.out  mlabru  [unt] FSS somado (fss_somas), frequency bias, verifica_lead.

2026.out  mlabru  nomes descritivos; calcula_metricas() dividida em categóricas e
                  contínuas; formata_resumo() sem compreensões aninhadas.

2026.out  mlabru  initial version (Linux/Python)
"""
# < imports >----------------------------------------------------------------------------

# python library
import json
import logging
import pathlib
import typing

# numPy
import numpy as np

# sciPy
from scipy import ndimage

# catálogo (contrato dos CAPPIs)
import cls_common.nowcast.nwc_catalog as oc

# < constants >--------------------------------------------------------------------------

# limiares (dBZ) das métricas categóricas e do FSS: 20 (chuva fraca), 30 (moderada),
# 36 (convecção), 40 (convecção forte -- a que mais pesa na navegação aérea)
CT_LIMIARES_DBZ = (20.0, 30.0, 36.0, 40.0)

# escalas (lado da janela, km) do FSS. Ímpares para a janela ficar centrada no pixel;
# 1 km = pixel a pixel (a grade dos CAPPIs é 1 km/pixel)
CT_ESCALAS_FSS_KM = (1, 5, 11, 21)

# a partir deste valor (dBZ) um pixel conta como "eco" para MAE/bias
CF_ECHO_DBZ = 10.0

# piso (dBZ) aplicado antes das métricas: -inf (R = 0 na conversão mm/h -> dBZ), NaN
# e valores abaixo do "sem eco" viram este valor
CF_PISO_DBZ = oc.CF_DBZ_SEM_ECO

# limiar (dBZ) e escala (km) do FSS mostrado no resumo do log
CS_LIMIAR_FSS_RESUMO = "30"
CS_ESCALA_FSS_RESUMO = "11"

# < logging >----------------------------------------------------------------------------

# logger
M_LOG = logging.getLogger(__name__)
M_LOG.setLevel(logging.INFO)

# -------------------------------------------------------------------------------------
def calcula_passo_do_target(fi_timestamp_ultima_entrada: int, fi_timestamp_target: int,
                            fi_passo_minutos: int) -> int:
    """
    descobre qual passo da previsão (1, 2, ...) cai no horário do target.

    nas sequências do 27.nowcast o target vem um intervalo depois da última
    entrada, então o resultado normalmente é 1.

    :param fi_timestamp_ultima_entrada: epoch UTC do último CAPPI de entrada
    :param fi_timestamp_target: epoch UTC do target observado
    :param fi_passo_minutos: minutos entre passos da previsão

    :returns: número do passo (no mínimo 1)
    """
    lf_segundos_ate_target = fi_timestamp_target - fi_timestamp_ultima_entrada
    lf_passos_ate_target = lf_segundos_ate_target / (fi_passo_minutos * 60.0)

    li_passo = int(round(lf_passos_ate_target))

    return max(1, li_passo)

# < limiar de chuva dos backends >-------------------------------------------------------

def limiares_verificaveis(ff_limiar_dbz: typing.Optional[float]) -> tuple:
    """
    limiares das métricas categóricas que um backend com limiar de chuva
    ff_limiar_dbz tem como acertar: os de CT_LIMIARES_DBZ >= ff_limiar_dbz.
    Abaixo do limiar o backend não prevê nada, e a métrica só mediria isso.

    :param ff_limiar_dbz: limiar de chuva dos backends (None = sem limiar)

    :returns: tupla de limiares (dBZ); se nenhum de CT_LIMIARES_DBZ servir
              (limiar acima de todos), só o próprio limiar
    """
    if ff_limiar_dbz is None:
        return CT_LIMIARES_DBZ

    llst_limiares = []

    for lf_limiar in CT_LIMIARES_DBZ:
        if lf_limiar >= ff_limiar_dbz:
            llst_limiares.append(lf_limiar)

    if not llst_limiares:
        return (float(ff_limiar_dbz),)

    return tuple(llst_limiares)

# -------------------------------------------------------------------------------------
def limiar_de_eco(ff_limiar_dbz: typing.Optional[float]) -> float:
    """
    a partir de que valor (dBZ) um pixel conta como "eco" para MAE/bias:
    CF_ECHO_DBZ, ou o limiar de chuva dos backends, se for maior.

    :param ff_limiar_dbz: limiar de chuva dos backends (None = sem limiar)

    :returns: limiar de eco (dBZ)
    """
    if ff_limiar_dbz is None:
        return CF_ECHO_DBZ

    return max(CF_ECHO_DBZ, float(ff_limiar_dbz))

# -------------------------------------------------------------------------------------
def aplica_limiar_na_persistencia(fnp_campo_dbz: np.ndarray,
                                  ff_limiar_dbz: typing.Optional[float]) -> np.ndarray:
    """
    a persistência com o mesmo limiar de chuva dos backends: abaixo dele o
    pixel vira NaN ("sem chuva"; o piso é aplicado depois, em
    calcula_metricas). Igual ao painel de persistência (ofl_persistencia).

    :param fnp_campo_dbz: último CAPPI de entrada (dBZ, NaN fora da cobertura)
    :param ff_limiar_dbz: limiar (None ou <= CF_PISO_DBZ: campo intacto)

    :returns: cópia com NaN abaixo do limiar (ou o próprio campo)
    """
    if ff_limiar_dbz is None or ff_limiar_dbz <= CF_PISO_DBZ:
        return fnp_campo_dbz

    with np.errstate(invalid="ignore"):
        return np.where(fnp_campo_dbz >= ff_limiar_dbz, fnp_campo_dbz, np.nan)

# < auxiliares >-------------------------------------------------------------------------

def _razao_ou_none(ff_numerador: float, ff_denominador: float) -> typing.Optional[float]:
    """
    divisão que devolve None quando o denominador é zero (métrica
    indefinida, ex.: POD sem nenhum pixel observado acima do limiar).
    """
    if 0 == ff_denominador:
        return None

    return float(ff_numerador) / float(ff_denominador)

# -------------------------------------------------------------------------------------
def _aplica_piso(fnp_campo_dbz: np.ndarray) -> np.ndarray:
    """
    troca NaN/-inf por CF_PISO_DBZ e limita tudo por baixo a CF_PISO_DBZ.
    """
    lnp_sem_invalidos = np.nan_to_num(fnp_campo_dbz, nan=CF_PISO_DBZ, neginf=CF_PISO_DBZ)

    return np.maximum(lnp_sem_invalidos, CF_PISO_DBZ)

# -------------------------------------------------------------------------------------
def _maximo_ou_none(fnp_valores: np.ndarray) -> typing.Optional[float]:
    """
    maior valor do array, ou None se ele estiver vazio.
    """
    if 0 == fnp_valores.size:
        return None

    return float(fnp_valores.max())

# -------------------------------------------------------------------------------------
def chave_limiar(ff_limiar_dbz: float) -> str:
    """
    chave do limiar nos dicionários de métricas, sem casas decimais desnecessárias:
    20.0 -> "20", 36.5 -> "36.5".
    """
    return f"{ff_limiar_dbz:g}"

# < categóricas e contínuas >------------------------------------------------------------

def calcula_metricas_categoricas(fnp_previsto_dbz: np.ndarray, fnp_observado_dbz: np.ndarray,
                                 ff_limiar_dbz: float) -> dict:
    """
    tabela de contingência e POD/FAR/CSI/frequency bias para um limiar.

    :param fnp_previsto_dbz: pixels previstos (1D, só os cobertos, com piso)
    :param fnp_observado_dbz: pixels observados (1D, mesmos pixels)
    :param ff_limiar_dbz: limiar do evento

    :returns: {"hits", "misses", "false_alarms", "pod", "far", "csi", "freq_bias"}
    """
    lnp_evento_observado = fnp_observado_dbz >= ff_limiar_dbz
    lnp_evento_previsto = fnp_previsto_dbz >= ff_limiar_dbz

    li_acertos = int(np.sum(lnp_evento_observado & lnp_evento_previsto))
    li_perdas = int(np.sum(lnp_evento_observado & ~lnp_evento_previsto))
    li_falsos_alarmes = int(np.sum(~lnp_evento_observado & lnp_evento_previsto))

    return {
        "hits": li_acertos,
        "misses": li_perdas,
        "false_alarms": li_falsos_alarmes,
        "pod": _razao_ou_none(li_acertos, li_acertos + li_perdas),
        "far": _razao_ou_none(li_falsos_alarmes, li_acertos + li_falsos_alarmes),
        "csi": _razao_ou_none(li_acertos, li_acertos + li_perdas + li_falsos_alarmes),
        "freq_bias": _razao_ou_none(li_acertos + li_falsos_alarmes, li_acertos + li_perdas),
    }

# -------------------------------------------------------------------------------------
def calcula_metricas_continuas(fnp_previsto_dbz: np.ndarray,
                               fnp_observado_dbz: np.ndarray,
                               ff_limiar_eco_dbz: float=CF_ECHO_DBZ) -> dict:
    """
    MAE e bias (dBZ) só nos pixels com eco em algum dos dois campos -- senão
    o céu limpo (a maioria dos pixels) dilui tudo para ~0.

    abaixo do limiar de eco o valor conta como o próprio limiar, para que um
    eco perdido custe no máximo (eco - ff_limiar_eco_dbz).

    :param fnp_previsto_dbz: pixels previstos (1D, só os cobertos, com piso)
    :param fnp_observado_dbz: pixels observados (1D, mesmos pixels)
    :param ff_limiar_eco_dbz: a partir daqui o pixel é "eco" (ver limiar_de_eco)

    :returns: {"pixels_eco", "mae_dbz", "bias_dbz"} (None se não há eco)
    """
    lnp_tem_eco = ((fnp_observado_dbz >= ff_limiar_eco_dbz) |
                   (fnp_previsto_dbz >= ff_limiar_eco_dbz))
    li_pixels_eco = int(lnp_tem_eco.sum())

    if 0 == li_pixels_eco:
        return {"pixels_eco": 0, "mae_dbz": None, "bias_dbz": None}

    lnp_previsto_limitado = np.maximum(fnp_previsto_dbz[lnp_tem_eco], ff_limiar_eco_dbz)
    lnp_observado_limitado = np.maximum(fnp_observado_dbz[lnp_tem_eco], ff_limiar_eco_dbz)

    lnp_erro_dbz = lnp_previsto_limitado - lnp_observado_limitado

    return {
        "pixels_eco": li_pixels_eco,
        "mae_dbz": float(np.mean(np.abs(lnp_erro_dbz))),
        "bias_dbz": float(np.mean(lnp_erro_dbz)),
    }

# < FSS >--------------------------------------------------------------------------------

def janela_em_pixels(fi_escala_km: float, ff_km_por_pixel: float=oc.CF_KM_POR_PIXEL) -> int:
    """
    lado da janela do FSS em pixels (no mínimo 1).
    """
    return max(1, int(round(fi_escala_km / ff_km_por_pixel)))

# -------------------------------------------------------------------------------------
def _fracoes_na_janela(fnp_evento: np.ndarray, fnp_coberto: np.ndarray,
                       fi_janela_px: int) -> np.ndarray:
    """
    fração de pixels-evento em cada janela fi_janela_px x fi_janela_px, contando só os
    pixels cobertos (média móvel do evento / média móvel da cobertura).

    :param fnp_evento: campo binário 2D (float, 0 fora da cobertura)
    :param fnp_coberto: máscara 2D da cobertura (float 0/1)
    :param fi_janela_px: lado da janela em pixels

    :returns: campo 2D de frações (0 onde a janela não tem pixel coberto)
    """
    lnp_soma_evento = ndimage.uniform_filter(fnp_evento, size=fi_janela_px, mode="constant")
    lnp_soma_coberto = ndimage.uniform_filter(fnp_coberto, size=fi_janela_px, mode="constant")

    lnp_fracoes = np.zeros_like(fnp_evento)
    lnp_tem_cobertura = lnp_soma_coberto > 1e-9
    lnp_fracoes[lnp_tem_cobertura] = (lnp_soma_evento[lnp_tem_cobertura] /
                                      lnp_soma_coberto[lnp_tem_cobertura])

    return lnp_fracoes

# -------------------------------------------------------------------------------------
def calcula_somas_fss(fnp_previsto_dbz: np.ndarray, fnp_observado_dbz: np.ndarray,
                      ff_limiar_dbz: float, fi_janela_px: int) -> dict:
    """
    termos do FSS de um limiar em uma escala, SOMADOS sobre os pixels cobertos no
    observado (não-NaN):

        erro       = soma((Pp - Po)²)
        referencia = soma(Pp²) + soma(Po²)

    somados em várias janelas, dão o FSS agregado (Roberts & Lean 2008; pysteps):
    1 - soma(erro) / soma(referencia).

    :param fnp_previsto_dbz: campo previsto 2D (dBZ)
    :param fnp_observado_dbz: campo observado 2D (dBZ, NaN fora da cobertura)
    :param ff_limiar_dbz: limiar do evento
    :param fi_janela_px: lado da janela em pixels

    :returns: {"erro", "referencia"} (referencia 0 se nenhum dos dois campos tem evento)
    """
    lnp_coberto = np.isfinite(fnp_observado_dbz)
    lnp_coberto_float = lnp_coberto.astype(np.float64)

    lnp_previsto = _aplica_piso(fnp_previsto_dbz)
    lnp_observado = _aplica_piso(fnp_observado_dbz)

    lnp_evento_previsto = ((lnp_previsto >= ff_limiar_dbz) & lnp_coberto).astype(np.float64)
    lnp_evento_observado = ((lnp_observado >= ff_limiar_dbz) & lnp_coberto).astype(np.float64)

    lnp_fracao_prev = _fracoes_na_janela(lnp_evento_previsto, lnp_coberto_float, fi_janela_px)
    lnp_fracao_obs = _fracoes_na_janela(lnp_evento_observado, lnp_coberto_float, fi_janela_px)

    lnp_fracao_prev = lnp_fracao_prev[lnp_coberto]
    lnp_fracao_obs = lnp_fracao_obs[lnp_coberto]

    return {"erro": float(np.sum((lnp_fracao_prev - lnp_fracao_obs) ** 2)),
            "referencia": float(np.sum(lnp_fracao_prev ** 2) + np.sum(lnp_fracao_obs ** 2))}

# -------------------------------------------------------------------------------------
def fss_das_somas(ff_erro: float, ff_referencia: float) -> typing.Optional[float]:
    """
    FSS = 1 - erro / referencia, ou None se referencia <= 0 (sem evento: indefinido).
    """
    if ff_referencia <= 0.0:
        return None

    return 1.0 - ff_erro / ff_referencia

# -------------------------------------------------------------------------------------
def calcula_fss(fnp_previsto_dbz: np.ndarray, fnp_observado_dbz: np.ndarray,
                ff_limiar_dbz: float, fi_janela_px: int) -> typing.Optional[float]:
    """
    Fractions Skill Score de um limiar em uma escala, sobre os pixels cobertos no
    observado (não-NaN). 1 = perfeito, 0 = sem habilidade.

    :param fnp_previsto_dbz: campo previsto 2D (dBZ)
    :param fnp_observado_dbz: campo observado 2D (dBZ, NaN fora da cobertura)
    :param ff_limiar_dbz: limiar do evento
    :param fi_janela_px: lado da janela em pixels

    :returns: FSS, ou None se nenhum dos dois campos tem evento (indefinido)
    """
    ldct_somas = calcula_somas_fss(fnp_previsto_dbz, fnp_observado_dbz, ff_limiar_dbz,
                                   fi_janela_px)

    return fss_das_somas(ldct_somas["erro"], ldct_somas["referencia"])

# -------------------------------------------------------------------------------------
def calcula_somas_fss_todas(fnp_previsto_dbz: np.ndarray, fnp_observado_dbz: np.ndarray,
                            ft_limiares_dbz: tuple=CT_LIMIARES_DBZ,
                            ft_escalas_km: tuple=CT_ESCALAS_FSS_KM) -> dict:
    """
    termos do FSS (calcula_somas_fss) de cada limiar em cada escala.

    :returns: {"20": {"1": {"erro", "referencia"}, "5": {...}, ...}, "30": {...}, ...}
    """
    ldct_somas = {}

    for lf_limiar_dbz in ft_limiares_dbz:
        ldct_por_escala = {}

        for li_escala_km in ft_escalas_km:
            ldct_por_escala[str(li_escala_km)] = calcula_somas_fss(
                fnp_previsto_dbz, fnp_observado_dbz, lf_limiar_dbz,
                janela_em_pixels(li_escala_km))

        ldct_somas[chave_limiar(lf_limiar_dbz)] = ldct_por_escala

    return ldct_somas

# -------------------------------------------------------------------------------------
def fss_das_somas_todas(fdct_somas: dict) -> dict:
    """
    FSS de cada limiar em cada escala a partir dos termos (calcula_somas_fss_todas).

    :returns: {"20": {"1": fss, "5": fss, ...}, "30": {...}, ...}
    """
    ldct_fss = {}

    for ls_limiar, ldct_escalas in fdct_somas.items():
        ldct_fss[ls_limiar] = {ls_escala: fss_das_somas(ldct["erro"], ldct["referencia"])
                               for ls_escala, ldct in ldct_escalas.items()}

    return ldct_fss

# -------------------------------------------------------------------------------------
def calcula_fss_todos(fnp_previsto_dbz: np.ndarray, fnp_observado_dbz: np.ndarray,
                      ft_limiares_dbz: tuple=CT_LIMIARES_DBZ,
                      ft_escalas_km: tuple=CT_ESCALAS_FSS_KM) -> dict:
    """
    FSS de cada limiar em cada escala.

    :returns: {"20": {"1": fss, "5": fss, ...}, "30": {...}, ...}
    """
    return fss_das_somas_todas(calcula_somas_fss_todas(fnp_previsto_dbz, fnp_observado_dbz,
                                                       ft_limiares_dbz, ft_escalas_km))

# < métricas de um campo >---------------------------------------------------------------

def calcula_metricas(fnp_previsto_dbz: np.ndarray, fnp_observado_dbz: np.ndarray,
                     ft_limiares_dbz: tuple=CT_LIMIARES_DBZ,
                     ff_limiar_eco_dbz: float=CF_ECHO_DBZ) -> dict:
    """
    compara um campo previsto com o observado (ambos em dBZ, 2D, mesma grade).

    pixels NaN no observado (fora da cobertura) são ignorados.

    :param fnp_previsto_dbz: campo previsto
    :param fnp_observado_dbz: campo observado (target)
    :param ft_limiares_dbz: limiares das métricas categóricas e do FSS
    :param ff_limiar_eco_dbz: "eco" de MAE/bias (ver limiar_de_eco)

    :returns: {"pixels", "max_obs", "max_prev", "limiares": {"20": {...}, ...},
               "pixels_eco", "mae_dbz", "bias_dbz", "fss": {lim: {esc: fss}},
               "fss_somas": {lim: {esc: {"erro", "referencia"}}}}
    """
    # só os pixels cobertos pelo radar no observado (vetor 1D)
    lnp_pixel_coberto = np.isfinite(fnp_observado_dbz)

    lnp_previsto = _aplica_piso(fnp_previsto_dbz[lnp_pixel_coberto])
    lnp_observado = np.maximum(fnp_observado_dbz[lnp_pixel_coberto], CF_PISO_DBZ)

    ldct_metricas = {
        "pixels": int(lnp_pixel_coberto.sum()),
        "max_obs": _maximo_ou_none(lnp_observado),
        "max_prev": _maximo_ou_none(lnp_previsto),
        "limiares": {},
    }

    for lf_limiar_dbz in ft_limiares_dbz:
        ldct_metricas["limiares"][chave_limiar(lf_limiar_dbz)] = calcula_metricas_categoricas(
            lnp_previsto, lnp_observado, lf_limiar_dbz)

    ldct_metricas.update(calcula_metricas_continuas(lnp_previsto, lnp_observado,
                                                    ff_limiar_eco_dbz))

    # FSS nos campos 2D (a vizinhança precisa da grade); os termos somados vão junto,
    # para a agregação de várias janelas
    ldct_metricas["fss_somas"] = calcula_somas_fss_todas(fnp_previsto_dbz, fnp_observado_dbz,
                                                         ft_limiares_dbz)
    ldct_metricas["fss"] = fss_das_somas_todas(ldct_metricas["fss_somas"])

    return ldct_metricas

# -------------------------------------------------------------------------------------
def fss_de(fdct_metricas: dict, fs_limiar: str, fs_escala: str) -> typing.Optional[float]:
    """
    FSS de um limiar e escala nas métricas de um avaliado (None se ausente). Lê também
    o formato antigo do ofl_verify (limiares.<lim>.fss.<esc>, antes de 2026.nov), para
    os verify.json já gravados.
    """
    lf_fss = fdct_metricas.get("fss", {}).get(fs_limiar, {}).get(fs_escala)

    if lf_fss is not None:
        return lf_fss

    return fdct_metricas.get("limiares", {}).get(fs_limiar, {}).get("fss", {}).get(fs_escala)

# < verificação de uma passada >---------------------------------------------------------

def verifica_previsoes(fdct_previsoes: dict, fnp_ultima_entrada_dbz: np.ndarray,
                       fnp_observado_dbz: np.ndarray, fi_passo: int,
                       ff_limiar_dbz: typing.Optional[float]=None) -> dict:
    """
    avalia cada backend no passo fi_passo contra o observado, mais a
    persistência (o último CAPPI de entrada usado como "previsão").

    com ff_limiar_dbz (o limiar de chuva dos backends), a persistência
    recebe o mesmo limiar e só os limiares verificáveis entram (ver
    limiares_verificaveis / limiar_de_eco); None = sem limiar (todos os
    CT_LIMIARES_DBZ, persistência bruta).

    :param fdct_previsoes: nome do backend -> previsão (passos, linhas,
                           colunas) em dBZ
    :param fnp_ultima_entrada_dbz: último CAPPI de entrada (persistência)
    :param fnp_observado_dbz: CAPPI observado do target
    :param fi_passo: passo a avaliar (1 = primeiro passo previsto)
    :param ff_limiar_dbz: limiar de chuva dos backends (None = sem limiar)

    :returns: {"lead": fi_passo, "backends": {nome: métricas},
               "persistencia": métricas}
    """
    ldct_resultado = {"lead": fi_passo, "backends": {}}

    lt_limiares = limiares_verificaveis(ff_limiar_dbz)
    lf_limiar_eco = limiar_de_eco(ff_limiar_dbz)

    for ls_nome_backend, lnp_previsao_dbz in fdct_previsoes.items():
        li_num_passos_previstos = lnp_previsao_dbz.shape[0]

        if fi_passo > li_num_passos_previstos:
            M_LOG.warning(f"[!] {ls_nome_backend}: passo {fi_passo} além do horizonte "
                          f"({li_num_passos_previstos} passos); não verificado.")
            continue

        # o passo N está na posição N-1 do array
        ldct_resultado["backends"][ls_nome_backend] = calcula_metricas(
            lnp_previsao_dbz[fi_passo - 1], fnp_observado_dbz, lt_limiares, lf_limiar_eco)

    lnp_persistencia = aplica_limiar_na_persistencia(fnp_ultima_entrada_dbz, ff_limiar_dbz)

    ldct_resultado["persistencia"] = calcula_metricas(lnp_persistencia, fnp_observado_dbz,
                                                      lt_limiares, lf_limiar_eco)

    return ldct_resultado

# -------------------------------------------------------------------------------------
def verifica_lead(fnp_previsao_dbz: np.ndarray, fnp_observado_dbz: np.ndarray,
                  fi_passo: int) -> typing.Optional[dict]:
    """
    métricas de um passo de uma previsão (avaliação multi-lead do untEval).

    :param fnp_previsao_dbz: previsão (passos, linhas, colunas) em dBZ
    :param fnp_observado_dbz: CAPPI observado do horário do passo
    :param fi_passo: passo a avaliar (1 = primeiro passo previsto)

    :returns: métricas (calcula_metricas), ou None se o passo está além do horizonte
    """
    if fi_passo > fnp_previsao_dbz.shape[0]:
        return None

    return calcula_metricas(fnp_previsao_dbz[fi_passo - 1], fnp_observado_dbz)

# < saída >------------------------------------------------------------------------------

def _formata_valor(fx_valor: typing.Optional[float], fs_formato: str) -> str:
    """
    formata um número, ou "-" se ele for None (métrica indefinida).
    """
    if fx_valor is None:
        return "-"

    return format(fx_valor, fs_formato)

# -------------------------------------------------------------------------------------
def formata_resumo(fdct_resultado: dict) -> list:
    """
    monta uma linha legível por backend (e a persistência) para o log, ex.:

        rainnet       +1p CSI20=0.61 CSI30=0.48 CSI36=0.35 MAE=4.2dBZ FSS30@11=0.72

    :param fdct_resultado: saída de verifica_previsoes

    :returns: lista de linhas
    """
    # backends primeiro, persistência por último
    llst_avaliados = list(fdct_resultado["backends"].items())
    llst_avaliados.append(("persistencia", fdct_resultado["persistencia"]))

    llst_linhas = []

    for ls_nome, ldct_metricas in llst_avaliados:
        llst_textos_csi = []

        for ls_limiar, ldct_limiar in ldct_metricas["limiares"].items():
            llst_textos_csi.append(f"CSI{ls_limiar}={_formata_valor(ldct_limiar['csi'], '.2f')}")

        ls_textos_csi = " ".join(llst_textos_csi)
        ls_mae = _formata_valor(ldct_metricas["mae_dbz"], ".1f")
        ls_fss = _formata_valor(fss_de(ldct_metricas, CS_LIMIAR_FSS_RESUMO,
                                       CS_ESCALA_FSS_RESUMO), ".2f")

        llst_linhas.append(f"{ls_nome:<13} +{fdct_resultado['lead']}p {ls_textos_csi} "
                           f"MAE={ls_mae}dBZ FSS{CS_LIMIAR_FSS_RESUMO}@"
                           f"{CS_ESCALA_FSS_RESUMO}={ls_fss}")

    return llst_linhas

# -------------------------------------------------------------------------------------
def grava_json(fdct_resultado: dict, fpth_json: typing.Union[str, pathlib.Path]) -> None:
    """
    grava o resultado da verificação em JSON (indentado, UTF-8 legível).

    :param fdct_resultado: saída de verifica_previsoes (+ dados da execução)
    :param fpth_json: caminho do arquivo
    """
    ls_json = json.dumps(fdct_resultado, indent=2, ensure_ascii=False)

    pathlib.Path(fpth_json).write_text(ls_json)

# < the end >----------------------------------------------------------------------------
