"""Reversão seletiva de placeholders em documentos derivados (ex.: minutas de decisão).

Suporta modo `completo` (restaura os dados originais) e modo `iniciais`
(anonimização fraca em nível processual: ex. "João Marcelo Silva" -> "J.M.S.").
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

PREPOSICOES_INICIAIS = {
    "da",
    "de",
    "do",
    "das",
    "dos",
    "e",
    "del",
    "di",
    "du",
    "van",
    "von",
}

MODOS_REVERSAO = ("completo", "iniciais")

REGEX_PLACEHOLDER = re.compile(r"\[([A-Z]+)_(\d+)\]")


def _normalizar_token(token: str) -> str:
    sem_acento = "".join(
        c
        for c in unicodedata.normalize("NFD", token)
        if unicodedata.category(c) != "Mn"
    )
    return sem_acento.lower().strip(".,;:'\"()[]{}")


def para_iniciais(nome: str, separador: str = "") -> str:
    """Converte um nome completo em iniciais, ignorando preposições.

    Exemplos:
        "João Marcelo Silva" -> "J.M.S."
        "João Carlos da Silva Souza" -> "J.C.S.S."
    """
    tokens = [t.strip(".,;:'\"()[]{}") for t in re.split(r"\s+", nome.strip()) if t]
    tokens = [t for t in tokens if t]
    if not tokens:
        return nome

    significativos = [
        t for t in tokens if _normalizar_token(t) not in PREPOSICOES_INICIAIS
    ]
    alvo = significativos or tokens
    iniciais = [f"{t[0].upper()}." for t in alvo if t]
    return separador.join(iniciais)


@dataclass
class ResultadoReversao:
    texto: str
    substituicoes: dict[str, int] = field(default_factory=dict)
    desconhecidos: list[str] = field(default_factory=list)
    mantidos: list[str] = field(default_factory=list)


def reverter_texto(
    texto: str,
    valores_mapa: dict[str, str],
    *,
    modo: str = "completo",
    classes_reverter: set[str] | None = None,
    separador_iniciais: str = "",
) -> ResultadoReversao:
    """Substitui placeholders `[CLASSE_N]` em passagem única usando `valores_mapa`.

    - `modo="completo"`: restaura todas as classes presentes no mapa (ou apenas
      as listadas em `classes_reverter`, se informado).
    - `modo="iniciais"`: converte `NOME` para iniciais (ex.: `J.M.S.`) e mantém
      as demais classes mascaradas por padrão, salvo se explicitamente incluídas
      em `classes_reverter`.
    """
    modo_norm = (modo or "completo").strip().lower()
    if modo_norm not in MODOS_REVERSAO:
        raise ValueError(
            f"modo de reversão inválido: {modo!r} (aceitos: {', '.join(MODOS_REVERSAO)})"
        )

    substituicoes: dict[str, int] = {}
    desconhecidos: set[str] = set()
    mantidos: set[str] = set()

    def _substituir(match: re.Match[str]) -> str:
        placeholder = match.group(0)
        classe = match.group(1)

        if placeholder not in valores_mapa:
            desconhecidos.add(placeholder)
            return placeholder

        valor_original = valores_mapa[placeholder]

        if modo_norm == "iniciais":
            if classe == "NOME":
                substituicoes[classe] = substituicoes.get(classe, 0) + 1
                return para_iniciais(valor_original, separador=separador_iniciais)
            if classes_reverter is not None and classe in classes_reverter:
                substituicoes[classe] = substituicoes.get(classe, 0) + 1
                return valor_original
            mantidos.add(placeholder)
            return placeholder

        # modo == "completo"
        if classes_reverter is not None and classe not in classes_reverter:
            mantidos.add(placeholder)
            return placeholder

        substituicoes[classe] = substituicoes.get(classe, 0) + 1
        return valor_original

    saida = REGEX_PLACEHOLDER.sub(_substituir, texto)
    return ResultadoReversao(
        texto=saida,
        substituicoes=substituicoes,
        desconhecidos=sorted(desconhecidos),
        mantidos=sorted(mantidos),
    )


def _acumular(destino: ResultadoReversao, parcial: ResultadoReversao) -> None:
    for classe, qtd in parcial.substituicoes.items():
        destino.substituicoes[classe] = destino.substituicoes.get(classe, 0) + qtd
    if parcial.desconhecidos:
        destino.desconhecidos = sorted(set(destino.desconhecidos) | set(parcial.desconhecidos))
    if parcial.mantidos:
        destino.mantidos = sorted(set(destino.mantidos) | set(parcial.mantidos))


def _reverter_paragrafo_docx(
    paragrafo,
    valores_mapa: dict[str, str],
    *,
    modo: str,
    classes_reverter: set[str] | None,
    separador_iniciais: str,
    acumulado: ResultadoReversao,
) -> None:
    texto_cheio = paragrafo.text
    if not texto_cheio or "[" not in texto_cheio:
        return

    # 1) Tenta substituir run a run (preserva negrito/itálico/fonte individuais)
    if any(REGEX_PLACEHOLDER.search(r.text or "") for r in paragrafo.runs):
        for run in paragrafo.runs:
            if not run.text or "[" not in run.text:
                continue
            res = reverter_texto(
                run.text,
                valores_mapa,
                modo=modo,
                classes_reverter=classes_reverter,
                separador_iniciais=separador_iniciais,
            )
            if res.texto != run.text:
                run.text = res.texto
            _acumular(acumulado, res)

        # Verifica se algum placeholder ficou dividido entre runs adjacentes
        if not any(
            m.group(0) in valores_mapa and m.group(0) not in acumulado.mantidos
            for m in REGEX_PLACEHOLDER.finditer(paragrafo.text)
        ):
            return

    # 2) Fallback quando o Word fragmentou um placeholder em múltiplos runs
    res_full = reverter_texto(
        paragrafo.text,
        valores_mapa,
        modo=modo,
        classes_reverter=classes_reverter,
        separador_iniciais=separador_iniciais,
    )
    if res_full.texto != paragrafo.text and paragrafo.runs:
        paragrafo.runs[0].text = res_full.texto
        for run in paragrafo.runs[1:]:
            run.text = ""
    _acumular(acumulado, res_full)


def reverter_docx(
    origem: Path,
    destino: Path,
    valores_mapa: dict[str, str],
    *,
    modo: str = "completo",
    classes_reverter: set[str] | None = None,
    separador_iniciais: str = "",
) -> ResultadoReversao:
    """Reverte placeholders em um arquivo `.docx` preservando sua formatação."""
    try:
        import docx  # type: ignore
    except ImportError as exc:
        raise RuntimeError("python-docx não instalado — veja requirements.txt") from exc

    documento = docx.Document(str(origem))
    acumulado = ResultadoReversao(texto="")

    def _processar_container(container) -> None:
        for p in container.paragraphs:
            _reverter_paragrafo_docx(
                p,
                valores_mapa,
                modo=modo,
                classes_reverter=classes_reverter,
                separador_iniciais=separador_iniciais,
                acumulado=acumulado,
            )
        for tabela in container.tables:
            for linha in tabela.rows:
                for celula in linha.cells:
                    _processar_container(celula)

    _processar_container(documento)
    for secao in documento.sections:
        _processar_container(secao.header)
        _processar_container(secao.footer)

    destino.parent.mkdir(parents=True, exist_ok=True)
    documento.save(str(destino))
    return acumulado
