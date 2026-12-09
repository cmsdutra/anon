# sigillum — Anonimizador de documentos judiciais

Anonimiza dados pessoais em petições, decisões e demais documentos, por linha de
comando, **sem passar por agente de IA**. Lê `.txt`, `.md`, `.docx` e PDF (nativo
ou escaneado, via OCR) e grava sempre `.txt`.

## Instalação

Clone o repositório:

```bash
git clone https://github.com/cmsdutra/sigillum.git
cd sigillum
```

Instale as dependências:

```bash
py -3 -m pip install -r requirements.txt      # Windows
python3 -m pip install -r requirements.txt    # Linux
```

Dependência de sistema para o OCR (Tesseract, com o idioma português):

- **Windows:** `winget install UB-Mannheim.TesseractOCR`
- **Debian/Ubuntu:** `sudo apt install tesseract-ocr tesseract-ocr-por`
- **Fedora:** `sudo dnf install tesseract tesseract-langpack-por`
- **macOS:** `brew install tesseract tesseract-lang`

O script localiza o binário sozinho; se estiver em caminho incomum, aponte com a
variável de ambiente `TESSERACT_CMD`. Sem Tesseract, tudo funciona menos o OCR.

## Uso

```bash
py -3 anonimiza.py peticao.pdf \
    --saida C:\anonimizados \
    --nome "João Carlos da Silva Souza" \
    --nome "Maria Aparecida Souza" \
    --cpf 123.456.789-00 \
    --endereco "Rua das Flores, 100, apto 5" \
    --mapa C:\anonimizados\mapa.enc
```

Lote com pasta e subpastas:

```bash
py -3 anonimiza.py C:\processos\0001234 --recursivo --saida C:\anonimizados --nome "..."
```

Saída: `<nome-original>.sigillum.txt` na pasta de `--saida`. Nunca sobrescreve sem
`--forcar`.

### Opções

| Opção | Efeito |
| --- | --- |
| `--nome`, `--cpf`, `--cnpj`, `--rg`, `--endereco` | termos a anonimizar (repetível) |
| `--termo "[CLASSE:]texto"` | termo literal qualquer; classe opcional (ex.: `EMAIL:x@y.com`) |
| `--mapa arquivo.enc` | grava/reusa o mapa reverso cifrado |
| `--recursivo`, `--forcar` | varredura de subpastas; sobrescrita |
| `--sem-auto` | desliga a detecção de padrões estruturados |
| `--sem-ocr` | não faz OCR de PDF sem camada de texto |
| `--revisao r.json` | em vez de perguntar, grava os candidatos para revisão |
| `--aplicar-revisao r.json` | aplica as decisões do arquivo revisado |
| `--motor {regex,presidio,hibrido}` | motor de detecção automática (`regex` padrão, `presidio` ou `hibrido`) |
| `--presidio-modelo MODELO` | modelo spaCy PT para o Presidio (`auto` → `pt_core_news_lg`/`md`/`sm`) |
| `--presidio-limiar-score 0..1` | score mínimo do Presidio para propor candidato (padrão `0.5`) |
| `--presidio-limiar-auto 0..1` | score mínimo do Presidio para anonimizar automaticamente sem checkpoint |
| `--banco arquivo.sqlite3` | ativa cache de extração/OCR, memória de decisões e auditoria em SQLite |
| `--sem-cache` | ignora o cache de extração/OCR nesta execução |
| `--cache-ttl-dias N` | validade do cache em dias (padrão `30`; `0` = sem expiração) |
| `--escopo-memoria NOME` | namespace para isolar a memória de decisões (padrão `global`) |
| `--config c.json` | usa esta configuração em vez da procurada automaticamente |
| `--sem-config` | ignora qualquer arquivo de configuração |

## Arquivo de configuração

O script procura `anonimiza.json` **na pasta atual** e, não achando, **ao lado do
script**. `--config` aponta outro arquivo; `--sem-config` desliga a busca. A linha
de comando sempre vence: a configuração só preenche o que você não digitou.

```json
{
  "entrada_padrao": "C:\\Processos",
  "saida_padrao": "C:\\Anonimizados",
  "mapa_padrao": "C:\\Anonimizados\\mapa.enc",
  "obrigatorias": ["saida", "mapa"],
  "recursivo": true,
  "classes_auto": ["CPF", "CNPJ", "EMAIL"],
  "sufixo_saida": ".sigillum.txt"
}
```

| Chave | Tipo | Efeito |
| --- | --- | --- |
| `entrada_padrao` | texto | base para resolver caminhos de entrada relativos que não existam na pasta atual |
| `saida_padrao` | texto | pasta de destino quando `--saida` não é informado |
| `mapa_padrao` | texto | mapa reverso usado quando `--mapa` não é informado |
| `obrigatorias` | lista | opções sem as quais o script se recusa a rodar: `saida`, `mapa`, `nome`, `cpf`, `cnpj`, `rg`, `endereco`, `termo` |
| `recursivo`, `forcar`, `sem_auto`, `sem_ocr` | booleano | valor padrão dessas flags |
| `classes_auto` | lista | restringe quais classes entram na detecção automática |
| `limiar_fuzzy` | número | similaridade mínima (0–100) do casamento aproximado em OCR |
| `min_chars_pagina` | inteiro | abaixo disso, a página de PDF é considerada sem texto e vai ao OCR |
| `ocr_idioma` | texto | idioma passado ao Tesseract (padrão `por`) |
| `tesseract_cmd` | texto | caminho do binário do Tesseract, se estiver em local incomum |
| `sufixo_saida` | texto | sufixo do arquivo gerado (padrão `.sigillum.txt`) |
| `motor` | texto | motor de detecção automática: `regex`, `presidio` ou `hibrido` |
| `presidio_modelo` | texto | modelo spaCy PT para o Presidio (`auto` ou nome do pacote) |
| `presidio_limiar_score` | número | score mínimo (0–1) do Presidio para propor detecção (padrão `0.5`) |
| `presidio_limiar_auto` | número | score mínimo (0–1) do Presidio para anonimização automática sem checkpoint |
| `banco_sqlite` | texto | caminho do banco SQLite para cache, memória de decisões e histórico |
| `cache_ttl_dias` | inteiro | validade das entradas de cache em dias (padrão `30`) |
| `sem_cache` | booleano | desliga o uso do cache de extração/OCR |
| `escopo_memoria` | texto | namespace da memória de decisões (padrão `global`) |
| `_comentario` | texto | espaço livre para anotação; JSON não aceita comentários |

Texto vazio (`""`) equivale a não definir a chave. Chave desconhecida, tipo
errado ou JSON malformado abortam a execução com mensagem apontando o arquivo —
configuração silenciosamente ignorada é pior que erro.

> [!tip] `obrigatorias` é a trava de fluxo: com `["mapa"]`, esquecer o mapa reverso
> vira erro em vez de uma anonimização sem volta.

## Como funciona

**Máscaras.** `[NOME_1]`, `[CPF_1]`, `[ENDERECO_1]`… Classes: `NOME`, `CPF`,
`CNPJ`, `ENDERECO`, `EMAIL`, `TELEFONE`, `RG`, `OAB`, `CEP`, `TERMO`. A
numeração dos termos informados segue a ordem dos argumentos; a dos detectados
automaticamente, a ordem de aparição. A mesma pessoa recebe a mesma máscara em
todo o lote.

**Variantes de nome.** De "João Carlos da Silva Souza" derivam automaticamente o
nome completo, as formas abreviadas por inicial ("J. C. Silva Souza") e
primeiro+último ("João Souza"). Preposições (da, de, dos) não contam como
sobrenome. Um token isolado ("Souza") **nunca** é anonimizado automaticamente:
vai ao checkpoint.

**CPF/CNPJ/RG.** O casamento é feito sobre a sequência de dígitos, com qualquer
pontuação intercalada — `123.456.789-00`, `12345678900` e `123 456 789 00` são o
mesmo dado.

**Endereço.** Casamento tolerante a abreviações (Rua/R., Avenida/Av., nº/n./no),
pontuação e acentos; a forma não literal passa pelo checkpoint.

**Detecção automática.** CPF, CNPJ, CEP, e-mail, telefone, OAB e RG que
aparecerem no texto sem terem sido informados são detectados e levados ao
checkpoint, agrupados por valor único:

```
  CPF «123.456.789-00» — 7 ocorrência(s) — detectado automaticamente — anonimizar? [S/n]
```

Números de processo no padrão CNJ são preservados de propósito. Nomes próprios
nunca são detectados por heurística.

**OCR.** Cada página de PDF é testada: só as sem camada de texto vão ao
Tesseract. Em trecho OCRizado o script também procura casamentos aproximados
(distância de edição), porque o OCR erra — e todo casamento aproximado passa
pelo checkpoint. Fora do OCR, o casamento aproximado nunca é usado.

**Ambiguidade.** Se dois interessados compartilham um sobrenome, "Souza"
sozinho não é anonimizado: o script mostra linha e contexto e, no terminal,
oferece resolver ocorrência a ocorrência **antes de gravar**.

**Verificação final.** Antes de gravar, o script relê o texto de saída e
confirma que nenhum termo ou variante automática sobreviveu. Se sobreviveu, o
documento **não é gravado** e o processo aborta.

## Mapa reverso

Só é gravado com `--mapa`. Formato: JSON cifrado com AES-GCM, chave derivada da
senha por Scrypt. A senha é pedida no prompt — nunca passe senha em argumento,
que fica no histórico do shell.

- Arquivo inexistente → pede senha nova, confirmada duas vezes.
- Arquivo existente → pede a senha e **continua a numeração**, de modo que uma
  peça processada amanhã reuse `[NOME_1]` para a mesma pessoa.
- Leitura: `py -3 anonimiza.py abrir-mapa mapa.enc`.
- Reversão seletiva de documento derivado (ex.: minuta de decisão):
  ```bash
  python3 anonimiza.py reverter minuta.docx --mapa mapa.enc --saida ./finais
  python3 anonimiza.py reverter minuta.docx --mapa mapa.enc --saida ./finais --modo iniciais
  ```
  No modo `iniciais`, nomes são convertidos para iniciais (`João Marcelo Silva` → `J.M.S.`, ignorando preposições) e demais classes permanecem mascaradas salvo se listadas em `--classes`.

**Senha perdida = mapa irrecuperável.** O `mapa.enc` é o arquivo mais sensível
do fluxo: ele contém todos os dados pessoais.

## Interface Gráfica (GUI)

Para abrir a interface gráfica desktop (modo texto rápido colar/copiar para o PJe, revisão visual, lote de arquivos e reversão de minutas):

```bash
python3 anonimiza.py gui      # Linux / macOS
py -3 anonimiza.py gui        # Windows
# ou
python3 -m sigillum.gui
```

### Dependências de sistema da GUI

- **Windows:** o pacote `PySide6` já inclui todas as DLLs do Qt6 — **não exige instalação extra** de bibliotecas gráficas (apenas o *Microsoft Visual C++ Redistributable 2015–2022*, geralmente já presente no sistema).
- **Debian/Ubuntu (X11):** o Qt 6.5+ exige `libxcb-cursor0` para o plugin `xcb`:
  ```bash
  sudo apt update && sudo apt install -y libxcb-cursor0
  ```
- **Fedora (X11):**
  ```bash
  sudo dnf install xcb-util-cursor
  ```
- **macOS:** o `PySide6` usa o backend nativo Cocoa sem dependências extras.

## Testes

```bash
py -3 -m pytest tests -q
```

Os testes geram os documentos em código (nada de dado real no repositório). O
teste de OCR é pulado automaticamente se o Tesseract não estiver instalado.
