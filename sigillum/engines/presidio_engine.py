"""Motor de detecção e anonimização baseado em Microsoft Presidio (100% offline)."""

from __future__ import annotations

from sigillum.engines.base import DetectionResult, sobrepoe, spans_excluidos

# Ordem de preferência para resolução automática de modelo spaCy em português
MODELOS_SPACY_PT: tuple[str, ...] = (
    "pt_core_news_lg",
    "pt_core_news_md",
    "pt_core_news_sm",
)

# Mapeamento entidade Presidio -> classe interna do sigillum
PRESIDIO_PARA_CLASSE: dict[str, str] = {
    "PERSON": "NOME",
    "LOCATION": "ENDERECO",
    "BR_CPF": "CPF",
    "BR_CNPJ": "CNPJ",
    "BR_OAB": "OAB",
    "BR_RG": "RG",
    "BR_CEP": "CEP",
    "BR_TELEFONE": "TELEFONE",
    "BR_EMAIL": "EMAIL",
    "EMAIL_ADDRESS": "EMAIL",
    "PHONE_NUMBER": "TELEFONE",
}


def _importar_presidio():
    try:
        import spacy
        from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
        from presidio_analyzer.nlp_engine import NlpEngineProvider
        from presidio_analyzer.predefined_recognizers import SpacyRecognizer
        from presidio_anonymizer import AnonymizerEngine
        from presidio_anonymizer.entities import OperatorConfig, RecognizerResult
    except ImportError as exc:
        raise RuntimeError(
            "dependências do Presidio não instaladas. Instale com:\n"
            "  pip install presidio-analyzer presidio-anonymizer spacy\n"
            "  python -m spacy download pt_core_news_lg"
        ) from exc
    return (
        spacy,
        AnalyzerEngine,
        RecognizerRegistry,
        NlpEngineProvider,
        SpacyRecognizer,
        AnonymizerEngine,
        OperatorConfig,
        RecognizerResult,
    )


def resolver_modelo_spacy(modelo_solicitado: str | None = None) -> str:
    """Resolve o modelo spaCy instalado localmente para português (sem acesso à rede)."""
    spacy, *_ = _importar_presidio()

    if modelo_solicitado and modelo_solicitado.lower() != "auto":
        if spacy.util.is_package(modelo_solicitado):
            return modelo_solicitado
        raise RuntimeError(
            f"modelo spaCy {modelo_solicitado!r} não encontrado localmente. "
            f"Instale com: python -m spacy download {modelo_solicitado}"
        )

    for candidato in MODELOS_SPACY_PT:
        if spacy.util.is_package(candidato):
            return candidato

    raise RuntimeError(
        "nenhum modelo spaCy em português encontrado localmente "
        f"(procurados: {', '.join(MODELOS_SPACY_PT)}). "
        "Instale com: python -m spacy download pt_core_news_lg"
    )


class PresidioEngine:
    """Motor de detecção e anonimização usando Microsoft Presidio + reconhecedores BR."""

    nome = "presidio"

    def __init__(
        self,
        modelo: str | None = None,
        limiar_score: float = 0.5,
    ) -> None:
        (
            _spacy,
            AnalyzerEngine,
            RecognizerRegistry,
            NlpEngineProvider,
            SpacyRecognizer,
            AnonymizerEngine,
            OperatorConfig,
            RecognizerResult,
        ) = _importar_presidio()
        from sigillum.engines.br_recognizers import construir_recognizers_br

        self.modelo = resolver_modelo_spacy(modelo)
        self.limiar_score = float(limiar_score)
        self._OperatorConfig = OperatorConfig
        self._RecognizerResult = RecognizerResult

        nlp_config = {
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "pt", "model_name": self.modelo}],
        }
        nlp_engine = NlpEngineProvider(nlp_configuration=nlp_config).create_engine()

        registry = RecognizerRegistry(supported_languages=["pt"])
        registry.add_recognizer(
            SpacyRecognizer(
                supported_language="pt",
                supported_entities=["PERSON", "LOCATION"],
            )
        )
        for rec in construir_recognizers_br():
            registry.add_recognizer(rec)

        self.analyzer = AnalyzerEngine(
            nlp_engine=nlp_engine,
            registry=registry,
            supported_languages=["pt"],
        )
        self.anonymizer = AnonymizerEngine()

    def _entidades_para_classes(self, classes: set[str]) -> list[str]:
        return [
            entidade
            for entidade, classe in PRESIDIO_PARA_CLASSE.items()
            if classe in classes
        ]

    def detectar(self, texto: str, classes: set[str]) -> list[DetectionResult]:
        if not classes or not texto.strip():
            return []

        entidades = self._entidades_para_classes(classes)
        if not entidades:
            return []

        brutos = self.analyzer.analyze(
            text=texto,
            language="pt",
            entities=entidades,
            score_threshold=self.limiar_score,
        )

        spans_cnj, spans_doc_id, spans_cep = spans_excluidos(texto)
        resultados: list[DetectionResult] = []

        for item in brutos:
            classe = PRESIDIO_PARA_CLASSE.get(item.entity_type)
            if classe is None or classe not in classes:
                continue
            inicio, fim = int(item.start), int(item.end)
            trecho = texto[inicio:fim]
            if not trecho.strip():
                continue
            if sobrepoe(inicio, fim, spans_cnj):
                continue  # preserva número de processo CNJ
            if classe == "TELEFONE" and sobrepoe(inicio, fim, spans_doc_id):
                continue  # preserva ID de documento/movimento do PJe
            if classe == "TELEFONE" and sobrepoe(inicio, fim, spans_cep):
                continue  # evita classificar CEP como telefone

            score = round(float(item.score), 4)
            resultados.append(
                DetectionResult(
                    inicio=inicio,
                    fim=fim,
                    texto=trecho,
                    classe=classe,
                    score=score,
                    origem=self.nome,
                    rotulo=f"detectado via Presidio (score {score:.2f})",
                )
            )
        return resultados

    def anonimizar_spans(
        self, texto: str, spans: list[tuple[int, int, str]]
    ) -> str:
        """Aplica substituições de spans usando `presidio_anonymizer.AnonymizerEngine`."""
        if not spans:
            return texto

        analyzer_results = []
        operators = {}
        for idx, (inicio, fim, mascara) in enumerate(spans):
            chave = f"ANON_{idx}"
            analyzer_results.append(
                self._RecognizerResult(
                    entity_type=chave,
                    start=inicio,
                    end=fim,
                    score=1.0,
                )
            )
            operators[chave] = self._OperatorConfig(
                "replace", {"new_value": mascara}
            )

        resultado = self.anonymizer.anonymize(
            text=texto,
            analyzer_results=analyzer_results,
            operators=operators,
        )
        return resultado.text
