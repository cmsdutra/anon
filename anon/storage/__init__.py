"""Camada de persistência local (SQLite + criptografia AES-GCM)."""

from anon.storage.crypto import (
    MAGICO,
    ErroCriptografia,
    cifrar_bytes,
    decifrar_bytes,
    derivar_chave,
)
from anon.storage.sqlite_store import (
    SCHEMA_VERSAO,
    RegistroHistorico,
    StorageDB,
    hash_arquivo,
    hash_decisao,
)

__all__ = [
    "ErroCriptografia",
    "MAGICO",
    "RegistroHistorico",
    "SCHEMA_VERSAO",
    "StorageDB",
    "cifrar_bytes",
    "decifrar_bytes",
    "derivar_chave",
    "hash_arquivo",
    "hash_decisao",
]
