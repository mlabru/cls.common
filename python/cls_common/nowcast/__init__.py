# -*- coding: utf-8 -*-
"""
Centro Logístico de Simulação Meteorológica
Copyright (c) 1995-2026, Instituto de Controle do Espaço Aéreo

cls_common.nowcast
código comum aos projetos de nowcast que leem o catálogo do 27.nowcast (25.oflow e
25.u-net): catálogo e CAPPIs (nwc_catalog), verificação (nwc_verify), feições do mapa
(nwc_mapa), histórico da verificação tardia (nwc_historico), peças comuns dos backends
(nwc_backend_comum) e as ferramentas nwc_makgif / nwc_listseq (cada projeto mantém só um
script fino com o seu prefixo).

Antes eram cópias em cada projeto (ofl_* e unt_*), e uma correção num não chegava ao
outro -- em 2026-11 o verify já media o FSS de dois jeitos diferentes.

Não importa nada aqui: os subpacotes puxam numpy/scipy/cartopy.

2026.nov  mlabru  initial version (Linux/Python), unificação de 25.oflow e 25.u-net
"""

# < the end >──────────────────────────────────────────────────────────────────────────
