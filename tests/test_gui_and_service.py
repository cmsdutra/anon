"""Testes da camada de serviços desacoplada e da interface gráfica PySide6 (modo offscreen)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import anonimiza as an  # noqa: E402
from sigillum.service import (  # noqa: E402
    EntidadesExplicitas,
    abrir_mapa_com_senha,
    analisar_texto,
    aplicar_anonimizacao_texto,
    criar_mapa_com_senha,
    processar_lote,
    reverter_texto_com_mapa,
)


def test_servico_analisar_aplicar_e_reverter_iniciais(tmp_path: Path):
    texto = (
        "João Marcelo Silva, CPF 529.982.247-25, e-mail joao@exemplo.com.br, "
        "requer juntada aos autos."
    )
    analise = analisar_texto(
        texto,
        explicitas=EntidadesExplicitas(nomes=["João Marcelo Silva"]),
        motor_nome="regex",
    )
    assert len(analise.ocorrencias) >= 3

    caminho_mapa = tmp_path / "caso.enc"
    mapa = criar_mapa_com_senha(caminho_mapa, "segredo")
    aprovacoes = {i: True for i in range(len(analise.ocorrencias))}
    anonimizado, subs = aplicar_anonimizacao_texto(analise, aprovacoes, mapa)
    mapa.gravar()

    assert "[NOME_1]" in anonimizado
    assert "[CPF_1]" in anonimizado
    assert "[EMAIL_1]" in anonimizado
    assert subs["NOME"] == 1

    # Reabre o mapa sem terminal e reverte em modo iniciais e modo completo
    mapa_reaberto = abrir_mapa_com_senha(caminho_mapa, "segredo")
    res_iniciais = reverter_texto_com_mapa(anonimizado, mapa_reaberto, modo="iniciais")
    assert "J.M.S." in res_iniciais.texto
    assert "[CPF_1]" in res_iniciais.texto

    res_completo = reverter_texto_com_mapa(anonimizado, mapa_reaberto, modo="completo")
    assert "João Marcelo Silva" in res_completo.texto
    assert "529.982.247-25" in res_completo.texto


def test_servico_processar_lote_com_sqlite_e_progresso(tmp_path: Path):
    doc = tmp_path / "peticao.txt"
    doc.write_text("Autor: João Marcelo Silva.", encoding="utf-8")
    saida = tmp_path / "out"
    banco = tmp_path / "cache.sqlite3"
    progresso: list[tuple[int, int, str]] = []

    rels = processar_lote(
        [doc],
        saida,
        explicitas=EntidadesExplicitas(nomes=["João Marcelo Silva"]),
        banco_sqlite=banco,
        on_progress=lambda i, t, n: progresso.append((i, t, n)),
    )
    assert progresso == [(1, 1, "peticao.txt")]
    assert len(rels) == 1
    assert "[NOME_1]" in (saida / "peticao.sigillum.txt").read_text(encoding="utf-8")
    assert rels[0].cache_hit is False

    # Segunda execução no mesmo banco deve usar cache
    rels2 = processar_lote(
        [doc],
        saida,
        explicitas=EntidadesExplicitas(nomes=["João Marcelo Silva"]),
        banco_sqlite=banco,
        forcar=True,
    )
    assert rels2[0].cache_hit is True


def test_gui_modo_texto_rapido_pje_offscreen():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from sigillum.gui.app import JanelaPrincipal

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    janela = JanelaPrincipal()

    # 1) Preenche entidade explícita e texto de entrada
    janela.txt_nomes.setPlainText("João Marcelo Silva")
    janela.txt_entrada.setPlainText("Intime-se João Marcelo Silva, CPF 529.982.247-25.")

    # Executa análise de forma síncrona no teste e alimenta o callback da UI
    analise = analisar_texto(
        janela.txt_entrada.toPlainText(),
        explicitas=janela._coletar_entidades_explicitas(),
        motor_nome="regex",
    )
    janela._ao_concluir_analise_texto(analise)

    saida_anon = janela.txt_saida.toPlainText()
    assert "[NOME_1]" in saida_anon
    assert "[CPF_1]" in saida_anon
    assert janela.tabela_revisao.rowCount() >= 2

    # 2) Testa botão "Copiar saída (PJe)"
    janela._copiar_saida_pje()
    assert app.clipboard().text() == saida_anon

    # 3) Testa reversão da minuta diretamente na caixa de texto em modo Iniciais (J.M.S.)
    janela.txt_entrada.setPlainText("DECISÃO: Defiro o pedido de [NOME_1], CPF [CPF_1].")
    janela.combo_operacao.setCurrentIndex(2)  # Reverter minuta (Iniciais — J.M.S.)
    janela._executar_texto_rapido()
    assert janela.txt_saida.toPlainText() == "DECISÃO: Defiro o pedido de J.M.S., CPF [CPF_1]."

    # 4) Testa reversão completa
    janela.combo_operacao.setCurrentIndex(1)  # Reverter minuta (Completo)
    janela._executar_texto_rapido()
    assert (
        janela.txt_saida.toPlainText()
        == "DECISÃO: Defiro o pedido de João Marcelo Silva, CPF 529.982.247-25."
    )

    janela.close()
