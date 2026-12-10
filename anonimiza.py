#!/usr/bin/env python3
"""Anonimizador de dados pessoais em petições, decisões e documentos judiciais.

Uso direto em linha de comando, sem agente de IA. Ver README.md.
"""

from __future__ import annotations

import argparse
import difflib
import getpass
import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sigillum import __version__
from sigillum.engines import DetectionEngine, MOTORES_DISPONIVEIS, RegexEngine, criar_motor
from sigillum.engines.base import AUTO_REGEX, REGEX_CNJ, REGEX_DOC_ID
from sigillum.reverter import (
    MODOS_REVERSAO,
    ResultadoReversao,
    para_iniciais,
    reverter_docx,
    reverter_texto,
)
from sigillum.storage import (
    MAGICO,
    ErroCriptografia,
    StorageDB,
    cifrar_bytes,
    decifrar_bytes,
    derivar_chave,
    hash_arquivo,
)

# --------------------------------------------------------------------------
# Dependências opcionais (carregadas sob demanda para não exigir tudo sempre)
# --------------------------------------------------------------------------

try:  # casamento aproximado; difflib é o fallback
    from rapidfuzz.fuzz import ratio as _fuzz_ratio  # type: ignore

    def similaridade(a: str, b: str) -> float:
        return float(_fuzz_ratio(a, b))
except ImportError:  # pragma: no cover - depende do ambiente

    def similaridade(a: str, b: str) -> float:
        return difflib.SequenceMatcher(None, a, b).ratio() * 100.0


CLASSES = [
    "NOME",
    "CPF",
    "CNPJ",
    "ENDERECO",
    "EMAIL",
    "TELEFONE",
    "RG",
    "OAB",
    "CEP",
    "TERMO",
]

EXTENSOES = {".txt", ".md", ".docx", ".pdf"}

# Limiar de caracteres numa página de PDF abaixo do qual consideramos que não
# há camada de texto e recorremos ao OCR.
MIN_CHARS_PAGINA = 30

# Similaridade mínima para propor um casamento aproximado em texto OCRizado.
LIMIAR_FUZZY = 88.0

# Nome do arquivo de configuração procurado automaticamente.
NOME_CONFIG = "anonimiza.json"

# Chaves aceitas no arquivo de configuração e o tipo esperado de cada uma.
CHAVES_CONFIG: dict[str, type | tuple[type, ...]] = {
    "entrada_padrao": str,
    "saida_padrao": str,
    "mapa_padrao": str,
    "obrigatorias": list,
    "recursivo": bool,
    "forcar": bool,
    "sem_auto": bool,
    "sem_ocr": bool,
    "classes_auto": list,
    "limiar_fuzzy": (int, float),
    "min_chars_pagina": int,
    "ocr_idioma": str,
    "tesseract_cmd": str,
    "sufixo_saida": str,
    "motor": str,
    "presidio_modelo": str,
    "presidio_limiar_score": (int, float),
    "presidio_limiar_auto": (int, float),
    "banco_sqlite": str,
    "cache_ttl_dias": int,
    "sem_cache": bool,
    "escopo_memoria": str,
    "_comentario": str,
}

# Opções que podem ser exigidas via "obrigatorias".
EXIGIVEIS = {"saida", "mapa", "nome", "cpf", "cnpj", "rg", "endereco", "termo"}

# Ajustáveis pelo arquivo de configuração em tempo de execução.
OCR_IDIOMA = "por"
SUFIXO_SAIDA = ".sigillum.txt"


# --------------------------------------------------------------------------
# Normalização e construção de expressões regulares tolerantes
# --------------------------------------------------------------------------

ACENTOS = {
    "a": "aáàâãä",
    "e": "eéèêë",
    "i": "iíìîï",
    "o": "oóòôõö",
    "u": "uúùûü",
    "c": "cç",
    "n": "nñ",
}

LETRA = "0-9A-Za-zÀ-ÿ"
NAO_LETRA_ANTES = f"(?<![{LETRA}])"
NAO_LETRA_DEPOIS = f"(?![{LETRA}])"

PREPOSICOES = {"da", "de", "do", "das", "dos", "e", "del", "di", "du", "van", "von"}

ABREV_LOGRADOURO = {
    "rua": ["rua", "r"],
    "avenida": ["avenida", "av", "avda"],
    "alameda": ["alameda", "al"],
    "travessa": ["travessa", "tv"],
    "praca": ["praca", "praça", "pca", "pç"],
    "rodovia": ["rodovia", "rod"],
    "estrada": ["estrada", "estr"],
    "apartamento": ["apartamento", "apto", "apt", "ap"],
    "numero": ["numero", "número", "n", "nº", "no"],
    "bloco": ["bloco", "bl"],
    "quadra": ["quadra", "qd"],
    "conjunto": ["conjunto", "cj", "conj"],
    "edificio": ["edificio", "edifício", "ed"],
}


def sem_acento(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


def normalizar(texto: str) -> str:
    """Chave de comparação: sem acento, minúsculo, espaços colapsados."""
    return re.sub(r"\s+", " ", sem_acento(texto).lower()).strip()


def flex_char(ch: str) -> str:
    baixo = ch.lower()
    for base, variantes in ACENTOS.items():
        if baixo in variantes:
            baixo = base
            break
    if baixo in ACENTOS:
        classe = ACENTOS[baixo]
        return "[" + classe + classe.upper() + "]"
    if baixo.isalpha():
        return "[" + baixo + baixo.upper() + "]"
    return re.escape(ch)


def flex(palavra: str) -> str:
    """Regex que casa a palavra ignorando acentuação e caixa."""
    return "".join(flex_char(c) for c in palavra)


def cercar(corpo: str) -> re.Pattern:
    return re.compile(NAO_LETRA_ANTES + corpo + NAO_LETRA_DEPOIS)


# --------------------------------------------------------------------------
# Entidades e geração de variantes
# --------------------------------------------------------------------------


@dataclass
class Variante:
    """Uma forma pela qual uma entidade pode aparecer no texto."""

    regex: re.Pattern
    modo: str  # "auto" | "checkpoint"
    rotulo: str  # descrição para o relatório
    token_unico: bool = False


@dataclass
class Entidade:
    classe: str
    valor: str
    chave: str = ""
    variantes: list[Variante] = field(default_factory=list)
    origem: str = "flag"  # "flag" | "auto"

    def __post_init__(self) -> None:
        if not self.chave:
            self.chave = normalizar(self.valor)


def tokens_nome(nome: str) -> list[str]:
    return [t for t in re.split(r"\s+", nome.strip()) if t]


def _e_preposicao(token: str) -> bool:
    return normalizar(token).strip(".'") in PREPOSICOES


def regex_nome_completo(nome: str) -> re.Pattern:
    """Casa o nome completo admitindo abreviação por inicial e preposição opcional."""
    toks = tokens_nome(nome)
    indices_sig = [i for i, t in enumerate(toks) if not _e_preposicao(t)]
    if not indices_sig:
        return cercar(flex(nome))
    ultimo = indices_sig[-1]
    partes: list[str] = []
    for i, tok in enumerate(toks):
        if i > ultimo:
            break
        if _e_preposicao(tok):
            partes.append(f"(?:{flex(tok)}\\s+)?")
        elif i == ultimo:
            partes.append(flex(tok))
        else:
            partes.append(f"(?:{flex(tok)}|{flex_char(tok[0])}\\.?)\\s+")
    return cercar("".join(partes))


def variantes_de_nome(nome: str) -> list[Variante]:
    toks = tokens_nome(nome)
    sig = [t for t in toks if not _e_preposicao(t)]
    variantes = [
        Variante(regex_nome_completo(nome), "auto", "nome completo (ou abreviado)")
    ]
    if len(sig) >= 2:
        primeiro, ultimo = sig[0], sig[-1]
        prep = "(?:(?:" + "|".join(flex(p) for p in ("da", "de", "do", "das", "dos")) + ")\\s+)?"
        variantes.append(
            Variante(
                cercar(f"{flex(primeiro)}\\s+{prep}{flex(ultimo)}"),
                "auto",
                "primeiro + último nome",
            )
        )
    if len(sig) >= 2:
        # Token isolado (primeiro nome ou sobrenome sozinho) nunca é automático.
        for tok in sig:
            variantes.append(
                Variante(
                    cercar(flex(tok)),
                    "checkpoint",
                    f"token isolado «{tok}»",
                    token_unico=True,
                )
            )
    return variantes


def regex_digitos(valor: str) -> re.Pattern | None:
    """Casa a sequência de dígitos com qualquer pontuação intercalada."""
    digitos = re.sub(r"\D", "", valor)
    if not digitos:
        return None
    corpo = r"[\.\s\-/]*".join(re.escape(d) for d in digitos)
    return re.compile(r"(?<!\d)" + corpo + r"(?!\d)")


def variantes_de_endereco(endereco: str) -> list[Variante]:
    """Casamento tolerante: abreviações de logradouro, nº, pontuação e acentos."""
    brutos = [t for t in re.split(r"[\s,;]+", endereco.strip()) if t]
    partes: list[str] = []
    for tok in brutos:
        limpo = tok.strip(".,;:")
        if not limpo:
            continue
        chave = normalizar(limpo)
        alternativas = None
        for canonico, formas in ABREV_LOGRADOURO.items():
            if chave in [normalizar(f) for f in formas] or chave == canonico:
                alternativas = formas
                break
        if alternativas:
            corpo = "(?:" + "|".join(flex(f) for f in alternativas) + ")\\.?"
        elif limpo.isdigit():
            corpo = re.escape(limpo)
        else:
            corpo = flex(limpo)
        partes.append(corpo)
    if not partes:
        return []
    separador = r"[\s,;\.\-]*"
    corpo = separador.join(partes)
    literal = cercar(flex(endereco))
    tolerante = cercar(corpo)
    return [
        Variante(literal, "auto", "endereço literal"),
        Variante(tolerante, "checkpoint", "endereço em forma variante"),
    ]


def construir_entidades(args: argparse.Namespace) -> list[Entidade]:
    entidades: list[Entidade] = []
    for nome in args.nome:
        e = Entidade("NOME", nome)
        e.variantes = variantes_de_nome(nome)
        entidades.append(e)
    for classe, valores in (("CPF", args.cpf), ("CNPJ", args.cnpj), ("RG", args.rg)):
        for valor in valores:
            rx = regex_digitos(valor)
            if rx is None:
                erro(f"valor inválido para --{classe.lower()}: {valor!r}")
            e = Entidade(classe, valor, chave=re.sub(r"\D", "", valor))
            e.variantes = [Variante(rx, "auto", "sequência de dígitos")]
            entidades.append(e)
    for endereco in args.endereco:
        e = Entidade("ENDERECO", endereco)
        e.variantes = variantes_de_endereco(endereco)
        entidades.append(e)
    for bruto in args.termo:
        if ":" in bruto and bruto.split(":", 1)[0].upper() in CLASSES:
            classe, valor = bruto.split(":", 1)
            classe = classe.upper()
        else:
            classe, valor = "TERMO", bruto
        e = Entidade(classe, valor)
        e.variantes = [Variante(cercar(flex(valor)), "auto", "termo literal")]
        entidades.append(e)
    marcar_ambiguidades(entidades)
    return entidades


def marcar_ambiguidades(entidades: list[Entidade]) -> dict[str, list[Entidade]]:
    """Tokens isolados compartilhados por mais de uma pessoa viram ambíguos."""
    donos: dict[str, list[Entidade]] = {}
    for ent in entidades:
        if ent.classe != "NOME":
            continue
        for tok in tokens_nome(ent.valor):
            if _e_preposicao(tok):
                continue
            donos.setdefault(normalizar(tok), []).append(ent)
    return {k: v for k, v in donos.items() if len(v) > 1}


# --------------------------------------------------------------------------
# Detecção automática de padrões estruturados (importados de sigillum.engines.base)
# --------------------------------------------------------------------------
# REGEX_CNJ, REGEX_DOC_ID e AUTO_REGEX são reexportados no topo do módulo
# para manter compatibilidade com importações diretas.


# --------------------------------------------------------------------------
# Extração de texto
# --------------------------------------------------------------------------


@dataclass
class Pagina:
    numero: int
    texto: str
    ocr: bool = False


def extrair_txt(caminho: Path) -> list[Pagina]:
    for codec in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
        try:
            return [Pagina(1, caminho.read_text(encoding=codec))]
        except UnicodeDecodeError:
            continue
    erro(f"não consegui decodificar {caminho}")


def extrair_docx(caminho: Path) -> list[Pagina]:
    try:
        import docx  # type: ignore
    except ImportError:
        erro("python-docx não instalado — veja requirements.txt")
    documento = docx.Document(str(caminho))
    blocos = [p.text for p in documento.paragraphs]
    for tabela in documento.tables:
        for linha in tabela.rows:
            blocos.append("\t".join(c.text.strip() for c in linha.cells))
    return [Pagina(1, "\n".join(blocos))]


def _caminho_tesseract() -> str | None:
    candidatos = [
        os.environ.get("TESSERACT_CMD"),
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        "/usr/bin/tesseract",
        "/usr/local/bin/tesseract",
    ]
    for c in candidatos:
        if c and Path(c).exists():
            return c
    from shutil import which

    return which("tesseract")


def extrair_pdf(caminho: Path, usar_ocr: bool = True) -> list[Pagina]:
    try:
        import fitz  # type: ignore
    except ImportError:
        erro("PyMuPDF não instalado — veja requirements.txt")
    paginas: list[Pagina] = []
    ocr_pronto: bool | None = None
    with fitz.open(str(caminho)) as pdf:
        for indice, pagina in enumerate(pdf, start=1):
            texto = pagina.get_text("text") or ""
            if len(texto.strip()) >= MIN_CHARS_PAGINA or not usar_ocr:
                paginas.append(Pagina(indice, texto))
                continue
            if ocr_pronto is None:
                ocr_pronto = _preparar_ocr()
            if not ocr_pronto:
                aviso(
                    f"{caminho.name} pág. {indice}: sem camada de texto e sem OCR "
                    "disponível — página exportada vazia"
                )
                paginas.append(Pagina(indice, texto))
                continue
            paginas.append(Pagina(indice, _ocr_pagina(pagina), ocr=True))
    return paginas


def _preparar_ocr() -> bool:
    try:
        import pytesseract  # type: ignore
    except ImportError:
        aviso("pytesseract não instalado — veja requirements.txt")
        return False
    binario = _caminho_tesseract()
    if not binario:
        aviso(
            "binário do Tesseract não encontrado. Windows: "
            "winget install UB-Mannheim.TesseractOCR | "
            "Linux: apt install tesseract-ocr tesseract-ocr-por"
        )
        return False
    pytesseract.pytesseract.tesseract_cmd = binario
    return True


def _ocr_pagina(pagina) -> str:
    import io

    import pytesseract  # type: ignore
    from PIL import Image  # type: ignore

    pix = pagina.get_pixmap(dpi=300)
    imagem = Image.open(io.BytesIO(pix.tobytes("png")))
    return pytesseract.image_to_string(imagem, lang=OCR_IDIOMA)


def extrair(caminho: Path, usar_ocr: bool = True) -> list[Pagina]:
    sufixo = caminho.suffix.lower()
    if sufixo in (".txt", ".md"):
        return extrair_txt(caminho)
    if sufixo == ".docx":
        return extrair_docx(caminho)
    if sufixo == ".pdf":
        return extrair_pdf(caminho, usar_ocr)
    erro(f"formato não suportado: {caminho}")


def montar_texto(paginas: list[Pagina]) -> tuple[str, list[tuple[int, int, bool]]]:
    """Junta as páginas e devolve os intervalos (início, fim, veio_de_ocr)."""
    partes: list[str] = []
    intervalos: list[tuple[int, int, bool]] = []
    posicao = 0
    varias = len(paginas) > 1
    for pagina in paginas:
        cabecalho = f"--- Página {pagina.numero} ---\n" if varias else ""
        corpo = re.sub(r"\n{3,}", "\n\n", pagina.texto.strip()) + "\n"
        bloco = cabecalho + corpo
        inicio = posicao + len(cabecalho)
        posicao += len(bloco) + 1
        intervalos.append((inicio, posicao, pagina.ocr))
        partes.append(bloco)
    return "\n".join(partes), intervalos


# --------------------------------------------------------------------------
# Mapa reverso cifrado
# --------------------------------------------------------------------------


class Mapa:
    """Guarda a correspondência máscara ↔ valor original, opcionalmente em disco."""

    def __init__(self, caminho: Path | None = None, senha: str | None = None):
        self.caminho = caminho
        self.senha = senha
        self.contadores: dict[str, int] = {c: 0 for c in CLASSES}
        self.mascaras: dict[tuple[str, str], str] = {}
        self.valores: dict[str, str] = {}

    # -- alocação ---------------------------------------------------------
    def mascara(self, classe: str, chave: str, valor: str) -> str:
        alvo = (classe, chave)
        if alvo in self.mascaras:
            return self.mascaras[alvo]
        self.contadores[classe] = self.contadores.get(classe, 0) + 1
        mascara = f"[{classe}_{self.contadores[classe]}]"
        self.mascaras[alvo] = mascara
        self.valores[mascara] = valor
        return mascara

    # -- persistência -----------------------------------------------------
    def como_dict(self) -> dict:
        return {
            "versao": 1,
            "contadores": self.contadores,
            "entradas": [
                {"mascara": m, "classe": c, "chave": k, "valor": self.valores[m]}
                for (c, k), m in self.mascaras.items()
            ],
        }

    def carregar(self, dados: dict) -> None:
        self.contadores.update(dados.get("contadores", {}))
        for entrada in dados.get("entradas", []):
            alvo = (entrada["classe"], entrada["chave"])
            self.mascaras[alvo] = entrada["mascara"]
            self.valores[entrada["mascara"]] = entrada["valor"]

    def gravar(self) -> None:
        if not self.caminho or self.senha is None:
            return
        bruto = json.dumps(self.como_dict(), ensure_ascii=False).encode("utf-8")
        self.caminho.write_bytes(cifrar(bruto, self.senha))


def _derivar_chave(senha: str, sal: bytes) -> bytes:
    return derivar_chave(senha, sal)


def cifrar(dados: bytes, senha: str) -> bytes:
    return cifrar_bytes(dados, senha, magico=MAGICO)


def decifrar(blob: bytes, senha: str) -> bytes:
    try:
        return decifrar_bytes(blob, senha, magico=MAGICO)
    except ErroCriptografia as exc:
        erro(str(exc))


def abrir_mapa(caminho: Path) -> Mapa:
    senha = getpass.getpass(f"Senha do mapa {caminho.name}: ")
    mapa = Mapa(caminho, senha)
    mapa.carregar(json.loads(decifrar(caminho.read_bytes(), senha)))
    return mapa


def criar_mapa(caminho: Path) -> Mapa:
    aviso(
        "o mapa reverso contém os dados pessoais em claro; a senha não pode ser "
        "recuperada — se esquecê-la, o mapa é irrecuperável"
    )
    senha = getpass.getpass("Senha nova para o mapa: ")
    if senha != getpass.getpass("Confirme a senha: "):
        erro("as senhas não conferem")
    if not senha:
        erro("senha vazia não é aceita")
    return Mapa(caminho, senha)


# --------------------------------------------------------------------------
# Casamento, checkpoint e substituição
# --------------------------------------------------------------------------


@dataclass
class Ocorrencia:
    inicio: int
    fim: int
    texto: str
    classe: str
    entidade: Entidade | None
    modo: str  # "auto" | "checkpoint"
    rotulo: str
    ambigua: bool = False
    candidatas: list[Entidade] = field(default_factory=list)
    score: float = 1.0
    motor: str = "regex"


def coletar(
    texto: str,
    entidades: list[Entidade],
    ambiguos: dict[str, list[Entidade]],
    classes_auto: set[str],
    intervalos_ocr: list[tuple[int, int, bool]],
    motor: DetectionEngine | None = None,
    limiar_auto: float | None = None,
) -> list[Ocorrencia]:
    ocorrencias: list[Ocorrencia] = []

    for ent in entidades:
        for var in ent.variantes:
            for m in var.regex.finditer(texto):
                chave = normalizar(m.group(0))
                ambigua = var.token_unico and chave in ambiguos
                ocorrencias.append(
                    Ocorrencia(
                        m.start(),
                        m.end(),
                        m.group(0),
                        ent.classe,
                        None if ambigua else ent,
                        var.modo,
                        var.rotulo,
                        ambigua=ambigua,
                        candidatas=ambiguos.get(chave, []) if ambigua else [],
                    )
                )

    if classes_auto:
        motor_efetivo = motor or RegexEngine()
        for det in motor_efetivo.detectar(texto, classes_auto):
            modo = (
                "auto"
                if (
                    limiar_auto is not None
                    and det.origem == "presidio"
                    and det.score >= limiar_auto
                )
                else "checkpoint"
            )
            ocorrencias.append(
                Ocorrencia(
                    det.inicio,
                    det.fim,
                    det.texto,
                    det.classe,
                    None,
                    modo,
                    det.rotulo,
                    score=det.score,
                    motor=det.origem,
                )
            )

    ocorrencias.extend(_coletar_fuzzy(texto, entidades, intervalos_ocr))
    return ocorrencias


def _coletar_fuzzy(
    texto: str, entidades: list[Entidade], intervalos_ocr: list[tuple[int, int, bool]]
) -> list[Ocorrencia]:
    """Casamento aproximado, restrito a trechos vindos de OCR."""
    trechos = [(i, f) for i, f, ocr in intervalos_ocr if ocr]
    if not trechos:
        return []
    alvos = [e for e in entidades if e.classe in ("NOME", "ENDERECO")]
    if not alvos:
        return []
    achados: list[Ocorrencia] = []
    for inicio, fim in trechos:
        janela = texto[inicio:fim]
        palavras = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", janela)]
        for ent in alvos:
            n = len(tokens_nome(ent.valor))
            alvo_norm = normalizar(ent.valor)
            for k in range(len(palavras) - n + 1):
                bloco = palavras[k : k + n]
                ini, fim_bloco = bloco[0][0], bloco[-1][1]
                trecho = janela[ini:fim_bloco]
                # pontuação de borda não faz parte do nome/endereço
                recuo = len(trecho) - len(trecho.rstrip(".,;:)]»\"'"))
                if recuo:
                    fim_bloco -= recuo
                    trecho = trecho[: len(trecho) - recuo]
                if not trecho or normalizar(trecho) == alvo_norm:
                    continue  # já casado exatamente
                if similaridade(normalizar(trecho), alvo_norm) < LIMIAR_FUZZY:
                    continue
                achados.append(
                    Ocorrencia(
                        inicio + ini,
                        inicio + fim_bloco,
                        trecho,
                        ent.classe,
                        ent,
                        "checkpoint",
                        "casamento aproximado (OCR)",
                    )
                )
    return achados


def resolver_sobreposicoes(ocorrencias: list[Ocorrencia]) -> list[Ocorrencia]:
    """Prefere o casamento automático; entre iguais, o mais longo e de maior score."""
    ordenadas = sorted(
        ocorrencias,
        key=lambda o: (o.inicio, 0 if o.modo == "auto" else 1, -(o.fim - o.inicio), -o.score),
    )
    resultado: list[Ocorrencia] = []
    limite = -1
    for oco in ordenadas:
        if oco.inicio < limite:
            continue
        resultado.append(oco)
        limite = oco.fim
    return resultado


def contexto(texto: str, inicio: int, fim: int, largura: int = 40) -> tuple[int, str]:
    linha = texto.count("\n", 0, inicio) + 1
    trecho = texto[max(0, inicio - largura) : fim + largura].replace("\n", " ")
    return linha, re.sub(r"\s+", " ", trecho).strip()


def interativo() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def perguntar(pergunta: str, padrao: bool = True) -> bool:
    sufixo = "[S/n]" if padrao else "[s/N]"
    while True:
        resposta = input(f"{pergunta} {sufixo} ").strip().lower()
        if not resposta:
            return padrao
        if resposta in ("s", "sim", "y"):
            return True
        if resposta in ("n", "nao", "não"):
            return False


# --------------------------------------------------------------------------
# Processamento de um documento
# --------------------------------------------------------------------------


@dataclass
class Relatorio:
    arquivo: str
    substituicoes: dict[str, int] = field(default_factory=dict)
    recusados: list[str] = field(default_factory=list)
    ambiguas: list[str] = field(default_factory=list)
    paginas_ocr: list[int] = field(default_factory=list)
    cache_hit: bool = False
    file_hash: str = ""


def _extrair_com_cache(
    caminho: Path,
    usar_ocr: bool,
    store: StorageDB | None,
    *,
    usar_cache: bool = True,
    ttl_dias: int = 30,
    senha: str | None = None,
) -> tuple[list[Pagina], bool, str]:
    fhash = hash_arquivo(caminho) if store is not None else ""
    if store is not None and usar_cache:
        cached = store.obter_extracao(
            fhash,
            usar_ocr=usar_ocr,
            ocr_idioma=OCR_IDIOMA,
            min_chars_pagina=MIN_CHARS_PAGINA,
            ttl_dias=ttl_dias,
            senha=senha,
        )
        if cached is not None:
            paginas = [
                Pagina(int(p["numero"]), str(p["texto"]), bool(p.get("ocr", False)))
                for p in cached
            ]
            return paginas, True, fhash

    paginas = extrair(caminho, usar_ocr=usar_ocr)
    if store is not None and usar_cache:
        store.salvar_extracao(
            fhash,
            [
                {"numero": p.numero, "texto": p.texto, "ocr": p.ocr}
                for p in paginas
            ],
            usar_ocr=usar_ocr,
            ocr_idioma=OCR_IDIOMA,
            min_chars_pagina=MIN_CHARS_PAGINA,
            senha=senha,
        )
    return paginas, False, fhash


def processar(
    caminho: Path,
    entidades: list[Entidade],
    ambiguos: dict[str, list[Entidade]],
    mapa: Mapa,
    args: argparse.Namespace,
    decisoes: dict[tuple[str, str], bool],
    motor: DetectionEngine | None = None,
    store: StorageDB | None = None,
) -> tuple[str, Relatorio, list[dict]]:
    usar_cache = not getattr(args, "sem_cache", False)
    ttl_dias = int(getattr(args, "cache_ttl_dias", 30))
    escopo = str(getattr(args, "escopo_memoria", "global") or "global")

    paginas, cache_hit, fhash = _extrair_com_cache(
        caminho,
        usar_ocr=not args.sem_ocr,
        store=store,
        usar_cache=usar_cache,
        ttl_dias=ttl_dias,
        senha=mapa.senha,
    )
    texto, intervalos = montar_texto(paginas)
    relatorio = Relatorio(str(caminho), cache_hit=cache_hit, file_hash=fhash)
    relatorio.paginas_ocr = [p.numero for p in paginas if p.ocr]

    classes_auto = set() if args.sem_auto else set(args.classes_auto or CLASSES)
    ocorrencias = resolver_sobreposicoes(
        coletar(
            texto,
            entidades,
            ambiguos,
            classes_auto,
            intervalos,
            motor=motor,
            limiar_auto=getattr(args, "presidio_limiar_auto", None),
        )
    )

    pendentes = [o for o in ocorrencias if o.modo == "checkpoint" and not o.ambigua]
    grupos: dict[tuple[str, str], list[Ocorrencia]] = {}
    for oco in pendentes:
        grupos.setdefault((oco.classe, normalizar(oco.texto)), []).append(oco)

    revisao: list[dict] = []
    for (classe, chave), itens in sorted(grupos.items()):
        if (classe, chave) in decisoes:
            continue
        if store is not None and args.revisao is None:
            memorizada = store.buscar_decisao(classe, chave, escopo=escopo)
            if memorizada is not None:
                decisoes[(classe, chave)] = memorizada
                continue
        exemplo = itens[0]
        rotulo = f"{classe} «{exemplo.texto}» — {len(itens)} ocorrência(s) — {exemplo.rotulo}"
        if args.revisao is not None:
            revisao.append(
                {
                    "classe": classe,
                    "chave": chave,
                    "exemplo": exemplo.texto,
                    "ocorrencias": len(itens),
                    "motivo": exemplo.rotulo,
                    "score": round(exemplo.score, 2),
                    "motor": exemplo.motor,
                    "anonimizar": True,
                }
            )
            decisoes[(classe, chave)] = False  # sem decisão ainda: não aplica agora
        elif interativo():
            escolha = perguntar(f"  {rotulo} — anonimizar?")
            decisoes[(classe, chave)] = escolha
            if store is not None:
                store.salvar_decisao(classe, chave, escolha, escopo=escopo)
        else:
            aviso(f"sem terminal para o checkpoint; ignorado: {rotulo}")
            decisoes[(classe, chave)] = False

    ambiguas = [o for o in ocorrencias if o.ambigua]
    if ambiguas and interativo() and args.revisao is None:
        print(
            f"\n{len(ambiguas)} ocorrência(s) ambígua(s) em {caminho.name} "
            "(token compartilhado por mais de uma pessoa)."
        )
        if perguntar("Resolver agora, antes de gravar?"):
            for oco in ambiguas:
                linha, ctx = contexto(texto, oco.inicio, oco.fim)
                print(f"\n  linha {linha}: …{ctx}…")
                for i, cand in enumerate(oco.candidatas, start=1):
                    print(f"    {i}) {cand.valor}")
                print("    0) manter sem anonimizar")
                escolha = input("  escolha: ").strip()
                if escolha.isdigit() and 1 <= int(escolha) <= len(oco.candidatas):
                    oco.entidade = oco.candidatas[int(escolha) - 1]
                    oco.ambigua = False

    aplicadas: list[Ocorrencia] = []
    recusadas: list[Ocorrencia] = []
    for oco in ocorrencias:
        if oco.ambigua:
            linha, ctx = contexto(texto, oco.inicio, oco.fim)
            relatorio.ambiguas.append(f"linha {linha}: …{ctx}…")
            recusadas.append(oco)
            continue
        if oco.modo == "checkpoint" and not decisoes.get(
            (oco.classe, normalizar(oco.texto)), False
        ):
            recusadas.append(oco)
            continue
        aplicadas.append(oco)

    spans_aplicados: list[tuple[int, int, str]] = []
    for oco in sorted(aplicadas, key=lambda o: o.inicio):
        if oco.entidade is not None:
            chave, valor = oco.entidade.chave, oco.entidade.valor
        else:
            chave = re.sub(r"\D", "", oco.texto) if oco.classe in ("CPF", "CNPJ", "CEP") else normalizar(oco.texto)
            valor = oco.texto
        mascara = mapa.mascara(oco.classe, chave, valor)
        spans_aplicados.append((oco.inicio, oco.fim, mascara))
        relatorio.substituicoes[oco.classe] = relatorio.substituicoes.get(oco.classe, 0) + 1

    if motor is not None and hasattr(motor, "anonimizar_spans"):
        saida = motor.anonimizar_spans(texto, spans_aplicados)
    else:
        partes: list[str] = []
        cursor = 0
        for inicio_span, fim_span, mascara in spans_aplicados:
            partes.append(texto[cursor:inicio_span])
            partes.append(mascara)
            cursor = fim_span
        partes.append(texto[cursor:])
        saida = "".join(partes)

    permitidos = {normalizar(o.texto) for o in recusadas}
    for chave, ok in decisoes.items():
        if not ok:
            permitidos.add(chave[1])
    relatorio.recusados = sorted(permitidos)
    verificar(saida, entidades, permitidos, caminho)
    return saida, relatorio, revisao


def verificar(
    saida: str, entidades: list[Entidade], permitidos: set[str], caminho: Path
) -> None:
    """Relê a saída e aborta se algum termo original tiver sobrevivido."""
    sobreviventes: list[str] = []
    for ent in entidades:
        for var in ent.variantes:
            if var.modo != "auto":
                continue
            for m in var.regex.finditer(saida):
                if normalizar(m.group(0)) in permitidos:
                    continue
                sobreviventes.append(f"{ent.classe} «{m.group(0)}» ({var.rotulo})")
    if sobreviventes:
        erro(
            f"verificação final falhou em {caminho.name}; nada foi gravado:\n  - "
            + "\n  - ".join(sorted(set(sobreviventes)))
        )


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def erro(msg: str) -> "NoReturn":  # type: ignore[valid-type]
    print(f"erro: {msg}", file=sys.stderr)
    raise SystemExit(2)


def aviso(msg: str) -> None:
    print(f"aviso: {msg}", file=sys.stderr)


def coletar_arquivos(
    entradas: list[str], recursivo: bool, base: str | None = None
) -> list[Path]:
    """Caminho relativo é resolvido contra `base` (entrada_padrao) quando não existe."""
    arquivos: list[Path] = []
    for bruto in entradas:
        caminho = Path(bruto)
        if base and not caminho.is_absolute() and not caminho.exists():
            caminho = Path(base) / bruto
        if caminho.is_dir():
            padrao = "**/*" if recursivo else "*"
            arquivos += [
                p for p in sorted(caminho.glob(padrao))
                if p.is_file() and p.suffix.lower() in EXTENSOES and not p.name.endswith(SUFIXO_SAIDA)
            ]
        elif caminho.is_file():
            arquivos.append(caminho)
        else:
            erro(f"não encontrado: {bruto}")
    return arquivos


def _dentro_do_vault(destino: Path) -> bool:
    atual = destino.resolve()
    for pai in [atual, *atual.parents]:
        if (pai / ".obsidian").is_dir():
            return True
    return False


def cmd_anonimizar(args: argparse.Namespace) -> int:
    exigir_obrigatorias(args)
    arquivos = coletar_arquivos(args.entradas, args.recursivo, args.entrada_padrao)
    if not arquivos:
        erro("nenhum arquivo suportado nas entradas informadas")

    entidades = construir_entidades(args)
    if not entidades and args.sem_auto:
        erro("nada a anonimizar: informe termos ou habilite a detecção automática")
    ambiguos = marcar_ambiguidades(entidades)

    saida_dir = Path(args.saida)
    saida_dir.mkdir(parents=True, exist_ok=True)
    if _dentro_do_vault(saida_dir) and interativo():
        if not perguntar(
            f"a pasta de saída {saida_dir} está dentro de um vault do Obsidian "
            "(será sincronizada/versionada). Continuar?",
            padrao=False,
        ):
            return 1

    if args.mapa:
        caminho_mapa = Path(args.mapa)
        mapa = abrir_mapa(caminho_mapa) if caminho_mapa.exists() else criar_mapa(caminho_mapa)
    else:
        mapa = Mapa()

    banco_caminho = getattr(args, "banco", None)
    store = StorageDB(banco_caminho) if banco_caminho else None
    escopo_memoria = str(getattr(args, "escopo_memoria", "global") or "global")

    try:
        decisoes: dict[tuple[str, str], bool] = {}
        if args.aplicar_revisao:
            for item in json.loads(
                Path(args.aplicar_revisao).read_text(encoding="utf-8-sig")
            ):
                decisao = bool(item.get("anonimizar"))
                decisoes[(item["classe"], item["chave"])] = decisao
                if store is not None:
                    store.salvar_decisao(
                        item["classe"], item["chave"], decisao, escopo=escopo_memoria
                    )

        motor_nome = getattr(args, "motor", None) or "regex"
        if not args.sem_auto and motor_nome != "regex":
            try:
                motor = criar_motor(
                    motor_nome,
                    modelo_presidio=getattr(args, "presidio_modelo", None),
                    limiar_score=getattr(args, "presidio_limiar_score", 0.5),
                )
            except (RuntimeError, ValueError) as exc:
                erro(str(exc))
        else:
            motor = RegexEngine()

        revisao_total: list[dict] = []
        relatorios: list[Relatorio] = []
        resultados: list[tuple[Path, str]] = []

        for arquivo in arquivos:
            print(f"\n» {arquivo}")
            destino = saida_dir / (arquivo.stem + SUFIXO_SAIDA)
            if destino.exists() and not args.forcar:
                erro(f"{destino} já existe; use --forcar para sobrescrever")
            texto, relatorio, revisao = processar(
                arquivo,
                entidades,
                ambiguos,
                mapa,
                args,
                decisoes,
                motor=motor,
                store=store,
            )
            revisao_total += revisao
            relatorios.append(relatorio)
            resultados.append((destino, texto))

        if args.revisao is not None:
            Path(args.revisao).write_text(
                json.dumps(revisao_total, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(
                f"\nRevisão gravada em {args.revisao} ({len(revisao_total)} candidato(s)). "
                f"Edite o campo \"anonimizar\" e rode de novo com "
                f"--aplicar-revisao {args.revisao}."
            )

        for destino, texto in resultados:
            destino.write_text(texto, encoding="utf-8")

        mapa.gravar()
        if mapa.caminho:
            print(f"\nMapa reverso cifrado gravado em {mapa.caminho} — arquivo SIGILOSO.")

        if store is not None:
            store.registrar_execucao(
                motor=motor_nome,
                versao_sigillum=__version__,
                escopo=escopo_memoria,
                arquivos=[
                    {
                        "file_hash": rel.file_hash,
                        "arquivo_nome": Path(rel.arquivo).name,
                        "substituicoes": rel.substituicoes,
                        "paginas_ocr": rel.paginas_ocr,
                        "cache_hit": rel.cache_hit,
                    }
                    for rel in relatorios
                ],
            )
    finally:
        if store is not None:
            store.fechar()

    print("\n=== Relatório ===")
    for rel in relatorios:
        total = sum(rel.substituicoes.values())
        classes = ", ".join(f"{c}={n}" for c, n in sorted(rel.substituicoes.items()))
        nota_cache = " [cache]" if rel.cache_hit else ""
        print(
            f"\n{rel.arquivo}: {total} substituição(ões) "
            f"{('(' + classes + ')') if classes else ''}{nota_cache}"
        )
        if rel.paginas_ocr:
            print(f"  páginas OCRizadas: {', '.join(map(str, rel.paginas_ocr))}")
        for amb in rel.ambiguas:
            print(f"  ambígua, mantida intacta — {amb}")
    return 0


def cmd_limpar_cache(args: argparse.Namespace) -> int:
    caminho = Path(args.banco)
    if not caminho.exists():
        erro(f"banco SQLite não encontrado: {caminho}")
    with StorageDB(caminho) as store:
        removidas = store.limpar_cache(ttl_dias=args.ttl_dias, tudo=args.tudo)
    print(f"Cache limpo em {caminho}: {removidas} entrada(s) removida(s).")
    return 0


def cmd_historico(args: argparse.Namespace) -> int:
    caminho = Path(args.banco)
    if not caminho.exists():
        erro(f"banco SQLite não encontrado: {caminho}")
    with StorageDB(caminho) as store:
        registros = store.listar_historico(limite=args.limite)
    if not registros:
        print("Nenhuma execução registrada no histórico.")
        return 0
    for reg in registros:
        quando = datetime.fromtimestamp(reg.criado_em).strftime("%Y-%m-%d %H:%M:%S")
        print(
            f"#{reg.run_id}\t{quando}\tmotor={reg.motor}\tv={reg.versao_sigillum}\t"
            f"arquivos={reg.total_arquivos}\tsubstituicoes={reg.total_substituicoes}\t"
            f"cache_hits={reg.cache_hits}"
        )
    return 0


def cmd_gui(_args: argparse.Namespace) -> int:
    try:
        from sigillum.gui import executar_gui
    except ImportError:
        erro("PySide6 não instalado — instale com: pip install PySide6")
    return executar_gui()


def cmd_abrir_mapa(args: argparse.Namespace) -> int:
    caminho = Path(args.arquivo)
    if not caminho.exists():
        erro(f"não encontrado: {caminho}")
    mapa = abrir_mapa(caminho)
    for (classe, _), mascara in sorted(mapa.mascaras.items(), key=lambda kv: kv[1]):
        print(f"{mascara}\t{classe}\t{mapa.valores[mascara]}")
    return 0


def cmd_reverter(args: argparse.Namespace) -> int:
    origem = Path(args.arquivo)
    if not origem.is_file():
        erro(f"arquivo não encontrado: {origem}")
    sufixo = origem.suffix.lower()
    if sufixo not in (".txt", ".md", ".docx"):
        erro(f"formato não suportado para reversão: {sufixo} (aceitos: .txt, .md, .docx)")

    caminho_mapa = Path(args.mapa)
    if not caminho_mapa.exists():
        erro(f"mapa não encontrado: {caminho_mapa}")

    saida_dir = Path(args.saida)
    saida_dir.mkdir(parents=True, exist_ok=True)
    destino = saida_dir / f"{origem.stem}.revertido{sufixo}"
    if destino.exists() and not args.forcar:
        erro(f"{destino} já existe; use --forcar para sobrescrever")

    classes_reverter: set[str] | None = None
    if args.classes:
        classes_reverter = {c.strip().upper() for c in args.classes if c.strip()}
        desconhecidas = classes_reverter - set(CLASSES)
        if desconhecidas:
            erro(f"classe(s) desconhecida(s) em --classes: {', '.join(sorted(desconhecidas))}")

    mapa = abrir_mapa(caminho_mapa)

    if sufixo == ".docx":
        try:
            res = reverter_docx(
                origem,
                destino,
                mapa.valores,
                modo=args.modo,
                classes_reverter=classes_reverter,
            )
        except RuntimeError as exc:
            erro(str(exc))
    else:
        paginas = extrair_txt(origem)
        res = reverter_texto(
            paginas[0].texto,
            mapa.valores,
            modo=args.modo,
            classes_reverter=classes_reverter,
        )
        destino.write_text(res.texto, encoding="utf-8")

    total = sum(res.substituicoes.values())
    classes_fmt = ", ".join(f"{c}={n}" for c, n in sorted(res.substituicoes.items()))
    print(
        f"Documento revertido ({args.modo}) gravado em {destino}: "
        f"{total} substituição(ões) {('(' + classes_fmt + ')') if classes_fmt else ''}"
    )
    if res.mantidos:
        print(f"  mantidos mascarados: {', '.join(res.mantidos)}")
    if res.desconhecidos:
        aviso(
            "placeholders não encontrados no mapa (mantidos intactos): "
            + ", ".join(res.desconhecidos)
        )
    return 0


def localizar_config(args: argparse.Namespace) -> Path | None:
    if getattr(args, "sem_config", False):
        return None
    if args.config:
        caminho = Path(args.config)
        if not caminho.exists():
            erro(f"configuração não encontrada: {caminho}")
        return caminho
    for candidato in (Path.cwd() / NOME_CONFIG, Path(__file__).resolve().parent / NOME_CONFIG):
        if candidato.exists():
            return candidato
    return None


def carregar_config(args: argparse.Namespace) -> dict:
    caminho = localizar_config(args)
    if caminho is None:
        return {}
    try:
        # utf-8-sig: o Bloco de Notas grava BOM, e isso quebraria o parser
        dados = json.loads(caminho.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        erro(f"configuração inválida em {caminho}: {exc}")
    if not isinstance(dados, dict):
        erro(f"a configuração {caminho} deve ser um objeto JSON")
    for chave, valor in dados.items():
        if chave not in CHAVES_CONFIG:
            erro(
                f"chave desconhecida na configuração {caminho}: {chave!r} "
                f"(aceitas: {', '.join(sorted(CHAVES_CONFIG))})"
            )
        if not isinstance(valor, CHAVES_CONFIG[chave]) or isinstance(valor, bool) != (
            CHAVES_CONFIG[chave] is bool
        ):
            esperado = CHAVES_CONFIG[chave]
            nome = esperado.__name__ if isinstance(esperado, type) else "número"
            erro(f"em {caminho}, {chave!r} deveria ser do tipo {nome}")
    for classe in dados.get("classes_auto", []):
        if classe not in CLASSES:
            erro(f"classe desconhecida em classes_auto: {classe!r}")
    for opcao in dados.get("obrigatorias", []):
        if opcao not in EXIGIVEIS:
            erro(
                f"opção desconhecida em obrigatorias: {opcao!r} "
                f"(aceitas: {', '.join(sorted(EXIGIVEIS))})"
            )
    if dados.get("motor") and dados["motor"] not in MOTORES_DISPONIVEIS:
        erro(
            f"motor desconhecido na configuração {caminho}: {dados['motor']!r} "
            f"(aceitos: {', '.join(MOTORES_DISPONIVEIS)})"
        )
    for limiar_chave in ("presidio_limiar_score", "presidio_limiar_auto"):
        if limiar_chave in dados and not (0.0 <= float(dados[limiar_chave]) <= 1.0):
            erro(f"em {caminho}, {limiar_chave!r} deve estar entre 0 e 1")
    dados["_arquivo"] = str(caminho)
    return dados


def aplicar_config(args: argparse.Namespace, cfg: dict) -> None:
    """A linha de comando sempre vence; a configuração só preenche o que faltou."""
    global MIN_CHARS_PAGINA, LIMIAR_FUZZY, OCR_IDIOMA, SUFIXO_SAIDA

    def texto(chave: str) -> str | None:
        # string vazia na configuração significa "não definido"
        valor = cfg.get(chave)
        return valor or None

    args.config_usada = cfg.get("_arquivo")
    args.entrada_padrao = texto("entrada_padrao")
    args.obrigatorias = list(cfg.get("obrigatorias", []))
    args.classes_auto = cfg.get("classes_auto") or None

    if args.saida is None:
        args.saida = texto("saida_padrao")
    if args.mapa is None:
        args.mapa = texto("mapa_padrao")
    if getattr(args, "motor", None) is None:
        args.motor = texto("motor") or "regex"
    if getattr(args, "presidio_modelo", None) is None:
        args.presidio_modelo = texto("presidio_modelo") or "auto"
    if getattr(args, "presidio_limiar_score", None) is None:
        args.presidio_limiar_score = float(cfg.get("presidio_limiar_score", 0.5))
    if getattr(args, "presidio_limiar_auto", None) is None and "presidio_limiar_auto" in cfg:
        args.presidio_limiar_auto = float(cfg["presidio_limiar_auto"])
    if getattr(args, "banco", None) is None:
        args.banco = texto("banco_sqlite")
    if getattr(args, "cache_ttl_dias", None) is None:
        args.cache_ttl_dias = int(cfg.get("cache_ttl_dias", 30))
    if getattr(args, "escopo_memoria", None) is None:
        args.escopo_memoria = texto("escopo_memoria") or "global"
    for flag in ("recursivo", "forcar", "sem_auto", "sem_ocr", "sem_cache"):
        if getattr(args, flag) is None:
            setattr(args, flag, bool(cfg.get(flag, False)))

    MIN_CHARS_PAGINA = int(cfg.get("min_chars_pagina", MIN_CHARS_PAGINA))
    LIMIAR_FUZZY = float(cfg.get("limiar_fuzzy", LIMIAR_FUZZY))
    OCR_IDIOMA = cfg.get("ocr_idioma", OCR_IDIOMA)
    SUFIXO_SAIDA = cfg.get("sufixo_saida", SUFIXO_SAIDA)
    if cfg.get("tesseract_cmd"):
        os.environ["TESSERACT_CMD"] = cfg["tesseract_cmd"]


def exigir_obrigatorias(args: argparse.Namespace) -> None:
    if args.saida is None:
        erro("informe --saida (ou defina saida_padrao no arquivo de configuração)")
    faltando = [
        opcao
        for opcao in args.obrigatorias
        if not getattr(args, opcao.replace("-", "_"), None)
    ]
    if faltando:
        erro(
            "exigido pela configuração "
            f"{args.config_usada}: {', '.join('--' + f for f in sorted(faltando))}"
        )


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="anonimiza",
        description="Anonimiza dados pessoais em documentos judiciais (.txt/.md/.docx/.pdf → .txt).",
    )
    sub = parser.add_subparsers(dest="comando", required=True)

    a = sub.add_parser("anonimizar", help="anonimiza um ou mais documentos")
    a.add_argument("entradas", nargs="+", help="arquivos e/ou pastas")
    a.add_argument("--saida", help="pasta de destino (padrão: saida_padrao do config)")
    a.add_argument("--recursivo", action="store_true", default=None, help="varre subpastas")
    a.add_argument("--forcar", action="store_true", default=None, help="sobrescreve saídas existentes")
    a.add_argument("--nome", action="append", default=[], metavar="NOME COMPLETO")
    a.add_argument("--cpf", action="append", default=[])
    a.add_argument("--cnpj", action="append", default=[])
    a.add_argument("--rg", action="append", default=[])
    a.add_argument("--endereco", action="append", default=[])
    a.add_argument(
        "--termo",
        action="append",
        default=[],
        metavar="[CLASSE:]TEXTO",
        help="termo literal; prefixe com uma classe (ex.: EMAIL:x@y.com)",
    )
    a.add_argument("--mapa", help="arquivo .enc do mapa reverso (cifrado por senha)")
    a.add_argument("--sem-auto", action="store_true", default=None, help="desliga a detecção de padrões")
    a.add_argument("--sem-ocr", action="store_true", default=None, help="não faz OCR de PDF escaneado")
    a.add_argument("--config", metavar="ARQUIVO.json", help=f"configuração (padrão: {NOME_CONFIG})")
    a.add_argument("--sem-config", action="store_true", help="ignora qualquer arquivo de configuração")
    a.add_argument("--revisao", metavar="ARQUIVO.json", help="grava os candidatos em vez de perguntar")
    a.add_argument("--aplicar-revisao", metavar="ARQUIVO.json", help="aplica decisões de um arquivo de revisão")
    a.add_argument(
        "--motor",
        choices=MOTORES_DISPONIVEIS,
        default=None,
        help="motor de detecção automática: regex (padrão), presidio ou hibrido",
    )
    a.add_argument(
        "--presidio-modelo",
        default=None,
        metavar="MODELO",
        help="modelo spaCy PT para o Presidio (padrão: auto → pt_core_news_lg/md/sm)",
    )
    a.add_argument(
        "--presidio-limiar-score",
        type=float,
        default=None,
        metavar="0..1",
        help="score mínimo do Presidio para propor detecção (padrão: 0.5)",
    )
    a.add_argument(
        "--presidio-limiar-auto",
        type=float,
        default=None,
        metavar="0..1",
        help="score mínimo do Presidio para anonimizar automaticamente sem checkpoint",
    )
    a.add_argument(
        "--banco",
        default=None,
        metavar="ARQUIVO.sqlite3",
        help="banco SQLite para cache de extração/OCR, memória de decisões e auditoria",
    )
    a.add_argument(
        "--sem-cache",
        action="store_true",
        default=None,
        help="ignora o cache de extração/OCR nesta execução",
    )
    a.add_argument(
        "--cache-ttl-dias",
        type=int,
        default=None,
        metavar="DIAS",
        help="validade do cache de extração/OCR em dias (padrão: 30; 0 = sem expiração)",
    )
    a.add_argument(
        "--escopo-memoria",
        default=None,
        metavar="ESCOPO",
        help="namespace da memória de decisões (padrão: global)",
    )
    a.set_defaults(func=cmd_anonimizar)

    m = sub.add_parser("abrir-mapa", help="exibe o conteúdo de um mapa cifrado")
    m.add_argument("arquivo")
    m.set_defaults(func=cmd_abrir_mapa)

    rv = sub.add_parser(
        "reverter",
        help="reverte placeholders [CLASSE_N] apenas em um documento derivado (ex.: minuta)",
    )
    rv.add_argument("arquivo", help="documento derivado (.txt, .md ou .docx)")
    rv.add_argument("--mapa", required=True, metavar="ARQUIVO.enc", help="mapa reverso cifrado")
    rv.add_argument("--saida", required=True, metavar="PASTA", help="pasta de destino")
    rv.add_argument(
        "--modo",
        choices=MODOS_REVERSAO,
        default="completo",
        help="completo (restaura dados originais) ou iniciais (ex.: J.M.S. para NOME)",
    )
    rv.add_argument(
        "--classes",
        nargs="+",
        metavar="CLASSE",
        help="restringe (em completo) ou adiciona (em iniciais) classes a reverter",
    )
    rv.add_argument("--forcar", action="store_true", help="sobrescreve saída existente")
    rv.set_defaults(func=cmd_reverter)

    lc = sub.add_parser("limpar-cache", help="remove entradas expiradas ou todas do cache SQLite")
    lc.add_argument("--banco", required=True, metavar="ARQUIVO.sqlite3")
    lc.add_argument("--ttl-dias", type=int, default=30, metavar="DIAS")
    lc.add_argument("--tudo", action="store_true", help="remove todas as entradas do cache")
    lc.set_defaults(func=cmd_limpar_cache)

    hi = sub.add_parser("historico", help="exibe histórico de execuções registradas no SQLite")
    hi.add_argument("--banco", required=True, metavar="ARQUIVO.sqlite3")
    hi.add_argument("--limite", type=int, default=20)
    hi.set_defaults(func=cmd_historico)

    g = sub.add_parser("gui", help="abre a interface gráfica desktop (PySide6)")
    g.set_defaults(func=cmd_gui)
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in (
        "anonimizar",
        "abrir-mapa",
        "reverter",
        "limpar-cache",
        "historico",
        "gui",
        "-h",
        "--help",
    ):
        argv.insert(0, "anonimizar")  # subcomando implícito
    args = construir_parser().parse_args(argv)
    if args.comando == "anonimizar":
        aplicar_config(args, carregar_config(args))
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
