"""Testes do anonimizador. Todos os documentos são sintéticos, gerados em código."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import anonimiza as an  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "anonimiza.py"


# --------------------------------------------------------------------------
# Fixtures: documentos sintéticos
# --------------------------------------------------------------------------

TEXTO_BASE = """EXCELENTÍSSIMO SENHOR JUIZ DE DIREITO

Processo nº 0001234-56.2024.8.26.0100

JOÃO CARLOS DA SILVA SOUZA, brasileiro, inscrito no CPF sob o nº
123.456.789-00, residente na Rua das Flores, 100, apto 5, vem propor a
presente ação em face de EMPRESA XYZ LTDA.

O autor, J. C. Silva Souza, informa que seu CPF (12345678900) consta do
contrato. Contato: joao.souza@exemplo.com.br.

Maria Aparecida Souza, terceira interessada, também assinou o documento.
Souza compareceu à audiência.

Endereço para intimação: R. das Flores nº 100 apto 5.
"""


@pytest.fixture
def doc_txt(tmp_path: Path) -> Path:
    caminho = tmp_path / "peticao.txt"
    caminho.write_text(TEXTO_BASE, encoding="utf-8")
    return caminho


@pytest.fixture
def doc_docx(tmp_path: Path) -> Path:
    docx = pytest.importorskip("docx")
    documento = docx.Document()
    for paragrafo in TEXTO_BASE.split("\n\n"):
        documento.add_paragraph(paragrafo)
    caminho = tmp_path / "peticao.docx"
    documento.save(str(caminho))
    return caminho


@pytest.fixture
def doc_pdf(tmp_path: Path) -> Path:
    fitz = pytest.importorskip("fitz")
    pdf = fitz.open()
    for bloco in (TEXTO_BASE[:600], TEXTO_BASE[600:]):
        pagina = pdf.new_page()
        pagina.insert_textbox(fitz.Rect(40, 40, 550, 780), bloco, fontsize=11)
    caminho = tmp_path / "peticao.pdf"
    pdf.save(str(caminho))
    pdf.close()
    return caminho


@pytest.fixture
def doc_pdf_escaneado(tmp_path: Path) -> Path:
    """PDF sem camada de texto: o conteúdo é rasterizado como imagem."""
    fitz = pytest.importorskip("fitz")
    origem = fitz.open()
    pagina = origem.new_page()
    pagina.insert_textbox(fitz.Rect(40, 40, 550, 780), TEXTO_BASE, fontsize=13)
    pix = pagina.get_pixmap(dpi=200)
    origem.close()

    destino = fitz.open()
    nova = destino.new_page(width=pix.width, height=pix.height)
    nova.insert_image(fitz.Rect(0, 0, pix.width, pix.height), pixmap=pix)
    caminho = tmp_path / "escaneado.pdf"
    destino.save(str(caminho))
    destino.close()
    return caminho


def rodar(*argumentos: str, entrada: str = "", esperar_ok: bool = True):
    args = list(argumentos)
    if "--config" not in args and "--sem-config" not in args:
        args.append("--sem-config")
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        input=entrada,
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
# Unidade: variantes, dígitos, endereço
# --------------------------------------------------------------------------


def test_variantes_de_nome_cobrem_abreviacao_e_primeiro_ultimo():
    variantes = an.variantes_de_nome("João Carlos da Silva Souza")
    automaticas = [v for v in variantes if v.modo == "auto"]
    for forma in (
        "João Carlos da Silva Souza",
        "J. C. da Silva Souza",
        "Joao Carlos Silva Souza",
        "João Souza",
    ):
        assert any(v.regex.search(forma) for v in automaticas), forma


def test_token_isolado_nunca_e_automatico():
    variantes = an.variantes_de_nome("João Carlos da Silva Souza")
    for var in variantes:
        if var.modo == "auto":
            assert not var.regex.fullmatch("Souza")
    assert any(v.token_unico and v.regex.fullmatch("Souza") for v in variantes)


def test_preposicao_nao_vira_sobrenome():
    variantes = an.variantes_de_nome("Ana de Souza")
    tokens = [v.rotulo for v in variantes if v.token_unico]
    assert not any("«de»" in t for t in tokens)


def test_cpf_casa_com_qualquer_pontuacao():
    rx = an.regex_digitos("123.456.789-00")
    for forma in ("123.456.789-00", "12345678900", "123 456 789 00", "123456789-00"):
        assert rx.search(forma), forma
    assert not rx.search("9123456789001")


def test_endereco_tolerante_casa_forma_abreviada():
    variantes = an.variantes_de_endereco("Rua das Flores, 100, apto 5")
    tolerante = [v for v in variantes if v.modo == "checkpoint"][0]
    for forma in ("R. das Flores, 100, ap 5", "Rua das Flores 100 apto 5", "r das flores, 100 apt 5"):
        assert tolerante.regex.search(forma), forma


def test_ambiguidade_detectada_entre_dois_souza():
    entidades = [
        an.Entidade("NOME", "João Carlos da Silva Souza"),
        an.Entidade("NOME", "Maria Aparecida Souza"),
    ]
    ambiguos = an.marcar_ambiguidades(entidades)
    assert "souza" in ambiguos and len(ambiguos["souza"]) == 2
    assert "joao" not in ambiguos


# --------------------------------------------------------------------------
# Integração: ponta a ponta pela CLI
# --------------------------------------------------------------------------


def test_txt_ponta_a_ponta(doc_txt: Path, tmp_path: Path):
    saida = tmp_path / "out"
    rodar(
        str(doc_txt),
        "--saida", str(saida),
        "--nome", "João Carlos da Silva Souza",
        "--cpf", "123.456.789-00",
        "--endereco", "Rua das Flores, 100, apto 5",
        "--sem-auto",
    )
    texto = (saida / "peticao.sigillum.txt").read_text(encoding="utf-8")
    assert "[NOME_1]" in texto
    assert "[CPF_1]" in texto
    assert "[ENDERECO_1]" in texto
    # nome completo, abreviado, CPF em ambas as formatações e endereço literal
    assert "SILVA SOUZA" not in texto.upper().replace("[NOME_1]", "")
    assert "123.456.789-00" not in texto
    assert "12345678900" not in texto


def test_processo_cnj_e_preservado(doc_txt: Path, tmp_path: Path):
    saida = tmp_path / "out"
    rodar(str(doc_txt), "--saida", str(saida), "--nome", "João Carlos da Silva Souza", "--sem-auto")
    texto = (saida / "peticao.sigillum.txt").read_text(encoding="utf-8")
    assert "0001234-56.2024.8.26.0100" in texto


def test_ambiguidade_mantida_intacta(doc_txt: Path, tmp_path: Path):
    saida = tmp_path / "out"
    proc = rodar(
        str(doc_txt),
        "--saida", str(saida),
        "--nome", "João Carlos da Silva Souza",
        "--nome", "Maria Aparecida Souza",
        "--sem-auto",
    )
    texto = (saida / "peticao.sigillum.txt").read_text(encoding="utf-8")
    assert "\nSouza compareceu" in texto  # token ambíguo preservado
    assert "ambígua" in proc.stdout


def test_deteccao_automatica_sem_terminal_nao_anonimiza(doc_txt: Path, tmp_path: Path):
    """Sem TTY, o checkpoint não pode ser respondido: o candidato fica intacto."""
    saida = tmp_path / "out"
    proc = rodar(str(doc_txt), "--saida", str(saida), "--nome", "Maria Aparecida Souza")
    texto = (saida / "peticao.sigillum.txt").read_text(encoding="utf-8")
    assert "joao.souza@exemplo.com.br" in texto
    assert "checkpoint" in proc.stderr


def test_fluxo_de_revisao_em_lote(doc_txt: Path, tmp_path: Path):
    saida = tmp_path / "out"
    revisao = tmp_path / "revisao.json"
    rodar(str(doc_txt), "--saida", str(saida), "--revisao", str(revisao))
    itens = json.loads(revisao.read_text(encoding="utf-8"))
    classes = {i["classe"] for i in itens}
    assert {"CPF", "EMAIL"} <= classes
    for item in itens:
        item["anonimizar"] = item["classe"] in ("CPF", "EMAIL")
    revisao.write_text(json.dumps(itens, ensure_ascii=False), encoding="utf-8")

    saida2 = tmp_path / "out2"
    rodar(str(doc_txt), "--saida", str(saida2), "--aplicar-revisao", str(revisao))
    texto = (saida2 / "peticao.sigillum.txt").read_text(encoding="utf-8")
    assert "[CPF_1]" in texto and "[EMAIL_1]" in texto
    assert "123.456.789-00" not in texto


def test_nao_sobrescreve_sem_forcar(doc_txt: Path, tmp_path: Path):
    saida = tmp_path / "out"
    args = [str(doc_txt), "--saida", str(saida), "--nome", "João Carlos da Silva Souza", "--sem-auto"]
    rodar(*args)
    proc = rodar(*args, esperar_ok=False)
    assert proc.returncode == 2 and "já existe" in proc.stderr
    rodar(*args, "--forcar")


def test_docx(doc_docx: Path, tmp_path: Path):
    saida = tmp_path / "out"
    rodar(str(doc_docx), "--saida", str(saida), "--nome", "João Carlos da Silva Souza", "--sem-auto")
    texto = (saida / "peticao.sigillum.txt").read_text(encoding="utf-8")
    assert "[NOME_1]" in texto and "SILVA SOUZA" not in texto.upper().replace("[NOME_1]", "")


def test_pdf_nativo_com_marcador_de_pagina(doc_pdf: Path, tmp_path: Path):
    saida = tmp_path / "out"
    rodar(str(doc_pdf), "--saida", str(saida), "--nome", "João Carlos da Silva Souza", "--sem-auto")
    texto = (saida / "peticao.sigillum.txt").read_text(encoding="utf-8")
    assert "--- Página 1 ---" in texto and "--- Página 2 ---" in texto
    assert "[NOME_1]" in texto


@pytest.mark.skipif(an._caminho_tesseract() is None, reason="Tesseract não instalado")
def test_pdf_escaneado_passa_por_ocr(doc_pdf_escaneado: Path, tmp_path: Path):
    saida = tmp_path / "out"
    proc = rodar(
        str(doc_pdf_escaneado),
        "--saida", str(saida),
        "--nome", "João Carlos da Silva Souza",
        "--sem-auto",
    )
    texto = (saida / "escaneado.sigillum.txt").read_text(encoding="utf-8")
    assert "páginas OCRizadas" in proc.stdout
    assert "[NOME_1]" in texto


# --------------------------------------------------------------------------
# Mapa reverso cifrado
# --------------------------------------------------------------------------


def test_mapa_cifrado_ida_e_volta(tmp_path: Path):
    dados = json.dumps({"a": 1}).encode()
    blob = an.cifrar(dados, "senha-forte")
    assert b"senha" not in blob
    assert an.decifrar(blob, "senha-forte") == dados


def test_mapa_reusa_numeracao_entre_execucoes(doc_txt: Path, tmp_path: Path, monkeypatch):
    """Segunda execução sobre outro documento mantém [NOME_1] para a mesma pessoa."""
    caminho = tmp_path / "mapa.enc"
    mapa = an.Mapa(caminho, "senha")
    mapa.mascara("NOME", "maria aparecida souza", "Maria Aparecida Souza")
    m1 = mapa.mascara("NOME", "joao carlos da silva souza", "João Carlos da Silva Souza")
    mapa.gravar()
    assert m1 == "[NOME_2]"

    monkeypatch.setattr(an.getpass, "getpass", lambda *a, **k: "senha")
    recarregado = an.abrir_mapa(caminho)
    assert recarregado.mascara("NOME", "joao carlos da silva souza", "x") == "[NOME_2]"
    assert recarregado.mascara("NOME", "novo alvo", "Novo Alvo") == "[NOME_3]"


def test_mapa_senha_errada(tmp_path: Path):
    blob = an.cifrar(b"segredo", "certa")
    with pytest.raises(SystemExit):
        an.decifrar(blob, "errada")


# --------------------------------------------------------------------------
# Verificação final
# --------------------------------------------------------------------------


def test_verificacao_aborta_se_termo_sobreviver(tmp_path: Path):
    entidade = an.Entidade("NOME", "João Carlos da Silva Souza")
    entidade.variantes = an.variantes_de_nome(entidade.valor)
    with pytest.raises(SystemExit):
        an.verificar("texto com João Carlos da Silva Souza", [entidade], set(), tmp_path / "x.txt")


def test_verificacao_aceita_recusa_deliberada(tmp_path: Path):
    entidade = an.Entidade("NOME", "João Carlos da Silva Souza")
    entidade.variantes = an.variantes_de_nome(entidade.valor)
    permitidos = {an.normalizar("João Carlos da Silva Souza")}
    an.verificar("texto com João Carlos da Silva Souza", [entidade], permitidos, tmp_path / "x.txt")


# --------------------------------------------------------------------------
# Arquivo de configuração
# --------------------------------------------------------------------------


def escrever_config(pasta: Path, **chaves) -> Path:
    caminho = pasta / "anonimiza.json"
    caminho.write_text(json.dumps(chaves, ensure_ascii=False), encoding="utf-8")
    return caminho


def test_config_fornece_saida_e_entrada_padrao(doc_txt: Path, tmp_path: Path):
    saida = tmp_path / "out"
    cfg = escrever_config(
        tmp_path, saida_padrao=str(saida), entrada_padrao=str(doc_txt.parent)
    )
    # entrada por caminho relativo, resolvida contra entrada_padrao; sem --saida
    rodar("peticao.txt", "--config", str(cfg), "--nome", "João Carlos da Silva Souza", "--sem-auto")
    assert (saida / "peticao.sigillum.txt").exists()


def test_cli_vence_a_config(doc_txt: Path, tmp_path: Path):
    cfg = escrever_config(tmp_path, saida_padrao=str(tmp_path / "config"))
    escolhida = tmp_path / "cli"
    rodar(
        str(doc_txt), "--config", str(cfg), "--saida", str(escolhida),
        "--nome", "João Carlos da Silva Souza", "--sem-auto",
    )
    assert (escolhida / "peticao.sigillum.txt").exists()
    assert not (tmp_path / "config").exists()


def test_obrigatorias_bloqueia_execucao(doc_txt: Path, tmp_path: Path):
    cfg = escrever_config(
        tmp_path, saida_padrao=str(tmp_path / "out"), obrigatorias=["mapa", "nome"]
    )
    proc = rodar(str(doc_txt), "--config", str(cfg), "--sem-auto", esperar_ok=False)
    assert proc.returncode == 2
    assert "--mapa" in proc.stderr and "--nome" in proc.stderr


def test_saida_ausente_em_toda_parte_e_erro(doc_txt: Path, tmp_path: Path):
    cfg = escrever_config(tmp_path, saida_padrao="")
    proc = rodar(str(doc_txt), "--config", str(cfg), "--nome", "X Y", esperar_ok=False)
    assert proc.returncode == 2 and "saida_padrao" in proc.stderr


def test_classes_auto_restringe_deteccao(doc_txt: Path, tmp_path: Path):
    """Com classes_auto sem EMAIL, o e-mail nem chega a virar candidato."""
    cfg = escrever_config(
        tmp_path, saida_padrao=str(tmp_path / "out"), classes_auto=["CPF"]
    )
    revisao = tmp_path / "revisao.json"
    rodar(str(doc_txt), "--config", str(cfg), "--revisao", str(revisao))
    classes = {i["classe"] for i in json.loads(revisao.read_text(encoding="utf-8"))}
    assert "CPF" in classes and "EMAIL" not in classes


def test_flags_booleanas_vindas_da_config(doc_txt: Path, tmp_path: Path):
    saida = tmp_path / "out"
    cfg = escrever_config(tmp_path, saida_padrao=str(saida), forcar=True, sem_auto=True)
    args = [str(doc_txt), "--config", str(cfg), "--nome", "João Carlos da Silva Souza"]
    rodar(*args)
    rodar(*args)  # forcar=True na config permite a segunda gravação
    assert (saida / "peticao.sigillum.txt").exists()


def test_sufixo_de_saida_configuravel(doc_txt: Path, tmp_path: Path):
    saida = tmp_path / "out"
    cfg = escrever_config(tmp_path, saida_padrao=str(saida), sufixo_saida="_sigillum.txt")
    rodar(str(doc_txt), "--config", str(cfg), "--nome", "João Carlos da Silva Souza", "--sem-auto")
    assert (saida / "peticao_sigillum.txt").exists()


def test_config_rejeita_chave_desconhecida(doc_txt: Path, tmp_path: Path):
    cfg = escrever_config(tmp_path, saida_padrao=str(tmp_path), pasta_de_saida="x")
    proc = rodar(str(doc_txt), "--config", str(cfg), "--nome", "X Y", esperar_ok=False)
    assert "chave desconhecida" in proc.stderr and "pasta_de_saida" in proc.stderr


def test_config_rejeita_tipo_errado(doc_txt: Path, tmp_path: Path):
    cfg = escrever_config(tmp_path, saida_padrao=str(tmp_path), recursivo="sim")
    proc = rodar(str(doc_txt), "--config", str(cfg), "--nome", "X Y", esperar_ok=False)
    assert "recursivo" in proc.stderr and "bool" in proc.stderr


def test_config_rejeita_json_invalido(doc_txt: Path, tmp_path: Path):
    cfg = tmp_path / "anonimiza.json"
    cfg.write_text("{ isso não é json }", encoding="utf-8")
    proc = rodar(str(doc_txt), "--config", str(cfg), "--nome", "X Y", esperar_ok=False)
    assert "configuração inválida" in proc.stderr


def test_config_inexistente_apontada_e_erro(doc_txt: Path, tmp_path: Path):
    proc = rodar(
        str(doc_txt), "--config", str(tmp_path / "nao_existe.json"),
        "--saida", str(tmp_path), "--nome", "X Y", esperar_ok=False,
    )
    assert "não encontrada" in proc.stderr


def test_sem_config_ignora_arquivo(doc_txt: Path, tmp_path: Path):
    escrever_config(tmp_path, saida_padrao=str(tmp_path / "out"))
    proc = rodar(str(doc_txt), "--sem-config", "--nome", "X Y", esperar_ok=False)
    assert proc.returncode == 2 and "--saida" in proc.stderr


def test_config_de_exemplo_do_repositorio_e_valida():
    exemplo = RAIZ / "anonimiza.json"
    dados = json.loads(exemplo.read_text(encoding="utf-8"))
    assert set(dados) <= set(an.CHAVES_CONFIG)
    assert set(dados["obrigatorias"]) <= an.EXIGIVEIS
    assert set(dados["classes_auto"]) <= set(an.CLASSES)


def test_config_com_bom_do_bloco_de_notas(doc_txt: Path, tmp_path: Path):
    """O Bloco de Notas grava UTF-8 com BOM; isso não pode quebrar o parser."""
    saida = tmp_path / "out"
    cfg = tmp_path / "anonimiza.json"
    cfg.write_text(json.dumps({"saida_padrao": str(saida)}), encoding="utf-8-sig")
    rodar(str(doc_txt), "--config", str(cfg), "--nome", "João Carlos da Silva Souza", "--sem-auto")
    assert (saida / "peticao.sigillum.txt").exists()
