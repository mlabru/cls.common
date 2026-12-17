# -*- coding: utf-8 -*-
"""
Centro Logístico de Simulação Meteorológica
Copyright (c) 1995-2026, Instituto de Controle do Espaço Aéreo

test_vol_dbase
testes unitários de vol_dbase (tabela volumes: schema-contrato com o
nowcast, registro, has_mvol e a view de pendentes do nowcast)

2026.dez  mlabru  fb_valid: .mvol ilegível nasce/passa a FAILED, bom volta a NEW
2026.nov  mlabru  movido para o repo cls.common (era 21.mvol/test); imports cls_common.*
2026.set  mlabru  fila/retry/PROCESSING saíram com a conversão (nowcast)
2026.set  mlabru  initial version (Linux/Python)
"""
# < imports >──────────────────────────────────────────────────────────────────────────

# python library
import sqlite3

# pytest
import pytest

# model
import cls_common.dbase.vol_dbase as vd

# < helpers >──────────────────────────────────────────────────────────────────────────

# colunas de volumes (contrato com o 27.nowcast; DDL em cls_common.dbase.schema)
MT_VOLUMES_COLUMNS = ("id", "radar", "alcance", "timestamp", "fullpath", "filesize", "sha1",
                      "has_mvol", "has_cappi", "cappi_path", "interpolated", "predicted",
                      "status", "rain_fraction", "valid_fraction", "created_at", "updated_at")

# -------------------------------------------------------------------------------------
def _insert(fs_db, fi_ts=1781530822, fs_radar="CGU"):
    with vd.transaction_write(fs_db) as ldb:
        ldb.insert_volume(fs_radar, 250, fi_ts, f"/x/{fs_radar}-{fi_ts}.mvol", 10, None)

# ─────────────────────────────────────────────────────────────────────────────────────
def test_schema_volumes_igual_ao_do_nowcast(tmp_path):
    ls_db = str(tmp_path / "catalog.db")
    vd.CVolDB(ls_db).close()

    lconn = sqlite3.connect(ls_db)
    lt_cols = tuple(lrow[1] for lrow in lconn.execute("PRAGMA table_info(volumes)"))

    assert MT_VOLUMES_COLUMNS == lt_cols

# -------------------------------------------------------------------------------------
def test_cvoldb_recusa_banco_nao_migrado(tmp_path):
    # abrir não cria mais tabela: banco fora da versão de esquema é erro de
    # banco (volScan/volPurge o tratam como tal: log e rc 1)
    ls_db = str(tmp_path / "nao_migrado.db")

    with pytest.raises(sqlite3.DatabaseError, match="versão 0"):
        vd.CVolDB(ls_db)

    lconn = sqlite3.connect(ls_db)
    assert [] == lconn.execute("SELECT name FROM sqlite_master").fetchall()
    lconn.close()

# -------------------------------------------------------------------------------------
def test_insert_volume_nasce_new_com_mvol(tmp_path):
    ls_db = str(tmp_path / "catalog.db")
    _insert(ls_db)

    with vd.transaction(ls_db) as ldb:
        lrow = ldb.get_volume("CGU", 250, 1781530822)

    assert (vd.CI_STATUS_NEW, 1, 0) == (lrow["status"], lrow["has_mvol"], lrow["has_cappi"])
    # created_at em UTC
    assert lrow["created_at"].endswith("+00:00")

# -------------------------------------------------------------------------------------
def test_update_volume_e_mark_mvol_removed(tmp_path):
    ls_db = str(tmp_path / "catalog.db")
    _insert(ls_db)

    with vd.transaction_write(ls_db) as ldb:
        ldb.mark_mvol_removed("CGU", 250, 1781530822)
        assert 0 == ldb.get_volume("CGU", 250, 1781530822)["has_mvol"]

        # o volScan revê o arquivo: has_mvol volta a 1
        ldb.update_volume("CGU", 250, 1781530822, "/y/CGU.mvol", 20, "abc")
        lrow = ldb.get_volume("CGU", 250, 1781530822)

    assert ("/y/CGU.mvol", 20, "abc", 1) == (lrow["fullpath"], lrow["filesize"], lrow["sha1"],
                                             lrow["has_mvol"])

# -------------------------------------------------------------------------------------
def test_insert_volume_invalido_nasce_failed(tmp_path):
    ls_db = str(tmp_path / "catalog.db")

    with vd.transaction_write(ls_db) as ldb:
        ldb.insert_volume("CGU", 250, 1781530822, "/x/CGU.mvol", 0, None, fb_valid=False)
        lrow = ldb.get_volume("CGU", 250, 1781530822)

    # continua registrado (auditoria), com o .mvol presente
    assert (vd.CI_STATUS_FAILED, 1) == (lrow["status"], lrow["has_mvol"])

# -------------------------------------------------------------------------------------
def test_update_volume_validade_muda_o_status(tmp_path):
    ls_db = str(tmp_path / "catalog.db")
    _insert(ls_db)

    def status():
        return ldb.get_volume("CGU", 250, 1781530822)["status"]

    with vd.transaction_write(ls_db) as ldb:
        # o arquivo foi trocado por um ilegível: FAILED
        ldb.update_volume("CGU", 250, 1781530822, "/y/CGU.mvol", 7, "a", fb_valid=False)
        assert vd.CI_STATUS_FAILED == status()

        # trocado de novo, agora por um bom: volta a NEW
        ldb.update_volume("CGU", 250, 1781530822, "/y/CGU.mvol", 9, "b")
        assert vd.CI_STATUS_NEW == status()

        # outro status (ex.: DONE de antes da mudança) não muda num update válido
        ldb.cursor.execute("UPDATE volumes SET status = ?", (vd.CI_STATUS_DONE,))
        ldb.update_volume("CGU", 250, 1781530822, "/y/CGU.mvol", 10, "c")
        assert vd.CI_STATUS_DONE == status()

# -------------------------------------------------------------------------------------
def test_has_pending_view(tmp_path):
    ls_db = str(tmp_path / "catalog.db")

    with vd.transaction(ls_db) as ldb:
        assert not ldb.has_pending_view()

    lconn = sqlite3.connect(ls_db)
    lconn.execute(f"CREATE VIEW {vd.CS_VIEW_PENDING} AS SELECT * FROM volumes")
    lconn.commit()
    lconn.close()

    with vd.transaction(ls_db) as ldb:
        assert ldb.has_pending_view()

# -------------------------------------------------------------------------------------
def test_disk_candidates_ordem_e_exclusoes(tmp_path):
    # não pendentes antes dos pendentes, mais antigos antes; sem PROCESSING,
    # sem sintéticos, sem quem já não tem o .mvol
    ls_db = str(tmp_path / "catalog.db")
    ldct_status = {100: vd.CI_STATUS_NEW, 200: vd.CI_STATUS_DONE, 300: vd.CI_STATUS_FAILED,
                   400: vd.CI_STATUS_PROCESSING, 500: vd.CI_STATUS_INTERPOLATED,
                   600: vd.CI_STATUS_DONE, 50: vd.CI_STATUS_DONE}

    for li_ts in ldct_status:
        _insert(ls_db, li_ts)

    with vd.transaction_write(ls_db) as ldb:
        for li_ts, li_status in ldct_status.items():
            ldb.cursor.execute("UPDATE volumes SET status = ? WHERE timestamp = ?", (li_status, li_ts))
        ldb.mark_mvol_removed("CGU", 250, 50)

    with vd.transaction(ls_db) as ldb:
        llst = [(ld["timestamp"], ld["pending"]) for ld in ldb.disk_candidates()]

    assert [(200, False), (300, False), (600, False), (100, True)] == llst

# -------------------------------------------------------------------------------------
def test_present_files_so_com_mvol(tmp_path):
    ls_db = str(tmp_path / "catalog.db")
    _insert(ls_db, 100)
    _insert(ls_db, 200)

    with vd.transaction_write(ls_db) as ldb:
        ldb.mark_mvol_removed("CGU", 250, 200)

    with vd.transaction(ls_db) as ldb:
        assert {"/x/CGU-100.mvol": 10} == ldb.present_files()

# < the end >──────────────────────────────────────────────────────────────────────────
