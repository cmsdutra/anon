# Plano de Melhoria e Adequação Regulatória — Anonimizador

Este documento estabelece a proposta técnica de evolução do projeto `Anonimizador` para garantir conformidade estrita com os parâmetros do Conselho Nacional de Justiça (Resoluções CNJ nº 332/2020, nº 363/2021 e nº 615/2025) e com a Lei Geral de Proteção de Dados Pessoais (Lei nº 13.709/2018), com foco na preparação de peças e documentos para consumo por modelos de inteligência artificial.

---

## 1. Diagnóstico do Estado Atual

### 1.1 Pontos Fortes Consolidados
* **Operação estritamente local (*Air-gapped*):** Higienização executada sem tráfego de dados para endpoints ou APIs externas.
* **Segurança do mapa reverso:** Cifragem via AES-GCM com chave derivada por Scrypt, com segredo recolhido em tempo de execução.
* **Tolerância a falhas materiais:** Tratamento de abreviações, variantes preposicionais e busca fuzzy em camadas de OCR via Tesseract.
* **Verificação pós-processamento:** Rotina de conferência final para evitar gravação em caso de falsos negativos.

### 1.2 Lacunas Frente às Normas do CNJ
* **Dependência humana estrita para identificação nominal:** O modelo não detecta nomes próprios por heurística, criando risco de vazamento de menções a testemunhas, servidores, peritos e terceiros citados incidentalmente nos autos.
* **Preservação deliberada do número de processo CNJ:** Risco crítico de quebra de sigilo em autos sob segredo de justiça (possibilidade de reconstituição via consulta pública ou DataJud).
* **Ausência de tratamento para singularização contextual (*Linkage Attacks*):** Vulnerabilidade perante fatos altamente específicos que viabilizam reidentificação indireta por correlação semântica.

---

## 2. Eixos de Melhoria e Implementação Técnica

### Eixo 1: Detecção Automatizada e Híbrida de Entidades (NER Local)
O projeto deve manter a diretriz de não depender de serviços de nuvem, integrando um pipeline local e leve de Reconhecimento de Entidades Nomeadas (NER) para apoiar a identificação de nomes próprios.

* **Integração de Modelo Local:** Incorporar suporte opcional ou configurável a pipelines locais de PLN treinados no domínio jurídico brasileiro (ex.: spaCy com modelo `pt_core_news_lg` ou checkpoints derivados do LeNER-Br via `transformers` em inferência de CPU/ONNX).
* **Pipeline em Duas Camadas:**
  1. *Camada Determinística (existente):* Prioridade máxima para os termos expressamente informados via argumentos CLI (`--nome`, `--cpf`, etc.).
  2. *Camada Heurística/Probabilística (nova):* Extração de candidatos a nomes pelo modelo de NER local, canalizando-os diretamente para o fluxo de revisão/checkpoint interativo antes da confirmação.
* **Flag de Controle:** Adicionar o parâmetro `--ner` e opção correspondente no `anonimiza.json` (`"usar_ner": false`), preservando a rapidez da ferramenta quando operada puramente via regras determinísticas.

### Eixo 2: Parametrização do Número Único de Processo (NPU)
A supressão do número de processo precisa deixar de ser rígida, atendendo à exigência de segredo de justiça imposta pela Resolução CNJ nº 615/2025.

* **Opção de Anonimização de Processo:** Implementar as flags `--mascarar-processo` ou `--segredo-justica`.
* **Detecção Regex Padrão CNJ:** Captura de padrões `NNNNNNN-DD.AAAA.J.TR.OOOO` (com ou sem pontuação).
* **Substituição Estruturada:** Inclusão da classe `[PROCESSO_1]`, `[PROCESSO_2]`, mantendo mapeamento consistente no `mapa.enc` caso o usuário necessite da correspondência reversa no gabinete.
* **Trava de Configuração:** Inclusão de chave `"mascarar_processo_padrao": true/false` no arquivo `anonimiza.json`.

### Eixo 3: Integração com Metadados Processuais Estruturados
Para reduzir a carga de digitação manual de argumentos (`--nome`), implementar conectores simples para ingestão de partes a partir de metadados do PJe ou extratos em JSON/XML.

* **Flag `--metadados <arquivo.json|xml>`:** Mapeamento automático de polos (ativo, passivo, advogados, terceiros e juiz/servidores) para preencher a lista de `--nome` e `--cpf` sem necessidade de inserção individual na linha de comando.
* **Compatibilidade com DataJud/PJe:** Parser capaz de extrair campos de autuação e certidões de distribuição comuns da Justiça Federal e Estadual.

### Eixo 4: Mitigação de Reidentificação Contextual (Generalização Semântica)
Atendimento às regras de proteção contra cruzamento de dados secundários.

* **Dicionários de Generalização Configuráveis:** Permitir arquivos de substituição contextual mapeados (ex.: substituir nomes de cidades com menos de 20.000 habitantes por `[MUNICÍPIO_PEQUENO_PORTE]`, ou datas precisas de nascimento por `[FAIXA_ETÁRIA_X]`).
* **Tratamento Específico de Dados Sensíveis:** Ampliação do suporte a regex e checkpoints para identificação de números de prontuário médico, benefícios previdenciários (NB - Número de Benefício), cartões do SUS e contas bancárias.

### Eixo 5: Governança, Rastreabilidade e Arquitetura de Software
Adequação à exigência de auditabilidade e rastreabilidade dos tratamentos de dados nos tribunais (Resolução CNJ nº 363/2021).

* **Geração de Relatório de Higienização (`--relatorio <saida.json>`):** Exportação de sumário técnico sem dados claros contendo: data/hora, hash SHA-256 do arquivo original, hash do arquivo resultante, quantidade de termos mascarados por classe e método de detecção utilizado (literal, regex, OCR fuzzy ou NER).
* **Modo Estrito de Conformidade (`--modo-cnj`):** Atalho que força a validação de parâmetros críticos: obrigatoriedade de mapa cifrado, supressão de número de processo e ativação de verificação dupla.

---

## 3. Roteiro de Implementação Sugerido

| Fase | Entrega Técnica | Impacto Regulatório |
| :--- | :--- | :--- |
| **Fase 1 (Curto Prazo)** | Suporte à flag `--mascarar-processo` e incorporação do regex de NPU CNJ à classe automática. | Resolução CNJ nº 615/2025 (Segredo de Justiça). |
| **Fase 2 (Curto Prazo)** | Relatório de auditoria de substituições e modo estrito de governança. | Resolução CNJ nº 363/2021 (Rastreabilidade e LGPD). |
| **Fase 3 (Médio Prazo)** | Ingestor de metadados processuais (JSON/PJe) para carga massiva de partes. | Redução de falso negativo operacional. |
| **Fase 4 (Médio Prazo)** | Módulo opcional de NER local para triagem assistida de nomes não informados. | Resolução CNJ nº 332/2020 e minimização de dados. |

---

## 4. Conclusão

Com a implementação destas etapas, o projeto avança de um utilitário de linha de comando baseado em termos conhecidos para um componente robusto de governança de dados e privacidade processual, garantindo segurança jurídica no fornecimento de autos higienizados para plataformas e rotinas de inteligência artificial.
