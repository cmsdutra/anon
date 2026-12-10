"""Camada de cache de extração/OCR, memória de decisões, auditoria e mapa cifrado em SQLite."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import zlib
from dataclasses import dataclass
from pathlib import Path

from sigillum.storage.crypto import cifrar_bytes, decifrar_bytes

SCHEMA_VERSAO = 1
MAGICO_CACHE = b"SIGLCAC1"


def hash_arquivo(caminho: Path) -> str:
    """Calcula SHA-256 do conteúdo do arquivo em blocos."""
    h = hashlib.sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(65536), b""):
            h.update(bloco)
    return h.hexdigest()


def hash_decisao(classe: str, chave_normalizada: str, escopo: str = "global") -> str:
    """Hash unidirecional (SHA-256) para memorizar decisões sem gravar PII em claro."""
    payload = f"{escopo}\x00{classe.upper()}\x00{chave_normalizada}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class RegistroHistorico:
    run_id: int
    criado_em: float
    motor: str
    versao_sigillum: str
    total_arquivos: int
    total_substituicoes: int
    cache_hits: int


class StorageDB:
    """Persistência local em SQLite (modo WAL) com migrações versionadas."""

    def __init__(self, caminho: Path | str) -> None:
        self.caminho = Path(caminho)
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.caminho))
        self._conn.row_factory = sqlite3.Row
        self._configurar_conexao()
        self._migrar()

    def _configurar_conexao(self) -> None:
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")

    def _migrar(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    versao INTEGER PRIMARY KEY,
                    aplicada_em REAL NOT NULL
                )
                """
            )
            atual = self._conn.execute(
                "SELECT COALESCE(MAX(versao), 0) FROM schema_migrations"
            ).fetchone()[0]

            if atual < 1:
                self._aplicar_v1()
                self._conn.execute(
                    "INSERT INTO schema_migrations (versao, aplicada_em) VALUES (?, ?)",
                    (1, time.time()),
                )

    def _aplicar_v1(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS extraction_cache (
                file_hash TEXT NOT NULL,
                usar_ocr INTEGER NOT NULL,
                ocr_idioma TEXT NOT NULL,
                min_chars_pagina INTEGER NOT NULL,
                encrypted INTEGER NOT NULL DEFAULT 0,
                payload BLOB NOT NULL,
                criado_em REAL NOT NULL,
                ultimo_uso REAL NOT NULL,
                PRIMARY KEY (file_hash, usar_ocr, ocr_idioma, min_chars_pagina)
            );

            CREATE TABLE IF NOT EXISTS decision_memory (
                decision_hash TEXT PRIMARY KEY,
                escopo TEXT NOT NULL,
                classe TEXT NOT NULL,
                anonimizar INTEGER NOT NULL,
                atualizado_em REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_decision_escopo
                ON decision_memory (escopo, classe);

            CREATE TABLE IF NOT EXISTS audit_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                criado_em REAL NOT NULL,
                motor TEXT NOT NULL,
                versao_sigillum TEXT NOT NULL,
                escopo TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL REFERENCES audit_runs(id) ON DELETE CASCADE,
                file_hash TEXT NOT NULL,
                arquivo_nome TEXT NOT NULL,
                substituicoes_json TEXT NOT NULL,
                paginas_ocr_json TEXT NOT NULL,
                cache_hit INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS reverse_maps (
                nome TEXT PRIMARY KEY,
                payload BLOB NOT NULL,
                atualizado_em REAL NOT NULL
            );
            """
        )

    def fechar(self) -> None:
        self._conn.close()

    def __enter__(self) -> StorageDB:
        return self

    def __exit__(self, *_exc) -> None:
        self.fechar()

    @property
    def versao_schema(self) -> int:
        return int(
            self._conn.execute(
                "SELECT COALESCE(MAX(versao), 0) FROM schema_migrations"
            ).fetchone()[0]
        )

    # ------------------------------------------------------------------
    # Cache de extração e OCR
    # ------------------------------------------------------------------

    def obter_extracao(
        self,
        file_hash: str,
        *,
        usar_ocr: bool,
        ocr_idioma: str,
        min_chars_pagina: int,
        ttl_dias: int = 30,
        senha: str | None = None,
    ) -> list[dict] | None:
        row = self._conn.execute(
            """
            SELECT encrypted, payload, criado_em
            FROM extraction_cache
            WHERE file_hash = ? AND usar_ocr = ? AND ocr_idioma = ? AND min_chars_pagina = ?
            """,
            (file_hash, int(usar_ocr), ocr_idioma, int(min_chars_pagina)),
        ).fetchone()
        if row is None:
            return None

        if ttl_dias > 0 and (time.time() - float(row["criado_em"])) > ttl_dias * 86400:
            with self._conn:
                self._conn.execute(
                    """
                    DELETE FROM extraction_cache
                    WHERE file_hash = ? AND usar_ocr = ? AND ocr_idioma = ? AND min_chars_pagina = ?
                    """,
                    (file_hash, int(usar_ocr), ocr_idioma, int(min_chars_pagina)),
                )
            return None

        bruto = bytes(row["payload"])
        if int(row["encrypted"]) == 1:
            if not senha:
                return None  # entrada cifrada não pode ser lida sem a senha
            try:
                bruto = decifrar_bytes(bruto, senha, magico=MAGICO_CACHE)
            except ValueError:
                return None

        paginas = json.loads(zlib.decompress(bruto).decode("utf-8"))
        with self._conn:
            self._conn.execute(
                """
                UPDATE extraction_cache
                SET ultimo_uso = ?
                WHERE file_hash = ? AND usar_ocr = ? AND ocr_idioma = ? AND min_chars_pagina = ?
                """,
                (time.time(), file_hash, int(usar_ocr), ocr_idioma, int(min_chars_pagina)),
            )
        return paginas

    def salvar_extracao(
        self,
        file_hash: str,
        paginas: list[dict],
        *,
        usar_ocr: bool,
        ocr_idioma: str,
        min_chars_pagina: int,
        senha: str | None = None,
    ) -> None:
        comprimido = zlib.compress(
            json.dumps(paginas, ensure_ascii=False).encode("utf-8"), level=6
        )
        if senha:
            payload = cifrar_bytes(comprimido, senha, magico=MAGICO_CACHE)
            encrypted = 1
        else:
            payload = comprimido
            encrypted = 0

        agora = time.time()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO extraction_cache (
                    file_hash, usar_ocr, ocr_idioma, min_chars_pagina,
                    encrypted, payload, criado_em, ultimo_uso
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (file_hash, usar_ocr, ocr_idioma, min_chars_pagina)
                DO UPDATE SET
                    encrypted = excluded.encrypted,
                    payload = excluded.payload,
                    criado_em = excluded.criado_em,
                    ultimo_uso = excluded.ultimo_uso
                """,
                (
                    file_hash,
                    int(usar_ocr),
                    ocr_idioma,
                    int(min_chars_pagina),
                    encrypted,
                    payload,
                    agora,
                    agora,
                ),
            )

    def limpar_cache(self, *, ttl_dias: int | None = None, tudo: bool = False) -> int:
        """Remove entradas expiradas (ou todas) do cache de extração/OCR."""
        with self._conn:
            if tudo:
                cur = self._conn.execute("DELETE FROM extraction_cache")
            else:
                dias = 30 if ttl_dias is None else int(ttl_dias)
                corte = time.time() - (dias * 86400)
                cur = self._conn.execute(
                    "DELETE FROM extraction_cache WHERE criado_em < ?", (corte,)
                )
            removidas = cur.rowcount
        self._conn.execute("VACUUM")
        return int(removidas)

    # ------------------------------------------------------------------
    # Memória de decisões (allowlist / denylist sem PII em claro)
    # ------------------------------------------------------------------

    def buscar_decisao(
        self, classe: str, chave_normalizada: str, escopo: str = "global"
    ) -> bool | None:
        chave_h = hash_decisao(classe, chave_normalizada, escopo)
        row = self._conn.execute(
            "SELECT anonimizar FROM decision_memory WHERE decision_hash = ?",
            (chave_h,),
        ).fetchone()
        if row is None:
            return None
        return bool(row["anonimizar"])

    def salvar_decisao(
        self,
        classe: str,
        chave_normalizada: str,
        anonimizar: bool,
        escopo: str = "global",
    ) -> None:
        chave_h = hash_decisao(classe, chave_normalizada, escopo)
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO decision_memory (
                    decision_hash, escopo, classe, anonimizar, atualizado_em
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (decision_hash)
                DO UPDATE SET
                    anonimizar = excluded.anonimizar,
                    atualizado_em = excluded.atualizado_em
                """,
                (chave_h, escopo, classe.upper(), int(anonimizar), time.time()),
            )

    def limpar_decisoes(self, escopo: str | None = None) -> int:
        with self._conn:
            if escopo is None:
                cur = self._conn.execute("DELETE FROM decision_memory")
            else:
                cur = self._conn.execute(
                    "DELETE FROM decision_memory WHERE escopo = ?", (escopo,)
                )
            return int(cur.rowcount)

    # ------------------------------------------------------------------
    # Histórico e auditoria (sem texto sensível)
    # ------------------------------------------------------------------

    def registrar_execucao(
        self,
        *,
        motor: str,
        versao_sigillum: str,
        escopo: str,
        arquivos: list[dict],
    ) -> int:
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO audit_runs (criado_em, motor, versao_sigillum, escopo)
                VALUES (?, ?, ?, ?)
                """,
                (time.time(), motor, versao_sigillum, escopo),
            )
            run_id = int(cur.lastrowid)
            for item in arquivos:
                self._conn.execute(
                    """
                    INSERT INTO audit_files (
                        run_id, file_hash, arquivo_nome,
                        substituicoes_json, paginas_ocr_json, cache_hit
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        item["file_hash"],
                        item["arquivo_nome"],
                        json.dumps(item.get("substituicoes", {}), ensure_ascii=False),
                        json.dumps(item.get("paginas_ocr", [])),
                        int(bool(item.get("cache_hit", False))),
                    ),
                )
            return run_id

    def listar_historico(self, limite: int = 20) -> list[RegistroHistorico]:
        rows = self._conn.execute(
            """
            SELECT r.id, r.criado_em, r.motor, r.versao_sigillum,
                   COUNT(f.id) AS total_arquivos,
                   COALESCE(SUM(f.cache_hit), 0) AS cache_hits
            FROM audit_runs r
            LEFT JOIN audit_files f ON f.run_id = r.id
            GROUP BY r.id
            ORDER BY r.id DESC
            LIMIT ?
            """,
            (int(limite),),
        ).fetchall()

        registros: list[RegistroHistorico] = []
        for row in rows:
            run_id = int(row["id"])
            subs_rows = self._conn.execute(
                "SELECT substituicoes_json FROM audit_files WHERE run_id = ?",
                (run_id,),
            ).fetchall()
            total_subs = sum(
                sum(json.loads(sr["substituicoes_json"]).values()) for sr in subs_rows
            )
            registros.append(
                RegistroHistorico(
                    run_id=run_id,
                    criado_em=float(row["criado_em"]),
                    motor=str(row["motor"]),
                    versao_sigillum=str(row["versao_sigillum"]),
                    total_arquivos=int(row["total_arquivos"]),
                    total_substituicoes=int(total_subs),
                    cache_hits=int(row["cache_hits"]),
                )
            )
        return registros

    # ------------------------------------------------------------------
    # Mapa reverso cifrado em SQLite (compatível com formato .enc)
    # ------------------------------------------------------------------

    def salvar_mapa_cifrado(self, nome: str, dados: dict, senha: str) -> None:
        bruto = json.dumps(dados, ensure_ascii=False).encode("utf-8")
        blob = cifrar_bytes(bruto, senha)
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO reverse_maps (nome, payload, atualizado_em)
                VALUES (?, ?, ?)
                ON CONFLICT (nome)
                DO UPDATE SET
                    payload = excluded.payload,
                    atualizado_em = excluded.atualizado_em
                """,
                (nome, blob, time.time()),
            )

    def carregar_mapa_cifrado(self, nome: str, senha: str) -> dict | None:
        row = self._conn.execute(
            "SELECT payload FROM reverse_maps WHERE nome = ?", (nome,)
        ).fetchone()
        if row is None:
            return None
        bruto = decifrar_bytes(bytes(row["payload"]), senha)
        return json.loads(bruto.decode("utf-8"))

    def listar_mapas(self) -> list[str]:
        rows = self._conn.execute(
            "SELECT nome FROM reverse_maps ORDER BY nome"
        ).fetchall()
        return [str(r["nome"]) for r in rows]
