"""Aplicação desktop PySide6 (Qt6) para anonimização e reversão offline (modo PJe + lote)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QIcon, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import anonimiza as an
from sigillum import __version__
from sigillum.engines import MOTORES_DISPONIVEIS
from sigillum.service import (
    AnaliseTexto,
    EntidadesExplicitas,
    abrir_mapa_com_senha,
    analisar_texto,
    aplicar_anonimizacao_texto,
    criar_mapa_com_senha,
    processar_lote,
    reverter_arquivo_com_mapa,
    reverter_texto_com_mapa,
)

CORES_CLASSE: dict[str, str] = {
    "NOME": "#FFF3CD",
    "CPF": "#F8D7DA",
    "CNPJ": "#F8D7DA",
    "ENDERECO": "#D1ECF1",
    "EMAIL": "#D4EDDA",
    "TELEFONE": "#E2D9F3",
    "OAB": "#FCE5CD",
    "RG": "#F5C6CB",
    "CEP": "#D6D8DB",
    "TERMO": "#E2E3E5",
}


class _SinaisWorker(QObject):
    concluido = Signal(object)
    erro = Signal(str)
    progresso = Signal(int, int, str)


class _Worker(QRunnable):
    """Executa tarefas pesadas (Presidio, OCR, lote) fora da thread da interface."""

    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.sinais = _SinaisWorker()

    def run(self) -> None:
        try:
            resultado = self.fn(*self.args, **self.kwargs)
        except Exception as exc:  # noqa: BLE001
            self.sinais.erro.emit(str(exc))
            return
        self.sinais.concluido.emit(resultado)


class ListaArquivosDrop(QListWidget):
    """QListWidget com suporte a arrastar e soltar arquivos ou pastas."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        if not event.mimeData().hasUrls():
            super().dropEvent(event)
            return
        for url in event.mimeData().urls():
            caminho = Path(url.toLocalFile())
            self.adicionar_caminho(caminho)
        event.acceptProposedAction()

    def adicionar_caminho(self, caminho: Path) -> None:
        if caminho.is_dir():
            for arq in sorted(caminho.rglob("*")):
                if arq.is_file() and arq.suffix.lower() in an.EXTENSOES:
                    self._inserir_unico(str(arq))
        elif caminho.is_file() and caminho.suffix.lower() in an.EXTENSOES:
            self._inserir_unico(str(caminho))

    def _inserir_unico(self, texto: str) -> None:
        existentes = {self.item(i).text() for i in range(self.count())}
        if texto not in existentes:
            self.addItem(texto)


ICONE_PATH = Path(__file__).resolve().parents[1] / "assets" / "icon.png"


def _carregar_icone() -> QIcon:
    if ICONE_PATH.is_file():
        return QIcon(str(ICONE_PATH))
    return QIcon()


class JanelaPrincipal(QMainWindow):
    """Janela principal do Anonimizador Judicial (100% offline)."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"sigillum v{__version__} — Anonimizador Judicial")
        icone = _carregar_icone()
        if not icone.isNull():
            self.setWindowIcon(icone)
        self.resize(1160, 760)

        self.pool = QThreadPool.globalInstance()
        self.mapa_ativo: an.Mapa = an.Mapa()
        self.ultima_analise: AnaliseTexto | None = None
        self._workers_ativos: list[_Worker] = []

        self.abas = QTabWidget()
        self.setCentralWidget(self.abas)

        self._construir_aba_texto_rapido()
        self._construir_aba_lote()
        self._construir_aba_entidades_e_mapa()

        self.statusBar().showMessage("Pronto (operação 100% offline).")

    # ------------------------------------------------------------------
    # Aba 1: Modo Texto Rápido (colar → processar → copiar para PJe)
    # ------------------------------------------------------------------

    def _construir_aba_texto_rapido(self) -> None:
        aba = QWidget()
        layout = QVBoxLayout(aba)

        # Barra de controle superior
        barra = QHBoxLayout()
        barra.addWidget(QLabel("Operação:"))
        self.combo_operacao = QComboBox()
        self.combo_operacao.addItems(
            [
                "Anonimizar texto",
                "Reverter minuta (Completo)",
                "Reverter minuta (Iniciais — J.M.S.)",
            ]
        )
        barra.addWidget(self.combo_operacao)

        barra.addWidget(QLabel("Motor:"))
        self.combo_motor_rapido = QComboBox()
        self.combo_motor_rapido.addItems(list(MOTORES_DISPONIVEIS))
        barra.addWidget(self.combo_motor_rapido)

        barra.addWidget(QLabel("Limiar score:"))
        self.spin_score = QDoubleSpinBox()
        self.spin_score.setRange(0.0, 1.0)
        self.spin_score.setSingleStep(0.05)
        self.spin_score.setValue(0.50)
        barra.addWidget(self.spin_score)

        self.btn_processar_texto = QPushButton("Processar texto")
        self.btn_processar_texto.clicked.connect(self._executar_texto_rapido)
        barra.addWidget(self.btn_processar_texto)

        barra.addStretch()
        layout.addLayout(barra)

        # Splitter principal: Entrada | Saída
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Painel de entrada
        box_in = QGroupBox("Entrada (cole o texto ou a minuta aqui)")
        v_in = QVBoxLayout(box_in)
        self.txt_entrada = QPlainTextEdit()
        self.txt_entrada.setPlaceholderText(
            "Cole aqui o texto da petição para anonimizar ou a minuta com [NOME_1] para reverter..."
        )
        v_in.addWidget(self.txt_entrada)

        acoes_in = QHBoxLayout()
        btn_colar = QPushButton("Colar da área de transferência")
        btn_colar.clicked.connect(self._colar_entrada)
        btn_limpar = QPushButton("Limpar")
        btn_limpar.clicked.connect(self._limpar_texto_rapido)
        acoes_in.addWidget(btn_colar)
        acoes_in.addWidget(btn_limpar)
        acoes_in.addStretch()
        v_in.addLayout(acoes_in)

        # Painel de saída
        box_out = QGroupBox("Saída pronta (copie e cole diretamente no editor do PJe)")
        v_out = QVBoxLayout(box_out)
        self.txt_saida = QPlainTextEdit()
        self.txt_saida.setReadOnly(True)
        self.txt_saida.setPlaceholderText("O texto processado aparecerá aqui...")
        v_out.addWidget(self.txt_saida)

        acoes_out = QHBoxLayout()
        self.btn_copiar_pje = QPushButton("Copiar saída (PJe)")
        self.btn_copiar_pje.clicked.connect(self._copiar_saida_pje)
        acoes_out.addWidget(self.btn_copiar_pje)
        acoes_out.addStretch()
        v_out.addLayout(acoes_out)

        splitter.addWidget(box_in)
        splitter.addWidget(box_out)
        splitter.setSizes([560, 560])
        layout.addWidget(splitter, stretch=3)

        # Painel inferior: Revisão de entidades detectadas
        box_rev = QGroupBox("Revisão interativa de entidades detectadas")
        v_rev = QVBoxLayout(box_rev)
        self.tabela_revisao = QTableWidget(0, 5)
        self.tabela_revisao.setHorizontalHeaderLabels(
            ["Aprovar", "Classe", "Texto detectado", "Score", "Motivo / Motor"]
        )
        self.tabela_revisao.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )
        self.tabela_revisao.horizontalHeader().setSectionResizeMode(
            4, QHeaderView.ResizeMode.Stretch
        )
        v_rev.addWidget(self.tabela_revisao)

        barra_rev = QHBoxLayout()
        self.btn_aplicar_revisao = QPushButton("Aplicar seleção na saída")
        self.btn_aplicar_revisao.clicked.connect(self._aplicar_selecao_revisao)
        barra_rev.addWidget(self.btn_aplicar_revisao)
        barra_rev.addStretch()
        v_rev.addLayout(barra_rev)

        layout.addWidget(box_rev, stretch=2)
        self.abas.addTab(aba, "Texto Rápido (PJe)")

    def _colar_entrada(self) -> None:
        texto = QApplication.clipboard().text()
        if texto:
            self.txt_entrada.setPlainText(texto)
            self.statusBar().showMessage("Texto colado da área de transferência.", 4000)

    def _limpar_texto_rapido(self) -> None:
        self.txt_entrada.clear()
        self.txt_saida.clear()
        self.tabela_revisao.setRowCount(0)
        self.txt_entrada.setExtraSelections([])
        self.ultima_analise = None

    def _copiar_saida_pje(self) -> None:
        texto = self.txt_saida.toPlainText()
        if not texto:
            self.statusBar().showMessage("Nada na saída para copiar.", 4000)
            return
        QApplication.clipboard().setText(texto)
        self.statusBar().showMessage(
            "Saída copiada! Cole diretamente no editor de texto do PJe (Ctrl+V).", 6000
        )

    def _executar_texto_rapido(self) -> None:
        texto = self.txt_entrada.toPlainText()
        if not texto.strip():
            QMessageBox.information(self, "Entrada vazia", "Cole algum texto antes de processar.")
            return

        operacao = self.combo_operacao.currentIndex()
        if operacao in (1, 2):
            if not self.mapa_ativo.valores:
                QMessageBox.warning(
                    self,
                    "Mapa vazio",
                    "Abra um mapa reverso (.enc) na aba 'Entidades & Mapa' ou anonimize um texto primeiro.",
                )
                return
            modo = "completo" if operacao == 1 else "iniciais"
            res = reverter_texto_com_mapa(texto, self.mapa_ativo, modo=modo)
            self.txt_saida.setPlainText(res.texto)
            self.tabela_revisao.setRowCount(0)
            self.txt_entrada.setExtraSelections([])
            total = sum(res.substituicoes.values())
            msg = f"Reversão ({modo}) concluída: {total} substituição(ões)."
            if res.desconhecidos:
                msg += f" Atenção: não encontrados no mapa: {', '.join(res.desconhecidos)}"
            self.statusBar().showMessage(msg, 8000)
            return

        # Modo anonimização (roda em background para não travar com Presidio)
        self.btn_processar_texto.setEnabled(False)
        self.statusBar().showMessage("Analisando texto...")
        explicitas = self._coletar_entidades_explicitas()
        motor_nome = self.combo_motor_rapido.currentText()
        limiar_score = float(self.spin_score.value())

        worker = _Worker(
            analisar_texto,
            texto,
            explicitas=explicitas,
            motor_nome=motor_nome,
            presidio_limiar_score=limiar_score,
        )
        worker.sinais.concluido.connect(self._ao_concluir_analise_texto)
        worker.sinais.erro.connect(self._ao_erro_worker)
        self._workers_ativos.append(worker)
        self.pool.start(worker)

    def _ao_concluir_analise_texto(self, analise: AnaliseTexto) -> None:
        self.btn_processar_texto.setEnabled(True)
        self.ultima_analise = analise
        self._preencher_tabela_revisao(analise)
        self._destacar_ocorrencias(analise)
        self._aplicar_selecao_revisao()
        self.statusBar().showMessage(
            f"Análise concluída: {len(analise.ocorrencias)} ocorrência(s) detectada(s).",
            6000,
        )

    def _preencher_tabela_revisao(self, analise: AnaliseTexto) -> None:
        self.tabela_revisao.setRowCount(len(analise.ocorrencias))
        for idx, oco in enumerate(analise.ocorrencias):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            marcado = not oco.ambigua
            chk.setCheckState(
                Qt.CheckState.Checked if marcado else Qt.CheckState.Unchecked
            )
            self.tabela_revisao.setItem(idx, 0, chk)
            self.tabela_revisao.setItem(idx, 1, QTableWidgetItem(oco.classe))
            self.tabela_revisao.setItem(idx, 2, QTableWidgetItem(oco.texto))
            self.tabela_revisao.setItem(idx, 3, QTableWidgetItem(f"{oco.score:.2f}"))
            motivo = f"{oco.rotulo} ({oco.motor})"
            if oco.ambigua:
                motivo = f"[AMBÍGUA] {motivo}"
            self.tabela_revisao.setItem(idx, 4, QTableWidgetItem(motivo))

    def _destacar_ocorrencias(self, analise: AnaliseTexto) -> None:
        selecoes: list[QTextEdit.ExtraSelection] = []
        for oco in analise.ocorrencias:
            sel = QTextEdit.ExtraSelection()
            fmt = QTextCharFormat()
            fmt.setBackground(QColor(CORES_CLASSE.get(oco.classe, "#FFF3CD")))
            cursor = self.txt_entrada.textCursor()
            cursor.setPosition(oco.inicio)
            cursor.setPosition(oco.fim, QTextCursor.MoveMode.KeepAnchor)
            sel.cursor = cursor
            sel.format = fmt
            selecoes.append(sel)
        self.txt_entrada.setExtraSelections(selecoes)

    def _aplicar_selecao_revisao(self) -> None:
        if self.ultima_analise is None:
            return
        aprovacoes: dict[int, bool] = {}
        for idx in range(self.tabela_revisao.rowCount()):
            item = self.tabela_revisao.item(idx, 0)
            aprovacoes[idx] = (
                item is not None and item.checkState() == Qt.CheckState.Checked
            )
        saida, subs = aplicar_anonimizacao_texto(
            self.ultima_analise, aprovacoes, self.mapa_ativo
        )
        self.txt_saida.setPlainText(saida)
        self._atualizar_tabela_mapa()
        if self.mapa_ativo.caminho and self.mapa_ativo.senha:
            self.mapa_ativo.gravar()
        total = sum(subs.values())
        self.statusBar().showMessage(f"Aplicadas {total} substituição(ões).", 5000)

    # ------------------------------------------------------------------
    # Aba 2: Lote de Arquivos (PDF / DOCX / TXT)
    # ------------------------------------------------------------------

    def _construir_aba_lote(self) -> None:
        aba = QWidget()
        layout = QVBoxLayout(aba)

        layout.addWidget(QLabel("Arraste arquivos (.pdf, .docx, .txt, .md) ou pastas para a lista abaixo:"))
        self.lista_arquivos = ListaArquivosDrop()
        layout.addWidget(self.lista_arquivos, stretch=2)

        barra_arq = QHBoxLayout()
        btn_add_arq = QPushButton("Adicionar arquivos...")
        btn_add_arq.clicked.connect(self._selecionar_arquivos_lote)
        btn_add_dir = QPushButton("Adicionar pasta...")
        btn_add_dir.clicked.connect(self._selecionar_pasta_lote)
        btn_limpar_arq = QPushButton("Limpar lista")
        btn_limpar_arq.clicked.connect(self.lista_arquivos.clear)
        barra_arq.addWidget(btn_add_arq)
        barra_arq.addWidget(btn_add_dir)
        barra_arq.addWidget(btn_limpar_arq)
        barra_arq.addStretch()
        layout.addLayout(barra_arq)

        form = QFormLayout()
        h_saida = QHBoxLayout()
        self.edit_saida_lote = QLineEdit()
        btn_saida = QPushButton("Escolher...")
        btn_saida.clicked.connect(self._escolher_pasta_saida)
        h_saida.addWidget(self.edit_saida_lote)
        h_saida.addWidget(btn_saida)
        form.addRow("Pasta de saída:", h_saida)

        h_db = QHBoxLayout()
        self.edit_banco_sqlite = QLineEdit()
        self.edit_banco_sqlite.setPlaceholderText("Opcional: caminho para .sqlite3 (cache OCR + memória)")
        btn_db = QPushButton("Escolher...")
        btn_db.clicked.connect(self._escolher_banco_sqlite)
        h_db.addWidget(self.edit_banco_sqlite)
        h_db.addWidget(btn_db)
        form.addRow("Banco SQLite:", h_db)

        h_opts = QHBoxLayout()
        self.combo_motor_lote = QComboBox()
        self.combo_motor_lote.addItems(list(MOTORES_DISPONIVEIS))
        self.chk_ocr = QCheckBox("Usar OCR em PDFs escaneados")
        self.chk_ocr.setChecked(True)
        self.chk_forcar = QCheckBox("Sobrescrever arquivos existentes")
        h_opts.addWidget(QLabel("Motor:"))
        h_opts.addWidget(self.combo_motor_lote)
        h_opts.addWidget(self.chk_ocr)
        h_opts.addWidget(self.chk_forcar)
        h_opts.addStretch()
        form.addRow("Opções:", h_opts)
        layout.addLayout(form)

        self.progresso_lote = QProgressBar()
        self.progresso_lote.setValue(0)
        layout.addWidget(self.progresso_lote)

        self.btn_executar_lote = QPushButton("Executar anonimização em lote")
        self.btn_executar_lote.clicked.connect(self._executar_lote)
        layout.addWidget(self.btn_executar_lote)

        self.log_lote = QPlainTextEdit()
        self.log_lote.setReadOnly(True)
        layout.addWidget(self.log_lote, stretch=1)

        self.abas.addTab(aba, "Lote de Arquivos")

    def _selecionar_arquivos_lote(self) -> None:
        arquivos, _ = QFileDialog.getOpenFileNames(
            self,
            "Selecionar documentos",
            "",
            "Documentos (*.pdf *.docx *.txt *.md);;Todos (*)",
        )
        for arq in arquivos:
            self.lista_arquivos.adicionar_caminho(Path(arq))

    def _selecionar_pasta_lote(self) -> None:
        pasta = QFileDialog.getExistingDirectory(self, "Selecionar pasta")
        if pasta:
            self.lista_arquivos.adicionar_caminho(Path(pasta))

    def _escolher_pasta_saida(self) -> None:
        pasta = QFileDialog.getExistingDirectory(self, "Pasta de saída")
        if pasta:
            self.edit_saida_lote.setText(pasta)

    def _escolher_banco_sqlite(self) -> None:
        arq, _ = QFileDialog.getSaveFileName(
            self, "Banco SQLite de cache/memória", "", "SQLite (*.sqlite3 *.db)"
        )
        if arq:
            self.edit_banco_sqlite.setText(arq)

    def _executar_lote(self) -> None:
        arquivos = [
            Path(self.lista_arquivos.item(i).text())
            for i in range(self.lista_arquivos.count())
        ]
        if not arquivos:
            QMessageBox.information(self, "Sem arquivos", "Adicione ao menos um documento.")
            return
        saida_str = self.edit_saida_lote.text().strip()
        if not saida_str:
            QMessageBox.information(self, "Sem pasta de saída", "Escolha a pasta de saída.")
            return

        banco_str = self.edit_banco_sqlite.text().strip()
        self.btn_executar_lote.setEnabled(False)
        self.progresso_lote.setRange(0, len(arquivos))
        self.progresso_lote.setValue(0)
        self.log_lote.appendPlainText(f"Iniciando lote de {len(arquivos)} arquivo(s)...")

        worker = _Worker(
            processar_lote,
            arquivos,
            Path(saida_str),
            explicitas=self._coletar_entidades_explicitas(),
            mapa=self.mapa_ativo,
            motor_nome=self.combo_motor_lote.currentText(),
            usar_ocr=self.chk_ocr.isChecked(),
            forcar=self.chk_forcar.isChecked(),
            banco_sqlite=Path(banco_str) if banco_str else None,
        )
        worker.kwargs["on_progress"] = lambda i, t, nome: worker.sinais.progresso.emit(i, t, nome)
        worker.sinais.progresso.connect(self._ao_progresso_lote)
        worker.sinais.concluido.connect(self._ao_concluir_lote)
        worker.sinais.erro.connect(self._ao_erro_worker)
        self._workers_ativos.append(worker)
        self.pool.start(worker)

    def _ao_progresso_lote(self, atual: int, total: int, nome: str) -> None:
        self.progresso_lote.setValue(atual)
        self.statusBar().showMessage(f"Processando ({atual}/{total}): {nome}")

    def _ao_concluir_lote(self, relatorios: list[an.Relatorio]) -> None:
        self.btn_executar_lote.setEnabled(True)
        self._atualizar_tabela_mapa()
        for rel in relatorios:
            total = sum(rel.substituicoes.values())
            nota = " [cache]" if rel.cache_hit else ""
            self.log_lote.appendPlainText(
                f"✓ {Path(rel.arquivo).name}: {total} substituição(ões){nota}"
            )
        self.statusBar().showMessage(
            f"Lote concluído ({len(relatorios)} arquivo(s)).", 6000
        )

    # ------------------------------------------------------------------
    # Aba 3: Entidades Explícitas & Mapa Reverso Cifrado
    # ------------------------------------------------------------------

    def _construir_aba_entidades_e_mapa(self) -> None:
        aba = QWidget()
        layout = QHBoxLayout(aba)

        # Esquerda: Entidades explícitas
        box_ent = QGroupBox("Entidades explícitas (uma por linha)")
        form_ent = QFormLayout(box_ent)
        self.txt_nomes = QPlainTextEdit()
        self.txt_nomes.setPlaceholderText("João Carlos da Silva Souza\nMaria Aparecida Souza")
        self.txt_cpfs = QPlainTextEdit()
        self.txt_cpfs.setPlaceholderText("529.982.247-25")
        self.txt_enderecos = QPlainTextEdit()
        self.txt_enderecos.setPlaceholderText("Rua das Flores, 100, apto 5")
        self.txt_termos = QPlainTextEdit()
        self.txt_termos.setPlaceholderText("EMPRESA XYZ LTDA\nEMAIL:contato@exemplo.com")

        form_ent.addRow("Nomes:", self.txt_nomes)
        form_ent.addRow("CPFs:", self.txt_cpfs)
        form_ent.addRow("Endereços:", self.txt_enderecos)
        form_ent.addRow("Termos:", self.txt_termos)
        layout.addWidget(box_ent, stretch=1)

        # Direita: Mapa reverso cifrado
        box_mapa = QGroupBox("Mapa Reverso Cifrado (.enc)")
        v_mapa = QVBoxLayout(box_mapa)

        form_mapa = QFormLayout()
        h_arq = QHBoxLayout()
        self.edit_caminho_mapa = QLineEdit()
        btn_sel_mapa = QPushButton("Selecionar...")
        btn_sel_mapa.clicked.connect(self._selecionar_arquivo_mapa)
        h_arq.addWidget(self.edit_caminho_mapa)
        h_arq.addWidget(btn_sel_mapa)
        form_mapa.addRow("Arquivo .enc:", h_arq)

        self.edit_senha_mapa = QLineEdit()
        self.edit_senha_mapa.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_senha_mapa.setPlaceholderText("Senha do mapa (nunca salva em disco)")
        form_mapa.addRow("Senha:", self.edit_senha_mapa)
        v_mapa.addLayout(form_mapa)

        h_btns = QHBoxLayout()
        btn_abrir = QPushButton("Abrir mapa")
        btn_abrir.clicked.connect(self._abrir_mapa)
        btn_novo = QPushButton("Criar novo mapa")
        btn_novo.clicked.connect(self._criar_novo_mapa)
        btn_reverter_arq = QPushButton("Reverter arquivo (.docx/.txt)...")
        btn_reverter_arq.clicked.connect(self._reverter_arquivo_dialogo)
        h_btns.addWidget(btn_abrir)
        h_btns.addWidget(btn_novo)
        h_btns.addWidget(btn_reverter_arq)
        v_mapa.addLayout(h_btns)

        self.tabela_mapa = QTableWidget(0, 3)
        self.tabela_mapa.setHorizontalHeaderLabels(["Máscara", "Classe", "Valor original"])
        self.tabela_mapa.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )
        v_mapa.addWidget(self.tabela_mapa)

        layout.addWidget(box_mapa, stretch=1)
        self.abas.addTab(aba, "Entidades & Mapa")

    def _coletar_entidades_explicitas(self) -> EntidadesExplicitas:
        def _linhas(widget: QPlainTextEdit) -> list[str]:
            return [ln.strip() for ln in widget.toPlainText().splitlines() if ln.strip()]

        return EntidadesExplicitas(
            nomes=_linhas(self.txt_nomes),
            cpfs=_linhas(self.txt_cpfs),
            enderecos=_linhas(self.txt_enderecos),
            termos=_linhas(self.txt_termos),
        )

    def _selecionar_arquivo_mapa(self) -> None:
        arq, _ = QFileDialog.getSaveFileName(
            self, "Mapa reverso cifrado", "", "Mapa cifrado (*.enc);;Todos (*)"
        )
        if arq:
            self.edit_caminho_mapa.setText(arq)

    def _abrir_mapa(self) -> None:
        caminho = Path(self.edit_caminho_mapa.text().strip())
        senha = self.edit_senha_mapa.text()
        if not caminho.is_file():
            QMessageBox.warning(self, "Arquivo inválido", "Selecione um arquivo .enc existente.")
            return
        try:
            self.mapa_ativo = abrir_mapa_com_senha(caminho, senha)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Erro ao abrir mapa", str(exc))
            return
        self._atualizar_tabela_mapa()
        self.statusBar().showMessage(
            f"Mapa carregado ({len(self.mapa_ativo.valores)} entrada(s)).", 5000
        )

    def _criar_novo_mapa(self) -> None:
        caminho = Path(self.edit_caminho_mapa.text().strip())
        senha = self.edit_senha_mapa.text()
        if not str(caminho) or not senha:
            QMessageBox.warning(
                self, "Dados obrigatórios", "Informe o caminho do arquivo .enc e a senha."
            )
            return
        self.mapa_ativo = criar_mapa_com_senha(caminho, senha)
        self.mapa_ativo.gravar()
        self._atualizar_tabela_mapa()
        self.statusBar().showMessage(f"Novo mapa criado em {caminho}.", 5000)

    def _atualizar_tabela_mapa(self) -> None:
        itens = sorted(self.mapa_ativo.mascaras.items(), key=lambda kv: kv[1])
        self.tabela_mapa.setRowCount(len(itens))
        for row, ((classe, _), mascara) in enumerate(itens):
            self.tabela_mapa.setItem(row, 0, QTableWidgetItem(mascara))
            self.tabela_mapa.setItem(row, 1, QTableWidgetItem(classe))
            self.tabela_mapa.setItem(
                row, 2, QTableWidgetItem(self.mapa_ativo.valores[mascara])
            )

    def _reverter_arquivo_dialogo(self) -> None:
        if not self.mapa_ativo.valores:
            QMessageBox.warning(self, "Mapa vazio", "Abra um mapa reverso antes de reverter.")
            return
        origem_str, _ = QFileDialog.getOpenFileName(
            self,
            "Selecionar minuta derivada",
            "",
            "Documentos (*.docx *.txt *.md)",
        )
        if not origem_str:
            return
        origem = Path(origem_str)
        destino_str, _ = QFileDialog.getSaveFileName(
            self,
            "Salvar documento revertido",
            str(origem.with_name(f"{origem.stem}.revertido{origem.suffix}")),
            f"Documento (*{origem.suffix})",
        )
        if not destino_str:
            return

        resp = QMessageBox.question(
            self,
            "Modo de reversão",
            "Deseja usar ANONIMIZAÇÃO FRACA POR INICIAIS (ex.: J.M.S.)?\n\n"
            "• Sim → Iniciais (anonimização em nível processual)\n"
            "• Não → Reversão completa (dados originais)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        modo = "iniciais" if resp == QMessageBox.StandardButton.Yes else "completo"
        try:
            res = reverter_arquivo_com_mapa(
                origem, Path(destino_str), self.mapa_ativo, modo=modo
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Erro na reversão", str(exc))
            return

        total = sum(res.substituicoes.values())
        aviso_extra = (
            f"\nPlaceholders não encontrados no mapa: {', '.join(res.desconhecidos)}"
            if res.desconhecidos
            else ""
        )
        QMessageBox.information(
            self,
            "Reversão concluída",
            f"Arquivo salvo em {destino_str}\nModo: {modo}\nSubstituições: {total}{aviso_extra}",
        )

    # ------------------------------------------------------------------
    # Tratamento de erros de workers
    # ------------------------------------------------------------------

    def _ao_erro_worker(self, mensagem: str) -> None:
        self.btn_processar_texto.setEnabled(True)
        self.btn_executar_lote.setEnabled(True)
        QMessageBox.critical(self, "Erro no processamento", mensagem)
        self.statusBar().showMessage("Erro no processamento.", 5000)


def executar() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    icone = _carregar_icone()
    if not icone.isNull():
        app.setWindowIcon(icone)
    janela = JanelaPrincipal()
    janela.show()
    return app.exec()
