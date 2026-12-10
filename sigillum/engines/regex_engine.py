"""Motor legado de detecção automática baseado em expressões regulares."""

from __future__ import annotations

from sigillum.engines.base import AUTO_REGEX, DetectionResult, sobrepoe, spans_excluidos


class RegexEngine:
    """Motor determinístico baseado nas expressões regulares estruturadas."""

    nome = "regex"

    def detectar(self, texto: str, classes: set[str]) -> list[DetectionResult]:
        if not classes:
            return []

        spans_cnj, spans_doc_id, spans_cep = spans_excluidos(texto)
        resultados: list[DetectionResult] = []

        for classe in sorted(classes):
            rx = AUTO_REGEX.get(classe)
            if rx is None:
                continue
            for m in rx.finditer(texto):
                inicio, fim = m.start(), m.end()
                if sobrepoe(inicio, fim, spans_cnj):
                    continue  # parte de um número de processo CNJ
                if classe == "TELEFONE" and sobrepoe(inicio, fim, spans_doc_id):
                    continue  # id de documento/movimento do PJe, não é telefone
                if classe == "TELEFONE" and sobrepoe(inicio, fim, spans_cep):
                    continue  # já é um CEP
                resultados.append(
                    DetectionResult(
                        inicio=inicio,
                        fim=fim,
                        texto=m.group(0),
                        classe=classe,
                        score=1.0,
                        origem=self.nome,
                        rotulo="detectado automaticamente",
                    )
                )
        return resultados
