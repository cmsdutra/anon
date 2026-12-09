"""Testes unitários e de integração da reversão seletiva de documentos derivados (Issue #4)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import anonimiza as an  # noqa: E402
from sigillum.reverter import para_iniciais, reverter_docx, reverter_texto  # noqa: E402


def test_para_iniciais_ignora_preposicoes():
    assert para_iniciais("João Marcelo Silva") == "J.M.S."
    assert para_iniciais("João Carlos da Silva Souza") == "J.C.S.S."
    assert para_iniciais("Maria de Lurdes dos Santos e Oliveira") == "M.L.S.O."
    assert para_iniciais("Ana") == "A."


def test_reverter_texto_completo_passagem_unica_e_desconhecidos():
    mapa = {
        "[NOME_1]": "João Marcelo Silva",
        "[CPF_1]": "529.982.247-25",
        # Valor contendo padrão parecido com outro placeholder não pode ser re-substituído
        "[TERMO_1]": "referência a [NOME_1]",
    }
    minuta = (
        "DECISÃO: Defiro o pedido de [NOME_1], CPF [CPF_1], "
        "conforme [TERMO_1]. Terceiro não mapeado: [NOME_9]."
    )
    res = reverter_texto(minuta, mapa, modo="completo")
    assert "João Marcelo Silva" in res.texto
    assert "529.982.247-25" in res.texto
    # Passagem única: [NOME_1] dentro do valor de [TERMO_1] permanece literal
    assert "conforme referência a [NOME_1]." in res.texto
    assert res.desconhecidos == ["[NOME_9]"]
    assert res.substituicoes == {"NOME": 1, "CPF": 1, "TERMO": 1}


def test_reverter_texto_modo_iniciais_mantem_demais_classes_mascaradas():
    mapa = {
        "[NOME_1]": "João Marcelo Silva",
        "[NOME_2]": "Maria de Lurdes Souza",
        "[CPF_1]": "529.982.247-25",
        "[OAB_1]": "OAB/SP 123456",
    }
    minuta = (
        "Vistos. Trata-se de ação movida por [NOME_1] ([CPF_1]) em face de [NOME_2], "
        "patrono [OAB_1]."
    )
    res = reverter_texto(minuta, mapa, modo="iniciais")
    assert "J.M.S." in res.texto
    assert "M.L.S." in res.texto
    assert "[CPF_1]" in res.texto
    assert "[OAB_1]" in res.texto
    assert res.mantidos == ["[CPF_1]", "[OAB_1]"]
    assert res.substituicoes == {"NOME": 2}

    # Permitindo reverter OAB explicitamente junto com iniciais de NOME
    res_com_oab = reverter_texto(
        minuta, mapa, modo="iniciais", classes_reverter={"OAB"}
    )
    assert "J.M.S." in res_com_oab.texto
    assert "OAB/SP 123456" in res_com_oab.texto
    assert "[CPF_1]" in res_com_oab.texto


def test_reverter_docx_preserva_formatacao_e_tabelas(tmp_path: Path):
    docx = pytest.importorskip("docx")
    origem = tmp_path / "minuta.docx"
    destino = tmp_path / "minuta.revertido.docx"

    doc = docx.Document()
    p = doc.add_paragraph()
    r1 = p.add_run("Autor: ")
    r1.bold = True
    # Simula placeholder fragmentado em múltiplos runs (comum no Word/LibreOffice)
    p.add_run("[NOME_")
    p.add_run("1]")

    tabela = doc.add_table(rows=1, cols=2)
    tabela.cell(0, 0).text = "CPF"
    tabela.cell(0, 1).text = "[CPF_1]"
    doc.save(str(origem))

    mapa = {"[NOME_1]": "João Marcelo Silva", "[CPF_1]": "529.982.247-25"}
    res = reverter_docx(origem, destino, mapa, modo="iniciais")
    assert res.substituicoes == {"NOME": 1}
    assert res.mantidos == ["[CPF_1]"]

    lido = docx.Document(str(destino))
    assert "Autor: J.M.S." in lido.paragraphs[0].text
    assert lido.paragraphs[0].runs[0].bold is True
    assert lido.tables[0].cell(0, 1).text == "[CPF_1]"


def test_cli_reverter_txt_e_protecao_sobrescrita(tmp_path: Path, monkeypatch, capsys):
    caminho_mapa = tmp_path / "caso.enc"
    mapa = an.Mapa(caminho_mapa, "senha123")
    mapa.mascara("NOME", "joao marcelo silva", "João Marcelo Silva")
    mapa.mascara("CPF", "52998224725", "529.982.247-25")
    mapa.gravar()

    minuta = tmp_path / "minuta.txt"
    minuta.write_text("Intime-se [NOME_1], CPF [CPF_1].", encoding="utf-8")
    saida = tmp_path / "finais"

    monkeypatch.setattr(an.getpass, "getpass", lambda *a, **k: "senha123")

    rc = an.main(
        [
            "reverter",
            str(minuta),
            "--mapa",
            str(caminho_mapa),
            "--saida",
            str(saida),
            "--modo",
            "iniciais",
        ]
    )
    assert rc == 0
    destino = saida / "minuta.revertido.txt"
    assert destino.read_text(encoding="utf-8") == "Intime-se J.M.S., CPF [CPF_1]."

    # Segunda execução sem --forcar deve abortar
    with pytest.raises(SystemExit) as exc:
        an.main(
            [
                "reverter",
                str(minuta),
                "--mapa",
                str(caminho_mapa),
                "--saida",
                str(saida),
                "--modo",
                "completo",
            ]
        )
    assert exc.value.code == 2

    # Com --forcar sobrescreve em modo completo
    rc2 = an.main(
        [
            "reverter",
            str(minuta),
            "--mapa",
            str(caminho_mapa),
            "--saida",
            str(saida),
            "--modo",
            "completo",
            "--forcar",
        ]
    )
    assert rc2 == 0
    assert (
        destino.read_text(encoding="utf-8")
        == "Intime-se João Marcelo Silva, CPF 529.982.247-25."
    )
