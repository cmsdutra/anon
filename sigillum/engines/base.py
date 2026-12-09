"""Interface base para motores de detecção e validadores do domínio jurídico brasileiro."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

# --------------------------------------------------------------------------
# Padrões estruturados do domínio jurídico brasileiro
# --------------------------------------------------------------------------

REGEX_CNJ = re.compile(r"\d{7}[\-\s]?\d{2}\.?\d{4}\.?\d\.?\d{2}\.?\d{4}")

# IDs de documento/movimento do PJe (ex.: "Num. 2136521370", "Documento id 2136521370",
# "(ID 2136521370)") — números longos sem formatação que não são telefone.
REGEX_DOC_ID = re.compile(
    r"\b(?:Num(?:ero|\.)?s?|Documento\s+ids?|IDs?|Id\.?s?)\s*[:\.\-]?\s*"
    r"(\d{6,}(?:\s*(?:,|/|e|ou)\s*\d{6,})*)\b",
    re.IGNORECASE,
)

AUTO_REGEX: dict[str, re.Pattern] = {
    "CPF": re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}\-?\d{2}(?!\d)"),
    "CNPJ": re.compile(r"(?<!\d)\d{2}\.?\d{3}\.?\d{3}/?\d{4}\-?\d{2}(?!\d)"),
    "CEP": re.compile(r"(?<!\d)\d{5}\-?\d{3}(?!\d)"),
    "EMAIL": re.compile(r"[\w\.\-\+]+@[\w\-]+(?:\.[\w\-]+)+"),
    "TELEFONE": re.compile(
        r"(?<!\d)(?:\+55\s?)?(?:\(?\d{2}\)?[\s\-\.]?)?9?\d{4}[\s\-\.]?\d{4}(?!\d)"
    ),
    "OAB": re.compile(r"\bOAB[\s/]*[A-Z]{2}[\s\-nº\.]*\d{2,6}\b", re.IGNORECASE),
    "RG": re.compile(r"\bRG[\s:nº\.]*[\d\.\-]{5,15}\b", re.IGNORECASE),
}


# --------------------------------------------------------------------------
# Validadores matemáticos (módulo 11)
# --------------------------------------------------------------------------


def validar_cpf(valor: str) -> bool:
    """Valida CPF pelos dois dígitos verificadores (módulo 11)."""
    digitos = re.sub(r"\D", "", valor)
    if len(digitos) != 11 or len(set(digitos)) == 1:
        return False

    soma1 = sum(int(digitos[i]) * (10 - i) for i in range(9))
    dv1 = (soma1 * 10) % 11
    dv1 = 0 if dv1 == 10 else dv1
    if dv1 != int(digitos[9]):
        return False

    soma2 = sum(int(digitos[i]) * (11 - i) for i in range(10))
    dv2 = (soma2 * 10) % 11
    dv2 = 0 if dv2 == 10 else dv2
    return dv2 == int(digitos[10])


def validar_cnpj(valor: str) -> bool:
    """Valida CNPJ pelos dois dígitos verificadores (módulo 11)."""
    digitos = re.sub(r"\D", "", valor)
    if len(digitos) != 14 or len(set(digitos)) == 1:
        return False

    pesos1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    resto1 = sum(int(digitos[i]) * pesos1[i] for i in range(12)) % 11
    dv1 = 0 if resto1 < 2 else 11 - resto1
    if dv1 != int(digitos[12]):
        return False

    pesos2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    resto2 = sum(int(digitos[i]) * pesos2[i] for i in range(13)) % 11
    dv2 = 0 if resto2 < 2 else 11 - resto2
    return dv2 == int(digitos[13])


# --------------------------------------------------------------------------
# Exclusões contextuais (CNJ, PJe, CEP)
# --------------------------------------------------------------------------


def spans_excluidos(
    texto: str,
) -> tuple[list[tuple[int, int]], list[tuple[int, int]], list[tuple[int, int]]]:
    """Retorna spans de números CNJ, IDs de documento do PJe e CEPs."""
    spans_cnj = [(m.start(), m.end()) for m in REGEX_CNJ.finditer(texto)]
    spans_doc_id = [(m.start(1), m.end(1)) for m in REGEX_DOC_ID.finditer(texto)]
    spans_cep = [(m.start(), m.end()) for m in AUTO_REGEX["CEP"].finditer(texto)]
    return spans_cnj, spans_doc_id, spans_cep


def sobrepoe(inicio: int, fim: int, spans: list[tuple[int, int]]) -> bool:
    return any(inicio < f and i < fim for i, f in spans)


# --------------------------------------------------------------------------
# Contrato dos motores de detecção
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class DetectionResult:
    """Resultado normalizado retornado por qualquer motor de detecção."""

    inicio: int
    fim: int
    texto: str
    classe: str
    score: float = 1.0
    origem: str = "regex"
    rotulo: str = "detectado automaticamente"


@runtime_checkable
class DetectionEngine(Protocol):
    """Interface comum para motores de detecção automática de PII."""

    nome: str

    def detectar(self, texto: str, classes: set[str]) -> list[DetectionResult]:
        """Detecta entidades candidatas pertencentes às `classes` solicitadas."""
        ...
