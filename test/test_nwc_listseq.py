# -*- coding: utf-8 -*-
"""
Centro Logístico de Simulação Meteorológica
Copyright (c) 1995-2026, Instituto de Controle do Espaço Aéreo

test_nwc_listseq
testes unitários de cls_common.nowcast.nwc_listseq (arg_parse nos dois modos e
prefixos, avalia_sequencia, avalia_serie_operacional, formata_duracao e main()
sobre um catálogo temporário)

2026.nov  mlabru  initial version (Linux/Python), unificação de test_oflListSeq e test_untListSeq
"""
# < imports >----------------------------------------------------------------------------

# python library
import sqlite3
import time

# numPy
import numpy as np

# pytest
import pytest

# model
import cls_common.nowcast.nwc_catalog as oc
import cls_common.nowcast.nwc_listseq as ols

# < constants >--------------------------------------------------------------------------

# nome do catálogo do nowcast nos testes: o conftest já cria <tmp_path>/catalog.db
# com o esquema do mvol (outro banco)
CS_CATALOGO = "nowcast.db"

# os dois modos de chamar main()/arg_parse(): oflListSeq (operacional, --sequencias)
# e untListSeq (só por sequência)
MDCT_MODO_OFL = {"fs_prefixo": "OFL", "fb_operacional": True}
MDCT_MODO_UNT = {"fs_prefixo": "UNT", "fb_operacional": False}

# argumentos que levam cada modo ao modo por sequência
MLST_SEQUENCIAS_OFL = ["--sequencias"]
MLST_SEQUENCIAS_UNT = []

# parametrização dos testes do modo por sequência, um por projeto
ML_MODOS_SEQUENCIA = pytest.mark.parametrize(
    "fdct_modo,flst_sequencias",
    [(MDCT_MODO_OFL, MLST_SEQUENCIAS_OFL), (MDCT_MODO_UNT, MLST_SEQUENCIAS_UNT)],
    ids=["ofl", "unt"])

# < arg_parse >--------------------------------------------------------------------------

@pytest.mark.parametrize("fs_prefixo", ["OFL", "UNT"])
def test_arg_parse_defaults(monkeypatch, fs_prefixo):
    monkeypatch.delenv(f"{fs_prefixo}_CATALOG_DB", raising=False)
    monkeypatch.delenv(f"{fs_prefixo}_CAPPI_DIR", raising=False)

    largs = ols.arg_parse([], fs_prefixo, "OFL" == fs_prefixo)

    assert largs.radar is None
    assert largs.alcance is None
    assert not largs.all
    assert "./data/dbase/catalog.db" == largs.catalog
    assert "./data/cappi" == largs.cappi_dir
    assert ols.CI_IDADE_MAXIMA_PADRAO_SEGUNDOS == largs.max_age

# -------------------------------------------------------------------------------------
@pytest.mark.parametrize("fs_prefixo", ["OFL", "UNT"])
def test_arg_parse_env_vars_definem_defaults(monkeypatch, fs_prefixo):
    monkeypatch.setenv(f"{fs_prefixo}_CATALOG_DB", f"/env/{fs_prefixo}/catalog.db")
    monkeypatch.setenv(f"{fs_prefixo}_CAPPI_DIR", f"/env/{fs_prefixo}/cappi")

    largs = ols.arg_parse([], fs_prefixo, "OFL" == fs_prefixo)

    assert f"/env/{fs_prefixo}/catalog.db" == largs.catalog
    assert f"/env/{fs_prefixo}/cappi" == largs.cappi_dir

# -------------------------------------------------------------------------------------
def test_arg_parse_env_vars_de_outro_prefixo_nao_valem(monkeypatch):
    monkeypatch.setenv("OFL_CATALOG_DB", "/ofl/catalog.db")
    monkeypatch.setenv("OFL_CAPPI_DIR", "/ofl/cappi")
    monkeypatch.delenv("UNT_CATALOG_DB", raising=False)
    monkeypatch.delenv("UNT_CAPPI_DIR", raising=False)

    largs = ols.arg_parse([], **MDCT_MODO_UNT)

    assert "./data/dbase/catalog.db" == largs.catalog
    assert "./data/cappi" == largs.cappi_dir

# -------------------------------------------------------------------------------------
def test_arg_parse_cli_tem_precedencia_sobre_env(monkeypatch):
    monkeypatch.setenv("UNT_CATALOG_DB", "/env/catalog.db")

    largs = ols.arg_parse(["--catalog", "/cli/catalog.db"], **MDCT_MODO_UNT)

    assert "/cli/catalog.db" == largs.catalog

# -------------------------------------------------------------------------------------
def test_arg_parse_operacional_e_o_padrao_do_ofl():
    largs = ols.arg_parse([], **MDCT_MODO_OFL)

    assert not largs.sequencias
    assert ols.arg_parse(["--sequencias"], **MDCT_MODO_OFL).sequencias

# -------------------------------------------------------------------------------------
def test_arg_parse_ofl_all_exige_sequencias():
    with pytest.raises(SystemExit):
        ols.arg_parse(["--all"], **MDCT_MODO_OFL)

    assert ols.arg_parse(["--sequencias", "--all"], **MDCT_MODO_OFL).all

# -------------------------------------------------------------------------------------
def test_arg_parse_unt_sempre_por_sequencia_e_all_sozinho():
    assert ols.arg_parse([], **MDCT_MODO_UNT).sequencias

    largs = ols.arg_parse(["--all"], **MDCT_MODO_UNT)

    assert largs.sequencias
    assert largs.all

# -------------------------------------------------------------------------------------
def test_arg_parse_unt_nao_tem_sequencias():
    with pytest.raises(SystemExit):
        ols.arg_parse(["--sequencias"], **MDCT_MODO_UNT)

# < formata_duracao >--------------------------------------------------------------------

def test_formata_duracao_sem_dias():
    assert "01h05m" == ols.formata_duracao(3900)

# -------------------------------------------------------------------------------------
def test_formata_duracao_com_dias():
    assert "2d01h00m" == ols.formata_duracao(2 * 86400 + 3600)

# -------------------------------------------------------------------------------------
def test_formata_duracao_negativa():
    assert "-01h00m" == ols.formata_duracao(-3600)

# < fixtures do catálogo >---------------------------------------------------------------

def _cria_tabelas_sequencias(fconexao, fv_com_preset=False):
    """
    tabelas sequences (com ou sem quality/preset) e radar_sites.
    """
    ls_extra = ", quality INTEGER, preset TEXT" if fv_com_preset else ""

    fconexao.execute(f"""CREATE TABLE sequences (
                             radar TEXT, alcance INTEGER,
                             input_1 INTEGER, input_2 INTEGER,
                             input_3 INTEGER, input_4 INTEGER,
                             target INTEGER{ls_extra})""")
    fconexao.execute("""CREATE TABLE radar_sites (
                            radar TEXT PRIMARY KEY,
                            latitude REAL, longitude REAL, altitude REAL)""")

# -------------------------------------------------------------------------------------
def _make_catalog(tmp_path, fi_alcance=400, fi_timestamps=(10, 20, 30, 40),
                  fi_target=None, fv_com_geometria=True):
    """
    monta um catálogo temporário (schema mínimo) com uma única sequência
    para (CGU, fi_alcance).
    """
    lpth_db = tmp_path / CS_CATALOGO
    lconn = sqlite3.connect(lpth_db)

    _cria_tabelas_sequencias(lconn)

    li_target = fi_target if fi_target is not None else fi_timestamps[-1] + 10

    lconn.execute("INSERT INTO sequences VALUES (?, ?, ?, ?, ?, ?, ?)",
                  ("CGU", fi_alcance, *fi_timestamps, li_target))

    if fv_com_geometria:
        lconn.execute("INSERT INTO radar_sites VALUES (?, ?, ?, ?)",
                      ("CGU", -23.5, -46.6, 760.0))

    lconn.commit()
    lconn.close()

    return lpth_db

# -------------------------------------------------------------------------------------
def _make_cappi_files(tmp_path, radar, alcance, timestamps, shape=(4, 4)):
    """
    grava um .npy por timestamp no layout plano (catálogo antigo, sem preset).
    """
    lpth_cappi_dir = tmp_path / "cappi"
    lpth_cappi_dir.mkdir(exist_ok=True)

    for li_ts in timestamps:
        lnp = np.full(shape, float(li_ts), dtype=np.float32)
        np.save(lpth_cappi_dir / f"{radar}_{alcance}_{li_ts}.npy", lnp)

    return lpth_cappi_dir

# -------------------------------------------------------------------------------------
def _sequencia_mais_recente(fpth_db, fs_radar="CGU", fi_alcance=400):
    lconn = oc.abre_catalogo_somente_leitura(str(fpth_db))

    return lconn, oc.busca_sequencia_mais_recente(lconn, fs_radar, fi_alcance)

# < avalia_sequencia >-------------------------------------------------------------------

def test_avalia_sequencia_valida(tmp_path):
    ltimestamps = (10, 20, 30, 40)
    li_target = 50
    lpth_db = _make_catalog(tmp_path, fi_timestamps=ltimestamps, fi_target=li_target)
    lpth_cappi_dir = _make_cappi_files(tmp_path, "CGU", 400, ltimestamps)

    lconn, ldct_seq = _sequencia_mais_recente(lpth_db)

    lv_valida, llst_motivos = ols.avalia_sequencia(lconn, ldct_seq, str(lpth_cappi_dir),
                                                   fi_idade_maxima=3600,
                                                   fi_agora=li_target + 60)

    assert lv_valida
    assert [] == llst_motivos

# -------------------------------------------------------------------------------------
def test_avalia_sequencia_cappi_ausente(tmp_path):
    lpth_db = _make_catalog(tmp_path)
    lpth_cappi_dir = tmp_path / "cappi"
    lpth_cappi_dir.mkdir()

    lconn, ldct_seq = _sequencia_mais_recente(lpth_db)

    lv_valida, llst_motivos = ols.avalia_sequencia(lconn, ldct_seq, str(lpth_cappi_dir),
                                                   fi_idade_maxima=3600,
                                                   fi_agora=ldct_seq["target"])

    assert not lv_valida
    assert any("CAPPI ausente" in ls_motivo for ls_motivo in llst_motivos)

# -------------------------------------------------------------------------------------
def test_avalia_sequencia_sem_geometria(tmp_path):
    ltimestamps = (10, 20, 30, 40)
    lpth_db = _make_catalog(tmp_path, fi_timestamps=ltimestamps, fv_com_geometria=False)
    lpth_cappi_dir = _make_cappi_files(tmp_path, "CGU", 400, ltimestamps)

    lconn, ldct_seq = _sequencia_mais_recente(lpth_db)

    lv_valida, llst_motivos = ols.avalia_sequencia(lconn, ldct_seq, str(lpth_cappi_dir),
                                                   fi_idade_maxima=3600,
                                                   fi_agora=ldct_seq["target"])

    assert not lv_valida
    assert any("geometria" in ls_motivo for ls_motivo in llst_motivos)

# -------------------------------------------------------------------------------------
def test_avalia_sequencia_expirada(tmp_path):
    ltimestamps = (10, 20, 30, 40)
    lpth_db = _make_catalog(tmp_path, fi_timestamps=ltimestamps)
    lpth_cappi_dir = _make_cappi_files(tmp_path, "CGU", 400, ltimestamps)

    lconn, ldct_seq = _sequencia_mais_recente(lpth_db)

    lv_valida, llst_motivos = ols.avalia_sequencia(lconn, ldct_seq, str(lpth_cappi_dir),
                                                   fi_idade_maxima=10,
                                                   fi_agora=ldct_seq["target"] + 3600)

    assert not lv_valida
    assert any("expirada" in ls_motivo for ls_motivo in llst_motivos)

# -------------------------------------------------------------------------------------
def test_avalia_sequencia_max_age_zero_desliga_filtro_de_idade(tmp_path):
    ltimestamps = (10, 20, 30, 40)
    lpth_db = _make_catalog(tmp_path, fi_timestamps=ltimestamps)
    lpth_cappi_dir = _make_cappi_files(tmp_path, "CGU", 400, ltimestamps)

    lconn, ldct_seq = _sequencia_mais_recente(lpth_db)

    # replay de dados antigos (03.dat/tst): target meses atrás, sem limite
    lv_valida, llst_motivos = ols.avalia_sequencia(lconn, ldct_seq, str(lpth_cappi_dir),
                                                   fi_idade_maxima=0,
                                                   fi_agora=ldct_seq["target"] + 90 * 86400)

    assert lv_valida
    assert [] == llst_motivos

# -------------------------------------------------------------------------------------
def test_avalia_sequencia_layout_com_preset(tmp_path):
    ltimestamps = (10, 20, 30, 40)
    lpth_db = tmp_path / CS_CATALOGO
    lconn = sqlite3.connect(lpth_db)
    _cria_tabelas_sequencias(lconn, fv_com_preset=True)
    lconn.execute("INSERT INTO sequences VALUES ('STI', 250, ?, ?, ?, ?, 50, 0, 'nwc250v2')",
                  ltimestamps)
    lconn.execute("INSERT INTO radar_sites VALUES ('STI', -29.2, -54.9, 430.0)")
    lconn.commit()
    lconn.close()

    # layout atual do 27.nowcast: <cappi>/<preset>/<R>_<A>/<R>_<A>_<ts>.npy
    lpth_dir = tmp_path / "cappi" / "nwc250v2" / "STI_250"
    lpth_dir.mkdir(parents=True)
    for li_ts in ltimestamps:
        np.save(lpth_dir / f"STI_250_{li_ts}.npy", np.zeros((4, 4), dtype=np.float32))

    lconn, ldct_seq = _sequencia_mais_recente(lpth_db, "STI", 250)

    lv_valida, llst_motivos = ols.avalia_sequencia(lconn, ldct_seq, str(tmp_path / "cappi"),
                                                   fi_idade_maxima=0, fi_agora=60)

    assert lv_valida, llst_motivos

# < main, modo por sequência (OFL --sequencias e UNT) >----------------------------------

@ML_MODOS_SEQUENCIA
def test_main_sem_sequencias_retorna_1(tmp_path, fdct_modo, flst_sequencias):
    lpth_db = tmp_path / CS_CATALOGO
    lconn = sqlite3.connect(lpth_db)
    _cria_tabelas_sequencias(lconn)
    lconn.commit()
    lconn.close()

    assert 1 == ols.main(flst_sequencias + ["--catalog", str(lpth_db)], **fdct_modo)

# -------------------------------------------------------------------------------------
@ML_MODOS_SEQUENCIA
def test_main_sequencia_valida_retorna_0(tmp_path, capsys, fdct_modo, flst_sequencias):
    ltimestamps = (10, 20, 30, 40)
    li_target = int(time.time())
    lpth_db = _make_catalog(tmp_path, fi_timestamps=ltimestamps, fi_target=li_target)
    lpth_cappi_dir = _make_cappi_files(tmp_path, "CGU", 400, ltimestamps)

    assert 0 == ols.main(flst_sequencias + ["--catalog", str(lpth_db),
                                            "--cappi-dir", str(lpth_cappi_dir)],
                         **fdct_modo)

    ls_saida = capsys.readouterr().out
    assert "CGU" in ls_saida
    assert "target" in ls_saida
    assert "1/1 sequência(s) válida(s)" in ls_saida

# -------------------------------------------------------------------------------------
@ML_MODOS_SEQUENCIA
def test_main_filtra_por_radar_e_alcance_sem_correspondencia(tmp_path, fdct_modo,
                                                             flst_sequencias):
    ltimestamps = (10, 20, 30, 40)
    lpth_db = _make_catalog(tmp_path, fi_alcance=400, fi_timestamps=ltimestamps)
    lpth_cappi_dir = _make_cappi_files(tmp_path, "CGU", 400, ltimestamps)

    assert 1 == ols.main(flst_sequencias + ["--catalog", str(lpth_db),
                                            "--cappi-dir", str(lpth_cappi_dir),
                                            "-a", "250"],
                         **fdct_modo)

# -------------------------------------------------------------------------------------
@ML_MODOS_SEQUENCIA
def test_main_all_lista_todas_as_sequencias_do_par(tmp_path, capsys, fdct_modo,
                                                   flst_sequencias):
    lpth_db = tmp_path / CS_CATALOGO
    lconn = sqlite3.connect(lpth_db)
    _cria_tabelas_sequencias(lconn)
    lconn.execute("INSERT INTO sequences VALUES ('CGU', 400, 10, 20, 30, 40, 50)")
    lconn.execute("INSERT INTO sequences VALUES ('CGU', 400, 20, 30, 40, 50, 60)")
    lconn.execute("INSERT INTO radar_sites VALUES ('CGU', -23.5, -46.6, 760.0)")
    lconn.commit()
    lconn.close()

    lpth_cappi_dir = _make_cappi_files(tmp_path, "CGU", 400, (10, 20, 30, 40, 50))

    llst_argv = flst_sequencias + ["--catalog", str(lpth_db),
                                   "--cappi-dir", str(lpth_cappi_dir), "--max-age", "0"]

    # sem --all: só a mais recente
    assert 0 == ols.main(llst_argv, **fdct_modo)
    assert "1/1 sequência(s) válida(s)" in capsys.readouterr().out

    assert 0 == ols.main(llst_argv + ["--all"], **fdct_modo)
    assert "2/2 sequência(s) válida(s)" in capsys.readouterr().out

# < modo operacional (OFL, padrão) >-----------------------------------------------------

def _make_catalog_operacional(tmp_path, flst_produtos, fv_com_geometria=True):
    """
    catálogo só com cappi_products (sem sequences, como o MNS) e radar_sites.
    Cada produto é (radar, alcance, timestamp, origin, status).
    """
    lpth_db = tmp_path / CS_CATALOGO
    lconn = sqlite3.connect(lpth_db)

    lconn.execute("""CREATE TABLE cappi_products (
                         radar TEXT, alcance INTEGER, timestamp INTEGER,
                         preset TEXT, origin TEXT, status INTEGER)""")
    lconn.execute("""CREATE TABLE radar_sites (
                         radar TEXT PRIMARY KEY,
                         latitude REAL, longitude REAL, altitude REAL)""")

    for ls_radar, li_alcance, li_ts, ls_origem, li_status in flst_produtos:
        lconn.execute("INSERT INTO cappi_products VALUES (?, ?, ?, 'nwc250v2', ?, ?)",
                      (ls_radar, li_alcance, li_ts, ls_origem, li_status))

    if fv_com_geometria:
        lconn.execute("INSERT INTO radar_sites VALUES ('MNS', -3.1, -60.0, 100.0)")

    lconn.commit()
    lconn.close()

    return lpth_db

# -------------------------------------------------------------------------------------
def _make_cappis_com_preset(tmp_path, fs_radar, fi_alcance, flst_timestamps):
    """
    grava os CAPPIs no layout <cappi>/nwc250v2/<R>_<A>/<R>_<A>_<ts>.npy.
    """
    lpth_raiz = tmp_path / "cappi"
    lpth_dir = lpth_raiz / "nwc250v2" / f"{fs_radar}_{fi_alcance}"
    lpth_dir.mkdir(parents=True, exist_ok=True)

    for li_ts in flst_timestamps:
        np.save(lpth_dir / f"{fs_radar}_{fi_alcance}_{li_ts}.npy",
                np.zeros((4, 4), dtype=np.float32))

    return lpth_raiz

# -------------------------------------------------------------------------------------
def _produtos_observados(fi_inicio, fi_num, fi_passo=600):
    return [("MNS", 250, fi_inicio + li * fi_passo, "observed", 2) for li in range(fi_num)]

# -------------------------------------------------------------------------------------
def _serie_operacional(fpth_db):
    lconn = oc.abre_catalogo_somente_leitura(str(fpth_db))

    return lconn, oc.busca_entradas_operacionais(lconn, "MNS", 250)

# -------------------------------------------------------------------------------------
def test_lista_pares_operacionais_so_observados_prontos(tmp_path):
    lpth_db = _make_catalog_operacional(tmp_path, [
        ("MNS", 250, 600, "observed", 2),
        ("CGU", 400, 600, "interpolated", 2),
        ("STI", 250, 600, "observed", 3),
    ])

    lconn = oc.abre_catalogo_somente_leitura(str(lpth_db))

    assert [("MNS", 250)] == ols.lista_pares(lconn, fv_sequencias=False)

# -------------------------------------------------------------------------------------
def test_avalia_serie_operacional_valida(tmp_path):
    llst_produtos = _produtos_observados(6000, 4)
    lpth_db = _make_catalog_operacional(tmp_path, llst_produtos)
    lpth_cappi = _make_cappis_com_preset(tmp_path, "MNS", 250, [lt[2] for lt in llst_produtos])

    lconn, ldct_serie = _serie_operacional(lpth_db)

    lv_valida, llst_motivos = ols.avalia_serie_operacional(lconn, ldct_serie, str(lpth_cappi),
                                                           fi_idade_maxima=3600,
                                                           fi_agora=ldct_serie["input_4"] + 60)
    assert lv_valida, llst_motivos

# -------------------------------------------------------------------------------------
def test_avalia_serie_operacional_com_buraco(tmp_path):
    # o terceiro volume foi perdido: intervalo de 1200 s
    llst_produtos = [("MNS", 250, li_ts, "observed", 2) for li_ts in (6000, 6600, 7800, 8400)]
    lpth_db = _make_catalog_operacional(tmp_path, llst_produtos)
    lpth_cappi = _make_cappis_com_preset(tmp_path, "MNS", 250, [lt[2] for lt in llst_produtos])

    lconn, ldct_serie = _serie_operacional(lpth_db)

    lv_valida, llst_motivos = ols.avalia_serie_operacional(lconn, ldct_serie, str(lpth_cappi),
                                                           fi_idade_maxima=0, fi_agora=9000)
    assert not lv_valida
    assert any("intervalo de 1200 s" in ls_motivo for ls_motivo in llst_motivos)

# -------------------------------------------------------------------------------------
def test_avalia_serie_operacional_idade_pela_ultima_entrada(tmp_path):
    llst_produtos = _produtos_observados(6000, 4)
    lpth_db = _make_catalog_operacional(tmp_path, llst_produtos)
    lpth_cappi = _make_cappis_com_preset(tmp_path, "MNS", 250, [lt[2] for lt in llst_produtos])

    lconn, ldct_serie = _serie_operacional(lpth_db)

    lv_valida, llst_motivos = ols.avalia_serie_operacional(lconn, ldct_serie, str(lpth_cappi),
                                                           fi_idade_maxima=600,
                                                           fi_agora=ldct_serie["input_4"] + 3600)
    assert not lv_valida
    assert any("expirada (idade=01h00m" in ls_motivo for ls_motivo in llst_motivos)

# -------------------------------------------------------------------------------------
def test_main_operacional_par_sem_sequencias(tmp_path, capsys):
    # MNS não tem nenhuma linha em sequences: só o modo operacional o enxerga
    li_agora = int(time.time())
    llst_produtos = _produtos_observados(li_agora - 1800, 3)
    lpth_db = _make_catalog_operacional(tmp_path, llst_produtos)
    lpth_cappi = _make_cappis_com_preset(tmp_path, "MNS", 250, [lt[2] for lt in llst_produtos])

    llst_argv = ["--catalog", str(lpth_db), "--cappi-dir", str(lpth_cappi)]

    assert 1 == ols.main(llst_argv, **MDCT_MODO_OFL)

    ls_saida = capsys.readouterr().out
    assert "última entrada" in ls_saida
    assert "só 3 volume(s) observado(s)" in ls_saida
    assert "0/1 série(s) operacional(is) válida(s)" in ls_saida

    # chega o quarto volume: a série fica pronta
    lpth_db.unlink()
    llst_produtos = _produtos_observados(li_agora - 1800, 4)
    _make_catalog_operacional(tmp_path, llst_produtos)
    _make_cappis_com_preset(tmp_path, "MNS", 250, [lt[2] for lt in llst_produtos])

    assert 0 == ols.main(llst_argv, **MDCT_MODO_OFL)
    assert "1/1 série(s) operacional(is) válida(s)" in capsys.readouterr().out

# -------------------------------------------------------------------------------------
def test_main_operacional_catalogo_sem_cappi_products_retorna_1(tmp_path):
    lpth_db = _make_catalog(tmp_path)

    assert 1 == ols.main(["--catalog", str(lpth_db)], **MDCT_MODO_OFL)

# -------------------------------------------------------------------------------------
def test_main_unt_catalogo_so_operacional_retorna_1(tmp_path):
    # o untListSeq só lê sequences: um catálogo só com cappi_products é ilegível
    lpth_db = _make_catalog_operacional(tmp_path, _produtos_observados(6000, 4))

    assert 1 == ols.main(["--catalog", str(lpth_db)], **MDCT_MODO_UNT)

# -------------------------------------------------------------------------------------
def test_main_usa_o_catalogo_do_prefixo(tmp_path, monkeypatch, capsys):
    ltimestamps = (10, 20, 30, 40)
    lpth_db = _make_catalog(tmp_path, fi_timestamps=ltimestamps, fi_target=int(time.time()))
    lpth_cappi_dir = _make_cappi_files(tmp_path, "CGU", 400, ltimestamps)

    # sem --catalog/--cappi-dir: UNT_CATALOG_DB/UNT_CAPPI_DIR
    monkeypatch.setenv("UNT_CATALOG_DB", str(lpth_db))
    monkeypatch.setenv("UNT_CAPPI_DIR", str(lpth_cappi_dir))

    assert 0 == ols.main([], **MDCT_MODO_UNT)
    assert "1/1 sequência(s) válida(s)" in capsys.readouterr().out

# < the end >----------------------------------------------------------------------------
