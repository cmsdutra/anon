# Anonimizador — passo a passo

Como usar o script que troca dados pessoais de petições, decisões e documentos
por máscaras genéricas (`[NOME_1]`, `[CPF_1]`, `[ENDERECO_1]`…). Tudo por linha
de comando, sem IA envolvida.

Script: `100_Projetos/Anonimizador/anonimiza.py`

---

## Parte 1 — Instalação (só na primeira vez)

### Passo 1. Abrir o terminal

Tecle `Win`, digite **PowerShell**, `Enter`. Vai abrir uma janela preta ou azul
com um cursor piscando. É ali que você digita tudo daqui em diante.

### Passo 2. Ir até a pasta do script

Copie a linha abaixo, cole no terminal (botão direito do mouse cola) e tecle `Enter`:

```powershell
cd "C:\Users\to48109\Desktop\Chaos\100_Projetos\Anonimizador"
```

> [!tip] Como saber se deu certo
> O começo da linha do terminal passa a mostrar o caminho da pasta. Se aparecer
> "não foi possível encontrar o caminho", confira se digitou o endereço inteiro,
> com as aspas.

### Passo 3. Instalar as bibliotecas

```powershell
py -3 -m pip install -r requirements.txt
```

Vai rolar bastante texto na tela. Espere terminar e o cursor voltar a piscar.

### Passo 4. Instalar o leitor de documento escaneado (OCR)

Só é necessário se você for anonimizar **PDF digitalizado** (aquele que é uma
foto da página, em que você não consegue selecionar o texto com o mouse):

```powershell
winget install UB-Mannheim.TesseractOCR
```

> [!info] Já está instalado nesta máquina
> Este passo já foi feito no seu computador. Ele só é necessário de novo em
> outro computador.

Pronto. A instalação acabou e não precisa ser repetida.

---

## Parte 2 — O primeiro documento

### Passo 1. Junte o que você vai precisar

- **Onde está o documento.** Ex.: `C:\Users\to48109\Downloads\peticao.pdf`
- **Onde a versão anonimizada deve ir.** Escolha uma pasta, ex.:
  `C:\Users\to48109\Desktop\Anonimizados`. Se não existir, o script cria.
- **Quais dados anonimizar.** Nomes completos, CPFs, endereços — exatamente como
  você os conhece, não precisa ser como estão escritos no documento.

> [!tip] Como descobrir o caminho de um arquivo
> No Explorador de Arquivos, clique no arquivo com o botão direito e escolha
> **Copiar como caminho**. Ele vai para a área de transferência já com aspas.

### Passo 2. Monte o comando

O formato é sempre este:

```powershell
py -3 anonimiza.py "CAMINHO DO DOCUMENTO" --saida "PASTA DE DESTINO" --nome "FULANO DE TAL"
```

Um exemplo completo e realista:

```powershell
py -3 anonimiza.py "C:\Users\to48109\Downloads\peticao.pdf" `
    --saida "C:\Users\to48109\Desktop\Anonimizados" `
    --nome "João Carlos da Silva Souza" `
    --cpf "123.456.789-00" `
    --endereco "Rua das Flores, 100, apto 5"
```

> [!warning] Sobre a crase (`) no fim das linhas
> Ela serve só para quebrar um comando longo em várias linhas. Se preferir,
> escreva tudo numa linha só e não use crase nenhuma. Se usar, ela precisa ser o
> **último** caractere da linha, sem espaço depois.

**Regras que evitam 90% dos erros:**

- Tudo que vem depois de `--nome`, `--cpf`, `--saida` etc. vai **entre aspas**.
- Para anonimizar mais de uma pessoa, repita a opção:
  `--nome "Fulano" --nome "Beltrana"`.
- Opções disponíveis: `--nome`, `--cpf`, `--cnpj`, `--rg`, `--endereco` e
  `--termo` (para qualquer outra coisa: apelido, nome de empresa, número de
  contrato).

### Passo 3. Rode e responda as perguntas

Tecle `Enter`. O script vai trabalhar e, em certo momento, parar e perguntar
coisas assim:

```
  CPF «987.654.321-00» — 3 ocorrência(s) — detectado automaticamente — anonimizar? [S/n]
```

Isso é o script avisando: *"achei um CPF que você não me passou. Escondo também?"*

- Tecle `Enter` ou `s` para **sim**.
- Tecle `n` para **não** (é um CPF que pode ficar visível, por exemplo).

> [!note] Por que ele pergunta
> O script só esconde sozinho o que você mandou esconder. Qualquer coisa que
> ele descobriu por conta própria passa por você antes. Quem decide é você.

### Passo 4. Confira o resultado

Ao final, aparece um relatório:

```
=== Relatório ===

C:\...\peticao.pdf: 27 substituição(ões) (CPF=4, ENDERECO=3, NOME=20)
  páginas OCRizadas: 2, 3
```

O arquivo pronto está na pasta de destino, com o nome
`peticao.anon.txt`. Abra e leia antes de usar.

---

## Parte 3 — Situações que vão aparecer

### "Souza compareceu à audiência" — e há dois Souzas

Se duas pessoas que você mandou anonimizar compartilham um sobrenome, o script
**não adivinha** de quem é o "Souza" solto. Ele mostra a linha e pergunta:

```
3 ocorrência(s) ambígua(s) em peticao.pdf.
Resolver agora, antes de gravar? [S/n]

  linha 42: …Souza compareceu à audiência…
    1) João Carlos da Silva Souza
    2) Maria Aparecida Souza
    0) manter sem anonimizar
  escolha:
```

Digite `1`, `2` ou `0` e `Enter`. Na dúvida, `0`: é melhor deixar visível do que
atribuir a frase à pessoa errada.

### Vários documentos de uma vez

Passe a **pasta** em vez do arquivo. Com `--recursivo`, entra também nas subpastas:

```powershell
py -3 anonimiza.py "C:\Processos\0001234" --recursivo --saida "C:\Anonimizados" --nome "João Carlos da Silva Souza"
```

A mesma pessoa recebe a mesma máscara em todos os documentos do lote.

### Guardar a "chave" para saber quem é `[NOME_1]`

Acrescente `--mapa` com um caminho de arquivo:

```powershell
py -3 anonimiza.py "peticao.pdf" --saida "C:\Anonimizados" --nome "João Carlos da Silva Souza" --mapa "C:\Anonimizados\mapa.enc"
```

O script pede uma senha (digite duas vezes; a tela **não mostra** o que você
digita, é normal). Depois, para consultar quem é quem:

```powershell
py -3 anonimiza.py abrir-mapa "C:\Anonimizados\mapa.enc"
```

> [!danger] Duas coisas sérias sobre o mapa
> 1. **Senha esquecida = mapa perdido para sempre.** Não há recuperação.
> 2. O `mapa.enc` é o arquivo mais sensível de todos: ele contém todos os dados
>    pessoais. Guarde-o separado das versões anonimizadas e nunca o envie junto.

Usando o mesmo `--mapa` numa próxima peça do mesmo processo (amanhã, semana que
vem), o script pede a senha e **mantém a numeração**: quem era `[NOME_1]`
continua `[NOME_1]`.

---

## Parte 3½ — Cansou de digitar sempre a mesma coisa? (configuração)

Se você usa sempre as mesmas pastas, dá para guardá-las num arquivo e parar de
repeti-las em todo comando.

### Passo 1. Abrir o arquivo de configuração

Ele já existe: `100_Projetos/Anonimizador/anonimiza.json`. Abra no Bloco de
Notas (botão direito → Abrir com → Bloco de Notas).

### Passo 2. Preencher as pastas

Troque as aspas vazias pelos seus caminhos. **Toda barra invertida precisa ser
dobrada** — é exigência do formato JSON:

```json
{
  "entrada_padrao": "C:\\Processos",
  "saida_padrao": "C:\\Users\\to48109\\Desktop\\Anonimizados",
  "obrigatorias": ["saida"]
}
```

Salve e feche.

### Passo 3. Usar

Agora o comando encurta bastante — sem `--saida`, e com o nome do arquivo em vez
do caminho inteiro (ele é procurado dentro de `entrada_padrao`):

```powershell
py -3 anonimiza.py "peticao.pdf" --nome "João Carlos da Silva Souza"
```

> [!tip] O que você digita sempre vence
> Se um dia quiser mandar a saída para outro lugar, é só acrescentar `--saida
> "OUTRA PASTA"`: a linha de comando tem prioridade sobre o arquivo.

### O que mais dá para deixar pronto

| Linha no arquivo | O que faz |
| --- | --- |
| `"mapa_padrao": "C:\\Anonimizados\\mapa.enc"` | usa sempre o mesmo mapa (pede só a senha) |
| `"recursivo": true` | entrar nas subpastas vira o comportamento padrão |
| `"obrigatorias": ["saida", "mapa"]` | o script **se recusa a rodar** sem essas opções |
| `"classes_auto": ["CPF", "CNPJ"]` | ele só procura CPF e CNPJ por conta própria, e para de perguntar sobre telefone, e-mail etc. |

> [!warning] `obrigatorias` é uma trava proposital
> Com `"obrigatorias": ["mapa"]`, esquecer o mapa reverso vira uma mensagem de
> erro em vez de uma anonimização da qual não há como voltar atrás. Vale a pena.

> [!question] Errei o arquivo e agora nada roda
> As mensagens são explícitas: `chave desconhecida`, `deveria ser do tipo` ou
> `configuração inválida` (esta última é erro de digitação no JSON — vírgula
> sobrando, aspas faltando). Para rodar ignorando o arquivo enquanto conserta,
> acrescente `--sem-config` ao comando.

---

## Parte 4 — Quando algo dá errado

| O que aparece na tela | O que fazer |
| --- | --- |
| `erro: verificação final falhou (...); nada foi gravado` | O script achou que um dado escaparia e **cancelou de propósito** — nada foi salvo pela metade. Costuma acontecer quando você recusou no checkpoint algo que precisava ser escondido. Rode de novo respondendo `s`. |
| `erro: (...) já existe; use --forcar` | Você já anonimizou esse documento antes. Acrescente `--forcar` ao fim do comando para substituir o anterior. |
| `aviso: binário do Tesseract não encontrado` | O PDF é digitalizado e falta o OCR. Volte à Parte 1, Passo 4. |
| `aviso: sem terminal para o checkpoint; ignorado: (...)` | O script não conseguiu te perguntar nada, então **não escondeu** os itens detectados. Rode o comando digitando direto no terminal, não por atalho ou agendador. |
| `py : O termo 'py' não é reconhecido` | O Python não está instalado ou não está no PATH. |
| A janela fecha sozinha | Você deu duplo clique no `.py`. Não faça isso: abra o PowerShell primeiro e digite o comando. |

> [!question] O documento saiu como `.txt` e eu queria Word
> É por definição: a saída é sempre texto puro, para não carregar metadados
> escondidos do arquivo original (autor, comentários, revisões) — que também são
> dados pessoais. Abra o `.txt`, copie e cole no Word se precisar.

---

## Cola rápida

```powershell
# ir para a pasta
cd "C:\Users\to48109\Desktop\Chaos\100_Projetos\Anonimizador"

# um documento
py -3 anonimiza.py "arquivo.pdf" --saida "C:\Anonimizados" --nome "Fulano de Tal"

# lote com subpastas, várias pessoas, guardando a chave
py -3 anonimiza.py "C:\Processos" --recursivo --saida "C:\Anonimizados" `
    --nome "Fulano de Tal" --nome "Beltrana Silva" --mapa "C:\Anonimizados\mapa.enc"

# ver quem é quem
py -3 anonimiza.py abrir-mapa "C:\Anonimizados\mapa.enc"

# ver todas as opções
py -3 anonimiza.py --help
```

Documentação técnica completa: `100_Projetos/Anonimizador/README.md`.
