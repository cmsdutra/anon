"""Testes unitários e de integração da camada SQLite (cache, memória, auditoria e mapa cifrado)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sigillum.storage import (  # noqa: E402
    ErroCriptografia,
    SCHEMA_VERSAO,
    StorageDB,
    hash_arquivo,
)

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "anonimiza.py"


def rodar(*argumentos: str, esperar_ok: bool = True):
    args = list(argumentos)
    if "--config" not in args and "--sem-config" not in args and args and args[0] not in ("limpar-cache", "historico"):
        args.append("--sem-config")
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    if esperar_ok:
        assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc


# --------------------------------------------------------------------------
# Testes unitários da camada StorageDB
# --------------------------------------------------------------------------


def test_schema_wal_e_migracao(tmp_path: Path):
    db_path = tmp_path / "sigillum.sqlite3"
    with StorageDB(db_path) as store:
        assert store.versao_schema == SCHEMA_VERSAO
        modo = store._conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(modo).lower() == "wal"


def test_cache_extracao_hit_invalidacao_e_ttl(tmp_path: Path):
    db_path = tmp_path / "cache.sqlite3"
    doc = tmp_path / "doc.txt"
    doc.write_text("Conteúdo original de teste", encoding="utf-8")
    h1 = hash_arquivo(doc)

    paginas = [{"numero": 1, "texto": "Conteúdo original de teste", "ocr": False}]
    with StorageDB(db_path) as store:
        assert store.obter_extracao(h1, usar_ocr=True, ocr_idioma="por", min_chars_pagina=30) is None
        store.salvar_extracao(h1, paginas, usar_ocr=True, ocr_idioma="por", min_chars_pagina=30)
        assert store.obter_extracao(h1, usar_ocr=True, ocr_idioma="por", min_chars_pagina=30) == paginas

        # Alterar arquivo gera novo hash → cache miss automático
        doc.write_text("Conteúdo alterado", encoding="utf-8")
        h2 = hash_arquivo(doc)
        assert h2 != h1
        assert store.obter_extracao(h2, usar_ocr=True, ocr_idioma="por", min_chars_pagina=30) is None

        # Simula expiração por TTL
        store._conn.execute(
            "UPDATE extraction_cache SET criado_em = ? WHERE file_hash = ?",
            (time.time() - 40 * 86400, h1),
        )
        store._conn.commit()
        assert store.obter_extracao(
            h1, usar_ocr=True, ocr_idioma="por", min_chars_pagina=30, ttl_dias=30
        ) is None


def test_cache_extracao_cifrado_nao_vaza_pii_em_claro(tmp_path: Path):
    db_path = tmp_path / "cache_enc.sqlite3"
    segredo = "João Carlos da Silva Souza CPF 529.982.247-25"
    paginas = [{"numero": 1, "texto": segredo, "ocr": True}]

    with StorageDB(db_path) as store:
        store.salvar_extracao(
            "hash123",
            paginas,
            usar_ocr=True,
            ocr_idioma="por",
            min_chars_pagina=30,
            senha="senha-super-secreta",
        )
        # Sem senha ou com senha errada não retorna o conteúdo
        assert store.obter_extracao(
            "hash123", usar_ocr=True, ocr_idioma="por", min_chars_pagina=30
        ) is None
        assert store.obter_extracao(
            "hash123", usar_ocr=True, ocr_idioma="por", min_chars_pagina=30, senha="errada"
        ) is None
        # Com a senha correta retorna intacto
        assert store.obter_extracao(
            "hash123", usar_ocr=True, ocr_idioma="por", min_chars_pagina=30, senha="senha-super-secreta"
        ) == paginas

    bruto = db_path.read_bytes()
    assert b"529.982.247-25" not in bruto
    assert b"Silva Souza" not in bruto


def test_memoria_decisoes_hasheada_e_escopos(tmp_path: Path):
    db_path = tmp_path / "mem.sqlite3"
    with StorageDB(db_path) as store:
        store.salvar_decisao("EMAIL", "sigiloso@exemplo.com.br", True, escopo="proc-1")
        store.salvar_decisao("EMAIL", "sigiloso@exemplo.com.br", False, escopo="proc-2")

        assert store.buscar_decisao("EMAIL", "sigiloso@exemplo.com.br", escopo="proc-1") is True
        assert store.buscar_decisao("EMAIL", "sigiloso@exemplo.com.br", escopo="proc-2") is False
        assert store.buscar_decisao("EMAIL", "sigiloso@exemplo.com.br", escopo="global") is None

        removidas = store.limpar_decisoes(escopo="proc-1")
        assert removidas == 1
        assert store.buscar_decisao("EMAIL", "sigiloso@exemplo.com.br", escopo="proc-1") is None

    # Garante que o e-mail em claro nunca foi gravado no banco SQLite
    assert b"sigiloso@exemplo.com.br" not in db_path.read_bytes()


def test_mapa_reverso_cifrado_em_sqlite(tmp_path: Path):
    db_path = tmp_path / "mapas.sqlite3"
    dados = {
        "versao": 1,
        "contadores": {"NOME": 1},
        "entradas": [
            {
                "mascara": "[NOME_1]",
                "classe": "NOME",
                "chave": "maria aparecida souza",
                "valor": "Maria Aparecida Souza",
            }
        ],
    }
    with StorageDB(db_path) as store:
        store.salvar_mapa_cifrado("processo-001", dados, "minha-senha")
        assert store.listar_mapas() == ["processo-001"]
        assert store.carregar_mapa_cifrado("processo-001", "minha-senha") == dados
        with pytest.raises(ErroCriptografia):
            store.carregar_mapa_cifrado("processo-001", "senha-errada")

    assert b"Maria Aparecida Souza" not in db_path.read_bytes()


# --------------------------------------------------------------------------
# Integração ponta a ponta via CLI
# --------------------------------------------------------------------------


def test_cli_cache_memoria_historico_e_limpar_cache(tmp_path: Path):
    doc = tmp_path / "peticao.txt"
    doc.write_text(
        "Contato: joao.souza@exemplo.com.br\nCPF: 123.456.789-00\n",
        encoding="utf-8",
    )
    banco = tmp_path / "sigillum.sqlite3"
    revisao = tmp_path / "revisao.json"
    saida1 = tmp_path / "out1"
    saida2 = tmp_path / "out2"
    saida3 = tmp_path / "out3"

    # 1) Primeira execução gera revisão e popula cache de extração
    proc1 = rodar(
        str(doc),
        "--saida", str(saida1),
        "--banco", str(banco),
        "--revisao", str(revisao),
    )
    assert "[cache]" not in proc1.stdout

    # Aprova EMAIL e recusa CPF na revisão
    itens = json.loads(revisao.read_text(encoding="utf-8"))
    for item in itens:
        item["anonimizar"] = item["classe"] == "EMAIL"
    revisao.write_text(json.dumps(itens, ensure_ascii=False), encoding="utf-8")

    # 2) Aplica revisão: deve dar cache hit e memorizar as decisões no SQLite
    proc2 = rodar(
        str(doc),
        "--saida", str(saida2),
        "--banco", str(banco),
        "--aplicar-revisao", str(revisao),
    )
    assert "[cache]" in proc2.stdout
    texto2 = (saida2 / "peticao.sigillum.txt").read_text(encoding="utf-8")
    assert "[EMAIL_1]" in texto2
    assert "123.456.789-00" in texto2

    # 3) Terceira execução SEM --aplicar-revisao: reutiliza memória de decisões + cache
    proc3 = rodar(
        str(doc),
        "--saida", str(saida3),
        "--banco", str(banco),
    )
    assert "[cache]" in proc3.stdout
    texto3 = (saida3 / "peticao.sigillum.txt").read_text(encoding="utf-8")
    assert "[EMAIL_1]" in texto3
    assert "123.456.789-00" in texto3

    # 4) Subcomando historico lista as 3 execuções
    hist = rodar("historico", "--banco", str(banco))
    linhas = [ln for ln in hist.stdout.strip().splitlines() if ln.strip()]
    assert len(linhas) == 3

    # 5) Subcomando limpar-cache remove as entradas
    limp = rodar("limpar-cache", "--banco", str(banco), "--tudo")
    assert "1 entrada(s) removida(s)" in limp.stdout
