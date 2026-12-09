"""Camada de serviços desacoplada da CLI para uso pela GUI e integrações programáticas.

Nenhuma função deste módulo chama `input()`, `getpass()`, `print()` ou `SystemExit`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import anonimiza as an
from sigillum import __version__
from sigillum.engines import DetectionEngine, RegexEngine, criar_motor
from sigillum.reverter import ResultadoReversao, reverter_docx, reverter_texto
from sigillum.storage import StorageDB, decifrar_bytes, hash_arquivo


@dataclass
class EntidadesExplicitas:
    nomes: list[str] = field(default_factory=list)
    cpfs: list[str] = field(default_factory=list)
    cnpjs: list[str] = field(default_factory=list)
    rgs: list[str] = field(default_factory=list)
    enderecos: list[str] = field(default_factory=list)
    termos: list[str] = field(default_factory=list)


@dataclass
class AnaliseTexto:
    texto_original: str
    entidades: list[an.Entidade]
    ambiguos: dict[str, list[an.Entidade]]
    ocorrencias: list[an.Ocorrencia]


def construir_entidades_explicitas(dados: EntidadesExplicitas) -> list[an.Entidade]:
    """Constrói entidades a partir de listas explícitas sem depender de `argparse`."""
    entidades: list[an.Entidade] = []
    for nome in dados.nomes:
        nome = nome.strip()
        if not nome:
            continue
        e = an.Entidade("NOME", nome)
        e.variantes = an.variantes_de_nome(nome)
        entidades.append(e)

    for classe, valores in (
        ("CPF", dados.cpfs),
        ("CNPJ", dados.cnpjs),
        ("RG", dados.rgs),
    ):
        for valor in valores:
            valor = valor.strip()
            if not valor:
                continue
            rx = an.regex_digitos(valor)
            if rx is None:
                raise ValueError(f"valor inválido para {classe}: {valor!r}")
            e = an.Entidade(classe, valor, chave=re.sub(r"\D", "", valor))
            e.variantes = [an.Variante(rx, "auto", "sequência de dígitos")]
            entidades.append(e)

    for endereco in dados.enderecos:
        endereco = endereco.strip()
        if not endereco:
            continue
        e = an.Entidade("ENDERECO", endereco)
        e.variantes = an.variantes_de_endereco(endereco)
        entidades.append(e)

    for bruto in dados.termos:
        bruto = bruto.strip()
        if not bruto:
            continue
        if ":" in bruto and bruto.split(":", 1)[0].upper() in an.CLASSES:
            classe, valor = bruto.split(":", 1)
            classe = classe.upper()
        else:
            classe, valor = "TERMO", bruto
        e = an.Entidade(classe, valor)
        e.variantes = [an.Variante(an.cercar(an.flex(valor)), "auto", "termo literal")]
        entidades.append(e)

    an.marcar_ambiguidades(entidades)
    return entidades


def abrir_mapa_com_senha(caminho: Path, senha: str) -> an.Mapa:
    """Abre um mapa reverso cifrado `.enc` sem usar prompt de terminal."""
    dados = json.loads(decifrar_bytes(caminho.read_bytes(), senha).decode("utf-8"))
    mapa = an.Mapa(caminho, senha)
    mapa.carregar(dados)
    return mapa


def criar_mapa_com_senha(caminho: Path, senha: str) -> an.Mapa:
    if not senha:
        raise ValueError("senha vazia não é aceita")
    return an.Mapa(caminho, senha)


def analisar_texto(
    texto: str,
    *,
    explicitas: EntidadesExplicitas | None = None,
    classes_auto: set[str] | None = None,
    motor_nome: str = "regex",
    presidio_modelo: str = "auto",
    presidio_limiar_score: float = 0.5,
    presidio_limiar_auto: float | None = None,
    motor_instancia: DetectionEngine | None = None,
) -> AnaliseTexto:
    """Analisa texto livre e retorna todas as ocorrências detectadas para revisão ou aplicação."""
    entidades = construir_entidades_explicitas(explicitas or EntidadesExplicitas())
    ambiguos = an.marcar_ambiguidades(entidades)
    classes = set(an.CLASSES) if classes_auto is None else set(classes_auto)

    if motor_instancia is not None:
        motor = motor_instancia
    elif classes and motor_nome != "regex":
        motor = criar_motor(
            motor_nome,
            modelo_presidio=presidio_modelo,
            limiar_score=presidio_limiar_score,
        )
    else:
        motor = RegexEngine()

    ocorrencias = an.resolver_sobreposicoes(
        an.coletar(
            texto,
            entidades,
            ambiguos,
            classes,
            [],
            motor=motor,
            limiar_auto=presidio_limiar_auto,
        )
    )
    return AnaliseTexto(
        texto_original=texto,
        entidades=entidades,
        ambiguos=ambiguos,
        ocorrencias=ocorrencias,
    )


def aplicar_anonimizacao_texto(
    analise: AnaliseTexto,
    aprovacoes: dict[int, bool],
    mapa: an.Mapa,
    *,
    motor_instancia: DetectionEngine | None = None,
) -> tuple[str, dict[str, int]]:
    """Aplica as ocorrências aprovadas sobre `analise.texto_original` usando `mapa`."""
    spans_aplicados: list[tuple[int, int, str]] = []
    substituicoes: dict[str, int] = {}

    for idx, oco in enumerate(analise.ocorrencias):
        padrao = oco.modo == "auto" and not oco.ambigua
        if not aprovacoes.get(idx, padrao):
            continue
        if oco.entidade is not None:
            chave, valor = oco.entidade.chave, oco.entidade.valor
        else:
            chave = (
                re.sub(r"\D", "", oco.texto)
                if oco.classe in ("CPF", "CNPJ", "CEP")
                else an.normalizar(oco.texto)
            )
            valor = oco.texto
        mascara = mapa.mascara(oco.classe, chave, valor)
        spans_aplicados.append((oco.inicio, oco.fim, mascara))
        substituicoes[oco.classe] = substituicoes.get(oco.classe, 0) + 1

    if motor_instancia is not None and hasattr(motor_instancia, "anonimizar_spans"):
        saida = motor_instancia.anonimizar_spans(analise.texto_original, spans_aplicados)
    else:
        partes: list[str] = []
        cursor = 0
        for inicio_s, fim_s, mascara in spans_aplicados:
            partes.append(analise.texto_original[cursor:inicio_s])
            partes.append(mascara)
            cursor = fim_s
        partes.append(analise.texto_original[cursor:])
        saida = "".join(partes)

    return saida, substituicoes


def reverter_texto_com_mapa(
    texto: str,
    mapa: an.Mapa,
    *,
    modo: str = "completo",
    classes_reverter: set[str] | None = None,
) -> ResultadoReversao:
    """Reverte placeholders em texto livre usando `mapa` (`completo` ou `iniciais`)."""
    return reverter_texto(
        texto,
        mapa.valores,
        modo=modo,
        classes_reverter=classes_reverter,
    )


def reverter_arquivo_com_mapa(
    origem: Path,
    destino: Path,
    mapa: an.Mapa,
    *,
    modo: str = "completo",
    classes_reverter: set[str] | None = None,
) -> ResultadoReversao:
    """Reverte um arquivo `.txt`, `.md` ou `.docx` derivado usando `mapa`."""
    sufixo = origem.suffix.lower()
    if sufixo == ".docx":
        return reverter_docx(
            origem,
            destino,
            mapa.valores,
            modo=modo,
            classes_reverter=classes_reverter,
        )
    if sufixo in (".txt", ".md"):
        paginas = an.extrair_txt(origem)
        res = reverter_texto(
            paginas[0].texto,
            mapa.valores,
            modo=modo,
            classes_reverter=classes_reverter,
        )
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(res.texto, encoding="utf-8")
        return res
    raise ValueError(f"formato não suportado para reversão: {sufixo}")


def processar_lote(
    arquivos: list[Path],
    saida_dir: Path,
    *,
    explicitas: EntidadesExplicitas | None = None,
    mapa: an.Mapa | None = None,
    motor_nome: str = "regex",
    presidio_modelo: str = "auto",
    presidio_limiar_score: float = 0.5,
    presidio_limiar_auto: float | None = 0.85,
    classes_auto: set[str] | None = None,
    usar_ocr: bool = True,
    forcar: bool = False,
    banco_sqlite: Path | None = None,
    escopo_memoria: str = "global",
    on_progress: Callable[[int, int, str], None] | None = None,
) -> list[an.Relatorio]:
    """Processa um lote de arquivos de forma desacoplada da CLI (ideal para worker da GUI)."""
    saida_dir.mkdir(parents=True, exist_ok=True)
    mapa_efetivo = mapa if mapa is not None else an.Mapa()
    entidades = construir_entidades_explicitas(explicitas or EntidadesExplicitas())
    ambiguos = an.marcar_ambiguidades(entidades)
    classes = set(an.CLASSES) if classes_auto is None else set(classes_auto)

    motor: DetectionEngine = (
        criar_motor(
            motor_nome,
            modelo_presidio=presidio_modelo,
            limiar_score=presidio_limiar_score,
        )
        if (classes and motor_nome != "regex")
        else RegexEngine()
    )

    store = StorageDB(banco_sqlite) if banco_sqlite else None
    relatorios: list[an.Relatorio] = []
    total = len(arquivos)

    try:
        for idx, arquivo in enumerate(arquivos, start=1):
            if on_progress:
                on_progress(idx, total, arquivo.name)

            destino = saida_dir / (arquivo.stem + an.SUFIXO_SAIDA)
            if destino.exists() and not forcar:
                raise FileExistsError(f"{destino} já existe; marque sobrescrever para continuar")

            paginas, cache_hit, fhash = an._extrair_com_cache(
                arquivo,
                usar_ocr=usar_ocr,
                store=store,
                usar_cache=store is not None,
                senha=mapa_efetivo.senha,
            )
            texto, intervalos = an.montar_texto(paginas)
            ocorrencias = an.resolver_sobreposicoes(
                an.coletar(
                    texto,
                    entidades,
                    ambiguos,
                    classes,
                    intervalos,
                    motor=motor,
                    limiar_auto=presidio_limiar_auto,
                )
            )
            analise = AnaliseTexto(texto, entidades, ambiguos, ocorrencias)
            aprovacoes = {
                i: (
                    (o.modo == "auto" and not o.ambigua)
                    or (
                        store is not None
                        and not o.ambigua
                        and bool(
                            store.buscar_decisao(
                                o.classe, an.normalizar(o.texto), escopo=escopo_memoria
                            )
                        )
                    )
                )
                for i, o in enumerate(ocorrencias)
            }
            saida_texto, subs = aplicar_anonimizacao_texto(
                analise, aprovacoes, mapa_efetivo, motor_instancia=motor
            )
            destino.write_text(saida_texto, encoding="utf-8")
            rel = an.Relatorio(
                arquivo=str(arquivo),
                substituicoes=subs,
                paginas_ocr=[p.numero for p in paginas if p.ocr],
                cache_hit=cache_hit,
                file_hash=fhash or hash_arquivo(arquivo),
            )
            relatorios.append(rel)

        mapa_efetivo.gravar()

        if store is not None:
            store.registrar_execucao(
                motor=motor_nome,
                versao_sigillum=__version__,
                escopo=escopo_memoria,
                arquivos=[
                    {
                        "file_hash": rel.file_hash,
                        "arquivo_nome": Path(rel.arquivo).name,
                        "substituicoes": rel.substituicoes,
                        "paginas_ocr": rel.paginas_ocr,
                        "cache_hit": rel.cache_hit,
                    }
                    for rel in relatorios
                ],
            )
    finally:
        if store is not None:
            store.fechar()

    return relatorios
