"""Fábrica e composição de motores de detecção de PII."""

from __future__ import annotations

from sigillum.engines.base import DetectionEngine, DetectionResult
from sigillum.engines.presidio_engine import PresidioEngine
from sigillum.engines.regex_engine import RegexEngine

MOTORES_DISPONIVEIS = ("regex", "presidio", "hibrido")


class HybridEngine:
    """Combina Microsoft Presidio (NLP + validadores BR) com fallback em regex legado."""

    nome = "hibrido"

    def __init__(
        self,
        modelo: str | None = None,
        limiar_score: float = 0.5,
    ) -> None:
        self.presidio = PresidioEngine(modelo=modelo, limiar_score=limiar_score)
        self.regex = RegexEngine()

    def detectar(self, texto: str, classes: set[str]) -> list[DetectionResult]:
        resultados = list(self.presidio.detectar(texto, classes))
        vistos = {(r.inicio, r.fim, r.classe) for r in resultados}
        for item in self.regex.detectar(texto, classes):
            if (item.inicio, item.fim, item.classe) not in vistos:
                resultados.append(item)
        return resultados

    def anonimizar_spans(
        self, texto: str, spans: list[tuple[int, int, str]]
    ) -> str:
        return self.presidio.anonimizar_spans(texto, spans)


def criar_motor(
    nome: str = "regex",
    *,
    modelo_presidio: str | None = None,
    limiar_score: float = 0.5,
) -> DetectionEngine:
    """Instancia o motor de detecção solicitado (`regex`, `presidio` ou `hibrido`)."""
    chave = (nome or "regex").strip().lower()
    if chave == "regex":
        return RegexEngine()
    if chave == "presidio":
        return PresidioEngine(modelo=modelo_presidio, limiar_score=limiar_score)
    if chave == "hibrido":
        return HybridEngine(modelo=modelo_presidio, limiar_score=limiar_score)
    raise ValueError(
        f"motor desconhecido: {nome!r} (aceitos: {', '.join(MOTORES_DISPONIVEIS)})"
    )


__all__ = [
    "DetectionEngine",
    "DetectionResult",
    "HybridEngine",
    "MOTORES_DISPONIVEIS",
    "PresidioEngine",
    "RegexEngine",
    "criar_motor",
]
