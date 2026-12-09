"""Utilitários criptográficos compartilhados (Scrypt + AES-GCM)."""

from __future__ import annotations

import os

MAGICO = b"SIGLMAP1"


class ErroCriptografia(ValueError):
    """Erro ao decifrar dados (formato inválido, senha incorreta ou corrupção)."""


def derivar_chave(senha: str, sal: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    kdf = Scrypt(salt=sal, length=32, n=2**14, r=8, p=1)
    return kdf.derive(senha.encode("utf-8"))


def cifrar_bytes(dados: bytes, senha: str, magico: bytes = MAGICO) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    sal = os.urandom(16)
    nonce = os.urandom(12)
    chave = derivar_chave(senha, sal)
    return magico + sal + nonce + AESGCM(chave).encrypt(nonce, dados, magico)


def decifrar_bytes(blob: bytes, senha: str, magico: bytes = MAGICO) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not blob.startswith(magico):
        raise ErroCriptografia("arquivo ou registro cifrado em formato desconhecido")
    offset = len(magico)
    sal = blob[offset : offset + 16]
    nonce = blob[offset + 16 : offset + 28]
    ct = blob[offset + 28 :]
    try:
        return AESGCM(derivar_chave(senha, sal)).decrypt(nonce, ct, magico)
    except InvalidTag as exc:
        raise ErroCriptografia("senha incorreta (ou dados corrompidos)") from exc
