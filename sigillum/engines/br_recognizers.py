"""Reconhecedores customizados do Microsoft Presidio para o domínio jurídico brasileiro."""

from __future__ import annotations

from presidio_analyzer import Pattern, PatternRecognizer

from sigillum.engines.base import validar_cnpj, validar_cpf


class BrCpfRecognizer(PatternRecognizer):
    """Reconhecedor de CPF com validação matemática (módulo 11)."""

    PATTERNS = [
        Pattern(
            name="br_cpf_formatado",
            regex=r"(?<!\d)\d{3}\.\d{3}\.\d{3}\-\d{2}(?!\d)",
            score=0.85,
        ),
        Pattern(
            name="br_cpf_digitos",
            regex=r"(?<!\d)\d{11}(?!\d)",
            score=0.55,
        ),
    ]
    CONTEXT = ["cpf", "cadastro de pessoa", "inscrito", "inscrita", "portador"]

    def __init__(self) -> None:
        super().__init__(
            supported_entity="BR_CPF",
            patterns=self.PATTERNS,
            context=self.CONTEXT,
            supported_language="pt",
            name="BrCpfRecognizer",
        )

    def validate_result(self, pattern_text: str) -> bool:
        return validar_cpf(pattern_text)


class BrCnpjRecognizer(PatternRecognizer):
    """Reconhecedor de CNPJ com validação matemática (módulo 11)."""

    PATTERNS = [
        Pattern(
            name="br_cnpj_formatado",
            regex=r"(?<!\d)\d{2}\.\d{3}\.\d{3}/\d{4}\-\d{2}(?!\d)",
            score=0.85,
        ),
        Pattern(
            name="br_cnpj_digitos",
            regex=r"(?<!\d)\d{14}(?!\d)",
            score=0.55,
        ),
    ]
    CONTEXT = ["cnpj", "pessoa jurídica", "inscrita", "matriz", "filial", "ltda", "s/a"]

    def __init__(self) -> None:
        super().__init__(
            supported_entity="BR_CNPJ",
            patterns=self.PATTERNS,
            context=self.CONTEXT,
            supported_language="pt",
            name="BrCnpjRecognizer",
        )

    def validate_result(self, pattern_text: str) -> bool:
        return validar_cnpj(pattern_text)


class BrOabRecognizer(PatternRecognizer):
    """Reconhecedor de número de inscrição na OAB."""

    PATTERNS = [
        Pattern(
            name="br_oab",
            regex=r"\bOAB[\s/]*[A-Z]{2}[\s\-nº\.]*\d{2,6}\b",
            score=0.90,
        ),
    ]
    CONTEXT = ["oab", "advogado", "advogada", "procurador", "procuradora", "patrono"]

    def __init__(self) -> None:
        super().__init__(
            supported_entity="BR_OAB",
            patterns=self.PATTERNS,
            context=self.CONTEXT,
            supported_language="pt",
            name="BrOabRecognizer",
        )


class BrRgRecognizer(PatternRecognizer):
    """Reconhecedor de Registro Geral (RG)."""

    PATTERNS = [
        Pattern(
            name="br_rg",
            regex=r"\bRG[\s:nº\.]*[\d\.\-]{5,15}\b",
            score=0.85,
        ),
    ]
    CONTEXT = ["rg", "identidade", "ssp", "detran", "ifp", "cédula"]

    def __init__(self) -> None:
        super().__init__(
            supported_entity="BR_RG",
            patterns=self.PATTERNS,
            context=self.CONTEXT,
            supported_language="pt",
            name="BrRgRecognizer",
        )


class BrCepRecognizer(PatternRecognizer):
    """Reconhecedor de CEP brasileiro."""

    PATTERNS = [
        Pattern(
            name="br_cep_formatado",
            regex=r"(?<!\d)\d{5}\-\d{3}(?!\d)",
            score=0.80,
        ),
        Pattern(
            name="br_cep_digitos",
            regex=r"(?<!\d)\d{8}(?!\d)",
            score=0.45,
        ),
    ]
    CONTEXT = ["cep", "endereço", "endereco", "rua", "avenida", "logradouro", "bairro"]

    def __init__(self) -> None:
        super().__init__(
            supported_entity="BR_CEP",
            patterns=self.PATTERNS,
            context=self.CONTEXT,
            supported_language="pt",
            name="BrCepRecognizer",
        )


class BrPhoneRecognizer(PatternRecognizer):
    """Reconhecedor de telefone brasileiro (fixo e celular)."""

    PATTERNS = [
        Pattern(
            name="br_telefone_ddd",
            regex=r"(?<!\d)(?:\+55\s?)?\(\d{2}\)\s?9?\d{4}[\s\-\.]?\d{4}(?!\d)",
            score=0.85,
        ),
        Pattern(
            name="br_telefone_flex",
            regex=r"(?<!\d)(?:\+55\s?)?(?:\d{2}[\s\-\.])?9?\d{4}\-\d{4}(?!\d)",
            score=0.65,
        ),
    ]
    CONTEXT = ["telefone", "tel", "celular", "whatsapp", "fone", "contato", "ramal"]

    def __init__(self) -> None:
        super().__init__(
            supported_entity="BR_TELEFONE",
            patterns=self.PATTERNS,
            context=self.CONTEXT,
            supported_language="pt",
            name="BrPhoneRecognizer",
        )


class BrEmailRecognizer(PatternRecognizer):
    """Reconhecedor de endereço de e-mail."""

    PATTERNS = [
        Pattern(
            name="br_email",
            regex=r"[\w\.\-\+]+@[\w\-]+(?:\.[\w\-]+)+",
            score=0.90,
        ),
    ]
    CONTEXT = ["email", "e-mail", "correio", "contato", "eletrônico"]

    def __init__(self) -> None:
        super().__init__(
            supported_entity="BR_EMAIL",
            patterns=self.PATTERNS,
            context=self.CONTEXT,
            supported_language="pt",
            name="BrEmailRecognizer",
        )


def construir_recognizers_br() -> list[PatternRecognizer]:
    """Instancia todos os reconhecedores customizados para o domínio jurídico brasileiro."""
    return [
        BrCpfRecognizer(),
        BrCnpjRecognizer(),
        BrOabRecognizer(),
        BrRgRecognizer(),
        BrCepRecognizer(),
        BrPhoneRecognizer(),
        BrEmailRecognizer(),
    ]
