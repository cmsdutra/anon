"""Testes unitários e de integração do motor Microsoft Presidio e validadores BR."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sigillum.engines import MOTORES_DISPONIVEIS, RegexEngine, criar_motor  # noqa: E402
from sigillum.engines.base import validar_cnpj, validar_cpf  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "anonimiza.py"


def _presidio_disponivel() -> bool:
    try:
        from sigillum.engines.presidio_engine import resolver_modelo_spacy

        resolver_modelo_spacy("auto")
        return True
    except RuntimeError:
        return False


PRESIDIO_OK = _presidio_disponivel()

TEXTO_JURIDICO_SINTETICO = """EXCELENTÍSSIMO SENHOR JUIZ DE DIREITO

Processo nº 0001234-56.2024.8.26.0100
Documento id 2136521370

João Carlos da Silva Souza, brasileiro, inscrito no CPF sob o nº
529.982.247-25, RG 12.345.678-9, residente em São Paulo, CEP 01310-100,
e-mail joao.souza@exemplo.com.br, telefone (11) 98765-4321,
representado por seu advogado inscrito na OAB/SP 123456, propõe ação
em face de Empresa Exemplo Ltda, CNPJ 11.222.333/0001-81.

Número inválido que não deve passar como CPF: 123.456.789-00.
Número inválido que não deve passar como CNPJ: 11.222.333/0001-99.
"""


def rodar(*argumentos: str, esperar_ok: bool = True):
    args = list(argumentos)
    if "--config" not in args and "--sem-config" not in args:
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
# Validadores matemáticos (CPF e CNPJ - módulo 11)
# --------------------------------------------------------------------------


def test_validar_cpf_valido_e_invalido():
    assert validar_cpf("529.982.247-25") is True
    assert validar_cpf("52998224725") is True
    assert validar_cpf("123.456.789-00") is False  # dígitos verificadores inválidos
    assert validar_cpf("111.111.111-11") is False  # sequência repetida
    assert validar_cpf("1234567890") is False      # tamanho incorreto


def test_validar_cnpj_valido_e_invalido():
    assert validar_cnpj("11.222.333/0001-81") is True
    assert validar_cnpj("11222333000181") is True
    assert validar_cnpj("11.222.333/0001-99") is False
    assert validar_cnpj("00.000.000/0000-00") is False


def test_criar_motor_regex_e_invalido():
    motor = criar_motor("regex")
    assert isinstance(motor, RegexEngine)
    assert "presidio" in MOTORES_DISPONIVEIS
    with pytest.raises(ValueError, match="motor desconhecido"):
        criar_motor("inexistente")


# --------------------------------------------------------------------------
# Motor Presidio (unitário e integração)
# --------------------------------------------------------------------------


@pytest.mark.skipif(not PRESIDIO_OK, reason="Presidio ou modelo spaCy PT não instalado")
def test_presidio_detecta_entidades_br_e_rejeita_digito_invalido():
    motor = criar_motor("presidio", modelo_presidio="auto", limiar_score=0.5)
    classes = {"NOME", "CPF", "CNPJ", "OAB", "RG", "CEP", "EMAIL", "TELEFONE", "ENDERECO"}
    resultados = motor.detectar(TEXTO_JURIDICO_SINTETICO, classes)

    por_classe: dict[str, list[str]] = {}
    for r in resultados:
        por_classe.setdefault(r.classe, []).append(r.texto)

    # CPF e CNPJ válidos detectados; inválidos rejeitados pelo módulo 11
    assert "529.982.247-25" in por_classe.get("CPF", [])
    assert "123.456.789-00" not in por_classe.get("CPF", [])
    assert "11.222.333/0001-81" in por_classe.get("CNPJ", [])
    assert "11.222.333/0001-99" not in por_classe.get("CNPJ", [])

    # Outras entidades jurídicas BR
    assert any("OAB/SP 123456" in v for v in por_classe.get("OAB", []))
    assert any("12.345.678-9" in v for v in por_classe.get("RG", []))
    assert "01310-100" in por_classe.get("CEP", [])
    assert "joao.souza@exemplo.com.br" in por_classe.get("EMAIL", [])
    assert any("98765-4321" in v for v in por_classe.get("TELEFONE", []))

    # NER em português (PERSON -> NOME)
    assert any("João" in v for v in por_classe.get("NOME", []))

    # Exclusões contextuais: CNJ e ID de documento do PJe preservados
    todos_textos = [r.texto for r in resultados]
    assert not any("0001234-56.2024.8.26.0100" in t for t in todos_textos)
    assert not any("2136521370" in t for t in todos_textos)


@pytest.mark.skipif(not PRESIDIO_OK, reason="Presidio ou modelo spaCy PT não instalado")
def test_presidio_anonymizer_spans():
    motor = criar_motor("presidio", modelo_presidio="auto")
    texto = "Autor: João Souza, CPF 529.982.247-25."
    spans = [
        (7, 17, "[NOME_1]"),
        (23, 37, "[CPF_1]"),
    ]
    saida = motor.anonimizar_spans(texto, spans)
    assert saida == "Autor: [NOME_1], CPF [CPF_1]."


@pytest.mark.skipif(not PRESIDIO_OK, reason="Presidio ou modelo spaCy PT não instalado")
def test_cli_presidio_fluxo_revisao_e_aplicacao(tmp_path: Path):
    doc = tmp_path / "peticao.txt"
    doc.write_text(TEXTO_JURIDICO_SINTETICO, encoding="utf-8")
    saida = tmp_path / "out"
    revisao = tmp_path / "revisao.json"

    rodar(
        str(doc),
        "--saida", str(saida),
        "--motor", "presidio",
        "--revisao", str(revisao),
    )

    itens = json.loads(revisao.read_text(encoding="utf-8"))
    assert itens, "Presidio deveria gerar candidatos para revisão"
    assert all("score" in i and i["motor"] == "presidio" for i in itens)
    classes = {i["classe"] for i in itens}
    assert {"CPF", "CNPJ", "EMAIL", "OAB"} <= classes

    # Aprova todos os candidatos e aplica revisão
    saida2 = tmp_path / "out2"
    rodar(
        str(doc),
        "--saida", str(saida2),
        "--motor", "presidio",
        "--aplicar-revisao", str(revisao),
    )
    texto_final = (saida2 / "peticao.sigillum.txt").read_text(encoding="utf-8")
    assert "[CPF_1]" in texto_final
    assert "[CNPJ_1]" in texto_final
    assert "[EMAIL_1]" in texto_final
    assert "[OAB_1]" in texto_final
    assert "529.982.247-25" not in texto_final
    assert "0001234-56.2024.8.26.0100" in texto_final  # CNJ preservado
    assert "2136521370" in texto_final  # ID PJe preservado


@pytest.mark.skipif(not PRESIDIO_OK, reason="Presidio ou modelo spaCy PT não instalado")
def test_cli_presidio_limiar_auto_anonimiza_alta_confianca(tmp_path: Path):
    doc = tmp_path / "peticao.txt"
    doc.write_text(TEXTO_JURIDICO_SINTETICO, encoding="utf-8")
    saida = tmp_path / "out"

    rodar(
        str(doc),
        "--saida", str(saida),
        "--motor", "presidio",
        "--presidio-limiar-auto", "0.85",
    )
    texto_final = (saida / "peticao.sigillum.txt").read_text(encoding="utf-8")
    # CPF validado (score 1.0) e e-mail (score 0.90) devem ser anonimizados automaticamente
    assert "[CPF_1]" in texto_final
    assert "[EMAIL_1]" in texto_final
    assert "529.982.247-25" not in texto_final
    assert "joao.souza@exemplo.com.br" not in texto_final
    # CNJ permanece intacto
    assert "0001234-56.2024.8.26.0100" in texto_final


@pytest.mark.skipif(not PRESIDIO_OK, reason="Presidio ou modelo spaCy PT não instalado")
def test_cli_motor_hibrido_com_entidade_explicita(tmp_path: Path):
    doc = tmp_path / "peticao.txt"
    doc.write_text(TEXTO_JURIDICO_SINTETICO, encoding="utf-8")
    saida = tmp_path / "out"

    rodar(
        str(doc),
        "--saida", str(saida),
        "--motor", "hibrido",
        "--nome", "João Carlos da Silva Souza",
        "--presidio-limiar-auto", "0.90",
    )
    texto_final = (saida / "peticao.sigillum.txt").read_text(encoding="utf-8")
    assert "[NOME_1]" in texto_final
    assert "João Carlos da Silva Souza" not in texto_final
    assert "[CPF_1]" in texto_final


def test_config_rejeita_motor_invalido(tmp_path: Path):
    doc = tmp_path / "doc.txt"
    doc.write_text("texto simples", encoding="utf-8")
    cfg = tmp_path / "anonimiza.json"
    cfg.write_text(
        json.dumps({"saida_padrao": str(tmp_path / "out"), "motor": "desconhecido"}),
        encoding="utf-8",
    )
    proc = rodar(str(doc), "--config", str(cfg), esperar_ok=False)
    assert proc.returncode == 2
    assert "motor desconhecido" in proc.stderr
