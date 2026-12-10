# Changelog

Todas as mudanças notáveis deste projeto são documentadas neste arquivo, seguindo [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Adicionado
- Ícone oficial do aplicativo (`anon/assets/icon.png` 512×512 transparente e `anon/assets/icon.ico` multi-resolução para Windows), integrado à janela e à barra de tarefas da interface gráfica PySide6.

### Alterado
- Pacote Python renomeado de `anon` para `sigillum` (`import sigillum`, `python -m sigillum.gui`). Os comandos instalados passam a ser `sigillum` e `sigillum-gui` (antes `anon` e `anon-gui`), e o nome de distribuição em `pyproject.toml` passa a ser `sigillum`. O sufixo padrão de saída passa de `.anon.txt` para `.sigillum.txt`, os cabeçalhos dos arquivos cifrados passam de `ANONMAP1`/`ANONCAC1` para `SIGLMAP1`/`SIGLCAC1` e a coluna `versao_anon` do SQLite passa a se chamar `versao_sigillum`. **Incompatível** com mapas `.enc` e bancos SQLite gerados por versões anteriores.

### Documentação
- Repositório renomeado de `cmsdutra/anon` para `cmsdutra/sigillum`; URL de clone e documentação atualizadas.
- Documentados os requisitos de sistema da interface gráfica (`PySide6`) em `README.md`, incluindo `libxcb-cursor0` (Debian/Ubuntu X11), `xcb-util-cursor` (Fedora X11) e funcionamento nativo no Windows e macOS.

## [0.2.0] - 2026-12-09

### Adicionado
- **Motor Microsoft Presidio offline (#1):** integração de `presidio-analyzer` e `presidio-anonymizer` com suporte a português (`pt_core_news_lg`/`md`/`sm`), reconhecedores jurídicos brasileiros customizados (CPF e CNPJ com validação módulo 11, OAB, RG, CEP, telefone, e-mail), exclusão contextual de números CNJ e IDs do PJe, e modos `--motor regex|presidio|hibrido` com controle de limiar de score (`--presidio-limiar-score`, `--presidio-limiar-auto`).
- **Cache e memória persistente em SQLite (#2):** camada `StorageDB` (modo WAL, migrações versionadas) com cache de extração/OCR indexado por SHA-256 (com compressão `zlib`, TTL e cifragem `AES-GCM` quando há senha), memória de decisões por escopo via hash SHA-256 (sem PII em claro), histórico de auditoria (`historico`) e limpeza de cache (`limpar-cache`).
- **Reversão seletiva de documentos derivados (#4):** subcomando `reverter` e módulo `anon.reverter` para restaurar placeholders `[CLASSE_N]` apenas em minutas (`.txt`, `.md` e `.docx` preservando formatação), em passagem única, com modo `completo` e modo `iniciais` (anonimização fraca em nível processual, ex.: `João Marcelo Silva` → `J.M.S.`).
- **Interface Gráfica Desktop em PySide6 (#3):** aplicação 100% offline (`anonimiza.py gui` / `python -m anon.gui`) com:
  - Aba **Texto Rápido (PJe)** para colar textos/minutas, revisar entidades com destaque colorido, anonimizar ou reverter (`completo` / `iniciais`) e copiar a saída em um clique para o editor do PJe;
  - Aba **Lote de Arquivos** com drag-and-drop, barra de progresso assíncrona (`QThreadPool`) e integração com SQLite;
  - Aba **Entidades & Mapa** para gestão de entidades explícitas, abertura/criação de mapas `.enc` com senha mascarada e reversão de arquivos `.docx`/`.txt`.
- **Empacotamento e documentação:** `pyproject.toml`, `docs/analise-projeto.md` e suíte expandida para 57 testes automatizados.

### Corrigido
- Isolamento da suíte de testes (`tests/test_anonimiza.py`) para não carregar `anonimiza.json` da raiz implicitamente durante execuções do `pytest`.
- URL do repositório atualizada em `README.md` (`cmsdutra/anon`).
