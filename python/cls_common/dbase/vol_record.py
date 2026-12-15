# -*- coding: utf-8 -*-
"""
Centro Logístico de Simulação Meteorológica
Copyright (c) 1995-2026, Instituto de Controle do Espaço Aéreo
    
vol_record
representa um arquivo .mvol identificado no sistema
                
                
2026.nov  mlabru  sem os traces de entrada M_LOG.debug(">> função") (diretiva
                  comum dos projetos cls, 2026-11-25)
2026.nov  mlabru  movido para o repo cls.common (pacote cls_common): imports
                  cls_common.dbase/radar/util (eram dbase/radar/util por symlink)
2026.nov  mlabru  logger em INFO (era DEBUG: o trace ">> função" de cada
                  chamada vazava para o handler do app)

2026.set  mlabru  import apps.domain.product_key (RainFlow) trocado
                  por vol_product_key deste repo

2026.aug  mlabru  initial version (Linux/Python)
"""
# < imports >──────────────────────────────────────────────────────────────────────────
        
# python library
from __future__ import annotations
    
import dataclasses
import datetime
import logging
import pathlib
        
# locals
import cls_common.dbase.vol_product_key as pk
        
# < logging >--------------------------------------------------------------------------
        
# logger
M_LOG = logging.getLogger(__name__)
M_LOG.setLevel(logging.INFO)

# < VolumeRecord >---------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class VolumeRecord:
    """
    representa um arquivo .mvol identificado no sistema
    """

    # radar + alcance
    product: pk.ProductKey
    # timestamp real obtido do nome do arquivo
    timestamp: datetime.datetime
    # caminho do arquivo
    filename: pathlib.Path

    # ---------------------------------------------------------------------------------
    def __post_init__(self) -> None:
        """
        post init
        """
        if self.timestamp.tzinfo is None:
            # raise an exception
            raise ValueError("timestamp deve possuir timezone")

        if self.timestamp.utcoffset() is None:
            # raise an exception
            raise ValueError("timestamp deve possuir UTC offset")

        if not isinstance(self.filename, pathlib.Path):
            # save filename
            object.__setattr__(self, "filename", pathlib.Path(self.filename))

    # ---------------------------------------------------------------------------------
    # properties
    #
    @property
    def timestamp_utc(self) -> datetime.datetime:
        """
        timestamp convertido para UTC
        """
        return self.timestamp.astimezone(datetime.timezone.utc)

# < the end >--------------------------------------------------------------------------
