"""Camada de persistência local (SQLite + criptografia AES-GCM)."""

from sigillum.storage.crypto import (
    MAGICO,
    ErroCriptografia,
    cifrar_bytes,
    decifrar_bytes,
    derivar_chave,
)
from sigillum.storage.sqlite_store import (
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
