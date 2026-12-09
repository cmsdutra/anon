# Análise da Situação Atual do Projeto (`sigillum`)

> **Data da análise:** 2026-12-09  
> **Branch de trabalho:** `develop` (criada a partir de `main` no commit `dc80365`)  
> **Repositório:** `cmsdutra/sigillum`

---

## 1. Visão Geral e Propósito

O **sigillum** (anteriormente `anon` e `Anonimizador`) é uma ferramenta CLI local para anonimização de dados pessoais em documentos judiciais brasileiros (petições, decisões e peças processuais), operando **100% offline e sem envio de dados a agentes externos de IA**.

### Capacidades atuais
- **Formatos de entrada:** `.txt`, `.md`, `.docx` (`python-docx`) e `.pdf` nativo ou escaneado (`PyMuPDF` + `pytesseract`/Tesseract OCR).
- **Formato de saída:** texto plano (`.sigillum.txt`, configurável via `sufixo_saida`).
- **Estratégias de anonimização:**
  - Entidades fornecidas explicitamente via CLI (`--nome`, `--cpf`, `--cnpj`, `--rg`, `--endereco`, `--termo`).
  - Geração de variantes de nomes (nome completo, abreviação por iniciais, primeiro + último nome, ignorando preposições; tokens isolados nunca são anonimizados automaticamente).
  - Detecção de ambiguidades quando duas ou mais pessoas compartilham o mesmo token (ex.: sobrenome comum), com resolução interativa no terminal.
  - Detecção automática baseada em expressões regulares (`CPF`, `CNPJ`, `CEP`, `EMAIL`, `TELEFONE`, `OAB`, `RG`) com exclusão explícita de números de processo CNJ e IDs de documento/movimento do PJe.
  - Casamento aproximado (*fuzzy matching* via `rapidfuzz` com fallback em `difflib`) restrito exclusivamente a trechos vindos de OCR.
- **Fluxo de revisão:** modo interativo no terminal ou modo em lote (`--revisao` / `--aplicar-revisao` via JSON).
- **Segurança e consistência:**
  - Verificação pós-anonimização (`verificar()`) que aborta a gravação caso algum termo/variante automática sobreviva no texto de saída.
  - Mapa reverso cifrado (`Scrypt + AES-GCM`) que preserva a correspondência `[CLASSE_N] ↔ valor original` entre execuções.
  - Aviso interativo ao gravar dentro de um vault do Obsidian.

---

## 2. Diagnóstico Técnico da Arquitetura Atual

### 2.1 Estrutura de arquivos
Atualmente o repositório possui uma estrutura mínima:

```text
sigillum/
├── anonimiza.py          # Script monolítico (1.173 linhas)
├── anonimiza.json        # Configuração padrão com caminhos estilo Windows
├── requirements.txt      # Dependências soltas sem pinagem exata
├── README.md             # Documentação (ainda cita URL antiga Anonimizador.git)
└── tests/
    └── test_anonimiza.py # Suíte de testes sintéticos (446 linhas)
```

### 2.2 Pontos fortes
1. **Regras de domínio jurídico bem cuidadas:** proteção de números CNJ, IDs do PJe, tratamento de abreviações de logradouros e nomes com preposições.
2. **Segurança por padrão:** não sobrescreve arquivos sem `--forcar`, exige confirmação de candidatos detectados automaticamente, valida sobrevivência de termos antes de gravar e cifra o mapa reverso com `Scrypt + AES-GCM`.
3. **Configuração estrita:** `anonimiza.json` valida tipos, chaves desconhecidas e suporte a BOM UTF-8 (Bloco de Notas).
4. **Testes sintéticos bem estruturados:** nenhum dado real no repositório; documentos `.txt`, `.docx`, `.pdf` e PDF rasterizado são gerados em tempo de teste.

### 2.3 Fragilidades, débitos técnicos e gargalos identificados

| Categoria | Problema observado | Impacto |
| --- | --- | --- |
| **Monolito acoplado** | `anonimiza.py` concentra CLI, config, extração, OCR, regex, criptografia, revisão interativa e relatório em um único arquivo de 1.173 linhas. | Dificulta integrar Presidio, SQLite e GUI sem regressões. |
| **I/O acoplado ao núcleo** | Funções de domínio (`processar`, `decifrar`, `extrair`, `verificar`) chamam `input()`, `getpass.getpass()`, `print()` e `SystemExit(2)` diretamente. | Impede reutilização limpa do motor por uma interface gráfica ou API. |
| **Estado global mutável** | `aplicar_config()` altera variáveis globais de módulo (`MIN_CHARS_PAGINA`, `LIMIAR_FUZZY`, `OCR_IDIOMA`, `SUFIXO_SAIDA`) e `os.environ["TESSERACT_CMD"]`. | Quebra isolamento entre execuções concorrentes ou sessões em GUI. |
| **Bug de isolamento nos testes** | `anonimiza.json` na raiz define `"mapa_padrao": "\\maps\\default-map.enc"` e caminhos Windows (`.\inbox\`). Ao rodar `pytest` na raiz, testes sem `--sem-config` carregam esse arquivo e travam esperando senha via `getpass`. | Suíte de testes trava em execução padrão. |
| **Detecção limitada a regex** | Nomes próprios, empresas, locais e endereços não informados via CLI nunca são detectados automaticamente; CPFs/CNPJs não têm validação de dígitos verificadores (módulo 11). | Alto esforço manual para listar partes/terceiros e maior risco de falsos positivos/negativos. |
| **Ausência de cache e memória persistente** | OCR (300 DPI) e extração de PDF são refeitos a cada execução (inclusive entre `--revisao` e `--aplicar-revisao`). O mapa reverso é um único blob JSON reescrito integralmente. | Lentidão em lotes grandes, falta de histórico/auditoria, ausência de listas persistentes (allowlist/denylist) e sem transações seguras. |
| **Versionamento inexistente** | Sem `pyproject.toml`, sem `__version__`, sem tags SemVer, sem `.gitignore`, sem CI e `README.md` ainda aponta para `Anonimizador.git`. | Dificulta empacotamento, releases e rastreabilidade de mudanças. |

---

## 3. Avaliação: Python Integral é a Escolha Mais Adequada?

A evolução proposta envolve quatro pilares:
1. **Extração de documentos e OCR** (PDF, DOCX, Tesseract);
2. **Motor de detecção de PII com Microsoft Presidio** (NLP/NER + reconhecedores customizados para português jurídico);
3. **Cache e memória local com SQLite**;
4. **Interface Gráfica (GUI)** para revisão visual e operação sem terminal.

### 3.1 Análise por camada

- **Motor de anonimização (Presidio + NLP):**  
  O **Microsoft Presidio** (`presidio-analyzer` e `presidio-anonymizer`) é nativamente escrito em **Python** e depende de motores de NLP do ecossistema Python (`spaCy`, `transformers`/ONNX). O processamento pesado (PyMuPDF, Tesseract, spaCy/Cython, `cryptography`/OpenSSL, `rapidfuzz`/C++) já executa em código nativo compilado (C/C++/Rust) sob a camada Python. Adotar outra linguagem (Rust, Go, C#) obrigaria a manter um serviço Python paralelo apenas para o Presidio ou reescrever todo o ecossistema de NER em português.
- **Cache e memória (SQLite):**  
  A biblioteca padrão `sqlite3` (em C) atende perfeitamente cargas locais de estação de trabalho, com suporte a transações ACID, WAL e, se necessário, criptografia transparente via **SQLCipher** (`sqlcipher3`) ou cifragem por registro com `AES-GCM` (já presente no projeto via `cryptography`).
- **Interface Gráfica (GUI) — único ponto com trade-offs reais:**
  - **Opção 1 — 100% Python com PySide6 (Qt6) [Recomendada para app desktop nativo]:**  
    Interface nativa multiplataforma (Windows/Linux/macOS), renderização rápida em C++, excelente suporte a tabelas de revisão, destaque visual de texto (*syntax/entity highlighting*), drag-and-drop e workers em segundo plano (`QThreadPool`) para não travar a tela durante OCR e inferência do Presidio. Mantém **uma única linguagem**, sem IPC ou servidor HTTP local.
  - **Opção 2 — 100% Python com UI Web Local (`NiceGUI` ou `FastAPI` + `pywebview`):**  
    Desenvolvimento muito ágil e destaque rico de entidades usando HTML/CSS, rodando em `127.0.0.1` (offline). Boa alternativa se a prioridade for rapidez de prototipação visual.
  - **Opção 3 — Híbrido (Backend Python + Frontend TypeScript/React em Tauri ou Electron):**  
    Melhor acabamento visual para anotadores complexos, porém dobra a complexidade (duas linguagens, comunicação IPC/HTTP, gerenciamento de processo filho Python e empacotamento bem mais trabalhoso).

### 3.2 Veredito

> **Sim — o uso integral de Python é a escolha mais adequada e pragmática para o projeto.**

**Condições arquiteturais recomendadas para que Python integral escale bem:**
1. **Modularizar o código** separando claramente o núcleo (`src/sigillum/core/`), persistência (`src/sigillum/storage/`), motores de detecção (`src/sigillum/engines/`), CLI (`src/sigillum/cli/`) e GUI (`src/sigillum/gui/`).
2. **Eliminar I/O direto e estado global do núcleo**, usando objetos de configuração imutáveis, exceções tipadas e callbacks/eventos de progresso.
3. **Executar OCR e Presidio fora da thread da UI** (`concurrent.futures` / `QThreadPool`) e usar cache SQLite por hash de documento/página para evitar retrabalho.
4. **Adotar empacotamento moderno** (`pyproject.toml`, `src/` layout, versionamento SemVer a partir de `0.1.0` / `0.2.0` e distribuição via PyInstaller/Nuitka quando a GUI estiver estável).

---

## 4. Roadmap Inicial e Estratégia de Versionamento

### 4.1 Convenção de branches e versões
- **`main`**: versão estável pronta para uso/release (tags `vX.Y.Z` seguindo [SemVer](https://semver.org/)).
- **`develop`**: branch de integração da evolução do programa (iniciada agora).
- **`feat/<nome>` / `fix/<nome>`**: branches curtas criadas a partir de `develop` vinculadas às issues.

### 4.2 Sequência sugerida de entregas
1. **Fundação (`v0.2.0`)**: refatoração modular (`src/sigillum`), `pyproject.toml`, correção do isolamento de testes com `anonimiza.json`, `.gitignore` e atualização do `README.md`.
2. **Motor Presidio (Issue #1)**: integração do `presidio-analyzer`/`presidio-anonymizer` com suporte a português (`pt_core_news_lg`) e reconhecedores brasileiros customizados (CPF/CNPJ com dígito verificador, OAB, RG, exclusão CNJ/PJe), preservando o motor atual como fallback/complemento.
3. **Cache e Memória em SQLite (Issue #2)**: banco SQLite local para cache de extração/OCR por hash SHA-256, memória persistente de decisões/revisões, listas de termos (allowlist/denylist) e evolução do mapa reverso cifrado.
4. **Interface Gráfica (Issue #3)**: aplicação desktop em Python (`PySide6` ou `pywebview`) com seleção de arquivos/pastas, barra de progresso assíncrona, painel visual de revisão de entidades detectadas e gerenciamento seguro do mapa reverso.
