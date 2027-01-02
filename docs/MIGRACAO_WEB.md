# Migração para a Web — inventário e checklist

Objetivo: usar o sistema **só pelo navegador**, sem perder nenhuma função dos programas do PC.
Este arquivo é o checklist: cada linha é uma função do PC e onde ela vai ficar na Web.
Uma tela do PC só é desligada quando **todas** as linhas dela estiverem ✅ e vocês tiverem
usado a versão Web em paralelo por alguns dias.

## Decisões (08/10/2026)

- Quem usa os programas do PC: **Rodrigo e esposa** → 2 contas de gestor, as duas com acesso a tudo.
- O servidor fica **na loja** → a área de Gestão começa abrindo **só na rede da loja** (como o
  painel hoje). Pela internet, só depois da etapa de segurança e se vocês quiserem.
- A área nova se chama **Gestão** (`/gestao`), feita para tela de computador (larga). O app de
  compras (`/compras`, celular) continua como está (12/2026: ganhou um layout de computador; no celular nada mudou).
- Os programas do PC continuam funcionando durante toda a migração (o do Estoque foi aposentado em 01/2027: abre com
  um aviso e fica só para o ☢️ Apagar tudo).

Legenda: ✅ já existe na Web/app (só conferir; no Estoque, aprovado e o programa do PC aposentado em 01/2027) · 🧪 pronto na Web, falta vocês usarem e aprovarem · 🟡 existe em parte · ⬜ falta fazer

---

## 1. Gestão de Estoque (`gestao_estoque_main.py` — 7.900 linhas, 94 botões, 23 janelas) — ✅ aposentado em 01/2027

**✅ Programa do PC aposentado em 01/2027.** O Rodrigo usou a Web junto com o programa do PC por alguns dias e
liberou ("pode aposentar o pc"): o estoque agora é só pela Web (Gestão › 📦 Estoque). O `gestao_estoque_main.py`
continua na pasta do servidor só para o ☢️ Apagar tudo (aba 6). Ao abrir, mostra o aviso "Programa aposentado"
(Sim abre; Não, que é o padrão, Enter, Esc ou fechar o aviso fecham sem abrir) e, se houver uma contagem do PC não
salva (`rascunho_contagem.json`), avisa também. O texto do aviso não tem emoji nem símbolos (na janela de aviso do
Linux eles podem sair em branco). Testado com o Tk 8.6 do Ubuntu numa tela virtual. Instalado e conferido pelo
Rodrigo em 01/2027 (`.bak141`): o aviso aparece ao abrir. O programa não recebe mais
melhorias; ao mexer no `database.py`, manter funcionando o que ele usa para abrir (as listas do começo: produtos,
fornecedores, contagens e categorias) e o ☢️ Apagar tudo (`resetar_dados_estoque_completo()` e o backup em Excel da
própria tela).

### 1.1 Catálogo Mestre
| Função | Na Web | Status |
|---|---|---|
| Cadastrar / editar / excluir / 💤 inativar produto (nome, unidade, categoria, mínimo, custo manual) | Gestão › 📦 Estoque › Catálogo | ✅ |
| Lista com busca, custo atual, mais barato (12m), situação | Gestão › 📦 Estoque › Catálogo | ✅ |
| Categorias (⚙️) e % de custo adicional (royalties) | Gestão › 📦 Estoque › Catálogo › ⚙️ Categorias | ✅ |
| Editar vários produtos de uma vez | Gestão › 📦 Estoque › Catálogo (marcar › ✏️ Editar juntos) | ✅ |
| Sugerir nomes limpos | Gestão › 📦 Estoque › Catálogo › 🧹 Nomes limpos | ✅ |
| Juntar produtos duplicados | Gestão › 📦 Estoque › Catálogo › 🔗 Duplicados | ✅ |
| Gráfico de preço do produto | Gestão › 📦 Estoque › Catálogo › 📈 | ✅ |
| Vínculos do produto | Gestão › 📦 Estoque › Catálogo (ficha: clicar no fornecedor abre o vínculo; 🔗 mostra só os do produto) | ✅ |

### 1.2 Fornecedores
| Função | Na Web | Status |
|---|---|---|
| Cadastrar / editar / excluir fornecedor | Gestão › 📦 Estoque › 🏭 Fornecedores | ✅ |

**Como ficou na Web (etapa 2, 12/2026: Gestão › 📦 Estoque, `/gestao/estoque`, só gestor).** As abas 📋 Catálogo e
🏭 Fornecedores do programa do PC, com as mesmas regras e as mesmas gravações (as funções do `database.py` são as mesmas).
No computador, tabela; no celular (menos de 900 px), cartões.
- **Catálogo**: busca sem acento por nome ou ID (várias palavras), filtro de categoria e **Mostrar** (os mesmos do PC,
  com 💤 Inativos), colunas que ordenam (custo real, última compra, mais barato em 12 meses, última contagem, situação).
  Clicar na linha abre a **ficha**: nome, unidade, categoria, mínimo; **custo manual** só em produto sem compra paga (o das
  notas aparece travado, com a explicação); fornecedores ligados (desde a etapa 3A, clicar abre o vínculo); histórico; 📈; 💤 Inativar / ✅ Reativar;
  🗑️ Excluir (produto com histórico não apaga: explica e sugere 🔗 Juntar).
- **➕ Novo produto**: nome de um produto 💤 inativo → pergunta se reativa o antigo ou cria outro; nome igual a outro ativo
  pede confirmação (novo na Web, também ao renomear).
- **Marcar vários** (caixinhas; Shift + clique marca um intervalo; Esc desmarca): ✏️ Editar juntos (categoria, unidade
  com aviso, mínimo), 🔗 Juntar, 🧹 Nomes, 💤 Inativar / ✅ Reativar (avisa quem ainda tinha estoque na última contagem).
- **🔗 Duplicados**: grupos com o mesmo nome ou o mesmo EAN; escolhe quem fica (✅ Fica este) e pode deixar algum de fora;
  unidades diferentes pedem confirmação. Atualiza os sabores do 🍦 Buffet (`config_sabores_buffet.json`) como o PC.
- **🧹 Nomes limpos** (da lista exibida ou só dos marcados): escolhe quais sugestões salvar.
- **⚙️ Categorias**: criar, renomear (muda nos produtos), apagar (só vazia) e % de royalties (0 a 500; contagens do Valor
  do Estoque já abertas: usar 🔄 Recalcular no PC).
- **📈 Gráfico** (6, 12 ou 24 meses): preço pago por fornecedor, estoque contado com a linha do mínimo e comprado ×
  consumido por mês, mais o resumo do PC (último preço, menor, variação, consumo médio). Passar o mouse (ou as setas do
  teclado) mostra cada ponto; **Ver em tabela** mostra os números.
- **🏭 Fornecedores**: CNPJ, notas, última nota e produtos ligados; criar/editar (CNPJ ou CPF; dígito errado pede
  confirmação; CNPJ repetido é recusado). Proteções novas da Web: o fornecedor interno (custo manual) não troca o CNPJ nem
  apaga; fornecedor com notas ou produtos ligados não apaga.
- App de Compras (versão 42): Gestão › 🏪 Loja › Gestão da loja ganhou **📦 Catálogo e fornecedores** (abre esta página).
- Continua no programa do PC por enquanto: contagens, Valor do Estoque, sugestão de compra, consultas e
  administração (etapas 4 a 7). Os vínculos vieram na etapa 3A e as notas na 3B (ver 1.3).
- Código: `gestao_estoque.py` + `templates/gestao_estoque.html`. Rotas (só gestor): `GET /api/gestao/estoque/catalogo`,
  `POST /api/gestao/estoque/produtos`, `GET|POST /api/gestao/estoque/produtos/<id>`, `POST .../produtos/<id>/excluir`,
  `GET .../produtos/<id>/grafico?meses=`, `POST .../produtos/{nomes,duplicados,ativos,massa,renomear,juntar}`,
  `GET .../categorias`, `POST .../categorias/{nova,renomear,excluir,custo}`, `GET|POST .../fornecedores`,
  `POST .../fornecedores/<id>[/excluir]`.

### 1.3 Notas fiscais (XML) e vínculos
| Função | Na Web | Status |
|---|---|---|
| Notas baixadas da SEFAZ: lista, abrir, "buscar na SEFAZ agora" | App › Receber e Gestão › 📦 Estoque › 🧾 Notas | ✅ |
| Vincular item / criar produto e vincular | App › Receber e Gestão › 📦 Estoque › 🧾 Notas | ✅ |
| Lançar no estoque (com a quantidade conferida; várias de uma vez; incompleta e completar depois) | App › Receber e Gestão › 📦 Estoque › 🧾 Notas | ✅ |
| "Já está no estoque: tirar da lista" | App › Receber (dispensar) e Gestão › 📦 Estoque › 🧾 Notas › 🗂️ Tirar da lista | ✅ |
| Importar XML de outra pasta (e-mail, download) | Gestão › 📦 Estoque › 🧾 Notas › 📤 Enviar XML | ✅ |
| Conferir Qtd/Cx pelo custo anterior ao vincular | Gestão › 📦 Estoque › 🧾 Notas › 🔗 Vincular ("Confira o fator" + 💡 dica do XML) | ✅ |
| Aviso de aumento de preço ao salvar | já sai no Telegram / app e no resultado do 💾 Salvar da Gestão | ✅ |
| Recalcular custos de notas já salvas (ST/frete) | Gestão › 📦 Estoque › 🧾 Notas › 🧾 Recalcular custos | ✅ |
| Ajustar notas antigas pelo valor total (sem XML) | Gestão › 📦 Estoque › 🧾 Notas › 🧮 Ajustar notas antigas | ✅ |
| Vínculos e auditoria de cadastros (filtros de problema, editar produto/Qtd/Cx/EAN/NCM) | Gestão › 📦 Estoque › 🔗 Vínculos | ✅ |
| ✏️ Corrigir quantidade / preço das compras (com XML e sugestão) | Gestão › 📦 Estoque › 🔗 Vínculos | ✅ |
| Juntar vínculos duplicados | Gestão › 📦 Estoque › 🔗 Vínculos › 🧹 Juntar duplicados | ✅ |
| Histórico e correção de compras do produto / corrigir NF (janela da Sugestão de compra) | 🔗 Vínculos › ✏️ Corrigir quantidade / preço, e a janela do produto na 🛒 Sugestão de compra (📜 duplo clique no produto › ✏️ Corrigir; etapa 5) | ✅ |

**Como ficou na Web (etapa 3A, 12/2026: Gestão › 📦 Estoque › 🔗 Vínculos, só gestor).** A janela de vínculos do
programa do PC, com as mesmas regras e as mesmas gravações (as funções do `database.py` são as mesmas). No computador,
tabela; no celular, cartões.
- **Lista**: fornecedor, descrição na nota, produto do estoque, EAN, Qtd/Cx, custo por unidade do estoque e custo da
  embalagem (como veio na nota), compras e última compra. Cores do PC: vermelho = Qtd/Cx ou custo provavelmente errado,
  lilás = duplicado, laranja = sem produto; coluna **Problemas**. Busca sem acento (fornecedor, descrição, produto, EAN,
  código do fornecedor, ID), filtro de fornecedor e **Mostrar** (os 8 do PC, com a quantidade de cada), colunas que ordenam.
- **Clicar abre o vínculo**: trocar o produto (busca por nome, EAN ou ID; sugestões pelo mesmo EAN e por nome parecido;
  Enter escolhe o primeiro), Qtd/Cx, EAN e NCM (conferidos antes de gravar), prévia com o "Por que fator?" e a última
  compra com o Qtd/Cx novo. **💾 Salvar** pergunta, como no PC, se corrige também as compras já importadas ou só as
  próximas notas. **➕ Criar produto novo** (nome sugerido pela descrição da nota; nome repetido é recusado).
  **🗑️ Excluir** só vínculo sem compras (com compras, explica o que fazer).
- **✏️ Corrigir quantidade / preço**: as compras do vínculo (vermelho = provavelmente errada, amarelo = outro Qtd/Cx),
  Embalagens × Qtd/Cx e preço de 1 embalagem com o "Vai ficar", **💡 sugestão** (pelo custo normal do produto ou pelo
  total da nota) e **📄 valores do XML** da nota (pasta da SEFAZ; vale a quantidade da conferência do app). Depois de
  salvar, pergunta se o vínculo passa a usar o Qtd/Cx novo nas próximas notas e se usa nas outras compras.
- **🧹 Juntar duplicados**: grupos do mesmo fornecedor e produto, escolhe quem fica (MANTER, a compra mais nova vem
  marcada); junta um grupo, ou todos os grupos com o mesmo Qtd/Cx de uma vez (os com Qtd/Cx diferentes, um por um, com aviso).
- Proteções novas da Web: o vínculo do custo manual (fornecedor interno) só aparece para ver (o custo muda no Catálogo)
  e não troca de produto; EAN que já está no vínculo de OUTRO produto pede confirmação; se o vínculo ou a compra mudou em
  outra tela enquanto você editava, a Web avisa e abre de novo com o que está gravado; EAN e NCM só são gravados se você
  mudou o campo (a importação das notas regrava o NCM); o Qtd/Cx aparece com até 4 casas (0,0833), como o banco guarda.
  Contagens com o valor do estoque já FECHADO não mudam (as abertas: 🔄 Recalcular no PC).
- Código: `gestao_estoque.py` (parte 🔗 VÍNCULOS) + `templates/gestao_estoque.html`. Rotas (só gestor):
  `GET /api/gestao/estoque/vinculos`, `POST .../vinculos/<id>`, `POST .../vinculos/<id>/{produto-novo,excluir,fator-em-todas}`,
  `GET .../vinculos/<id>/compras`, `POST .../vinculos/<id>/compras/<item>`, `GET .../vinculos/<id>/compras/<item>/xml`,
  `POST .../vinculos/juntar`.

**Como ficou na Web (etapa 3B, 12/2026: Gestão › 📦 Estoque › 🧾 Notas, só gestor).** A aba de importação de notas (XML)
do programa do PC, com as mesmas regras e as mesmas gravações: o reconhecimento dos itens é o mesmo do PC (pela descrição,
pelo EAN e pelo código do fornecedor) e salvar/completar usam as funções do `database.py`. Lê os XML da mesma pasta da
SEFAZ (`NFE_PASTA_XML`) e, como o PC, guarda na subpasta `importadas` as notas que terminaram. No computador, tabela; no
celular, cartões.
- **Lista**: as notas esperando para entrar no estoque, com as cores (verde = pronta, laranja = falta vincular, cinza =
  não entra: devolução, só comodato/remessa) e a situação de cada uma (fornecedor novo, conferida no app, salva
  INCOMPLETA). Busca sem acento (fornecedor, número da nota, CNPJ com ou sem pontos), **Mostrar** (todas, prontas, falta
  vincular, não entram), colunas que ordenam. Nota que já está no estoque sai da lista sozinha; XML com defeito (não abre
  ou tem um número estranho, como NaN) é avisado e não trava a lista: mande o XML bom por 📤 Enviar XML que ele entra no
  lugar do estragado.
- **Clicar abre a nota**: os itens como vieram e quanto entra no estoque (Qtd/Cx e custo por unidade com a ST, o frete e
  o desconto do total rateados, como o PC), avisos (itens reconhecidos pelo EAN ou código, bonificação com custo zero,
  rateio), a conferência do app (entra a quantidade que chegou) e o DANFE.
- **🔗 Vincular** o item sem vínculo: busca do produto (nome, EAN ou ID; sugestões pelo nome da nota), Qtd/Cx com a
  **💡 dica do XML** ("a nota diz 1 CX = 12 UN") e a prévia do que entra. Antes de gravar, a mesma conferência do PC
  ("Confira o fator", quando o custo fica muito diferente do normal); EAN de outro produto pede confirmação. **➕ Criar
  produto novo** e vincular (nome sugerido pela nota; lembra de mandar o cadastro para a franquia). Fornecedor novo é
  cadastrado no primeiro vínculo. Vínculo sem produto: **Arrumar o vínculo** abre a janela da aba 🔗 Vínculos, com
  ⬅️ Voltar à nota.
- **💾 Salvar no estoque** (a nota aberta, as marcadas ou **Salvar as prontas**): nota com item sem vínculo pergunta, como
  o PC, se salva só os itens já vinculados (ela continua na lista como 'faltam N itens') ou só as completas; depois de
  vincular o resto, **💾 Completar a nota** grava os que faltavam na MESMA nota. O resultado mostra as salvas, as que deram
  erro e os aumentos de preço. Se a nota mudou em outra tela (ou no PC) desde que foi aberta, a Web avisa e abre de novo.
  **Novo na Web** (o PC não faz): se a conferência do app chega DEPOIS de a nota ser salva incompleta, completar refaz o
  "valor fora do estoque" com o que entrou de fato (a parte que não chegou não vira "diferença" no 🧮 Ajustar); e se o item
  que faltava NÃO chegou, a nota fica "pronta para completar: o que faltava não chegou" e o 💾 a fecha sem item novo (no PC
  ela ficava incompleta para sempre).
- **🗂️ Tirar da lista** (nota que já está no estoque): pergunta e guarda o XML em `importadas`, sem lançar; avisa se
  alguma das notas foi salva incompleta.
- **📤 Enviar XML** (até 50 por vez, do e-mail ou de um download): cada arquivo diz o que aconteceu (entrou na lista, já
  estava, devolução não é guardada, nota já lançada fica guardada para o Recalcular, não é NF-e). A chave de acesso é
  conferida (dígito verificador, CNPJ, série e número da nota): arquivo alterado à mão não entra; XML que não é UTF-8 ou
  com número inválido também não.
- **🔎 Buscar na SEFAZ**: roda no servidor em segundo plano (pode fechar a janela) e respeita o intervalo da SEFAZ
  (mostra quando pode buscar de novo). Precisa do certificado da loja no servidor (`NFE_CERTIFICADO_PFX`,
  `NFE_CERTIFICADO_SENHA`, `NFE_CNPJ`); sem ele, use 📤 Enviar XML.
- **🧾 Recalcular custos** (últimos 3 ou 12 meses, ou todas as datas): relê o XML das notas já salvas e mostra os itens
  com o custo diferente (ST, frete); grava só os marcados.
- **🧮 Ajustar notas antigas** (sem XML): notas com o total maior que a soma dos itens; reparte a diferença no custo dos
  itens, com prévia. Como no PC, as acima de 40% e as com bonificação ficam em laranja e não entram no "Marcar todas";
  nota salva incompleta não é ajustada (vincule e salve os itens que faltam).
- Código: `gestao_notas.py` + `templates/gestao_estoque.html`. Rotas (só gestor): `GET /api/gestao/estoque/notas`,
  `GET .../notas/nota/<chave>`, `POST .../notas/nota/<chave>/itens/<n>/{vincular,produto-novo}`,
  `POST .../notas/{salvar,tirar,enviar,buscar-sefaz,recalcular,recalcular-aplicar,diferencas-aplicar}`,
  `GET .../notas/buscar-sefaz?id=`, `GET .../notas/diferencas[/<id>]`.
- Cliques e internet lenta: clique duplo ou Enter duas vezes não salva/tira/grava duas vezes; a resposta que chega depois
  de o usuário fechar a janela ou abrir outra nota não troca a janela nem faz pergunta (só avisa na mensagem de baixo).
- Limitação conhecida (igual a dois PCs ao mesmo tempo): salvar a MESMA nota no mesmo instante no programa do PC e na Web
  pode lançá-la duas vezes. Salve cada nota em um lugar só.

### 1.4 Contagem física e valor do estoque
| Função | Na Web | Status |
|---|---|---|
| Fazer contagem (busca, embalagem, somar locais, rascunho) | App › Início / Estoque | ✅ |
| Painel do balanço e diferenças em R$ | App › Estoque | ✅ |
| Histórico de contagens (ver itens) | Gestão › 📦 Estoque › 📝 Contagens | ✅ |
| Editar contagem (inserir, mudar qtd, remover) | Gestão › 📦 Estoque › 📝 Contagens (clicar na contagem) | ✅ |
| Consolidar contagens | Gestão › 📦 Estoque › 📝 Contagens › 🗜️ Juntar as marcadas | ✅ |
| Resolver itens avulsos (produto normal / desmembrar caixa) | Gestão › 📦 Estoque › 📝 Contagens › ⚠️ Itens avulsos | ✅ |
| Exportar folha de contagem (Excel) | Gestão › 📦 Estoque › 📝 Contagens › 📊 Folha de contagem | ✅ |
| 💰 Valor do Estoque: recalcular, fechar/reabrir valor, copiar total, Excel | Gestão › 📦 Estoque › 📝 Contagens › 💰 Valor do estoque | ✅ |
| Lançar contagem pelo computador (teclado e leitor de código de barras) | Gestão › 📦 Estoque › ✍️ Lançar contagem | ✅ |

**Como ficou na Web (etapa 4A, 01/2027: Gestão › 📦 Estoque › 📝 Contagens, só gestor).** O "Histórico de Contagens
Realizadas" da aba 4 do programa do PC e a janela 💰 Valor do Estoque, com as mesmas regras e as mesmas gravações (as
funções do `database.py` são as mesmas). No computador, tabela; no celular, cartões.
- **Lista**: as contagens do app e do PC, da mais recente para a mais antiga: ID, data, nome, responsável, produtos,
  avulsos e o valor do estoque fechado (🔒) ou em aberto (🔓); 📋 marca o dia com mais de uma contagem. Busca sem acento
  (nome, responsável, data, ID, valor), **Mostrar** (todas, valor em aberto, valor fechado, com avulsos, mais de uma no
  dia), colunas que ordenam; a lista cresce de 150 em 150.
- **Clicar abre a contagem**: os itens (avulsos primeiro, em laranja), com busca. **✏️ Mudar a quantidade** (aceita a
  conta: 36, 3x12, 3x12+5, 2,5; lançamentos repetidos viram um), **🗑️ Remover** (pergunta antes) e **➕ Inserir item
  esquecido** (busca por nome, EAN ou ID; produto que já está na contagem pergunta se soma ou substitui). Contagem com o
  valor FECHADO só mostra: para corrigir, 💰 Valor do estoque › 🔓 Reabrir.
- **🗜️ Juntar** (o "Consolidar" do PC): marque duas ou mais (ou **Juntar as do dia** na contagem). A prévia mostra a data
  que fica, os produtos que estão em mais de uma (serão SOMADOS) e avisa se são de dias diferentes. As de origem deixam
  de existir (a lista do app passa para a nova). Contagem com o valor fechado não junta.
- **⚠️ Itens avulsos** (todos, ou só os da contagem), com dica quando o EAN bipado já é de um produto. **Opção A** (produto
  normal: escolhe o produto, a quantidade e se aprende o EAN) e **Opção B** (desmembrar caixa: o cadastro da caixa,
  quantas unidades vêm nela e quantas foram contadas; antes de gravar mostra tudo o que muda: o produto passa a ser em
  unidades, compras e contagens × N, custo ÷ N). O mesmo avulso digitado com maiúsculas diferentes ('Leite' e 'LEITE') é
  um item só, como o banco compara.
- **📊 Folha de contagem (Excel)**: a mesma planilha do PC (produtos ativos por categoria, com a caixa e espaço para anotar).
- **💰 Valor do estoque** (de uma contagem): itens com quantidade, custo (média ponderada das compras dos 90 dias até a
  data da contagem + custo adicional da categoria) e a origem do custo, total por categoria e o TOTAL. **Conferência
  antes de fechar** com a ação em cada aviso: ❓ não contado (digite a quantidade, 0 se tinha acabado), 💲 sem custo
  (digite o custo), 🔍 custo suspeito (abre os 🔗 Vínculos do produto, com ⬅️ Voltar ao valor), 📦 avulso (resolver) e
  📋 outra contagem do dia (juntar). **🔒 Fechar valor** grava o retrato (se o total mudou desde que a janela abriu, avisa
  e mostra o novo), **🔓 Reabrir**, **🔄 Recalcular**, **📋 Copiar total** (só o número, para colar) e **💾 Exportar para Excel**.
- Proteções: clique duplo não grava duas vezes; se a contagem foi juntada, excluída ou teve o valor fechado em outra tela
  (ou no PC), a Web avisa e mostra o que está gravado; com o banco fora do ar, nada é gravado e não aparece erro cru.
- Código: `gestao_contagens.py` + `planilha_xlsx.py` (Excel sem instalar nada) + `templates/gestao_estoque.html`. Rotas
  (só gestor): `GET /api/gestao/estoque/contagens`, `GET .../contagens/<id>`, `POST .../contagens/<id>/itens`,
  `POST .../contagens/juntar/previa`, `POST .../contagens/juntar`, `GET .../contagens/avulsos`,
  `POST .../contagens/avulsos/resolver`, `GET .../contagens/folha.xlsx`, `POST .../contagens/custo-manual`,
  `GET .../contagens/<id>/valor`, `GET .../contagens/<id>/valor.xlsx`, `POST .../contagens/<id>/valor/{fechar,reabrir,quantidade}`.

**Como ficou na Web (etapa 4B, 01/2027: Gestão › 📦 Estoque › ✍️ Lançar contagem, só gestor).** A contagem pelo
computador da aba 4 do programa do PC ("Lançar Contagem"), com o teclado e o leitor de código de barras, as mesmas
perguntas e a mesma gravação (uma contagem nova, como o botão Salvar do PC). No computador, tabela; no celular, cartões
(no celular a contagem também continua no app de Compras › Estoque).
- **Teclado**: o cursor já começa na busca. Digite o nome (sem acento) ou bipe o código e tecle Enter; ↑ ↓ trocam o
  produto; na quantidade, Enter adiciona à lista e volta para a busca; Esc volta para a busca (na busca, limpa).
- **Leitor de código de barras**: o código da CAIXA já escolhe a caixa em "Contado em"; código de dois produtos mostra os
  dois para escolher com ↑ ↓; zero na frente (EAN-14) também acha; produto inativo e código não cadastrado avisam (não
  lançam nada); código ligado agora no app é achado (a tela relê os códigos). Bipar com o cursor na quantidade vai para o
  produto do código (não vira "7 bilhões de unidades").
- **Quantidade**: 36 · 2,5 · 3x12 · 3x12+5; em "Contado em" a unidade do estoque, as caixas dos fornecedores (a tela
  lembra a última usada em cada produto) ou ➕ Outra embalagem. Na caixa, 3+5 = 3 caixas + 5 soltas. A prévia mostra a
  conta, o valor e o alerta (⚠ mais / bem menos do que tinha + comprou).
- **As perguntas do programa**: "Confere a unidade?" (o número parece ser de caixas: usar as caixas, manter ou voltar) e
  "Produto já contado" (➕ Somar, 🔁 Substituir ou Cancelar).
- **Lista**: quantidade, custo, total, a contagem anterior, a diferença e como contou; laranja = diferença grande, marrom =
  sem custo, vermelho = saiu do catálogo. Duplo clique (ou Enter) corrige a quantidade, Delete remove (pergunta antes);
  o total da contagem usa as mesmas contas do 💰 Valor do Estoque.
- **📋 Contar por lista**: uma rotina do app, categoria(s) ou repetir uma contagem anterior. Os produtos entram em fila
  (sem os inativos e sem os já lançados), um de cada vez na quantidade: Enter grava e vai para o próximo, ↓ pula,
  ↑ volta, ⏹ Sair da lista. A contagem ganha o nome da lista (se estava "Geral").
- **✅ Conferir e salvar**: antes de gravar, o valor por categoria e os pontos para conferir, como no PC (🔁 já contado
  nesta data, ⚠ diferença grande, 💲 sem custo, ❓ custo suspeito, 📋 ficou sem contar da lista, 🛒 comprado e não
  contado), com ➡️ Ir até o produto. Depois de salva: ✍️ Lançar outra, 📝 Abrir a contagem ou 💰 Valor do estoque.
- **Não grava em dobro**: clique duplo, ou a internet que cai depois de gravar e antes da resposta, não cria duas
  contagens (Salvar de novo mostra a que já foi gravada), nem se o servidor reiniciar no meio: o código de cada envio
  fica no banco, na tabela nova `ContagemEnviosWeb` (criada sozinha na 1ª vez; guarda 90 dias). Se a lista mudou depois
  de gravada (ou enquanto salvava), a tela avisa, deixa a lista na tela e oferece abrir a contagem salva para corrigir.
- **Rascunho**: a contagem não salva fica guardada neste navegador (por usuário). Fechar a página e voltar pergunta se
  continua (com a lista que estava contando); a descartada pode ser recuperada. Outra aba do mesmo navegador acompanha.
  O rascunho não passa de um computador para outro, nem do programa do PC para a Web.
- **Data da contagem**: hoje ou antes (futuro não); o custo e a "última contagem" são os dessa data.
- **📅 Data gravada errada (01/2027)**: nem o PC nem a Web mudam a data de uma contagem já salva (a junção usa a data
  mais nova entre as contagens juntadas; foi assim que a 94, "Consolidado 30/09/2026", ficou com 09/10/2026). Para isso
  há a ferramenta `ajustar_data_contagem.py`, rodada no servidor: `venv_gamificacao/bin/python ajustar_data_contagem.py 94`
  só mostra; `... 94 30/09/2026 --era 09/10/2026` muda SÓ a data (só se hoje for a do `--era`; mantém o horário gravado),
  antes grava o backup (cabeçalho, itens e a lista das contagens) em `backups_contagens/` e no fim confere que itens,
  quantidades e as outras contagens ficaram iguais; `--voltar backups_contagens/<arquivo>.json` devolve a data exata.
  O 💰 Valor do estoque aberto passa a usar os custos até a data nova; o FECHADO continua com o valor gravado (🔓 Reabrir
  e fechar de novo para recalcular). Teste: `teste_ajuste_contagem.py`. ✅ Rodada no servidor pelo Rodrigo em 01/2027
  (contagem 94 → 30/09/2026; o backup ficou em `backups_contagens/`).
- Código: `gestao_contagens.py` (parte "Lançar contagem") + `templates/gestao_estoque.html`. Rotas (só gestor):
  `GET /api/gestao/estoque/contagens/nova/dados?data=`, `GET .../nova/codigos`, `POST .../nova/lista`,
  `POST .../nova/conferir`, `POST .../nova/salvar`.

### 1.5 Sugestão de compra
| Função | Na Web | Status |
|---|---|---|
| Gerar sugestão (pontos A/B, janela de dias), ver o cálculo | Gestão › 📦 Estoque › 🛒 Sugestão de compra (o app usa o automático na lista) | ✅ |
| Exportar sugestão (Excel) e 🖨️ imprimir (PDF) | Gestão › 📦 Estoque › 🛒 Sugestão de compra › 📊 Excel / 🖨️ Imprimir | ✅ |
| Pedido por fornecedor + mensagem WhatsApp + Excel | Gestão › 📦 Estoque › 🛒 Sugestão de compra › 📤 Pedido por fornecedor (o app › Orçar continua) | ✅ |
| 📜 Histórico de compras do produto e ✏️ correção (duplo clique) | Gestão › 📦 Estoque › 🛒 Sugestão de compra (duplo clique ou Enter no produto) | ✅ |
| 🍦 Buffet: top sabores e seleção de sabores (depurado 11/2026 no PC: litros 5L×10L, sabor novo, inativo, empate, erro do banco; regra em `database.ranking_buffet`) | Gestão › 📦 Estoque › 🛒 Sugestão de compra › 🍦 Buffet | ✅ |

**Como ficou na Web (etapa 5, 01/2027: Gestão › 📦 Estoque › 🛒 Sugestão de compra, só gestor).** A aba "5. Sugestão de
Compra" do programa do PC com a MESMA conta: `database.calcular_sugestao_compra` (a do programa e do app) e a
`calcular_linha_sugestao` do programa copiada sem mudar nada (o programa importa o tkinter, que o servidor não tem). Um
teste compara a Web com o programa em 70 sugestões (Pontos, janela, dias a cobrir, prazo e fornecedor): 56.700 linhas
iguais. No computador, tabela e o "🧮 Como calculei" embaixo; no celular, cartões (tocar abre a conta).
- **Parâmetros do programa**: Ponto B (a contagem final; segue a mais nova quando uma contagem nova é salva), Ponto A
  (🔄 automático pelos últimos N dias, 🧾 desde a primeira compra, ⏮️ todo o histórico ou uma contagem), **Comprar para
  cobrir** e **Prazo de entrega** (↑ ↓ mudam de 1 em 1; valor errado volta para o último bom e avisa). Mudar os dias a
  cobrir ou o prazo refaz só a conta, com a mesma "foto" do banco (como o programa); mudar os Pontos ou a janela pede
  🔄 Gerar. Os dias, o Ponto A e o "Mostrar" ficam guardados neste navegador.
- **Tabela**: as 10 colunas e as cores do programa (🔴 crítico, 🟡 comprar, 🟢 ok, ⚠️ conferir, ⚪ sem giro, ❔ nunca
  contado), o resumo com o pedido estimado, a ordem por gravidade (clicar no título ordena; o 3º clique volta), busca
  (nome ou ID, sem acento), categoria, fornecedor (os produtos com vínculo com ele) e **Mostrar** (ativos, só o que
  comprar, conferir, nunca contados mas comprados, parados, todos) com a conta de cada um. Os avisos do programa: Ponto
  B antigo (posição na data dele), Ponto A a menos de 7 dias do B, posição projetada para hoje e os nunca contados.
- **Tabela "de antes"**: qualquer gravação no estoque feita nesta página depois de gerar (contagem salva ou mudada,
  custo, nota importada, compra corrigida, vínculo, catálogo, fornecedor) mostra "⚠️ A TABELA É DE ANTES (motivo)" com
  🔄 Gerar agora (o programa do PC e o app não avisam a Web: depois de mexer lá, gere de novo).
- **📜 Histórico e correção de compras** (duplo clique ou Enter no produto, ou o botão embaixo da tabela): as compras do
  produto, da mais nova para a mais antiga; **✏️ Corrigir** (ou duplo clique na linha) abre a mesma correção de
  quantidade e preço dos 🔗 Vínculos, com **⬅️ Voltar ao histórico**. A mais que no PC: as colunas "Como veio na nota" e
  Total, e o botão ✏️ Corrigir em cada linha. O custo manual do catálogo (nota de quantidade 0 do fornecedor interno)
  não aparece como compra.
- **📤 Pedido por fornecedor**: os itens da tabela (com os filtros) que precisam de compra, agrupados pelo fornecedor da
  última compra, pelo mais barato em 12 meses ou pelo fornecedor do filtro; a mensagem pronta do programa (dá para
  editar; cada fornecedor guarda a sua enquanto a janela está aberta), **📋 Copiar**, **📲 Abrir no WhatsApp** (abre o
  WhatsApp de quem está usando com a mensagem pronta; a pessoa escolhe o contato e manda: o servidor não envia nada) e
  **💾 Excel** (resumo + uma aba por fornecedor). A mais que no PC: o grupo "Sem fornecedor" começa com "Olá! Tudo bem?"
  (o programa escrevia "Olá, Sem fornecedor (nunca comprado)!").
- **📊 Excel** (as 13 colunas do programa, na ordem da tela) e **🖨️ Imprimir**: o MESMO PDF do programa
  (`sugestao_pdf.py`): tudo da tabela ou só o que comprar, separado por fornecedor e com o "como calculei"; os filtros e
  os avisos da tela vão no cabeçalho (como lista). Precisa da biblioteca `fpdf2` no servidor (`pip install fpdf2`); sem
  ela, a tela avisa e o Excel continua funcionando.
- **🍦 Buffet** (o Gerenciador Inteligente de Buffet): a mesma conta (`database.ranking_buffet`: litros por semana, sabor
  novo, inativo, empate) e os arquivos do programa (`config_sabores_buffet.json` com os sabores marcados e
  `config_buffet_preferencias.json` com os dias e as vagas), na pasta do sistema NO SERVIDOR. Esses arquivos não ficam
  no banco: se o programa do PC roda em outro computador, a seleção dele fica lá e a Web começa sem sabores marcados
  (marque uma vez em **🛠️ Selecionar sabores**: busca, categoria, só os marcados). Se a seleção mudar em outra tela
  (ou no programa rodando na pasta do servidor) enquanto marca, a Web avisa e não grava por cima.
- A "foto" do 🔄 Gerar fica no servidor por até 4 horas (no máximo 12, de quem gerou); se o servidor reiniciar, a tela
  gera de novo sozinha com os mesmos Pontos. Escolha errada dos Pontos (iguais, A depois do B) só avisa (não vira erro
  no log).
- Código: `gestao_sugestao.py` + `sugestao_pdf.py` (o do programa) + `planilha_xlsx.py` + `templates/gestao_estoque.html`.
  Rotas (só gestor): `GET /api/gestao/estoque/sugestao/dados`, `POST .../sugestao/{gerar,linhas,pedido}`,
  `POST .../sugestao/{pedido.xlsx,tabela.xlsx,imprimir.pdf}`, `GET .../sugestao/historico/<produto>`,
  `GET /api/gestao/estoque/buffet?dias=&vagas=`, `GET|POST /api/gestao/estoque/buffet/sabores`.

### 1.6 Solicitações dos líderes
| Função | Na Web | Status |
|---|---|---|
| Ver solicitações, foto, aprovar / recusar | Gestão › Solicitações | ⬜ |

### 1.7 Consultas
| Função | Na Web | Status |
|---|---|---|
| Consulta por produto (cartões, comparação por fornecedor, compras, exportar) | Gestão › 📦 Estoque › 🔎 Consultas › 📦 Produto (o app tem o histórico de preços) | ✅ |
| Consulta por nota fiscal (itens + resumo do valor por categoria, com royalties) e 📄 DANFE | Gestão › 📦 Estoque › 🔎 Consultas › 🧾 Nota Fiscal | ✅ |
| Relatórios: gasto por categoria, inflação, mais barato | App › Gestão | ✅ |

**Como ficou na Web (etapa 6, 01/2027: Gestão › 📦 Estoque › 🔎 Consultas, só gestor).** A aba "Consultas" do programa
do PC com as MESMAS contas (as funções do `database.py` que o programa usa). Um teste compara a Web com o programa em
todos os produtos × os 4 períodos, em todas as notas, nas buscas e na ordem das colunas (junto com o 🏷️ Cadastro
Franquia: 2.041 conferências iguais). No computador, a lista de produtos à esquerda e tabelas; no celular, a lista em
cima e cartões.
- **📦 Produto**: busca (nome ou ID, sem acento, todas as palavras; Enter abre o primeiro), período (90 dias, 6 meses,
  12 meses ou todo o histórico), os 4 cartões (último preço, menor preço, média ponderada e o comprado no período), a
  comparação por fornecedor (⭐ o mais barato em verde) e as compras (a mais barata em verde, a mais cara em vermelho). O
  custo real soma os royalties da categoria (aparece no título). Clicar no título da coluna ordena (valor e data como
  número e data). **💾 Excel** do período (as abas "Por fornecedor" e "Histórico" do programa).
- **🧾 Nota Fiscal**: as notas (a mais nova primeiro; busca pelo número, fornecedor, CNPJ ou produto da nota; período;
  a tabela mostra 300 de cada vez, com "Mostrar mais"), os itens e o resumo por categoria (barra, % e royalties);
  clicar numa categoria mostra só os itens dela. A nota interna do custo manual não aparece (como no programa).
- **Ir e voltar**: duplo clique (ou Enter) numa compra abre a nota dela com o item destacado; duplo clique num item da
  nota abre o histórico do produto dele. No celular, um toque.
- **📄 DANFE**: abre numa aba nova o PDF montado do XML guardado no servidor (o mesmo do app e do aviso da nota nova).
  Precisa da chave de acesso na nota e do XML na pasta das notas (`NFE_PASTA_XML` ou `importadas/`); nota lançada à
  mão ou com XML antigo: a tela explica por que não tem. No servidor, precisa da biblioteca `brazilfiscalreport`. Se o
  XML não abre (em uso, sem permissão), a mensagem não mostra o caminho do arquivo no servidor: ele fica só no log
  (`danfe.py`, vale também para o app).
- De propósito diferente do programa: o item vindo do histórico é destacado pelo produto (o programa destacava pelas
  palavras do nome e errava com nomes repetidos); uma coluna clicada depois de outra sempre começa do menor (o programa
  lembrava o sentido de cada coluna); o nome do Excel troca espaço por "_" e não leva o "(inativo)"; textos como "NaN"
  ou "inf" ordenam como texto (o programa os lia como número e a ordem ficava bagunçada).
- Código: `gestao_consultas.py` + `planilha_xlsx.py` + `danfe.py` + `templates/gestao_estoque.html`. Rotas (só
  gestor): `GET /api/gestao/estoque/consultas/{produtos,notas}`, `GET .../consultas/produto/<id>?periodo=` (e
  `.../historico.xlsx?periodo=`), `GET .../consultas/nota/<id>`; o DANFE abre na rota do app
  (`GET /api/compras/recebimentos/<chave>/danfe`).

### 1.8 Administração
| Função | Na Web | Status |
|---|---|---|
| Excluir notas / excluir contagens | Gestão › 📦 Estoque › ⚙️ Administração (com confirmação dupla) | ✅ |
| Backup do estoque em Excel | Gestão › 📦 Estoque › ⚙️ Administração (💾 baixar) | ✅ |
| 🔍 Auditoria de cadastros | o botão abre 🔗 Vínculos em "Precisa de atenção" (a auditoria está lá desde a etapa 3A) | ✅ |
| ☢️ Apagar tudo e recomeçar o estoque | **Só no programa do PC** (decidido: não existe na Web, de propósito) | — |

**Como ficou na Web (etapa 7, 01/2027: Gestão › 📦 Estoque › ⚙️ Administração, só gestor).** A aba "6. Administração /
Reset" do programa do PC, com as MESMAS funções do `database.py` (`excluir_nota_fiscal_entrada`,
`excluir_contagem_estoque`, `exportar_tabelas_estoque`). No computador, as duas listas lado a lado (notas fiscais e
contagens); no celular, uma de cada vez (abinhas 🧾 Notas fiscais / 📝 Contagens) em cartões, com a linha "marcadas ·
Excluir" presa no alto enquanto rola.
- **Marcar**: clique (ou toque) na linha, no quadradinho ou em "marcar todas" (as que aparecem na busca); Shift +
  clique marca do último até ali; Esc desmarca. A busca (número, fornecedor, CNPJ, data, valor, "custo manual"; nas
  contagens, nome, responsável, data ou ID) desmarca o que sumiu da lista: só sai o que está na tela. 300 de cada vez,
  com "Mostrar mais".
- **Confirmação dupla**: o 1º clique só confere e mostra tudo o que vai sair (a lista, o total em R$ e itens) com os
  avisos do programa: ✍️ a nota do CUSTO MANUAL (o produto fica sem custo no Valor do Estoque), 📄 quantos XML voltam
  para "Notas baixadas da SEFAZ" (só os que existem no servidor), 🔒 a contagem com o VALOR DO ESTOQUE FECHADO (o valor
  também é apagado). O botão vermelho só liga depois de marcar "Entendo: excluir NÃO pode ser desfeito". Se algo
  mudou entre conferir e excluir (outra pessoa excluiu, a nota ganhou itens, a contagem ganhou o valor fechado), nada
  é apagado e a janela mostra o resumo novo para confirmar de novo. Sem conseguir conferir os valores fechados, nada
  é apagado (o aviso do programa). No máximo 500 de uma vez; uma exclusão de cada vez no servidor. Enquanto o 💾 backup
  baixa, o 🗑️ Excluir fica desligado, e a exclusão espera o backup terminar de ler o banco (a cópia "antes de excluir"
  sai inteira).
- **Depois de excluir**: a mensagem fica na tela ("2 de 2 nota(s) excluída(s) com sucesso..."); se o banco falhou numa
  delas (até se a conexão cair no meio), a linha fica amarela e diz qual não saiu (ela continua marcada); se o XML de
  uma nota não voltou para a lista, a linha também avisa. Se a resposta se perde no caminho, a tela diz que não dá para
  saber se terminou e lê tudo de novo. Cada exclusão vai para o log. As outras abas leem de novo: 📋 Catálogo,
  🧾 Notas (o XML aparece de novo para lançar), 🔗 Vínculos, 🏭 Fornecedores, 📝 Contagens, ✍️ Lançar; 🔎 Consultas e
  🏷️ Franquia leem ao abrir; a 🛒 Sugestão fica marcada "de antes", como no programa.
- **💾 Backup do estoque (Excel)**: a planilha com as tabelas como estão no banco, uma aba por tabela (as do backup que
  o programa faz antes do ☢️ Apagar tudo, mais o 🏷️ Cadastro Franquia e as rotinas do app), e a aba "Resumo" com
  quantas linhas cada uma tem. Também pela janela de confirmação, antes de excluir. Números continuam números, datas
  em AAAA-MM-DD HH:MM:SS, texto com Enter continua com Enter. Tabela com mais de 100 mil linhas vai em várias abas. Se
  uma tabela não abre, nenhum arquivo sai (nada de backup pela metade).
- De propósito diferente do programa: a busca nas listas; a confirmação dupla com o resumo conferido no servidor (o
  programa confiava na lista da tela); o backup é baixado no navegador e não fica gravado no servidor (as datas vão como
  texto AAAA-MM-DD, o programa grava data do Excel); coluna com nome
  de senha/token nunca vai para o backup (hoje nenhuma tabela do estoque tem; é uma rede de segurança); o ☢️ Apagar
  tudo não existe na Web.
- Código: `gestao_administracao.py` + `planilha_xlsx.py` + `templates/gestao_estoque.html`. Rotas (só gestor):
  `GET /api/gestao/estoque/admin/{notas,contagens}`, `POST .../admin/{notas,contagens}/{conferir,excluir}`,
  `GET .../admin/backup.xlsx`. Cada exclusão e cada backup vão para o log com o nome de quem fez. A trava e a
  conferência valem para a Web (o servidor é um processo só); o programa do PC não passa por elas.

### 1.9 🏷️ Cadastro Franquia (no programa do PC desde 11/2026)
| Função | Na Web | Status |
|---|---|---|
| Lista do que mandar para a franquia (📝 para enviar, 🚚 chegando nas notas novas, 📤 enviados, ✅ cadastrados, 🚫 não vende), com os avisos do que falta | Gestão › 📦 Estoque › 🏷️ Cadastro Franquia | ✅ |
| Editar nome, código de barras, NCM, custo, markup e preço de venda (custo × markup, terminando em ,90); ↺ Voltar à sugestão | Gestão › 📦 Estoque › 🏷️ Cadastro Franquia (editor embaixo; no celular, numa janela) | ✅ |
| Markup nos selecionados e ⚙️ Markup por categoria | Gestão › 📦 Estoque › 🏷️ Cadastro Franquia | ✅ |
| 📤 Planilha para a franquia e marcar como enviados; ✅ Já cadastrado, 🚫 Não vende, 📝 Voltar para 'Para enviar' | Gestão › 📦 Estoque › 🏷️ Cadastro Franquia | ✅ |
| 🔎 Códigos de barras da unidade pelas notas antigas | Gestão › 📦 Estoque › 🏷️ Cadastro Franquia (lê em segundo plano) | ✅ |

**Como ficou na Web (etapa 6, 01/2027: Gestão › 📦 Estoque › 🏷️ Cadastro Franquia, só gestor).** A aba do programa com
o MESMO `cadastro_franquia.py` (o do programa e do aviso de produto novo do robô): a mesma lista, as mesmas contas e a
mesma planilha. O teste de comparação confere a ordem, os filtros, as colunas, os avisos, a linha de detalhe e a conta
do preço. No computador, tabela com o editor embaixo (como no programa); no celular, cartões (tocar abre o editor numa
janela).
- **Lista**: Mostrar (📝 Para enviar, 🚚 Chegando nas notas novas, 📤 Enviados, ✅ Cadastrados, 🚫 Não vende, Todos),
  categoria e busca (nome para a franquia, nome do produto, código de barras ou ID). Os que estão chegando vêm
  primeiro; cores do programa (🚚 azul, aviso laranja, cadastrado verde, não vende cinza). Aviso quando um item das
  notas novas ainda não tem produto, com o botão 🧾 Abrir a aba Notas.
- **Selecionar** como no programa: clique (só este), Ctrl + clique (junta), Shift + clique (faixa), Ctrl+A (todos da
  lista), Esc (desmarca), setas (Shift junta), espaço e Enter (vai para o editor). No celular, a caixinha de cada cartão
  e "☑ Marcar todos da lista".
- **Editor**: nome, código de barras, NCM, custo, markup e venda; mudar custo ou markup refaz a venda (custo × markup,
  terminando em ,90); a linha de detalhe diz de onde veio o custo e o código, o markup da categoria, o markup real e a
  nota que está chegando. Enter ou 💾 Salvar grava só o que mudou desde que o produto foi aberto (como no programa).
  Se a lista recarrega enquanto se digita (🔄, voltar para a aba, fim de outra ação), o editor continua com o que foi
  digitado; sem nada digitado, ele mostra os valores de agora. Números gigantes (1 bilhão ou mais, ex.: a chave da nota
  colada no custo) são recusados com explicação.
- **Botões**: markup nos selecionados (enviados e cadastrados não mudam), **📤 Gerar planilha para a franquia** (as 5
  colunas que a franquia pede; avisa o que falta; depois de baixar pergunta se marca como enviados e guarda os valores
  mandados), ✅ Já cadastrado, 🚫 Não vende, 📝 Voltar para 'Para enviar', ↺ Voltar à sugestão, **⚙️ Markup por
  categoria** e **🔎 Códigos de barras das notas antigas** (lê os XMLs em segundo plano, mostrando "i de N" no próprio
  botão, que fica desligado até acabar; a tela continua livre).
- Diferenças de propósito: se a lista mudou no servidor (nota nova, o programa do PC ou outra tela) depois que a tela
  carregou, ✅ Já cadastrado e o "marcar como enviados" da planilha (que guardam os valores da tela) não gravam e
  mostram a lista nova ("A lista mudou…"); 🚫 Não vende e 📝 Voltar para 'Para enviar' só mudam a situação, então só
  recusam se a situação mudou; salvar ou aplicar markup num produto apagado ou juntado em outra tela não cria linha
  solta no cadastro (avisa e recarrega); a janela do markup por categoria confere todos os valores e grava todos juntos
  (um valor errado, uma categoria renomeada no programa bem na hora ou o banco caindo = nada gravado); e se o markup de
  uma categoria mudou enquanto a janela estava aberta, ela mostra o valor de agora em vez de gravar por cima.
- Código: `gestao_franquia.py` + `cadastro_franquia.py` (o do programa) + `planilha_xlsx.py` +
  `templates/gestao_estoque.html`. Rotas (só gestor): `GET /api/gestao/estoque/franquia`, `POST .../franquia/{salvar/<id>,
  voltar,markup,marcar,planilha.xlsx}`, `GET|POST .../franquia/markups`, `GET|POST .../franquia/codigos`.

---

## 2. Painel do Gestor — gamificação (`main.py` — 3.800 linhas, 14 abas)

> **🔕 GAMIFICAÇÃO DESLIGADA (01/2027) — não migrar.** A loja passou a usar outro programa de gamificação e o Rodrigo
> pediu para desligar a do Telegram por completo (e o bot, porque holerites, onboarding, canal confidencial, fotos de NF
> e `/lancar` também não são mais usados). Uma chave nova, **`GAMIFICACAO_ATIVA`** (não existe no config.py = **desligada**),
> lida na hora por `database.gamificacao_ativa()`, `agendador.gamificacao_ativa()` e `telegram_bot.bot_ativo()`:
> - **Para:** missões, início/fim de jornada e lembretes, fechamento do mês (pódio), drop, fotos de entrega/NF do bot e o
>   lembrete das 09:00 dos comunicados do Telegram (agendador); o bot fica parado sem falar com o Telegram (e o serviço
>   `gamificacao-bot` é desligado no servidor: `sudo systemctl disable --now gamificacao-bot.service`); pontos da meta
>   (`verificar_e_premiar_meta_diaria` não faz nada — vale para a Web, o PC e o bot); a tarefa escondida que cada
>   agendamento criava; na TV a aba 📋 Operacional (tarefas, pódio, feed, resgates) e a barra de progresso (a TV abre
>   no 🗺️ Mapa, com os 📅 Próximos Agendamentos em cima da escala); nos 👔 Fixos: 📋 Tarefas, 📢 Faltou hoje, 🔁
>   Transferir, 🧹 Zerar pontos e "Notificar às" (as rotas respondem 409 "desligada"); os ⭐ pontos dos 📨 Comunicados e
>   do 🧭 Perfil (também dos antigos que tinham pontos: quem lê ou responde com ela desligada fica com `SaldoOk = 0`, e
>   o robô nunca põe esses pontos no saldo, nem se ela for ligada de novo).
> - **Continua igual:** 📅 agendamentos (carrinho, festas de aniversário…: criar, editar, excluir, aviso no grupo do
>   Telegram, WhatsApp de confirmação e pós-venda, lembretes do `agendador_lembretes`; excluir ainda solta a tarefa dos
>   agendamentos antigos), tudo o que o sistema **manda** pelo Telegram (escala, folgas do mês, avisos da gestão, resumo
>   da folha…: não dependem do bot), metas e lucro na TV, comunicados e perfil (sem pontos), o cadastro dos 👔 Fixos.
> - **Fixos sem o bot:** o ID do Telegram e o horário de notificação ficam opcionais (o Telegram só serve para mandar as
>   folgas do mês pelo Telegram); funcionário novo sem Telegram ganha o horário 08:00 e o ID vem do próprio banco
>   (`SCOPE_IDENTITY`; antes era achado pelo Telegram, e vazio acharia outra pessoa). O programa do PC sempre exigiu o
>   Telegram: se o banco tiver esse campo como "único" e recusar o 2º fixo sem Telegram, a tela diz isso (nada é gravado).
> - **Faturamento sem o PC:** a **meta do mês nasce sozinha** às 00:05 do dia 1º (o robô confere todo dia e ao ligar),
>   e também ao lançar pela Gestão › 📊 Folha um dia sem meta
>   ("Meta MM/AAAA", do dia 1 ao último dia, valor e setor copiados da última meta, 0 pontos, Ativa, descrição vazia
>   como a do PC — a TV mostra); a janela avisa antes ("nova: é criada ao lançar"). Não encavala com uma meta do PC que
>   pegue parte do mês (ex.: a do PC vai até 04/01 → a nova começa em 05/01). O programa do PC só cria metas (não edita):
>   o **valor** muda em Gestão › 📊 Folha › ⚙️ Folha fixa e meta › **🎯 Meta de faturamento do mês** (01/2027; ver
>   abaixo, na seção da Folha). Dia de um mês antigo sem meta ganha a meta daquele mês
>   (não soma na meta do mês de hoje, que é a da TV). Dois lançamentos juntos criam uma meta só (trava + confere de novo).
> - **Para ligar de novo:** `GAMIFICACAO_ATIVA = True` no config.py, reiniciar a API e o agendador e
>   `sudo systemctl enable --now gamificacao-bot.service`. Nenhum dado foi apagado (tarefas, pontos, ranking e metas
>   antigas continuam no banco).
> **Instalada no servidor e conferida pelo Rodrigo em 01/01/2027** (com o `.bak137` e o bot desligado com
> `disable --now`: "funcionou, até o momento sem erros"). Próxima conferência natural: 01/02/2027 depois das 00:05, a TV
> deve mostrar a "Meta 02/2027" criada sozinha.
> Teste: `teste_gami_servico.py` (o banco de mentira `gami_banco.py`), com a chave desligada e ligada.

O painel Web de hoje (`/`) **mostra** tarefas, validação, feed, resgates, metas e lucro (tela de TV),
mas não deixa **mexer**. Os funcionários usam o bot do Telegram (continua igual). *(Até 01/2027; ver o quadro acima.)*

| Função | Na Web | Status |
|---|---|---|
| Dashboard (gráfico do ranking) | Gestão › Equipe › Dashboard (painel mostra pódio) | 🟡 |
| Funcionários: cadastrar, editar dados completos, excluir | Gestão › 👥 Equipe › 👔 Fixos | 🧪 |
| Histórico e pendências de hoje do funcionário (e as tarefas ativas) | Gestão › 👥 Equipe › 👔 Fixos › 📋 Tarefas | 🧪 |
| Zerar pontos do mês | Gestão › 👥 Equipe › 👔 Fixos › ✏️ Editar | 🧪 |
| 📢 Lançar tarefas no grupo (falta/atestado) | Gestão › 👥 Equipe › 👔 Fixos › 📢 Faltou hoje | 🧪 |
| 🔁 Transferir as tarefas fixas (diárias, semanais e mensais) para outro funcionário — ou copiar (os dois ficam); escolhe quais; não duplica o que o outro já tem; quem entrega mantém o histórico (no PC desde 10/2026: Funcionários › Tarefas Ativas ou Ações) | Gestão › 👥 Equipe › 👔 Fixos › 📋 Tarefas › 🔁 | 🧪 |
| Grupos: criar, editar, excluir, membros | Gestão › Equipe › Grupos | ⬜ |
| Catálogo de tarefas (modelos) | Gestão › Equipe › Tarefas | ⬜ |
| Atribuir tarefas (com recorrência), desatribuir | Gestão › Equipe › Atribuir | ⬜ |
| Validar entregas (foto, aprovar, recusar) | Gestão › Equipe › Validar (painel só mostra) | 🟡 |
| Ranking | Gestão › Equipe › Ranking (painel mostra) | 🟡 |
| Relatórios: pendências, análise de tarefas + justificativas, resgates | Gestão › Equipe › Relatórios | ⬜ |
| Feedbacks (filtros) | Gestão › Equipe › Feedbacks | ⬜ |
| Agenda semanal do funcionário | Gestão › Equipe › Agenda | ⬜ |
| Loja: produtos (criar/editar), aprovar / recusar resgate | Gestão › Equipe › Loja (painel mostra resgates) | 🟡 |
| Metas: meta principal, modelos de metas diárias, apuração diária, lucro mensal | Gestão › Metas (painel mostra) | 🟡 |
| Conquistas: criar / excluir | Gestão › Equipe › Conquistas | ⬜ |
| Consultar NFs (lançadas pela equipe): filtros, foto, recriar botões no Telegram | Gestão › Equipe › NFs | ⬜ |

**👔 Fixos na Web (11/2026: Gestão › 👥 Equipe, a antiga página 👤 Freelancers, agora com as abas 👔 Fixos, 👤 Freelancers e 📅 Folgas; `/gestao/freelancers` e `/gestao/equipe`):** o "Funcionários Cadastrados" do `main.py` (`gestao_equipe.py`). Cada funcionário vira um cartão (cargo, horário de notificação, folga semanal e domingo 6x1, Telegram ✅/⚠️, WhatsApp, 🏖️ férias) com 📋 Tarefas (pendências de hoje, tarefas ativas, 📜 histórico completo — os 400 mais recentes —, 🔁 transferir/copiar as fixas, 📢 lançar no grupo), ✏️ Editar (tudo da janela do PC: Telegram, WhatsApp, cargo, horário, folgas, férias/afastamento, verificador; embaixo, 🧹 Zerar pontos do mês e 🗑️ Excluir, com pergunta antes) e 📢 Faltou hoje. As regras e as funções do banco são as mesmas do PC. Segurança: o CPF e o verificador NUNCA vão para a página (o campo mostra só "••• cadastrado — digite só para trocar"; vazio = mantém; há a opção de apagar); a mensagem do 📢 não mostra o ID do grupo; não dá para excluir o próprio cadastro. Novo/editar não deixam dois funcionários com o mesmo Telegram (o bot se confundiria).

## 3. Escala da Loja (`escala_loja_main.py` — 3.000 linhas) — **1º módulo a migrar**

Levantamento completo do programa (10/10/2026): 43 funções. O painel da TV mostra só o mapa,
o fluxo e as pausas de **hoje**, sem deixar mexer. Na Web fica em **Gestão › Escala**.

### Entrega 1 — Escala do dia (instalada em 10/2026: Gestão › Escala)
| Função | Status |
|---|---|
| 1. Data: calendário, ◀ ▶, Hoje; dia da semana, "(hoje)" e 🎉 feriado | 🧪 |
| 2. Mapa da loja (imagem) com as posições no mesmo lugar do PC; cores: verde escalado, vermelho vazio, azul fixo sugerido, laranja de folga, amarelo turno sem pessoa | 🧪 |
| 3. Em cada posição: nomes e horários, [curta]/[longa] do freelancer, [FOLGA], (Fixo), setor | 🧪 |
| 4. Resumo do dia: pessoas, posições vazias, custo dos freelancers e quantos já pagos | 🧪 |
| 5. Alertas do dia: 2 lugares ao mesmo tempo, folga/férias/afastamento, sem horário, turno sem pessoa, posição removida, mais de 10h no dia, intervalo errado, mais de 6h sem intervalo | 🧪 |
| 6. Gráfico do fluxo: pessoas por hora (7h–23h) sem quem está no intervalo, filtro por setor, vermelho com menos de 3 | 🧪 |
| 7. Clicar na posição abre o painel com os turnos dela (vários turnos por posição) | 🧪 |
| 8. Escolher funcionário (com [FOLGA] marcado) ou freelancer | 🧪 |
| 9. Entrada, saída (preenchida pela jornada padrão) e intervalo, com máscara HH:MM | 🧪 |
| 10. Freelancer: diária Curta/Longa (sugerida pela duração, dá para trocar) e prévia do valor (✅ já pago) | 🧪 |
| 11. Foco do dia (texto do turno) | 🧪 |
| 12. Salvar / atualizar / limpar / excluir turno; Enter salva | 🧪 |
| 13. Conferências ao salvar: horário válido, entrada ≠ saída, intervalo completo e dentro do turno, mesma pessoa em 2 lugares (bloqueia), funcionário de folga/férias (pergunta), mais de 10h (pergunta), turno de freelancer já pago (avisa) | 🧪 |
| 14. Excluir turno já pago: avisa que o pagamento continua registrado | 🧪 |
| 15. 📋 Copiar escala de ontem / da semana passada (avisa que substitui a do dia) | 🧪 |
| 16. 🪄 Gerar intervalos automáticos (pergunta antes de substituir os feitos à mão, mostra conflitos) | 🧪 |
| 17. ⏱️ Gerenciar intervalos: lista do dia por setor e horário, verde/vermelho, Enter salva e passa para o próximo | 🧪 |
| 18. 📢 Enviar a escala no grupo do Telegram (com confirmação) | 🧪 |
| 19. 📱 Confirmar escala no WhatsApp: mensagem a cada pessoa (data com o dia da semana, posição, horário, intervalo) + diretriz do setor; antes de enviar pergunta **para quem**: 👥 todos, 👔 só os fixos (funcionários) ou 🧑‍🍳 só os freelancers (com quantos e quem em cada opção; igual no PC); resumo enviados/falhas | 🧪 |
| 20. Mensagens rápidas de status | 🧪 |
| 21. ☕ Intervalos no WhatsApp (só na Web): cada escalado recebe só o horário do intervalo dele + um aviso de que não seguir o horário prejudica a operação (aviso editável, com prévia); todos / só fixos / só freelancers; avisa quem fica de fora (sem intervalo ou sem telefone). Também na janela ⏱️ Gerenciar intervalos | 🧪 |
| 22. 🖨️ Imprimir escala (só na Web; substitui o Word do mural): folha A4 com a escala do dia por setor (entrada, saída, intervalo), a ordem dos intervalos e o aviso; escolhe o que sai no papel (lembra a escolha); imprime ou salva em PDF. **Cabe em 1 folha A4:** a letra se ajusta sozinha (14pt com pouca gente, até 7,5pt com dia cheio — 32 pessoas cabem), a escala é uma tabela só com o setor numa linha, e a ordem dos intervalos vai em 2 colunas com o nome curto (sem repetir); a janela avisa antes se cabe | 🧪 |

**Depuração da Entrega 1 (10/2026) — 17 correções:** turno que passa da meia-noite agora é conferido
contra os outros da mesma posição; turnos em posição removida do mapa aparecem (lista "Removidas do
mapa") e podem ser excluídos; banco fora do ar avisa em vez de mostrar o dia vazio; o fixo já escalado
em outra posição não aparece mais como "disponível" (também no PC); "830" digitado vira 08:30; trocar
de dia rápido não mostra mais a escala do dia errado; falha ao carregar limpa a tela e trava os botões;
clique duplo no Copiar não duplica; WhatsApp não manda "None às None" e o acompanhamento tenta de novo
quando a rede cai; trocar freelancer por funcionário apaga a diária curta/longa; a página se atualiza
ao voltar para a aba.

**Depuração 3 (19/10/2026) — Escala, freelancers, pagamentos, folha, avisos, clientes, comunicados, perfil e
liderança.** Robô passou nas 120 rotas da Gestão e das páginas públicas com dados certos, vazios e errados.
- Trocar o **freelancer** de um turno (Web, PC e escala fixa): o que já foi PAGO fica registrado para quem recebeu
  (💰 Pagamentos: "turno excluído") e quem entrou fica A PAGAR; a correção pendente (horário real, ajuste) do
  anterior não passa para o novo; ao pagar, o pagamento fica com o freelancer que está no turno (o recibo vai
  para o WhatsApp certo). A pergunta "Turno já pago" da Web diz quem fica a pagar.
- 🧭 Perfil e 👔 Liderança: fator "forte" = 30% ou mais **ou** parte do perfil do cartão (o "+ 🔵 Conforme" entra
  com 27%): a dica "Ninguém com C forte" não aparece mais com alguém 🟢 Estável + 🔵 Conforme na equipe; o
  "Traz para a equipe" do candidato segue a mesma regra. Vincular com cadastro inválido responde em vez de erro 500.
- 👔 Liderança: envio de WhatsApp interrompido no meio mostra o motivo (antes "WhatsApp falhou: ?").
- Folha: lançar o faturamento atualiza na hora a dica de dias parecidos da Escala (antes até 10 minutos depois).

**Depuração do mapa (13/10/2026) — posições encavaladas / fora da planta.** As posições eram guardadas em
proporção da *área do mapa da janela do programa do PC*, mas a planta tem tamanho fixo (1180 × 600). Abrir
o programa maximizado regravava esse tamanho e todas as bolinhas saíam do lugar (na Web e no PC). Correção:
- **📐 Arrumar mapa** (Web, só gestor): barras de largura/altura levam todas as bolinhas de volta de uma
  vez; depois dá para arrastar uma a uma (mouse ou dedo) e 💾 Salvar. Ao salvar, as posições passam a ser
  proporção da **planta** e o mapa fica **fixo** (`ConfiguracoesEscala.MapaFixo = 1`).
- Mapa fixo: o PC desenha e cria posições em proporção da planta e não regrava mais o tamanho da janela; a
  Web ignora o tamanho gravado (um PC com o programa antigo não tira mais nada do lugar).
- Avisos 📐 nos alertas do dia: "ainda depende da janela do PC", "fora da planta" e "uma em cima da outra".
- Textos de posições vizinhas não ficam mais um em cima do outro (Web e PC): o texto desce até ficar livre
  (fio tracejado até a bolinha na Web) e o [setor] repetido aparece uma vez só.

### Entrega 2 — Cadastros e configurações
(Os freelancers — itens 25 a 27 — foram junto com a Entrega 3: **Gestão › 👥 Equipe › 👤 Freelancers**.)

| Função | Status |
|---|---|
| 21. 🔧 Modo "configurar mapa": clicar num lugar vazio cria posição (nome + setor) | ⬜ |
| 22. Clicar numa posição: mudar nome e setor | ⬜ |
| 23. Remover posição do mapa (as escalas antigas continuam guardadas) | ⬜ |
| 24. Etiqueta do setor em cada posição ([Sem Setor] no modo configurar) | ⬜ |
| 25. 👤 Freelancers: lista com telefone e "a pagar até hoje" | 🧪 |
| 26. Freelancer: novo, editar, excluir (avisa se ainda falta pagar) | 🧪 |
| 27. Freelancer: botão Pagamentos (abre tudo o que está pendente dele) | 🧪 |
| 28. 📝 Diretrizes por setor (texto do WhatsApp, *negrito*) | ⬜ |
| 29. ⚙️ Automação: máx. horas sem pausa, duração do intervalo, jornada padrão | ⬜ |
| 30. Horários de pico por dia da semana | ⬜ |

### Entrega 3 — Pagamentos de freelancers (instalada em 10/2026: Gestão › 💰 Pagamentos)
No celular cada turno vira um cartão; toque marca, ✏️ corrige. Recibo: copia **e** abre a conversa do
WhatsApp com o texto pronto. Excel: baixa o .xlsx (feito pelo próprio servidor, sem precisar de programa extra).
As contas, os textos da lista, do recibo e do Excel são os MESMOS do PC (escala_regras.py).
**Recibo automático (10/2026):** ao ✅ Marcar como PAGO (opção "📱 Mandar o recibo no WhatsApp de cada freelancer",
lembrada no aparelho), cada freelancer recebe pelo número da loja o recibo SÓ dos turnos pagos agora, com o cabeçalho
"💰 Pagamento feito: R$ … · data · forma" (um de cada vez, a cada 2,5 s). A lista mostra em cada turno pago 📱 recibo
enviado / ⚠️ não foi (motivo) / 📵 sem WhatsApp; na janela 📋 Recibo, **📱 Mandar agora** reenvia. Se o WhatsApp
falhar, o pagamento continua salvo. Tabela `RecibosFreelancer`. Com turnos de **vários freelancers** marcados (ou a
lista toda), o 📋 Recibo abre "📱 Recibos de N freelancers": um recibo para cada um (ver o texto, quem já recebeu vem
desmarcado, quem não tem WhatsApp não dá para marcar) e **📱 Mandar para N**.

| Função | Status |
|---|---|
| 31. Filtros: período + atalhos (esta semana, semana passada, este mês, tudo até hoje), freelancer, pendentes/pagos/todos/🗑️ excluídos | 🧪 |
| 32. Linha com os valores atuais (diárias, hora extra, blocos) | 🧪 |
| 33. Tabela dos turnos: data (🎉), freelancer, posição, escala, real, horas, diária, extras, ajuste, total, situação (cores) | 🧪 |
| 34. Resumo por freelancer (turnos, pendente, pago); clicar filtra | 🧪 |
| 35. Totais: a pagar, pago, selecionados | 🧪 |
| 36. Selecionar vários turnos | 🧪 |
| 37. ✏️ Corrigir horário real, ajuste (+/-), observação e diária, com prévia do cálculo | 🧪 |
| 38. ✅ Marcar como pago: data e forma (Pix, Dinheiro, Transferência, Outro; lembra a última); bloqueia turno sem horário | 🧪 |
| 39. ↩️ Desfazer pagamento | 🧪 |
| 40. 📋 Recibo do freelancer para o WhatsApp (na Web: copiar **e** abrir a conversa) | 🧪 |
| 41. 📊 Exportar Excel (baixar) | 🧪 |
| 42. ⚙️ Valores: diárias longa/curta (tempo e valor seg-sáb / dom-feriado), hora extra, bloco, limite da curta, exemplos | 🧪 |
| 43. 📅 Feriados: lista por ano, adicionar, nacionais do ano, remover | 🧪 |
| 44. Recibo com a conta separada para quem teve ajuste **positivo** (PC e Web): "📅 dia · das X às Y / • Diária: R$ / • Hora extra: + R$ / • 🎁 Presente: + R$ (motivo) / Total pago". O valor combinado na 🙋 Vaga aparece como "💬 Valor combinado" (e o que for dado a mais na hora de pagar, como presente). Sem ajuste ou com desconto: a linha de sempre | 🧪 |
| 45. 🗑️ **Excluir da lista de pagamentos SEM tirar da escala** (11/2026, a pedido do Rodrigo): marca os turnos PENDENTES → janela com a lista e um motivo (opcional) → saem de ⏳ Pendentes, do "falta pagar" (Web e PC), da Folha e do custo da Escala, mas o freelancer continua escalado. Ficam em **Mostrar › 🗑️ Excluídos** ("Excluído dos pagamentos em dd/mm por Fulano · motivo"; a lista normal avisa "🗑️ N excluído(s) neste período") e voltam com **♻️ Restaurar** (com o horário real, ajuste e observação que tinham). Turno PAGO não é excluído (↩️ Desfazer antes); excluído não é corrigido, pago nem vai no recibo; se o freelancer do turno mudar na escala, quem entra aparece para pagar. Colunas novas em `PagamentosFreelancer` (Excluido, ExcluidoEm, ExcluidoPor, MotivoExclusao), criadas sozinhas | 🧪 |

**Como fica por dentro:** as regras da escala (conflitos, folga, jornada, intervalo, valor do
freelancer, recibo) passam para um arquivo só, usado **pelo PC e pela Web** — as duas versões
conferem igual. Na Web, as conferências são refeitas no servidor com os dados do banco na hora
de salvar (se o PC e a Web mexerem no mesmo dia, a última gravação confere de novo).

### Novo (só na Web) — 📊 Folha × Faturamento × Clima (10/2026: Gestão › 📊 Folha)
Meta: folha (fixos + freelancers) em até **18% do faturamento** (a meta muda na tela). Para cada dia:
- **Faturamento** = o lançado na Gamificação (Metas → Lançar Apuração Diária). Só há uma meta por vez;
  se o mesmo dia aparecer em duas, vale o maior (não soma duas vezes). *(01/2027: com a gamificação desligada, lançado
  pela 💰 Lançar faturamento daqui; a meta do mês nasce sozinha — ver o quadro da seção 2.)*
- **🎯 Meta de faturamento do mês** (01/2027; a da TV), em ⚙️ Folha fixa e meta
  (só o gestor): muda o valor da meta de **hoje** (a mesma que a TV mostra: cobre hoje, Ativa primeiro) e o das metas que
  **começam depois de hoje** (se o PC já tinha criado). Os meses seguintes nascem com esse valor (o robô das 00:05 copia
  da última). Metas de meses que já passaram nunca mudam. Sem meta hoje: cria a do mês já com o valor (com a gamificação
  ligada, recusa: a meta é a do programa do PC). Menos de R$ 1.000 é recusado ("300" no lugar de 300.000); a janela
  mostra "= R$ 300.000,00" enquanto digita. Log: `[GESTÃO] … meta de faturamento do mês … R$ antes -> R$ novo`.
  Teste: `teste_meta_faturamento.py` e `teste_meta_faturamento_tela.js`. **Instalado (`.bak138`) e usado pelo Rodrigo
  em 01/01/2027** (meta de 2027 salva pelo campo).
- **Fixos** = folha do mês (salários + encargos + benefícios), informada em ⚙️ Folha fixa e meta e
  dividida pelos dias do mês (custa igual com o funcionário de folga ou a loja fechada). Mês sem valor
  usa o mês informado mais perto (marcado com *).
- **Freelancers** = o valor de cada turno, o mesmo da tela de Pagamentos.
- **Pessoas e horas** = a escala do dia (sem o intervalo).
- **Clima** = máxima, mínima e chuva de Rondonópolis - MT (`clima.py`, Open-Meteo: gratuito, sem cadastro).
  O robô busca de 3 em 3 horas a previsão e os últimos 14 dias, e completa o histórico de todos os dias
  que têm faturamento (o cruzamento já começa com o passado). Outra cidade: `CLIMA_CIDADE`,
  `CLIMA_LATITUDE`, `CLIMA_LONGITUDE` no config.py.

Na tela: mês até o último dia lançado (fixo de todos os dias até ali + freelancers ÷ faturamento, com
aviso dos dias sem faturamento lançado), último dia lançado, **próximos dias** (previsão + média dos
"dias parecidos": mesmo tipo de dia e máxima até 1,5° de diferença), dia a dia do mês e **calor × vendas**
(faturamento, freelancers, pessoas e folha por faixa de temperatura; dias de chuva × sem chuva; filtro
semana × sáb/dom/feriado). Também aparece:
- na **Escala** (linha do clima do dia + "em dias parecidos: ~R$ X, N freelancers");
- no **app** (Gestão › Resumo: card com o último dia lançado e a previsão de hoje);
- no **Telegram**: quando o faturamento do dia é lançado, o robô manda o resumo (dias lançados
  atrasados vão juntos; o de hoje só depois das 21h; no fim, a previsão do próximo dia).

**Melhorias (10/2026):**
- **Chuva por horário**: guarda também a chuva da tarde/noite (12h–22h) e as horas de chuva; só ela conta como
  "dia de chuva" (chuva de madrugada quase não muda a venda). Dias antigos sem o horário usam 5 mm no dia.
- **📌 Dia atípico** (feriado prolongado, evento, loja fechada, sistema parado…): botão na tabela do dia a dia;
  o dia sai das médias de calor × vendas, dos "dias parecidos" e do "falta lançar" (os números continuam na folha).
- **"Dias parecidos"** = mesmo tipo de dia + máxima até 1,5° + o mesmo tempo (chuva à tarde × seco).
- **Comparar** com o mesmo dia da semana passada (7 dias antes) e do ano passado (364 dias: mesmo dia da semana):
  coluna na tabela, cartão do último dia e resumo do Telegram; cartão do mês compara com o mês anterior no mesmo período.
- **📈 Gráfico do mês**: três painéis no mesmo eixo de dias (faturamento; máxima com os dias de chuva à tarde;
  folha do dia × meta), com dica ao passar o dedo/mouse.
- **💰 Lançar faturamento** pela Gestão (e pelo app, que abre a mesma janela): MESMA regra da Gamificação e do
  `/lancar` do Telegram — `database.lancar_apuracao_diaria` + `verificar_e_premiar_meta_diaria` (pontos da meta,
  com estorno se corrigir para menos). Meta: a do lançamento que já existe no dia; senão a meta cujo período tem o
  dia; senão a ativa hoje. Lançar de novo o mesmo dia substitui o valor. **Gamificação desligada (01/2027):** sem
  pontos; sem meta no dia, cria a meta do mês do dia (não usa "a ativa hoje"); o lembrete das 09:15 fala só da Web.
- **Telegram** (agendador): 09:15 lembrete de faturamento não lançado (últimos 7 dias, sem os atípicos); 09:20 do
  dia 1 ao 5 o fechamento do mês anterior (espera os atrasados até o dia 5); 10:00 **boletim de previsão e escala**
  (todo dia): hoje e os próximos 3 dias com clima, faturamento e freelancers de dias parecidos × escalados; alertas de
  escala com menos freelancers do que costuma (dia seco) e de chuva à tarde quando nesses dias a venda cai 15% ou mais.

Arquivos: `folha_faturamento.py`, `clima.py`, `templates/gestao_folha.html`; tabelas `ClimaDiario`,
`FolhaFixaMensal`, `ParametrosFolha`, `DiasAtipicos` (criadas sozinhas).

### Novo (só na Web) — 📣 Avisos da gestão: Telegram ou grupo do WhatsApp (10/2026: Gestão › 📣 Avisos)
Todos os avisos da gestão que o robô manda (estoque, preços, notas da SEFAZ/XML, produtos novos para a franquia,
orçamentos, boletim de previsão e escala, resumo do faturamento e folha, lembrete e fechamento do mês) saem por
`alertas_estoque.enviar()`. Na tela se escolhe o canal: **Telegram**, **WhatsApp (grupo)** ou **os dois**, e o grupo
(lista dos grupos em que o número da Z-API participa; ou o ID à mão). Fica no banco (`ConfigAvisos`), então o robô e o
servidor usam a mesma escolha sem reiniciar. No WhatsApp a formatação do Telegram (`<b>`, `<i>`) vira `*` e `_`.
Se o WhatsApp falhar, o aviso vai pelo Telegram com um alerta (nada se perde). Os avisos da Gamificação (tarefas,
comunicados, pontos) e os comandos do grupo (`/lancar`…) continuam no Telegram. Arquivos: `notificador_whatsapp.py`
(`enviar_para_grupo`, `listar_grupos`, `html_para_whatsapp`), `alertas_estoque.py`, `templates/gestao_avisos.html`.

### Novo (só na Web) — 📢 Clientes: cadastro e mensagens no WhatsApp (10/2026: Gestão › 📢 Clientes)
Cadastro dos clientes (nome, WhatsApp, aniversário, etiquetas como "VIP", "Delivery", e se **autorizou** receber) e
mensagens como uma lista de transmissão: texto com `{nome}` (vira o primeiro nome), **foto tirada no celular**
(a página diminui para 1280 px antes de subir), para "Todos" ou uma ou mais etiquetas, **agora ou agendada**.
Saem por um **número só dos clientes** (2ª instância da Z-API; ID e token gravados no banco pela aba ⚙️ Ajustes,
nunca no config.py; recusa a instância da loja), para que um bloqueio não pare a escala e os avisos. O robô
(`agendador.py`, de minuto em minuto) manda em fila: 1 mensagem a cada 6–15 s, só das 8h às 21h, no máximo 300 por dia,
pula quem pediu para sair e **pausa sozinho** após 5 falhas seguidas (avisa no grupo; tipo 📢 em 📣 Avisos).
Toda mensagem termina com "responda SAIR": o webhook da Z-API (`/webhook/zapi-clientes/<segredo>`, "Ao receber") tira
a pessoa da lista e confirma; "VOLTAR" coloca de volta. Extras: 🎂 aniversário automático às 10h (texto e foto
configuráveis), **QR do balcão** (página pública `/clientes/cadastro`: o cliente se cadastra e autoriza, ganha a
etiqueta "Balcão" e uma mensagem de boas-vindas; limite por aparelho e por dia), importar planilha (.xlsx/.csv) ou a
agenda do celular (Android/Chrome), teste para o próprio número, histórico de cada envio (quem recebeu, falhou ou
pulou; cancelar, continuar, reenviar para quem falhou). Pela internet só ficam abertos o formulário do QR e o webhook.
Arquivos: `clientes.py`, `templates/gestao_clientes.html`, `templates/clientes_cadastro.html`; tabelas `Clientes`,
`ClienteEtiquetas`, `CampanhasClientes`, `CampanhaEnvios`, `ParametrosClientes`; fotos em `fotos_clientes/`.
O QR precisa de `pip install qrcode` no servidor (sem ele, o resto funciona e a tela avisa).
**Clientes+ (10/2026):** 💬 aba **Respostas** (tudo o que os clientes respondem, ligado à mensagem; quem não está
cadastrado vira cliente com um toque); 🏎️ **reserva por resposta** na mensagem (palavra, ex. QUERO, unidades e o que
é: quem responde entra numa fila, "QUERO 2" pede 2, resposta automática com a posição; quem não cabe fica na espera e
sobe sozinho — avisado — se alguém desistir; a gestão marca 📦 retirou / ❌ cancela / muda as unidades / 🔒 encerra
e pode avisar a espera que esgotou; aviso "Reservas esgotadas" no grupo da gestão); ✔️✔️ **entregue e lida** por
mensagem e por cliente (webhook "Status da mensagem"); 📵 **tem WhatsApp?** (o robô confere antes de mandar e pula
quem não tem, sem contar como falha; botão 🔎 Conferir números; vale 30 dias); 📋 **ficha do cliente** (mensagens,
leitura, respostas, reservas, 💬 Abrir no WhatsApp, ✉️ mensagem só para ele); ☑️ **seleção** (pôr/tirar etiqueta,
excluir, mensagem só para os marcados); ⭐ **filtros prontos** (aniversário no mês, novos, QR, responderam, sem
mensagem há 30 dias, nunca receberam, sem WhatsApp) e 🏷️ renomear/juntar/apagar etiquetas. Os dois webhooks da
instância dos clientes (Ao receber e Status da mensagem) usam o mesmo endereço de ⚙️ Ajustes. Tabelas novas:
`ClienteRespostas`, `CampanhaReservas` (+ colunas em `Clientes`, `CampanhaEnvios` e `CampanhasClientes`).

### Novo (só na Web) — ✅ Confirmar presença e 🙋 Vagas para freelancers (10/2026: Gestão › 🗓️ Escala)
**Confirmar presença:** a mensagem do 📱 Confirmar escala (WhatsApp) termina com um **link** de cada pessoa
(`/confirmar/<código>`): a página tem **✅ Confirmo** e **❌ Não posso** (com motivo opcional). No mapa, na lista e no
painel aparece ✅ / ⏳ / ❌ antes do nome, e o resumo do dia mostra "📲 Presença: ✅ n · ⏳ n · ❌ n". Quem avisa que não
vem gera aviso no grupo da gestão (tipo ✅ Presença e vagas em 📣 Avisos). Se a pessoa ou o horário mudar depois da
mensagem, a resposta antiga deixa de valer (volta a ⏳ quando a confirmação for mandada de novo; o link é o mesmo).
O pagamento continua com o 💰 (antes era ✅ no painel). Link e não botão do WhatsApp: pela Z-API o botão não aparece
em todo celular. O programa do PC também manda o link, mas só se o endereço da internet estiver gravado.
**🙋 Vagas:** a gestão cria a vaga (dia, posição, horário, **valor da diária** — o sistema sugere, dá para mudar —,
quantas pessoas, observação) e manda **no grupo dos freelancers** (um link para todos; a pessoa confirma com o WhatsApp
do cadastro, com limite de tentativas por aparelho) e/ou **no individual** (nome, horário, valor e o link de cada um; a
lista avisa quem já está na escala no dia e quem não tem WhatsApp). Quem quer aparece na janela e gera aviso no grupo
da gestão; **📌 Colocar na escala** escala o freelancer (mesmas conferências da escala; se a posição já tem gente, vai
para outra livre do mesmo setor ou a tela pergunta qual), grava o valor combinado como ajuste nos 💰 Pagamentos, marca
✅ e manda a confirmação. **✔️ Encerrar** avisa quem quis e não foi escolhido ("desta vez não deu"); **🗑️ Cancelar**
avisa que foi cancelada. Os links usam o endereço da internet gravado em 📢 Clientes › ⚙️ Ajustes (sem ele, só abrem
no Wi-Fi da loja e a tela avisa); pela internet só ficam abertos `/confirmar/`, `/vaga/` e `/api/presenca/`.
Arquivos: `confirmacoes.py`, `templates/presenca.html`, `templates/gestao.html`; tabelas `ConfirmacoesEscala`,
`VagasFreelancer`, `VagaRespostas`, `ParametrosVagas`.

### Novo (só na Web) — 📨 Comunicados para a equipe (10/2026: Gestão › 📨 Comunicados)
A gestão escreve o comunicado (título, chamada do WhatsApp, texto, **para quem**: todos, só fixos, só freelancers ou escolhendo um a um;
**vale até** — padrão 7 dias — e ⭐ pontos opcionais na gamificação para os fixos que confirmarem a leitura; a
mensagem do WhatsApp e a página do link avisam o fixo dos pontos antes, e o painel mostra "⭐ ganhou N pontos").
**Entrega só no horário de trabalho de cada um, pela escala do dia** (os fixos também: a escala fixa já preenche a
escala do dia): a mensagem sai de **30 min antes da entrada** até 10 min antes da saída, nunca no intervalo.
**📅 Escalados no dia** (em "Para quem?"): marca só quem tem turno na data escolhida (hoje até 14 dias para frente). Quem está de
folga ou não tem turno fica com o comunicado **guardado** e recebe no próximo turno; se não trabalhar até o "vale até",
fica ⌛ expirado. O robô (agendador) olha a fila a cada 2 minutos; quem já está no turno recebe na hora da criação.
No WhatsApp vai **só a chamada** (frase curta opcional, ex.: "Segue comunicado sobre um feedback positivo de uma
cliente"; em branco: "Tem um comunicado novo para você: *título*") com "Olá, <nome>!" e um **link**
(`/comunicado/<código>`): o comunicado completo a pessoa lê ao abrir o link, que tem o botão **✅ Li e estou ciente**
(os "tiques azuis" do WhatsApp não chegam ao sistema pela Z-API). **Controle de leitura** no detalhe de cada comunicado: ✅ leu (data/hora),
👀 abriu e não confirmou, 📤 recebeu e não abriu, ⏳ espera o turno (mostra quando), ⚠️ falhou, ⌛ expirou, 📵 sem
WhatsApp, ⛔ encerrado; filtros Todos / Leram / Faltam. Ações: **🔔 Lembrar quem não leu** (vai de novo no próximo
turno com "Lembrete"), **📤 Agora** (manda já, fora do turno — para uma pessoa ou para todos que esperam) e
**⛔ Encerrar** (para de mandar). O link usa o endereço da internet gravado em 📢 Clientes › ⚙️ Ajustes (sem ele a
tela não deixa criar); pela internet só ficam abertos `/comunicado/` e `/api/comunicado/`. Os comunicados antigos do
Telegram (Painel do Gestor) continuam como estavam. *(01/2027: gamificação desligada — sem o campo ⭐ pontos, sem pontos
ao confirmar, nem nos antigos; os do Telegram pararam com o bot.)*
Arquivos: `comunicados_equipe.py`, `templates/gestao_comunicados.html`, `templates/comunicado.html`; tabelas
`ComunicadosEquipe`, `ComunicadosEquipeDestinos` (criadas sozinhas na primeira vez).

### Novo (só na Web) — 🧭 Perfil da equipe (DISC) (10/2026: Gestão › 🧭 Perfil)
Avaliação de perfil comportamental **só para os fixos**. A gestão escolhe quem recebe (🆕 quem ainda não fez, 👥 todos,
📅 escalados no dia ou um a um), a validade e ⭐ pontos opcionais. O link vai no WhatsApp **no mesmo horário dos
📨 comunicados** (a partir de 30 min antes do turno, fora do intervalo; 📤 Agora manda na hora). No link (`/perfil/<código>`):
**24 grupos de 4 palavras** ("No trabalho, eu sou…": Decidido, Comunicativo, Paciente, Cuidadoso…) — em 2 passos com
cor, a pessoa toca na que 👍 MAIS e na que 👎 MENOS combina com ela. Antes vem uma **pergunta de treino** que não conta
("Qual sabor de sorvete…"), o selo **⭐ N pontos** aparece em todas as telas e o botão **🔊 Ouvir** lê em voz alta. O
andamento fica no celular: dá para fechar e continuar (a v2, com frases do dia a dia, voltou para as palavras a pedido).
**🧑‍💼 Processo seletivo** (aba própria): a gestão cadastra o candidato (nome, WhatsApp opcional, vaga) e o link vai **na
hora**, sem pontos e sem escala (sem WhatsApp: 🔗 copiar link). O candidato vê só um "obrigado"; a gestão vê o relatório, onde
ele combina na loja e **✨ o que ele traz que falta na equipe**. Use junto com a entrevista; 🗑️ Apagar remove nome, WhatsApp,
CPF, nascimento e respostas (LGPD). Candidatos não entram na equipe nem nos envios dos fixos (colunas `Tipo` e `Vaga` em `AvaliacoesDisc`).
**📸 Trabalhe conosco** (link da bio do Instagram: `/trabalhe-conosco`, público): a pessoa preenche nome, WhatsApp,
**CPF** (confere os dígitos) e **data de nascimento** (no lugar da idade; a idade é calculada e fica certa com o tempo), bairro, **tipo de vaga** (💼 fixa · 📅 freelancer · 🔁 os dois — pergunta própria, obrigatória), **áreas** (🍦 Atendimento,
👩‍🍳 Cozinha, 🧹 Zeladoria, ❄️ Câmara Fria/Repositor), disponibilidade,
experiência e autoriza guardar os dados; segue direto para o questionário. Não manda WhatsApp (o número foi digitado por
quem quis; o número da loja não pode virar spam). Proteções: campo escondido contra robô, até 5 cadastros por hora no mesmo
aparelho, e o mesmo WhatsApp (ou o mesmo CPF) em até 60 dias atualiza o cadastro em vez de duplicar. Na aba 🧑‍💼 Processo seletivo: o link
(🔗 copiar e 🔲 QR para imprimir), filtros por **tipo de vaga** (a fixa mostra também quem topa os dois), área e **etapa** (🆕 Novo · 📞 Entrevista · ✅ Contratado · ❌ Não seguiu),
💬 WhatsApp do candidato e os dados no relatório. **🪪 CPF e nascimento**: só aparecem num botão do card (não vão no
painel, no aviso do grupo nem no log; o log registra só quem abriu), com 📋 copiar nome + CPF + nascimento; a gestão grava ou
corrige ali (cadastro antigo ou criado pelo ➕, onde também são opcionais) — rota `/api/gestao/perfil/<id>/documentos`. Colunas novas em `AvaliacoesDisc`: `Origem`, `Areas`, `Idade`, `Bairro`,
`Disponibilidade`, `Experiencia`, `Etapa`, `AceiteEm`, `Cpf` (só os 11 números), `Nascimento`, `TipoVaga` (cadastro antigo: quem marcou a área Freelancer conta como
freelancer; quem não marcou fica "❔ Não informou" e a gestão marca no card); pela internet ficam abertos só `/trabalhe-conosco` e `/api/trabalhe-conosco`. O sistema soma 🔴 D Dominante, 🟡 I Influente, 🟢 S Estável e 🔵 C Conforme
(porcentagens que somam 100; dois fatores fortes e próximos viram perfil combinado, ex.: IS) e monta o **relatório da
gestão**: pontos fortes, o que motiva, o que desmotiva, como conversar, como dar feedback, como liderar, **onde rende
mais na loja** — TODAS as funções (Caixa, Recepção, Frente Loja, Salão, Varanda, Buffet, Cozinha, Limpeza, Câmara Fria e
liderança de turno) em ✅ combina muito / 🟡 pode funcionar / ⚠️ menos indicado, cada uma com o **porquê** (qual fator do
perfil ajuda ou falta, e avisos como "trabalho mais sozinho" para quem é muito Influente) — e pontos de atenção. A pessoa vê só um **resumo positivo** (perfil e pontos fortes) e ganha os pontos
uma vez. Aba 👥 Equipe: quantos de cada perfil, dicas do que falta na equipe e **sugestões para a escala** (quem combina
mais com cada setor); aba 📋 Envios: situação de cada link (🔔 Lembrar, 📤 Agora, ⛔ Cancelar). Aviso no grupo da gestão
quando alguém responde (desliga em 📣 Avisos › 🧭 Perfil da equipe). Questionário próprio, baseado na teoria DISC
(pública): ferramenta de orientação, não teste certificado — não serve sozinho para contratar ou demitir. Dado pessoal
(LGPD): só a gestão vê o relatório. Pela internet só ficam abertos `/perfil/` e `/api/perfil/`.
Arquivos: `perfil_disc.py`, `templates/gestao_perfil.html`, `templates/perfil_disc.html`; tabela `AvaliacoesDisc`
(criada sozinha na primeira vez; guarda os fatores escolhidos em cada grupo).

**🔗 Contratado → cadastro do fixo:** no card do candidato em ✅ Contratado aparece "Vincular ao cadastro do fixo" (já vem
sugerido o fixo do mesmo WhatsApp ou do mesmo nome). A avaliação dele passa a valer como o perfil do fixo em 👥 Equipe e no
📤 envio (não entra em "quem ainda não fez"), sem responder de novo e sem apagar o processo seletivo (coluna
`VinculoFuncionarioID`; "desfazer" no card). Se o fixo responder outra avaliação depois, vale a mais nova.
**📅 Freelancers escolhidos:** a janela 📤 Enviar avaliação tem 👥 Fixos e 📅 Freelancers (nenhum freelancer vem marcado: você
escolhe). O link vai no turno do freelancer (igual aos comunicados; 📤 Agora manda na hora), **sem pontos** (não está na
gamificação). Na 👥 Equipe aparecem os "📅 Freelancers avaliados" (fora da contagem dos fixos) e uma coluna 📅 Freelancers nas
sugestões para a escala (colunas `Tipo = 'free'` e `FreelancerID`).

**🔋 O que motiva (10/2026, parte 2 do link):** depois das 24 palavras vem a **parte 2: 28 perguntas de "Qual frase combina
mais com você?"** ("Gosto de ver o cliente saindo feliz" **ou** "Trabalho pensando nas coisas que quero conquistar"…). As frases
**descrevem a pessoa** — não são coisas que a loja daria (bônus, aumento, comissão, folga, curso) —, e a tela avisa que nada muda
no pagamento, na escala ou nas folgas por causa das respostas: assim ninguém responde pensando no que vai ganhar. São 8
motivações — 💰 Financeiro, 🏆 Reconhecimento, 📚 Aprendizado, 🤝 Equipe, 🛡️ Estabilidade, 🗽 Autonomia, 🎯 Desafio e 💜 Propósito
—, cada uma disputa uma vez com cada outra (28 duplas, frases diferentes, metade das vezes em cima) e ganha uma nota de 0 a 7. A pessoa vê as 2 que mais a movem; a gestão vê as 8 barras, **💡 como motivar**, **🎁 prêmios que funcionam**,
**🚫 evite** e o que pesa menos. Na 👥 Equipe: "🔋 Motiva: …" em cada card e o bloco **🔋 O que move a equipe** (quantos de cada,
dicas e os prêmios que mais motivam a equipe toda — bom para escolher a premiação da gamificação). O candidato também
responde (só a gestão vê). O link novo tem as 2 partes (uns 12 min); quem já fez o perfil recebe **🔋 Só a motivação** (uns
3 min): na janela 📤 Enviar avaliação › "O que enviar?" ou no botão 📤 Mandar só a motivação do relatório de quem ainda não respondeu. O relatório junta as 2 partes da mesma
pessoa (se vieram em links diferentes, diz de quando é cada uma); vale a mais nova. Links antigos (só o perfil) continuam
funcionando. Colunas novas em `AvaliacoesDisc`: `Partes` (`disc` antigo · `disc_motiv` · `motiv`), `Motivos` (as notas),
`MotivoRespostas` (o que escolheu em cada dupla) e `MotivoEm`. Arquivo novo: `perfil_motivacao.py`.
**🧠 Como aprende (10/2026, parte 3 do link):** 12 situações do dia a dia da loja ("Para aprender uma receita nova de
sobremesa, eu prefiro…") com 4 respostas — uma de cada jeito de aprender (modelo VAK/VARK): 👀 Visual (ver), 👂 Auditivo
(ouvir), ✍️ Leitura e escrita (ler/anotar) e 🖐️ Prático (fazer). A ordem das respostas muda em rodízio (cada jeito fica 3 vezes
em cada posição). Nota de 0 a 12 por jeito; o principal (e o 2º, se colado) ou "🔄 Vários jeitos" quando está tudo parecido.
A pessoa vê o lado positivo; a gestão vê as barras, **🧑‍🏫 como ensinar**, **📣 como mandar recados** e **🚫 evite**, e na
👥 Equipe o bloco **🧠 Como a equipe aprende** (quantos de cada jeito e as dicas de treinamento). É preferência, não
capacidade: a dica geral é mostrar + explicar + deixar fazer, começando pelo jeito preferido. As partes do link viraram um
conjunto (`CONJUNTOS` em `perfil_disc.py`: `disc`, `motiv`, `apr`, `disc_motiv`, `motiv_apr`, `disc_apr`, `tudo` — os códigos
antigos continuam valendo). Na janela 📤 Enviar avaliação as partes são caixas (🧭 Perfil · 🔋 Motivação · 🧠 Como aprende) e
**"Mandar só o que falta para cada um"** (ligado): quem já fez o perfil recebe só o que falta. No relatório, "⏳ Falta
responder… 📤 Mandar o que falta". O candidato continua com perfil + motivação. Colunas novas em `AvaliacoesDisc`:
`Aprendizado` (as notas), `AprendizadoRespostas` e `AprendizadoEm`. Arquivo novo: `perfil_aprendizado.py`.
**📘 Relatórios (10/2026):** o relatório da gestão (📄 Relatório) ficou em **6 partes numeradas**, com um índice no topo:
1. 🧭 Quem é (💪 pontos fortes e ⚠️ pontos de atenção) · 2. 💬 Como lidar no dia a dia (conversar, feedback, liderar) ·
3. 💚 Como cuidar e motivar (💚 como cuidar, o que motiva pelo perfil, 🪫 o que desmotiva, **🚨 sinais de que não está bem** e a
🔋 motivação do questionário) · 4. ⚡ Conflitos e pressão (**😤 como reage** e **🕊️ como lidar com o conflito**) ·
5. 🧑‍🏫 Como ensinar (🧠 o jeito de aprender + **pelo perfil**) · 6. 📍 Onde se encaixa melhor (todas as funções da loja, com
o porquê). Sem o perfil, ficam só as partes que têm dado. **🖨️ Imprimir / PDF** imprime só o relatório, inteiro, sem os
botões. **📤 Enviar relatório para a pessoa** libera no MESMO link dela o **relatório de autoconhecimento** e manda o link no
WhatsApp na hora (sem WhatsApp, ou se falhar, fica liberado e a tela copia o link): 🧭 seu jeito de trabalhar, 💪 pontos
fortes, 🌱 pontos para desenvolver e ✅ como desenvolver, 📍 onde rende mais (só as funções que combinam), ⚡ quando o dia
aperta, 🤝 nos conflitos, 👥 como trabalhar com colegas de cada jeito, 🔋 o que motiva, 🧠 como aprende (com dicas para
aprender mais rápido) e 🎯 um desafio do mês; botão 🖨️ Salvar em PDF. A pessoa **não** vê as notas da gestão (pontos de
atenção, sinais, funções menos indicadas, como lidar). Junta as partes de links diferentes da mesma pessoa (como o relatório da
gestão). Candidato: só depois de ✅ contratado e 🔗 vinculado. Depois de liberado, a gestão vê "📘 Liberado …", 👁️ Ver o que a
pessoa vê e 🔗 Copiar link, e pode mandar de novo. Textos novos em `perfil_relatorios.py` (`EXTRA` por fator DISC; o perfil
combinado junta um pouco do 2º fator) e as dicas `aprender` em `perfil_aprendizado.py`. Coluna nova em `AvaliacoesDisc`:
`RelatorioEm`. Rota nova: `POST /api/gestao/perfil/<id>/relatorio-pessoa` (só gestor).
**🛠️ Como pode ajudar em cada função (11/2026):** cada uma das 10 funções da loja tem 2 jeitos práticos de ajudar por fator
(`AJUDA_SETOR` em `perfil_disc.py`). No relatório da gestão (📍 Onde se encaixa melhor) e no da pessoa (📍 Onde você rende
mais), cada função ✅/🟡 mostra "Como pode ajudar" (pelo fator da pessoa que a função mais aproveita + 1 do 2º, se for forte).
**Tela do 🧑‍💼 Processo seletivo reorganizada:** barra com ➕ Avaliar um candidato, 📸 Trabalhe conosco (🔗 copiar e 🔲 QR) e
ℹ️ Como funciona; abas de etapa com a contagem (Todos · 🆕 Novo · 📞 Entrevista · ✅ Contratado · ❌ Não seguiu); Vaga e Área
em listas e 🔎 busca pelo nome. Cada card mostra só o essencial (nome, idade, etapa, tipo de vaga, áreas, bairro, perfil com a
barra DISC, 🔋 o que motiva e onde combina) e os botões 📄 Relatório, 💬 WhatsApp e **⋯** (🪪 CPF e nascimento, 🔗 copiar link,
📤 mandar agora, tipo de vaga, vincular ao fixo, cancelar e 🗑️ apagar).

### Novo (só na Web) — 📅 Folgas e a escala 5x2 (11/2026: Gestão › 👥 Equipe › 📅 Folgas)
Para a troca da 6x1 pela 5x2 (Emenda Constitucional do fim da 6x1, promulgada em 16/10/2026: 44h → 42h → 40h por semana,
2 descansos semanais, um de preferência no domingo — **confirmar datas e regras com o contador / convenção**).
- **Regra única (`folgas.py`)**: tudo o que pergunta "fulano está de folga neste dia?" pergunta ao mesmo lugar —
  escala automática dos fixos, 🗓️ Escala (Web e PC), robô (bom dia/lembrete/fim do dia do bot e tarefas jogadas no grupo),
  pendências de hoje e o ranking (que deixa de contar os dias de folga como dia de tarefa). A ordem: férias/afastamento →
  troca do dia → padrão de folgas que vale na data → sem padrão, a folga do cadastro (6x1: folga da semana + domingo do mês),
  exatamente como antes (o teste conferiu 90 dias × 3 pessoas iguais ao sistema antigo).
- **Padrão de folgas com data de início** (tabela `FolgasPadrao`): 5x2 fixo (os mesmos 2 dias toda semana), **rodízio** de
  2 a 8 semanas (ex.: seg+ter / ter+qua / dom+seg — a 1ª semana é a da data de início, de segunda a domingo) ou voltar para a
  folga do cadastro. Monte dezembro agora: até a data vale o padrão antigo. Ao salvar, pergunta se alguma semana não tem 2
  folgas, se alguém passa do máximo de dias seguidos (inclusive na passagem do padrão antigo para o novo) ou fica sem domingo.
- **Trocas de um dia** (`FolgasExcecao`): toque no dia → 🌴 dar folga / 💼 vai trabalhar / ↩️ voltar ao padrão (com motivo).
  A escala automática do fixo se acerta sozinha de amanhã em diante (o dia de hoje fica com o gestor, na 🗓️ Escala).
- **Grade** de 2 a 8 semanas: F = folga, horas de cada dia (*itálico* = previsto pelo fixo), coluna da semana (horas · folgas),
  quantos trabalham por dia e por setor. **Avisos**: semana com menos folgas que o padrão, dias seguidos sem folga, domingos
  seguidos trabalhando, horas acima do limite da semana, setor abaixo do mínimo, gente escalada na folga.
- **⚙️ Regras** (`FolgasRegras`): limite de horas por semana a partir de cada data (44h hoje; acrescente 42h e 40h nas datas da
  lei), avisar a partir de N domingos seguidos (padrão 3), máximo de dias seguidos (padrão 6), mínimo de pessoas por setor e
  dia da semana. O sistema só AVISA; não bloqueia.
- O cartão e o ✏️ Editar do 👔 Fixo mostram o padrão 5x2 que vale hoje; na 🗓️ Escala › 📌 Fixos, quem está na 5x2 mostra o
  padrão com o atalho "📅 mudar" (a folga do cadastro só vale para quem não tem padrão).
- **✨ Sugerir rodízio** (etapa 3, 11/2026): escolhe quem entra (vêm marcados os fixos da escala e quem já tem padrão), a
  data de início e o ciclo (padrão = a regra do domingo, ex.: 3 semanas). O sistema usa o **movimento de cada dia** (média do
  faturamento lançado das últimas 12 semanas, sem os dias atípicos; sem faturamento suficiente, todos os dias iguais) e monta
  as folgas de todos de uma vez: 2 por semana, 1 domingo de folga a cada N semanas (cada um num domingo diferente), no máximo
  N dias seguidos, o mínimo de cada setor, folgas nos dias mais fracos, as 2 folgas juntas quando der e as folgas "boas"
  divididas entre todos. Mostra a tabela (pessoa × semana do ciclo) e quantos trabalham por setor/dia; **🔄 Outra sugestão**;
  **✅ Aplicar** grava um padrão por pessoa com a mesma data de início (as semanas ficam alinhadas). Quando a conta não fecha,
  explica por quê (ex.: mínimo de domingo alto demais para o número de pessoas) e o que mudar.
  **A virada**: quem vinha trabalhando vários dias seguidos no padrão antigo recebe o ciclo com a folga mais cedo (troca de
  ciclo dentro do mesmo setor, sem mudar quantos trabalham por dia) e, se ainda passar do limite, **1 folga a mais** só na
  semana da troca (no dia mais fraco; aparece antes de aplicar e fica como troca na grade).
- **📲 Mandar folgas**: cada pessoa recebe só as folgas DELA no mês (este ou o próximo), semana a semana, com as trocas e as
  férias, pelo WhatsApp da loja ou pelo Telegram (escolha na janela; vem marcado quem está na escala e tem o contato). Vai em
  segundo plano, uma mensagem a cada 2,5 s, e a janela mostra o andamento e quem não recebeu. O motivo de uma falha aparece
  resumido ("sem conexão", "o WhatsApp recusou"): o texto bruto do erro da Z-API pode trazer o endereço com o token e nunca vai
  para a tela nem para o log.

### Novo (só na Web) — 👔 Liderança: sócios e líderes (10/2026: Gestão › 👔 Liderança)

Avaliação de perfil no nível da **gestão**, **à parte** do 🧭 Perfil da equipe (que não mudou em nada): módulo
`perfil_lideranca.py`, tabela própria `AvaliacoesLideranca` (+ `ConfigLideranca` para o acesso), página da gestão
`/gestao/lideranca` e link público `/lideranca/<código>` (liberado na internet só ele e `/api/lideranca/`).
- **Papéis:** 👑 sócio(a)/dono(a) · 🧑‍💼 líder da equipe · 🎯 candidato(a) a líder. Sem pontos. Com WhatsApp o link vai na
  hora (não espera turno); sem WhatsApp: 🔗 copiar o link ou **↗️ Responder aqui** (para o próprio sócio responder).
- **Questionário:** 24 **situações da gestão** (decisão importante, faturamento caindo, contratar, reunião, erro de
  funcionário, delegar, mudança grande, conflito, futuro da empresa, dinheiro e custos, cliente reclamando, cobrar a
  equipe, fornecedor, equipe desmotivada, sócio que discorda, notícia ruim…), cada uma com 4 frases (uma de cada fator,
  a ordem muda); a pessoa toca na que MAIS e na que MENOS parece com ela. Mesmo cálculo do DISC.
- **Relatório de gestão:** estilo (🔴 Líder executor · 🟡 inspirador · 🟢 agregador · 🔵 analítico), pontos fortes na gestão,
  riscos e pontos cegos, como decide, sob pressão, como delega, como se comunica, conflitos, quem precisa ao lado, para se
  desenvolver, como trabalhar com a pessoa e **as 8 áreas da gestão** (finanças, pessoas, operação, marketing, compras,
  expansão, crises, gerência da loja) em ✅/🟡/⚠️ com o **porquê**; 🖨️ imprimir.
- **👥 Time de gestão** (última resposta de cada sócio e líder): quem é forte em cada fator e o que falta na gestão.
  **🤝 Os sócios juntos:** como se complementam (pelo fator principal de cada um) e a **divisão sugerida das áreas**
  (quando nenhum dos dois tem o perfil da área, diz isso e sugere apoio de fora). **🎯 Candidato:** o que traz que falta
  na gestão e como combina com cada sócio; ele vê só o obrigado (sócio e líder veem o estilo e os pontos fortes).
- **🔒 Quem pode ver:** lista no banco (vazia = qualquer gestor). Depois de escolher, quem está fora vê só um cadeado e as
  rotas respondem 403. Não dá para se tirar da lista. **Nada vai para o grupo de avisos** (privacidade).
- **🔋🧠 O que motiva e como aprende (11/2026):** o link de liderança pode ter mais 2 partes, as mesmas perguntas do
  🧭 Perfil (🔋 28 perguntas de "qual frase combina mais com você" e 🧠 12 situações), com **textos de gestão** no relatório:
  🔋 **o que move na gestão**, 💡 como manter motivado(a), ⚠️ cuidado e o que pesa menos (`MOTIV_GESTAO`); 🧠 **como
  aprende e se informa**, 📊 como apresentar uma proposta, 🤝 como combinar e fazer reuniões e 📚 como se desenvolver como
  gestor(a) (`APR_GESTAO`). Em ➕ Nova avaliação, "O que enviar?" tem as 3 caixas (vêm marcadas; sem dizer pela API = só o
  perfil, como antes). As partes da **mesma pessoa** (mesmo nome, candidato à parte) se juntam: o 👥 Time mostra o estilo,
  🔋 Move e 🧠 Aprende de cada um, e **⏳ Falta … 📤 Mandar o que falta** cria um link só com o que ela não respondeu (com
  WhatsApp vai na hora; sem, ↗️ Responder aqui / 🔗 Copiar link). Com 2 ou mais faltando: **📤 Mandar o que falta para
  todos**. Não manda duas vezes (se já tem link esperando, o card mostra "⏳ Link esperando"). Bloco novo **🔋🧠 Como cada
  um funciona** (o que move cada um e como passar uma proposta para cada um). Quem só fez 🔋/🧠 aparece no time, mas não
  entra na cobertura nem nos sócios juntos. 🖨️ Imprimir / PDF agora imprime o relatório inteiro, sem botões. Colunas novas
  em `AvaliacoesLideranca`: `Partes`, `Motivos`, `MotivoRespostas`, `MotivoEm`, `Aprendizado`, `AprendizadoRespostas`,
  `AprendizadoEm`. Ação nova: `POST /api/gestao/lideranca/<id>/falta`.
- **🛠️ Como cada perfil pode ajudar (11/2026):** cada uma das 8 áreas da gestão tem o que o responsável **entrega** e 3 jeitos
  práticos de ajudar **por fator** que a área pede (`AJUDA_AREAS`). No relatório individual, cada área ✅/🟡 mostra "🛠️ Como
  pode ajudar" (pelo fator da pessoa que a área mais aproveita + 1 do 2º fator, se for forte); a ⚠️ mostra "🤝 Apoio" (quem
  chamar). A **divisão sugerida** dos sócios virou cartões: quem, por quê, 🛠️ como pode ajudar, 📦 o que entregar e 🤝 o
  apoio do outro sócio (pelo fator dele que a área pede e o responsável não cobre); "Os dois (dividam)" diz o lado de cada
  um; "Nenhum dos dois" diz o que o apoio de fora precisa fazer.

### Novo (só na Web) — 💬 Central de Atendimento do WhatsApp (10/2026: `/atendimento`, menu Gestão › 💬 Atendimento)

Atendimento e vendas pelo **número dos clientes** (o mesmo das campanhas: 2ª instância da Z-API, nunca o da loja), num
computador. Módulo `atendimento.py`, página `templates/atendimento.html`; tabelas `AtendimentoConversas`,
`AtendimentoMensagens`, `AtendimentoAtendentes`, `AtendimentoProdutos`, `AtendimentoBotoes`, `ParametrosAtendimento`.
- **As mensagens chegam** pelo webhook "Ao receber" que o 📢 Clientes já usa (`clientes.processar_webhook` chama
  `atendimento.do_webhook`; se a central falhar, o SAIR/VOLTAR/reservas seguem iguais). Uma conversa por WhatsApp:
  🔴 esperando (o mais antigo primeiro) · em atendimento · encerrada (volta para "esperando" se o cliente escrever).
  Foto, áudio, vídeo, arquivo e localização (link do mapa) aparecem na conversa. Resposta automática do 📢 Clientes
  (SAIR, VOLTAR, reserva) entra na conversa sem deixá-la esperando. ✔️✔️ entregue/lida pelo webhook "Status".
  Mandada pelo celular entra na conversa que já existe (precisa ligar "notificar as enviadas por mim" na Z-API);
  mensagem de campanha nunca cria conversa. A conversa é achada pelo número igual, com/sem o 9, ou pelo código
  `@lid` (coluna `Lid`, guardada quando o cliente escreve). Não confiar só no `fromApi`: fica de fora apenas o que o
  sistema reconhece como dele (cópia da central — número da mensagem ou mesmo texto em 2 min —, campanha em
  `CampanhaEnvios`, SAIR/VOLTAR → "Automática"); o resto é "Pelo celular", tira o cliente da espera e a conversa fica
  com "Celular" (se o cliente escrever de novo, volta para esperando). O 📡 mostra o que houve com a última mandada
  pelo celular (entrou / sem conversa com …1234 / erro).
  **@lid:** a resposta do celular costuma vir com o código `@lid` no lugar do número (a Z-API diz que não dá para
  converter o código em número; o `chatLid` é o identificador estável). A conversa aprende o próprio `@lid` por:
  `chatLid`/`senderLid` da mensagem do cliente; a cópia (`fromMe`) e o aviso de entregue/lida das mensagens da central;
  e o `phone-exists` da Z-API (devolve o `lid`; uma vez por dia por conversa, coluna `LidConferidoEm`). Chegou um
  `@lid` que ninguém conhece: pergunta o das conversas dos últimos 30 dias (até 10) em segundo plano e tenta de novo
  uma vez. Código `@lid` nunca é lido como telefone (antes `5544…@lid` virava um número falso).
- **Login:** atendente com o **próprio PIN** (cadastrado pela gestão a partir do cadastro de funcionários; 5 erros =
  15 min bloqueado, igual ao app), sem acesso ao resto da Gestão. Gestor entra com o PIN do app (ou já logado na
  Gestão). Entrar como atendente tira o login de gestor daquele navegador. Permissões por atendente: ver as conversas
  dos outros · mudar botões e preços · ver a visão da gestão.
- **Atender:** abrir uma conversa esperando = assumir (fica registrado); responder a de outro = assumir; ➡️ passar para
  outra pessoa; encerrar. Tudo o que vai fica com o nome de quem mandou. Texto, foto (o computador diminui), Enter manda.
  ⚠️ não foi → "Mandar de novo". Plim e contador no título quando chega mensagem (a página pergunta a cada 3 s).
- **Botões prontos** em 4 grupos (🍧 Produtos com foto + preços · 🎉 Serviços · Entrega e pagamento · Andamento do
  pedido): um clique manda para o cliente. Os **produtos ficam na lateral direita** (cartão com a foto), embaixo do
  cliente, e os serviços embaixo deles; entrega e andamento no rodapé. Um botão pode ficar **dentro de outro** (coluna `PaiID`, um nível só, mesmo grupo do de fora):
  aparece como "+ nome" no cartão (ex.: "+ Complementos" dentro do Açaí). Apagar o de fora solta os de dentro.
  Ajuste único (`botoes_v2`): Complementos entrou no Açaí e o "Em preparo" (texto original) saiu. No texto, `{nome}` = primeiro nome do cliente e `[Categoria]` = a lista dos itens da tabela
  dessa categoria que **tem hoje**, com o preço (complemento grátis sem preço, pago com "+R$").
- **Tabela de preços** (o preço que vai nas mensagens: o açaí igual ao 99Food, os picolés e os potes com o preço da loja; começou com os 3 açaís e os 24 complementos): categoria, nome, preço,
  complemento, "tem hoje". Mudou aqui, todos os botões mandam o preço novo. **Ordem dos itens** (é a ordem das
  listas nas mensagens): 🔤 A–Z por categoria (entende números: 300, 500, 700), arrastar pela alça ⠿ (só dentro da
  categoria; perto da borda a página rola) ou alça + setas ↑ ↓. Aviso "mudança sem salvar" e pergunta antes de sair da
  aba; o 💾 Salvar fica sempre à vista. O servidor já grava na ordem da lista (nada mudou nele).
- **📊 Visão da gestão:** conversas, esperando resposta agora, tempo médio até a 1ª resposta, mensagens, por pessoa
  (com quem está com a central aberta) e as conversas abertas. **Aviso no grupo da gestão** quando um cliente espera mais
  de X minutos (padrão 5; 0 desliga; tipo 💬 Atendimento no WhatsApp em 📣 Avisos), uma vez por espera (agendador, 1 min).
- Liberado na internet junto com a Gestão (`/atendimento`, `/api/atendimento`), sempre com login.
- **App próprio no computador** (`static/atendimento/manifest.webmanifest`, escopo `/atendimento`, ícone de balão): instalado
  pelo Chrome abre em janela própria, sem a faixa do endereço que aparecia quando a central abria dentro do app de
  compras (escopo `/compras/`); com `window-controls-overlay` o topo verde ocupa a barra de título. "Gestão" abre em
  outra janela. Tela compacta para 1280 × ~650 (Windows em 150%): topo e rodapé numa linha, filtros numa linha,
  conversa da lista em 2 linhas, ações curtas ("➡️ Passar", "✔️ Encerrar") — a área da conversa foi de 311 para 451 px.
  Botão "⬇️ Instalar app" (evento `beforeinstallprompt`: só aparece no Chrome quando dá para instalar). O app de compras
  passou a abranger o sistema todo (`scope: "/"`, `id: "/compras/"` — mesma identidade): Gestão e central abertas por
  dentro dele também ficam sem a faixa do endereço (o Chrome aplica ao fechar todas as janelas do app).
- **💾 Salvar contato** (lateral do cliente, quem pode ver a conversa): põe no cadastro do 📢 Clientes com o nome e o
  WhatsApp da conversa (origem "conversa no WhatsApp"), aniversário opcional, ofertas só marcando que o cliente
  autorizou; e, se marcado, na **agenda do celular** dos clientes (Z-API `contacts/add`; se recusar, o cadastro vale e a
  mensagem diz o motivo). Número oculto (`@lid`) não salva. Já cadastrado: avisa, não duplica.
- **📡 Diagnóstico (só a gestão vê, embaixo da busca):** quando chegou a última mensagem de cliente da Z-API (vale
  também a última mensagem de cliente já gravada na central); avisa se
  nunca chegou nenhuma (ou só avisos de entregue/lida), se o webhook é de **outra instância** (final do ID) e se uma
  mensagem chegou mas deu erro ao gravar (o motivo). A Web precisa repetir: ID da instância comparado sem diferenciar
  maiúsculas; corpo lido mesmo sem `Content-Type: application/json`; cliente com número oculto (`...@lid`) entra como
  "número oculto pelo WhatsApp"; a cópia do que o próprio sistema mandou (`fromApi`) não entra de novo (e, sem esse
  campo, texto igual mandado pela central nos últimos 2 min também não).
- **📖 Cardápio / botão com várias fotos (12/2026):** o botão aceita até **10 fotos** (coluna `Fotos` em
  `AtendimentoBotoes`, nomes separados por vírgula, na ordem; a 1ª continua em `Foto`, então botão antigo segue igual).
  No editor: "+ Escolher fotos" aceita várias de uma vez (entram na ordem do nome do arquivo, com números: pagina-2 antes
  de pagina-10), ← → mudam a ordem, × tira uma; a foto do botão vai a até 1600 px (o tamanho que o WhatsApp manda; as
  letras do cardápio continuam legíveis). Prévia: 1 foto = foto com legenda; 2 ou mais = o texto e depois as fotos.
  **Envio com 2+ fotos:** o texto primeiro e depois cada foto sem legenda (no WhatsApp do cliente viram um álbum), uma
  linha por mensagem em `AtendimentoMensagens` (cada uma com o seu ✔️✔️). Saem **uma depois da outra, na ordem**, e o que
  for para o mesmo cliente em seguida espera a vez (trava por telefone). Se uma não vai, as seguintes nem saem (ficam
  "⚠️ não foi: esperou a de cima"); **qualquer** "Mandar de novo" do clique manda todas as que não foram, na ordem (o
  cliente nunca recebe página fora de ordem). A fila de envio fica na memória (`_em_voo`): se o sistema reinicia no meio,
  o que ficou 🕓 por mais de 2 min vira "⚠️ não foi: o sistema reiniciou no meio do envio" ao abrir a conversa (só o que
  alguém mandou pela central; a 📅 agenda tem o seu jeito; a que foi mas o banco não gravou fica 🕓, sem convidar a
  duplicar). **Cópia (eco) da Z-API:** reconhecida pelo número da mensagem. Texto igual: nos 2 min do clique, ou se está
  na fila / saiu há menos de 3 min (`_recentes`: o "Mandar de novo" e o texto maior que a legenda, que sai depois da foto
  com outro número). Foto sem legenda não é comparada pelo texto vazio: só a que está na Z-API naquele instante
  (`_saindo`) ou a marcada `fromApi` no minuto do envio (senão uma foto mandada do celular durante ou logo depois do
  cardápio sumiria). Na conversa, as fotos seguidas do mesmo envio aparecem num quadro só (numeradas; 2 ou 4 fotos em 2 colunas; encolhe
  no celular); na 📊 Visão, o clique conta como 1 mensagem. **💡 O cliente pediu o cardápio:** se a última mensagem do
  cliente (depois da última resposta de alguém; as automáticas não contam) fala em cardápio/menu/catálogo, aparece em
  cima da caixa de mensagem o botão do cardápio (o botão ativo com "cardápio" ou "menu" no nome); some quando alguém
  responde ou no ×. Não aparece se o cardápio saiu (não o "não foi") menos de 6 h antes ("vi no cardápio que...") nem para quem só
  está olhando a conversa de outro atendente. Sem esse botão, quem pode editar botões vê como criar. No editor, uma
  escolha de fotos de cada vez; a foto que não abre (ex.: .heic) não para as outras e o aviso diz qual ficou de fora.
- **👍 Cliente que só agradece / lista mais limpa (12/2026):** `_so_agradeceu(texto, tipo)` reconhece mensagem que é
  SÓ agradecimento: obrigado/a, obg, valeu, vlw, grato/a, agradeço, gratidão, e os emojis de carinho 🙏 ❤️ 😍 🥰 (👍
  sozinho também; 👌 ✌ 🤝 só junto de um obrigado), ou reação ❤️ 🙏 👍 😍 (😡 👎 😢 😮 😂 esperam). As outras palavras só
  valem no lugar certo (`_NO_LUGAR`): o assunto só depois de pelo/pela/por ("Obrigada pela entrega" sim, "Entrega,
  obrigada" não; "por" só em "por tudo"), "boa noite", "até mais", "tá bom", "chegou tudo certinho", "feliz Natal",
  "e boa noite" (e não "e o cupom")... Sem um obrigado, só "Amei", "Deus abençoe (vocês)", "Amo vocês" e emojis
  ("Então tá 👍" e "Show 👍" esperam). "Ok"/"certo"/"beleza" só com um obrigado. Risada + assunto ("Obrigada pela
  entrega kkkk") é ironia: espera. Na dúvida NÃO é: qualquer palavra fora da lista, "?", número, "sim"/"não",
  figurinha, áudio e foto esperam resposta como antes. E se a loja pediu resposta desde a última mensagem do cliente
  (`_loja_perguntou`: "?" fora de link, jeito de pergunta sem "?" como "posso fechar", "vai ser", "me manda", áudio ou
  vídeo da loja, botão dos grupos produtos/entrega; a 🕐 do horário não conta), é resposta: espera ("Posso confirmar
  o pedido?" -> "👍"). Número novo: se a campanha / o parabéns dos últimos 3 dias tinha pergunta
  (`_campanha_perguntou`), o "👍" é pedido e espera. Se o cliente NÃO estava
  esperando (`EsperandoDesde` NULL: a loja já respondeu, ou encerrada), a conversa fica como estava (Com a atendente
  / Celular / Encerrada), sem `NaoLidas`, sem ⏱, sem aviso no grupo e sem a 🕐 resposta do horário; a prévia da lista
  vira "👍 agradeceu: …" e a mensagem do cliente ganha `Status = 'agradeceu'` (a 📊 Visão conta a conversa, mas não
  conta o obrigado como espera). Se estava esperando, continua esperando (o obrigado não apaga a pergunta). Número
  novo que só agradece (resposta ao parabéns / campanha) já entra encerrado. Resposta pelo celular zera `NaoLidas`
  quando nenhum atendente da central está com a conversa (antes a bolinha do "Celular" ficava para sempre), menos a
  cópia `fromApi` que o `_do_sistema` não reconheceu; abrir uma conversa "Celular"/encerrada zera também. O plim
  toca quando a bolinha de alguma conversa sobe (antes era a soma: uma zerando escondia a outra).
  `encerrar_paradas()` (dentro do `avisar_esperando`, que o agendador roda de minuto em minuto): uma vez por dia, a
  partir das 3h (`ParametrosAtendimento.paradas_dia`), conversa `atendendo`, sem cliente esperando, sem bolinha e sem
  mensagem há mais de 24 h vai para Encerradas com a nota "Encerrada sozinha…"; esperando NUNCA é encerrada, nem a
  que tem a última resposta de gente da loja ⚠️ não foi / 🕓 presa (as automáticas não contam), nem a de um
  atendente em que o cliente pediu algo depois da última resposta dele (cópia do sistema não reconhecida). Na 1ª vez (`paradas_legado`) vão também as "Celular" com
  bolinha (as de antes desta versão). Se a limpeza (agendador) encerrar no meio de uma mensagem do cliente (servidor
  web), o webhook devolve a conversa para esperando. Tempo de espera na tela e no aviso do grupo: "12 min · 2h15 ·
  1 dia · 3 dias" (`tempoEspera` / `_fmt_espera`).
- **🍭 Picolés (12/2026):** cadastro único `picoles_v1` (`_cadastrar_picoles`, chamado no `garantir_tabelas`): na
  tabela, a categoria **"Preço dos picolés"** (Unidade R$ 4,00 · A partir de 10 unidades (cada) R$ 3,00 — o preço da LOJA,
  não o do 99Food; Frutas e Leite custam igual) e os sabores do 99Food como complemento sem preço (na mensagem sai só o
  nome): **"Picolés de Frutas"** (13) e **"Picolés de Leite"** (12). Botão **Picolés** (Produtos, 2 fotos, com
  `[foto]` no texto → a foto das Frutas com o preço e os sabores de frutas na legenda, depois a do Leite com os de leite;
  antes ia o texto inteiro e as 2 fotos soltas, sem dizer qual era qual) com **+ Frutas** e **+ Leite** dentro (cada
  um: a foto com o preço e os sabores do tipo na legenda). **2ª versão `picoles_v2`** (`_atualizar_picoles_v2`, só no
  banco que já tinha a 1ª): troca o texto do Picolés pelo novo e "Acima de 10 unidades (cada)" por "A partir de 10
  unidades (cada)" (se o nome continua o de antes). O texto só é trocado se continua o da 1ª versão (`_comparavel`:
  emoji, "?" e espaço não contam, por causa de coluna antiga; maiúscula e *negrito* contam) E as fotos continuam as do
  cadastro, na ordem (`_mesma_foto`, byte a byte com `static/atendimento/picoles`: Frutas e depois Leite; senão os
  sabores iriam na foto errada). O nome do botão não importa ("🍭 Picolés" também). O log diz o que fez (ou "ficou
  como está (foi mudado à mão)" / "(as fotos dele foram mudadas à mão)"). Marca primeiro (API e agendador juntos não
  fazem 2 vezes); cadastro novo já marca `picoles_v1` e `picoles_v2` juntos (a atualização só roda depois de existir o
  `picoles_v1`). As fotos vêm de `static/atendimento/picoles/` (frutas.jpg,
  leite.jpg) e são copiadas para `fotos_clientes/` com nome novo. Mudou o preço? Só em "Preço dos picolés" (os 3
  botões usam). Acabou um sabor? Desmarca "tem hoje". Não repete o que já existe (categoria com o mesmo nome / botão
  "Picolés" criado à mão) e não volta se apagar. A marca é gravada primeiro: API e agendador subindo juntos não
  duplicam. Erro no meio: desfaz tudo (apaga as fotos copiadas, até a que parou no meio), a Central sobe normal e tenta
  de novo ao reiniciar. Foto que não veio na instalação ou com defeito (`_foto_jpg_ok`: 1 byte a 3 MB, começa
  `FF D8 FF` e termina `FF D9` — pega o 0 byte do 404, a página HTML e o download cortado): NADA é cadastrado, o log
  diz qual foto ("…falta a foto (ou veio com defeito)… Baixe de novo e reinicie.") e tenta de novo no próximo
  reinício. Item com preço 0 (ex.: sabor sem "complemento") sai só com o nome, nunca "R$ 0,00". Recheados: ainda não
  (falta a lista).
- **🍨 Potes (12/2026):** cadastro único `potes_v1` (`_cadastrar_potes`, chamado no `garantir_tabelas` depois dos
  picolés; o mesmo `_cadastrar_uma_vez` dos picolés, que virou genérico: marca primeiro, não repete categoria que já
  existe nem botão LIGADO "Potes"/"Pote"/"Potes de sorvete" criado à mão (sem contar acento, emoji e sinal: "🍨 Potes"
  também; um desligado, de rascunho, não impede) e o log diz o que ficou como estava ("já tinha o botão…", "a tabela
  já tinha…"), foto faltando ou com defeito = nada e o log diz qual, erro no meio (até no commit) = desfaz tudo e
  apaga as fotos copiadas; o "criado" só vai para o log depois de gravar; não volta se apagar). Preço da LOJA (o que
  o Rodrigo mandou). Cada linha tem o tamanho com o preço numa categoria e os sabores (complemento sem preço) em outra:
  **"Preço do Pote POP"** (1,5 L R$ 34,99) + **"Sabores do Pote POP"** (6), **"Preço do Pote Clássico"** (2 L
  R$ 46,99) + **"Sabores do Pote Clássico"** (12), **"Preço do Pote Super"** (1,5 L R$ 46,99) + **"Sabores do Pote
  Super"** (7), **"Potes de Açaí"** (Tradicional 2 L R$ 59,99 · 1 L R$ 39,99 · Trufado com Creme de Avelã 1 L e com
  Creme de Leitinho 1 L R$ 42,99) e **"Acompanhamentos"** (Cascão pacote com 10 R$ 11,99 · Cestinha pacote com 5
  R$ 7,99 · Cobertura de Caramelo, de Morango e de Chocolate 300 g R$ 17,99) — 37 itens, embaixo dos picolés. Passas
  ao Rum e Manga com Maracujá (pausados no 99Food) entram sem "tem hoje". O tamanho do Clássico (2 L) e do Super
  (1,5 L) vem da foto. Botão **Potes** (Produtos, 4 fotos de `static/atendimento/potes/`: pop.jpg, classico.jpg,
  super.jpg, acai.jpg, os PNG do Rodrigo com o fundo transparente posto em branco) com `[foto]` no texto: a foto do
  POP com o preço e os sabores dele, a do Clássico, a do Super e a do açaí com os potes de açaí e os acompanhamentos.
  Dentro: **+ POP**, **+ Clássico**, **+ Super**, **+ Pote de Açaí** (a foto com o preço, os sabores de hoje e os
  acompanhamentos — `[Acompanhamentos]` no texto, "Vai querer algum acompanhamento?") e **+ Acompanhamentos** (só o
  texto). Cada legenda cabe em 1000 letras mesmo com todos os sabores marcados. **2ª versão `potes_v2`**
  (`_atualizar_potes_v2`, só no banco que já tinha a 1ª, sem os acompanhamentos nos de dentro): troca o texto dos 4 de
  dentro pelo novo, achando pelo texto da 1ª versão (`POTES_V1_TEXTOS`, `_comparavel` como nos picolés; o nome pode ter
  mudado); texto mudado à mão ou botão apagado fica como está e o log diz ("+ POP, … agora mandam os acompanhamentos
  também" / "ficou como está (mudado à mão ou apagado): …"). Marca primeiro; erro = desfaz e tenta ao reiniciar;
  cadastro novo já marca `potes_v1` e `potes_v2` juntos.
- **🎉 Serviços (12/2026):** grupo novo **`servicos`** ("Serviços (festas e eventos)", em `GRUPOS` logo depois de
  Produtos). Na Central fica na lateral, embaixo dos produtos (`#servicos`, título "🎉 SERVIÇOS", cartões rosa
  `.prod.serv` / `.bt.servicos`, os "+" de dentro como nos produtos), e não na barra de baixo (`NA_LATERAL`); parte
  sem botão ligado some (`:empty`); sem produto, a linha de cima passa para os serviços; o "Abra uma conversa para
  mandar." sai uma vez só, no fim da lateral. Na 🍧 Botões e preços: grupo "🎉 Serviços (festas e eventos)" na lista e
  no editor (dá para criar outros serviços). Está em `GRUPOS_PERGUNTA`: o "Ok, obrigada" / 👍 depois de um botão de
  serviço é resposta (data, quantidade…) e espera, mesmo sem "?" no texto. Cadastro único por serviço
  (`SERVICOS_BOTOES`, uma marca cada: `servicos_carrinho_v1` e `servicos_aniversario_v1`, com o mesmo
  `_cadastrar_uma_vez`, agora com `grupo=` e sem tabela de preços — o log não conta itens): **Carrinho para festas**
  (a foto `static/atendimento/servicos/carrinho.jpg`, o story do carrinho do Rodrigo, 1080×1920 regravada em 300 KB,
  com o texto dele na legenda: R$ 2,75 o picolé de fruta ou ao leite acima de 10, carrinho de graça acima de 100,
  retirada e devolução na loja, pede data, horário, quantidade e sabores) e **Aniversário na loja** (só o texto, com o
  link do reel do Instagram, o que pode trazer, o que tem na loja, consumo mínimo de R$ 300, pede data, horário e
  convidados). O "口味" que veio no texto do Rodrigo no lugar do emoji virou 🍓. Os preços dos serviços ficam no texto
  (mudou? muda no editor do botão), não na tabela. Botão ligado feito à mão com nome parecido ("Carrinho",
  "Aniversário", "Festa na loja"… sem acento, emoji e sinal) = não cria outro e o log diz. Sem a foto do carrinho: o
  aniversário entra e o carrinho espera a foto (aviso no log), como nos potes.
- **[foto] no texto do botão (12/2026):** uma linha só com `[foto]` (maiúscula ou não, espaço em volta pode) =
  a vez da próxima foto, com o texto de baixo como legenda (`_partes_foto` / `_envios_botao`): o texto antes da 1ª
  `[foto]` vai sozinho; `[foto]` a mais que fotos → o texto vai sem foto; foto a mais que `[foto]` → no fim, sem
  legenda (álbum). Sem `[foto]`: igual a antes. Legenda acima de 1000 letras: a foto e depois o texto (o
  `clientes.enviar_para` já faz). Botão que não manda nada (só `[foto]`, sem foto): o editor não deixa salvar e a
  prévia avisa; um que já esteja assim no banco → 409 "sem texto e sem foto" ao clicar. Editor: marcador `[foto]`
  (entra sozinho na linha) e a prévia na ordem em que o cliente recebe (`/previa` devolve `antes` e `legendas`).
  Lateral: os botões só são refeitos quando muda alguma coisa (a página pergunta a cada 3 s; refazer sempre fazia
  perder o clique que caía bem na hora); foto da lateral que não carregou faz refazer na próxima busca (tenta de
  novo). Conversa: quem estava no fim continua no fim enquanto as fotos chegam (`irProFim`/`seguirFotos`; a foto só
  ganha altura quando chega e a resposta do cliente ficava escondida embaixo); `#mensagens` tem `overflow-anchor:
  none` (sem isso o próprio navegador mexe na rolagem quando a foto chega e parece que a pessoa rolou).
- **Tabela aberta desde antes (12/2026):** o 💾 Salvar tabela manda `vistos` (os itens que a tabela da página mostrava,
  `S.tabelaVistos`); o servidor só apaga destes. Se o banco tem item que a página não via (outro computador ou uma
  atualização, como os picolés) → 409 "Entraram itens novos na tabela… Atualize a página e faça a mudança de novo." e nada
  é gravado. Página de antes desta versão (não manda `vistos`) → 409 "Esta página é de antes da atualização do
  sistema. Atualize a página…". Celular:
  "complemento" e "tem hoje" lado a lado embaixo do nome; a lateral do cliente sem limite de altura (o cartão inteiro
  aparece). Foto no balão: até 260 px; com a coluna da conversa estreita (tela até 480 px, ou janela de 901 a
  1023 px no computador) no máximo a largura do balão, para não passar da borda.
- **🍧 Botões e preços mais clara (12/2026, `[TELA BP]`, só a tela; nada mudou no servidor):** duas partes no topo, 🧾
  Preços e sabores (o menu sempre abre nela) e 🔘 Botões da central ("✏️ Editar botões" da conversa abre direto nos
  botões). Preços: cada categoria é um cartão que abre e fecha, com o resumo ("3 itens · R$ 26,09 a R$ 38,99"; quando só
  alguns têm preço, "24 itens · 2 pagos (+R$ 6,00 a +R$ 9,80)"; complemento pago com "+R$"; "N em falta" em laranja);
  "Abrir todas"; 🔎 procurar (sem acento; abre só as categorias com o que achou; procurando, o rodapé da categoria e a
  alça ⠿ somem) e "⛔ Em falta: N" (só o que está com "tem hoje" desligado). Dentro: os nomes das colunas uma vez só
  (Item, Preço, Complemento, Tem hoje), que ficam no alto ao rolar uma categoria comprida no computador; preço 0 em
  branco com "sem preço" (a mensagem já mostrava só o nome; ao salvar, em branco = 0), sempre com caixinha (o nome ganha
  caixinha ao passar o mouse; no celular, sempre); "tem hoje" é uma chavinha verde (o desenho fica num `<span
  class="chave">` ao lado do checkbox de verdade, transparente por cima: o Safari do iPhone pode não desenhar `::after`
  no próprio checkbox); item em falta fica cinza e riscado; 🗑️ discreto no lugar do × vermelho. Rodapé da categoria: +
  Item, 🔤 A–Z, o nome da categoria e o [marcador]. Trocar o nome da categoria avisa quais botões usam o [nome antigo] (o
  servidor não muda o texto dos botões: o cliente receberia "[nome antigo]" escrito); tirar todos os itens de uma
  categoria que um botão usa também avisa (ela some ao salvar). Depois de salvar, o aviso continua: o "Tabela salva" vem
  amarelo dizendo qual botão usa [categoria] que não existe mais, a parte 🔘 Botões ganha "⚠️ N", uma faixa no alto e o
  aviso no cartão do botão, até trocar o texto do botão (ou voltar o nome). Antes de mandar, a tela confere item sem
  nome e categoria sem nome ou com [ ]: abre a categoria, põe o cursor no campo (em vermelho) e diz onde ("Tem item sem
  nome em Complementos"); erro que só o servidor acha (preço que não é número, alto demais) também abre a categoria do
  item e põe o cursor no preço (com o mesmo nome em duas categorias, fica com a linha cujo preço aparece na mensagem).
  Mudança sem salvar: a barra do 💾 fica amarela, com Desfazer (volta ao último salvo, pergunta antes), e a aba 🧾 mostra
  "não salvo" enquanto se está nos botões (a mudança continua lá). A categoria aberta continua aberta depois de salvar e
  depois de Desfazer (mesmo com o nome trocado). No celular/tablet (até 900 px) a página inteira rola e o `sticky` não
  funciona: com mudança, a barra do 💾 fica presa embaixo da tela (`position: fixed`, numa linha só: "💾 Salvar preços ·
  ⚠️ sem salvar · Desfazer"; até 380 px, "💾 Salvar"), e o aviso (toast) sobe para não cobri-la — importante porque o
  iPhone não avisa ao sair da página. Botões: um cartão por botão com a foto pequena (📷 se não abrir), o começo do texto
  (sem o `[foto]`), "N fotos", "desligado" e os de dentro no mesmo cartão; a seta que não dá fica escondida; tocar no
  botão abre o editor. Celular: abas "🧾 Preços" e "🔘 Botões"; item com nome e preço em cima e "complemento", "tem hoje"
  e 🗑️ embaixo (quebram a linha se não couber); nos botões, só o ✏️ (↑ ↓ ✏️ e 🗑️ maiores para o dedo). Celular estreito
  (até 380 px: iPhone com Zoom da Tela, SE): menos margem; o cartão da categoria não tem `overflow: hidden` (com ele,
  escrever no nome da categoria rolava o cartão para o lado, escondendo o começo das linhas).
- **Próxima fase:** pedido na lateral (itens, total, Pix copia e cola, comanda) e vendas WhatsApp × 99Food.

**📅 Agenda pelo número dos clientes (10/2026):** a confirmação do agendamento (na hora em que é criado), o lembrete do
dia anterior (D-1, 10h) e o pós-venda (D+1) saem pelo **número dos clientes** em vez do número da loja. A mensagem entra na
💬 Central como "📅 Agenda" (cliente sem conversa: cria uma já encerrada, ninguém fica esperando); quando o cliente
responde, a conversa abre com a confirmação junto. A cópia que a Z-API devolve não vira "respondida pelo celular", não
conta como resposta de atendente e o ✔️✔️ entregue/lida aparece. Se o envio falha, a mensagem sai da central e o robô tenta
de novo. Chave em 📢 Clientes › ⚙️ Ajustes › **📅 Mensagens da agenda** (número dos clientes · número da loja); sem o número
dos clientes configurado, sai pelo da loja. Arquivo novo `agenda_whatsapp.py` (usado pelo `api_server.py` na rota
`/agendamentos/novo` e pelo `agendador_lembretes.py`); a escolha fica em `ParametrosClientes` (`agenda_numero`).

**🕐 Horário de atendimento no WhatsApp (10/2026):** na 💬 Central › 📊 Visão da gestão › **🕐 Horário de atendimento**:
abre/fecha (padrão 13:00–21:20), 🛵 link do delivery e o texto (com {nome}, {inicio}, {fim}, {link}; prévia ao vivo).
Quem escreve **fora do horário** recebe na hora a mensagem com o horário e o link do delivery — uma vez por cliente em cada
período fechado (de quando fecha até abrir), nunca no meio de uma conversa que a loja respondeu na última hora, e nunca junto
com as respostas automáticas do SAIR/VOLTAR/QUERO. Modo **"sempre"**: também dentro do horário, 1 vez por dia, com um texto
próprio. A mensagem entra na conversa como "🕐 Horário" (a cópia da Z-API não vira "pelo celular" e não conta como resposta
de atendente); a conversa continua esperando. Fora do horário, o aviso de "cliente esperando" no grupo da gestão espera abrir.
Vem **desligado**: a gestão cola o link e liga. Guardado em `ParametrosAtendimento` (`horario_*`, `delivery_link`); rota
`/api/atendimento/horario`.

### Novo (só na Web) — 🤖 Claude na Central: sugestões de resposta (01/2027: Gestão › 💬 Clientes › 🤖 Claude)

Pedido do Rodrigo: "a gente ia ajudando a responder até o chat aprender". **Etapa 1 (aprovada em 01/2027): o Claude só
sugere, as atendentes enviam** — nada vai para o cliente sem o clique de uma pessoa. A etapa 2 (responder sozinho fora do
horário / o simples) aparece travada ("🔒 libera na etapa 2") e só entra depois de umas 2 semanas de placar bom.
Módulo novo `atendimento_ia.py`, página nova `templates/gestao_claude.html`; ganchos pequenos no `atendimento.py` (webhook,
painel, conversa e o `texto_antes` do envio de botão) e rotas no `api_server.py`. Biblioteca `anthropic` (pip); sem ela a
Central segue igual e a página avisa como instalar. Tabelas: `AtendimentoIAConfig` (chave/valor: ligado, modelo,
limite_mes, conhecimento, chave e o teste da chave), `AtendimentoIASugestoes` (uma linha por sugestão: o que leu, texto,
botão, custo, quem decidiu) e `AtendimentoIALicoes`.
- **Como funciona:** o cliente escreve → o sistema espera **20 s** (se ele escrever de novo, conta de novo) → um pedido ao
  Claude → o cartão **"🤖 Sugestão do Claude"** aparece em cima da caixa de mensagem ("leu as N mensagens de Fulana ·
  pronta em X s"), com **✅ Enviar · ✏️ Editar antes · 🔄 Outra sugestão · Descartar** e, se servir, um botão pronto com as
  fotos ("➕ junto vai o botão Picolés · 2 fotos · tirar"). Na lista, o selo **"🤖 sugestão pronta"**; no alto, o chip
  **"🤖 Claude: sugerindo"** (ou pausado / sem crédito). Conversa sem sugestão: "Quer uma sugestão do Claude? Pedir
  sugestão". Enviar vai pela Central, com o nome de quem clicou (primeiro o texto, depois as fotos do botão). A sugestão
  some quando alguém da loja responde do jeito dela ou o cliente escreve de novo (aí vem outra; a que ainda estava sendo
  escrita também fica para trás e só o gasto é anotado). Como a tela pergunta a cada 3 s, o ✅ Enviar confere de novo no
  servidor: se alguém da loja já respondeu ou o cliente escreveu depois da sugestão, nada sai e aparece o aviso (no ✏️
  Editar antes, o texto da atendente continua na caixa). "Obrigada!" sozinho (o agradecimento da Central) não pede
  sugestão. Conversa de outra atendente ou encerrada: sem cartão e sem selo. Até 4 sugestões são feitas ao mesmo tempo
  (as outras esperam a vez na fila, sem repetir conversa); uma "escrevendo" largada no meio (o servidor reiniciou) vira
  erro em 5 min, para poder pedir outra.
- **Passar para uma pessoa:** pedido/encomenda sendo fechado, reserva de carrinho ou festa, reclamação, pagamento/Pix/
  comprovante, desconto, áudio/foto que ele não vê, ou quando não tem certeza: o cartão avisa "👤 Melhor uma pessoa
  resolver: motivo" e sugere só uma frase curta para ganhar tempo.
- **O que o Claude lê:** o texto fixo (instruções + tabela de preços e sabores + botões prontos, com quantas fotos e os de
  dentro + horário + serviços + link do delivery + lições aprovadas, até 40 + o texto escrito pela gestão, até 4.000
  letras; guardado no cache de 1 h) e, a cada pedido, a conversa (últimas 30 mensagens, até 9.000 letras), o primeiro
  nome do cliente e a hora (loja aberta/fechada). **Nunca vai o telefone**; números compridos (telefone, CPF, cartão) e
  e-mails digitados viram `[número]`/`[e-mail]` (datas como 25/12/2026 continuam). 👀 "Ver tudo o que o Claude lê"
  mostra o texto fixo inteiro.
- **Aprender:** a atendente mudou a sugestão antes de mandar → vira uma lição pendente ("antes e depois") na página 🤖
  Claude; o Rodrigo ajusta o texto certo e clica ✅ Virar lição (entra nos pedidos seguintes como exemplo) ou Descartar;
  as aprovadas podem ser tiradas depois. Como a lição vai junto em **todas** as sugestões, ela é guardada sem os dados
  daquele cliente: o nome vira `[nome]`, telefones/CPF viram `[número]` e e-mails `[e-mail]` (também no texto que a
  gestão ajusta ao aprovar). Telefone, Pix e endereço da loja vão no "O que o Claude sabe".
- **Chave e gasto:** a chave da API (Claude Console › Obter chave de API › "Em outro lugar"; o uso da API não é cobrado na
  assinatura do Claude, mas os planos Max/Team trazem créditos mensais de API, vinculados no Console, que servem aqui;
  sem cartão, quando o crédito acaba o Claude só pausa até renovar) é colada só na página
  (campo de senha), fica **só no banco** e nunca volta para a tela nem para o log; 🧪 testar pede a lista de modelos (não
  gasta). Sem chave não liga; apagar a chave desliga. Modelo: **Opus 5.6** (padrão), Sonnet 5.6 ou Haiku 5.5 — estimativa
  com ~150 respostas por dia ≈ US$ 85 / 40 / 4 por mês. Gasto de hoje e do mês, média por pedido e um **limite do mês** (padrão
  US$ 30, de 1 a 2.000): chegou no limite, o Claude **pausa sozinho até o mês virar** (as atendentes seguem normal). O custo
  de cada pedido vem do uso que a API devolve (entrada, saída, cache lido e gravado; modelo fora da tabela usa preço de
  reserva). A Anthropic guarda as mensagens por até 30 dias (o Opus 5.6 exige).
- **Como o pedido vai:** resposta em formato fixo (`output_config` com `json_schema`: resposta, botão, precisa_pessoa,
  motivo) e esforço baixo; Opus e Sonnet com o **modelo reserva** da própria API (`fallbacks: "default"`, beta
  `server-side-fallback-2026-07-01`) para o caso de o modelo recusar; Haiku sem. Resposta cortada ou fora do formato:
  tenta mais 1 vez (o dobro de `max_tokens`) e conta o custo das duas. Tempo limite 60 s e 1 nova tentativa da biblioteca;
  no máximo 30 pedidos por minuto.
- **Deu problema:** nada muda para o cliente; o cartão mostra um motivo simples (chave não aceita, sem crédito, modelo
  não encontrado, muitos pedidos, sobrecarregado, sem conexão, "não quis sugerir") com 🔄 Tentar de novo. O erro de
  verdade vai para o log só com o tipo (nunca a chave). Se o módulo do Claude quebrar (biblioteca, tabela, banco), a
  Central abre sem o cartão e sem o selo (`_claude()` no `atendimento.py`; avisa no log no máximo a cada 10 min).
- **📈 Placar** (4 semanas): sugestões, % enviadas sem mudar (das que alguém decidiu: enviadas, corrigidas, descartadas),
  corrigidas, descartadas (🔄 Outra sugestão conta a que não serviu como descartada), não usadas (a atendente respondeu
  do jeito dela, o cliente escreveu de novo, a conversa foi encerrada) e com erro. A sugestão que ainda está na tela só
  entra quando alguém decide. Colunas de texto com folga para emoji (no SQL Server cada emoji conta 2) e índices por
  conversa, situação e data (a Central pergunta a cada 3 s).
- **Biblioteca:** o `pip install anthropic` escolhe a versão pelo Python do servidor: Python 3.10 ou mais novo → 2.x (usa a
  versão `2026-10-21` da API e manda a chave como `Authorization: Bearer`); Python 3.9 → 0.125.0 (`2023-06-01`, `x-api-key`).
  O código é o mesmo nas duas; as duas foram testadas "pelo fio" contra um servidor de mentira.
- Testes (Claude de mentira, sem gastar crédito nem mandar WhatsApp): serviço (192 conferências, com a conversa andando
  no meio do pedido, a fila com várias ao mesmo tempo, o banco falhando, emoji nas colunas e as lições sem dados do
  cliente), fio com a biblioteca de verdade nas duas versões, navegador (Gestão › 🤖 Claude e o cartão na Central,
  computador e celular, 79 conferências) e as suítes antigas da Central. Revisão adversarial em 01/2027 (7 pontos + 3
  menores, todos corrigidos antes de instalar).
- ✅ Instalado e conferido em 01/01/2027 (`.bak140`): chave guardada pela página, Claude ligado em "Só sugerir" e a
  primeira sugestão apareceu na Central. Créditos: os de API do plano do Claude, vinculados no Console. Próximo passo:
  umas 2 semanas de placar (e as lições revisadas) antes de falar da etapa 2.
- Regra da loja (01/2027): **a loja não faz mais entrega pelo WhatsApp**. Pedido para entregar vai para o 99Food ou o
  iFood: o Claude pergunta se o cliente quer o link da loja e, se ele quiser, sugere o botão "Delivery (99Food e iFood)".
  Retirada no balcão e as outras dúvidas seguem na Central. Foi feito só nas telas, sem mudar o código: os botões
  "Endereço" e "Saiu para entrega" foram desligados (o Claude lê os botões ligados, e o "Endereço" ensinava a pedir o
  endereço), a regra está no "O que o Claude sabe" e a mensagem automática do horário aponta para os apps. Os botões
  iniciais do código (`BOTOES_INICIAIS`) ainda trazem os de entrega: só valem numa instalação nova. A etapa 2 (responder
  sozinho) tem que respeitar essa regra.

### Novo (só na Web) — 🧊 Frente: checklist semanal dos freezers do atendimento (11/2026: Gestão › 🧊 Frente + app › Estoque)
Para o produto que chega e fica esquecido na câmara fria (o repositor não repõe) e para os campeões nunca faltarem na frente.
- **Cadastro (gestor, Gestão › 🧊 Frente)** (`exposicao.py`, tabelas `ExpositoresLoja`, `ExpositorProdutos`, `FrenteConfig`):
  os freezers da frente (nome, tipo horizontal/vertical, **quantas caixas cabem** — em branco = não sei), na ordem em que o
  repositor passa (▲▼); os produtos de cada freezer **na ordem em que estão lá dentro**, com procura, filtro por categoria,
  "só os que não estão em nenhum freezer" (etiqueta *fora da frente*) e "+ adicionar todos" da categoria. Remover um freezer
  não apaga os checklists antigos.
- **⭐ Campeões**: em cada freezer, os N% que mais vendem (padrão 30%), pelo volume comprado nas notas fiscais dos últimos
  90 dias (o que mais compramos é o que mais vende), mais os marcados à mão "sempre na frente". **🆕 Chegou**: produtos das
  notas desde o último checklist (produto novo = 1ª compra nos últimos 30 dias).
- **Checklist (repositor, app de Compras com PIN › Estoque › 🧊 Checklist da frente)**, 1x por semana (configurável): freezer
  por freezer, toca **0 / 1 / 2 / 3+** caixas de cada produto na frente (o que não marcar conta como 0 e o app avisa antes de
  terminar). Fica salvo no celular (pode fechar o app); sem internet, o "Terminar" espera e vai sozinho quando ela voltar
  (mandar 2 vezes não duplica). O Início mostra "Hora do checklist da frente" quando passa do prazo.
- **A lista do que repor** (`FrenteChecklists`, `FrenteChecklistItens`, `FrenteAcoes`), por freezer: falta e tem espaço →
  🧊 buscar na câmara; freezer cheio → 🔁 tirar 1 caixa de um repetido (ex.: tem 2 de Groselha) e pôr o que falta; campeão
  faltando e sem repetido → sai o que menos vende (nunca o que acabou de chegar); sobrou espaço → ➕ mais 1 caixa dos
  campeões; ℹ️ sem espaço (fica na câmara); ⚠️ chegou e não está em nenhum freezer (o gestor põe no cadastro). Ordem: campeões,
  depois o que chegou, depois o que mais vende. O repositor marca cada uma ✅ feito ou 🚫 não tem na câmara (↩️ desfaz).
- **Gestor**: situação (último checklist, quem fez, pendentes, atrasado), **🚫 o que não tinha na câmara nos últimos 14 dias**
  (para comprar) e os 12 últimos checklists (tempo, marcados, faltando, feitas/pendentes) com a lista de cada um.
  ⚙️ Configurar: de quantos em quantos dias, % de campeões, dias de venda. Nada vai para WhatsApp/Telegram.
- Rotas: app `GET /api/compras/frente/situacao`, `GET /api/compras/frente`, `POST /api/compras/frente/concluir`,
  `GET /api/compras/frente/checklist/<id>`, `POST /api/compras/frente/acao/<id>`; gestão (só gestor) `GET /api/gestao/frente`,
  `POST /api/gestao/frente/expositores[/<id>[/excluir|/produtos]|/ordem]`, `POST /api/gestao/frente/config`.
- **Depuração (01/2027, app versão 47, cache `gb-compras-v60`)** — o Início mostrava "Hora do checklist da frente · Ainda não
  foi feito nenhum" num caso em que não dava para fazer o checklist:
  - **Freezer sem produto não conta**: a situação só fica "configurada" (e "atrasada") com pelo menos 1 freezer ativo com 1
    produto ativo (`com_produtos`; `expositores` continua contando todos). Antes bastava um freezer cadastrado: com os
    freezers vazios o Início pedia o checklist e o "Terminar" dizia só "Marque pelo menos um produto". Agora: o app não pede,
    a tela do checklist avisa "Os freezers ainda não têm produtos" (sem o botão Começar; tocar no freezer não cria checklist
    vazio), a aba Contar diz o mesmo, o servidor recusa o terminar com esse motivo e a Gestão diz "Agora ponha os produtos em
    cada freezer" (o freezer vazio aparece com "sem produtos").
  - **Datas para o SQL como `date`**, nunca como texto `'AAAA-MM-DD'`: comparado com `DATETIME`, o texto depende do idioma do
    SQL Server (em português vira ano-DIA-mês: do dia 13 em diante dá erro e até o dia 12 pega a data errada). Era o único
    módulo que mandava assim (vendas dos ⭐ e o que 🆕 chegou).
  - **Fim do checklist e hora do ✅ pelo relógio do sistema** (`datetime.now()`, o mesmo do "hoje" das contas), não pelo
    `GETDATE()` do banco: com o banco em outro fuso o "há N dias" e o tempo do checklist erravam. "Há N dias" nunca negativo.
  - **⚠️ "Chegou e não está em nenhum freezer" só das categorias que estão nos freezers** (ex.: Sorvetes; maiúscula e espaço
    não importam; "Geral" e sem categoria não contam). Antes avisava tudo o que veio em nota (açúcar, creme de leite, água…)
    e a lista do que repor ficava cheia de aviso.
  - **Início**: passou do prazo → "Hora do checklist da frente" mesmo com a lista anterior ainda sem marcar (antes a lista
    velha escondia o aviso para sempre; ela continua na tela do checklist); terminado sem internet → "Checklist da frente
    terminado · vai quando a internet voltar" (sem pedir outro); "há 1 dia" / "hoje" (antes "há 1 dias" / "há 0 dias").
  - ✅ Instalado e conferido pelo Rodrigo em 01/2027 (`.bak145`, app versão 47).

### Novo (só na Web) — 📊 Linha do tempo da escala e 2ª pausa (12/2026: Gestão › 🗓️ Escala › 📊 Linha do tempo)
A escala continua por posição (mapa, fixos, regras e envios iguais); a linha do tempo é outro jeito de VER e ajustar o dia.
- **Linha do tempo** (ao lado de 🗺️ Mapa e 📋 Lista): uma linha por pessoa, agrupada por setor (cor do setor), com a posição
  (troca na própria linha: confere se a posição está livre), entrada e saída (editáveis na linha, com as regras de sempre),
  a barra numa régua de 30 em 30 min e os intervalos tracejados. **Clique na barra no horário = o descanso entra na hora**
  (sem janela: o 1º; depois o 2º; com os dois, muda o mais perto; a duração de cada um se escolhe no alto, padrão 1 h; não
  passa da saída nem invade o outro descanso); clique no descanso = mudar hora/duração ou tirar; clique no nome = painel;
  ✕ = tira da escala (pergunta; turno pago pergunta de novo); ➕ Escalar pessoa = escolhe a posição e abre o painel.
- **Melhorias (12/2026)**: **filtrar** um setor (fica guardado no navegador) e **recolher** um setor clicando no título;
  passando o mouse nos números de baixo aparece o menor número de **cada meia hora**; **⚖️ descansos juntos** (2 ou mais do
  mesmo setor descansando ao mesmo tempo e o setor abaixo do mínimo) ficam em vermelho, com um aviso no alto;
  **🪄 Espalhar descansos** por setor (`escala_regras.espalhar_pausas`, no servidor): mostra a prévia (antes × depois e quem
  muda) e só grava ao Aplicar; mantém quantos descansos cada um tem e a duração, dá o 1º a quem trabalha mais de 6h sem
  nenhum, fora da 1ª/última hora, em hora ou meia hora, 1h entre o 1º e o 2º, de preferência até 6h seguidas; ↩️ Desfazer;
  se a escala mudou depois da prévia, não aplica nada. **↔️ Arrastar** o descanso (de 15 em 15 min, sem sair do turno nem
  cruzar o outro) e as **pontas da barra** (entrada/saída, sem deixar descanso fora do turno). Rotas:
  `POST /api/gestao/escala/descansos/espalhar` (prévia) e `/descansos/aplicar` (grava ou desfaz, tudo ou nada).
- **Nomes mais claros (12/2026)**: cada setor é um **bloco** com a cor dele (fundo clarinho e faixa à esquerda; título maior
  com ▾/▸ e "N pessoas"); cada pessoa é uma linha inteira que acende ao passar o mouse (do nome até a barra); o ✅/⏳/❌ da
  presença fica numa coluna só dele (quem não recebeu o link fica com o lugar vazio), então **os nomes alinham**, e a
  legenda explica os sinais; o 📌 (fixo) vai depois do nome; nome comprido quebra em 2 linhas; nome cadastrado **TODO EM
  MAIÚSCULAS** aparece como "Rosangela Lisboa de Oliveira" (só na tela e na folha impressa: o cadastro não muda; nome com
  alguma minúscula fica como está; também nos avisos ⚖️/☕ e na prévia do 🪄); no celular (ou com o painel aberto) a 1ª
  coluna fica parada quando a régua rola: nome, título do setor, "Colaborador" e os rótulos "X na loja" tampam as horas
  que passam por baixo. O "(mín. 2)" saiu de cada linha da contagem e aparece uma vez só, sobre a régua de baixo ("Na
  loja (mín. 2 por setor)"). O ✅/⏳/❌ só reserva lugar quando alguém do dia recebeu o link. O fundo clarinho é calculado
  no JS (`tingir`), sem depender de `color-mix`. Só visual (`templates/gestao.html`, marcado `[NOMES CLAROS]`).
- **Contagem por hora**, embaixo: quantos de cada setor e o total na loja em cada hora — o MENOR número dentro da hora
  (quem está no intervalo não conta), para um buraco de 30 min não sumir. **Vermelho = menos de 2 no setor** (o mesmo
  número para todos os setores, como pediu o Rodrigo; só nas horas em que tem alguém na loja). Venda por hora: ainda não
  (o faturamento é lançado por dia).
- **🖨️ Imprimir (folha deitada)**: A4 deitado, uma linha por pessoa com os quadrinhos de 30 min (P = intervalo) e as
  contagens; a letra diminui até caber numa folha.
- **2ª pausa** (`InicioIntervalo2`/`FimIntervalo2` em `EscalaDiaria` e `EscalaFixa`, criadas sozinhas, do mesmo tipo do 1º
  intervalo): no painel, em ⏱️ Gerenciar intervalos, nos 📌 Fixos (entra sozinha todo dia), na cópia da escala, nos
  alertas (fora do turno / cruza com o 1º), nas pessoas por hora (gráfico, linha do tempo e TV), nas horas trabalhadas
  (📊 Folha e 📅 Folgas), nos 📨 Comunicados (não manda no intervalo), no Telegram, nas mensagens do WhatsApp (confirmação
  e ☕ intervalos), na escala impressa (quem tem 2 pausas aparece 2 vezes na ordem dos intervalos) e no painel da TV.
  O 🪄 automático preenche o 1º intervalo e não grava em cima de uma 2ª pausa já marcada (avisa).
  **Programa do PC (escala_loja_main.py)**: não mostra a 2ª pausa, mas também não a apaga ao salvar (a gravação sem a 2ª
  pausa mantém a que já está no turno); os alertas e as mensagens dele já contam as 2 pausas (regras em `escala_regras.py`).
- Rotas novas: `POST /api/gestao/escala/turno/<id>/mover` (trocar a posição). As de turno e intervalos aceitam
  `int2_ini`/`int2_fim` (sem os campos = a 2ª pausa fica como está).

### Novo (só na Web) — 🛵 Delivery: página de pedidos para a bio e os posts (11/2026: `/pedir` + Gestão › 🛵 Delivery)
Uma página PÚBLICA com a identidade da Gela Boca, com as marcas do delivery e os botões dos apps — o link da bio e dos posts.
- **Página `/pedir`** (`delivery.py`, `templates/pedir.html`): capa e logo, nome e frase, **🟢 Aberto agora / abre às…** (pelo
  horário da semana; vale fechar depois da meia-noite), 📢 aviso do dia, um cartão por **marca** (logo, o que vende) com os botões
  **Pedir no iFood / 99Food** (cores de cada app), Keeta, cardápio ou outro link, e **Pedir pelo WhatsApp** com a mensagem pronta
  ("…Marca: nome"); botão geral do WhatsApp, 📍 Como chegar (link do Maps ou procura pelo endereço), 📸 Instagram,
  🎁 "Receba as novidades" (leva ao cadastro de clientes) e os horários. Ao compartilhar o link, o Instagram/WhatsApp mostram a
  capa e o nome (etiquetas Open Graph, com o endereço da internet gravado em 📢 Clientes › ⚙️).
- **Gestão › 🛵 Delivery**: marcas (nome, descrição, logo, cor própria, links, WhatsApp sim/não, esconder sem apagar, ordem ▲▼),
  identidade (logo, capa, cor principal e de destaque — o texto em cima fica branco ou escuro sozinho), contato, horários,
  **prévia ao vivo** do jeito do celular, 📋 copiar o link, 🔳 QR Code para imprimir.
- **📊 Visitas e cliques** (7/30/90 dias): visitas, cliques por marca × app, WhatsApp, Como chegar, Instagram, novidades e
  **links de post** (`/pedir?de=reels-acai-novembro`: cada post com o seu link para saber qual trouxe mais pedidos; só contam os
  criados na Gestão). Só números do dia (`DeliveryCliques`): nada de quem clicou; prévia e clique repetido em 20 s não contam.
- **Segurança**: pela internet abre só `/pedir` (página, fotos dela e o contador). A página só mostra links: não tem formulário,
  não manda WhatsApp e não mostra nada do sistema. Links do gestor só `http(s)://`. Fotos em `fotos_delivery/` (só no servidor).
- Tabelas `DeliveryMarcas`, `DeliveryLinks`, `DeliveryConfig`, `DeliveryOrigens`, `DeliveryCliques` (criadas sozinhas).
  Rotas: `GET /pedir`, `GET /pedir/arquivos/<foto>`, `POST /pedir/clique`; gestão (só gestor) `GET /api/gestao/delivery`,
  `POST /api/gestao/delivery/{config,foto,marcas[/<id>[/excluir]|/ordem],origens[/<slug>/excluir]}`, `GET /api/gestao/delivery/qr`.

### App de compras — aba Gestão em 3 áreas (10/2026)
A aba **Gestão** do app (só o gestor vê) foi dividida em **🏪 Loja · 🛒 Compras · 📦 Estoque**, com o número de
pendências de cada área no botão (Loja: dias sem faturamento lançado; Compras: listas para aprovar + cupons para
conferir; Estoque: produtos que acabam em até 2 dias). A Gestão abre na última área usada.
- **🏪 Loja**: cartão da Folha × Faturamento (último dia, mês × meta, falta lançar, previsão de hoje e de amanhã),
  **💰 Lançar faturamento do dia** e a lista das páginas da Web, separadas pelas áreas do menu (01/2027): **👥 Equipe e
  escala**, **📦 Estoque**, **💬 Clientes** e **📣 Avisos do robô** (ver "Como acessar a Gestão").
- **🛒 Compras**: Resumo (listas, compras em andamento, cupons, compras do mês, listas esquecidas, maiores
  fornecedores) e os relatórios Categorias, Inflação, Mais barato, Preços e Cupons.
- **📦 Estoque**: Resumo (acabam em até 2 dias, abaixo do mínimo, preços que subiram) e Consumo.

### App de compras — layout de computador (12/2026, versão 41)
O mesmo endereço (`/compras`) se arruma sozinho pelo tamanho da tela: **celular igual a antes** (conferido foto a foto,
pixel por pixel, nas 30 telas, no tamanho de celular e numa janela de 900 px) e, a partir de **1000 px de largura**:
- O menu de baixo vira um **menu na lateral esquerda**, com a marca, as abas (Início, Estoque, Listas, Receber, Orçar,
  Gestão), os atalhos **Gestão da loja** (só gestor; desde 01/2027 só as **3 áreas**, cada uma com uma linha do que tem
  dentro) e, no pé, o nome de quem está usando e o **Sair**.
- O menu aparece **em todas as telas**, também nas de dentro (uma lista, uma nota, um orçamento, rotinas, balanço…), com
  a aba de onde a tela veio marcada. Só o **login** e a **contagem** (teclado grande) ficam sem menu, numa coluna no meio.
- **Abas principais** (Início, Estoque, Listas, Receber, Orçar, Gestão) usam até 1160 px; **telas de dentro**, uma coluna de
  920 px no meio. Cartões **dois por linha** em Listas, Receber, Orçar, Estoque, Rotinas e Frente; no Início o cartão de
  hoje fica ao lado do checklist e dos atalhos e os números ficam numa linha só. Gestão › Loja: atalhos em 2 colunas;
  Compras: os 4 números numa linha; Estoque: "devem acabar" e "abaixo do mínimo" lado a lado.
- Notebook pequeno (1000 a 1199 px): menu mais estreito (220 px) e margens menores.
- **Teclado**: no login o PIN pode ser digitado (números da fileira de cima ou do teclado numérico; ⌫ apaga; Esc volta para
  os nomes). **Esc fecha** qualquer janela aberta (como tocar fora dela). Janelas abrem no meio da tela.
- Feito só no `templates/compras_app.html` (CSS em `@media (min-width: 1000px)`; o corpo marca a tela em
  `body[data-tela-atual]`; telas de dentro ganham `<nav class="navbar so-pc">`, escondido no celular).

### App de compras — menu mais claro e telas mais limpas (01/2027, versão 44)
Aprovado pelo Rodrigo a partir das fotos "antes × depois". Muda só a tela do app (servidor e dados iguais; nada apagado).
Nas seções acima, a **aba Estoque** do app agora se chama **Contar** e a **aba Gestão** agora se chama **Painel** (assim
"Estoque" e "Gestão" não aparecem duas vezes no menu do computador, que também tem a Gestão Web). A ordem das abas não mudou.
- **Bolinhas no menu**: quantas coisas esperam em cada aba, com os mesmos números do "Para fazer agora" do Início. **Listas**:
  para comprar (o gestor vê também as para aprovar); **Receber**: notas para conferir; **Orçar** (só gestor): nota chegou com
  diferença. No celular a bolinha fica em cima do ícone; no computador, no fim da linha do menu. O leitor de tela fala
  "Listas (3 esperando)". Um dado estranho guardado no celular não trava o menu (no pior caso fica sem bolinha).
- **Contar**: título "Contar o estoque". O gestor acompanha cada contagem **dentro do cartão dela** ("Acompanhar: Ao vivo ·
  Diferenças R$"); a contagem de todos os produtos é acompanhada dentro de "Contar por categoria". Saiu a seção "Acompanhar
  (só o gestor)", que repetia os nomes. A funcionária vê como antes.
- **Listas**: 3 filtros numa linha (**Abertas · Finalizadas · Canceladas**; em celular estreito a letra diminui um pouco). Em
  Abertas, as listas vêm separadas: o gestor vê **Para aprovar** e depois **Para comprar**; a funcionária, **Para comprar**
  e depois **Esperando aprovação**. Os atalhos do Início ("Listas para aprovar", "Listas para comprar") abrem em Abertas com
  esse grupo primeiro. Finalizadas e Canceladas continuam por data. O botão do topo virou "Ler cupom".
- **Receber**: saiu o selo "Aguardando conferência", que aparecia em todas as notas (a seção já diz "Para conferir"). As já
  lançadas mostram o selo verde **✓ No estoque** (uma vez só). "Esperando o XML da SEFAZ" virou **"Ainda não liberadas pela
  SEFAZ"**, e "Já no estoque, lançadas no computador" virou **"Já lançadas no estoque"** (continua aberta; Conferidas,
  fechada). A instrução "abra a nota e bipe os produtos" foi para o subtítulo.
- **Orçar**: **"A nota chegou: confira"** aparece primeiro (antes de Rascunhos e Enviados); a explicação foi para o subtítulo.
- **Textos**: avisos que falavam do "Gestão de Estoque" (o programa do PC, aposentado) agora apontam para **Gestão › 📦
  Estoque** (e › 🧾 Notas); "1 itens ainda em aprendizado" virou "1 item". Fora do app: o aviso do estoque no Telegram/WhatsApp
  diz "veja no app › Painel › Estoque", o `procurar_nota.py` fala "Já lançadas no estoque" e a página 📦 Estoque › Lançar fala
  "aba Contar".
- Versão **44** no rodapé do Início; cache do app `gb-compras-v57`.

### App de compras — Adicionar produtos por fornecedor (01/2027, versão 45)
Aprovado pelo Rodrigo a partir das prévias (celular e computador). Na rotina (Painel › Rotinas › abrir uma rotina › **+
Adicionar produto do estoque**), a janela agora se chama **Adicionar produtos** e tem dois jeitos de procurar:
- **🔎 Por nome**: igual a antes (um por vez, botão "Incluir").
- **🏭 Por fornecedor**: busca o fornecedor (sem acento também acha); os marcados em **"Onde comprar"** da rotina vêm
  primeiro, com quantos produtos cada um tem. Tocando num fornecedor aparecem **todos os produtos do estoque ligados a ele
  nas notas** (🔗 Vínculos), por categoria, com a **última compra**. A pessoa marca quais entram (filtro pelo nome ou pela
  categoria, **Marcar todos** = os que estão à vista, **Limpar**), escolhe a seção (ou o **Local**, na contagem por local)
  e toca em **Incluir N produtos na rotina**: eles vão para o fim da lista, na ordem da janela. Os que já estão na rotina
  aparecem marcados em cinza, com "na rotina". A seta volta para a lista de fornecedores.
- **Nada é gravado na janela**: os itens só ficam quando a pessoa toca em **Salvar rotina** (como antes). Fechar com o X,
  com Esc ou tocando fora não inclui o que estava marcado; o que já foi incluído aparece na rotina na hora.
- Fica de fora: vínculo sem produto, produto apagado e produto 💤 inativo (o mesmo produto em vários vínculos aparece uma
  vez). Fornecedor sem nenhum produto ligado mostra "nenhum produto ligado ainda" e explica que falta ligar os itens das
  notas em Gestão › 📦 Estoque › 🔗 Vínculos. A PRODUÇÃO INTERNA não aparece (como no "Onde comprar").
- Bipar um produto com o leitor com a janela aberta: ele entra na rotina e a janela já mostra "na rotina".
- Celular: a janela ocupa quase a tela toda, só a lista rola (o topo, o filtro e o botão ficam à vista); o teclado só abre
  sozinho no "Por nome". Computador: janela no meio, com o filtro pronto para digitar. Tela baixa (celular deitado): a
  janela inteira rola, para o botão não ficar cortado. Sem internet ou com erro: aviso claro e **Tentar de novo**.
- Servidor: `GET /api/compras/fornecedores/<id>/produtos` (só o gestor; **só lê** o banco) e a lista de fornecedores do
  app ganhou `produtos` (se essa contagem falhar, a lista vem sem ela e o app mostra as notas, como antes).
- Versão **45** no rodapé do Início; cache do app `gb-compras-v58`.

### App de compras — Trocar os dias da lista depois da contagem (01/2027, versão 46)
Aprovado pelo Rodrigo a partir das prévias (celular e computador). Na lista já contada, o cartão da estimativa tem o botão
**📅 N dias · Trocar** (só o **gestor**, só em lista **aguardando aprovação** ou **aprovada**). Ele abre **Comprar para
quantos dias?**:
- Botões **3, 5, 7, 10, 15 e 30 dias** (o atual vem marcado "agora") ou **Outro número de dias** (de 1 a 90, só números).
- Prévia na hora: **Agora · N dias** × **Com N dias** (quantos itens e ≈ R$) e até que dia a lista cobre (a partir do dia
  da contagem, mais o prazo de entrega da rotina).
- **A contagem não muda**: o app refaz a conta com o que ficou gravado em cada item (estoque usado, consumo por dia,
  mínimo e caixa) — a **mesma conta** de quando a lista foi feita: consumo/dia × (prazo + dias) + mínimo − estoque.
- **Itens mudados à mão** (alguém mexeu na quantidade): a janela diz quais são e pergunta **Manter o que eu mudei**
  (padrão: só os outros são refeitos) ou **Refazer tudo pela conta**. Mexeu e voltou para o mesmo número = não conta como
  mudado. Na mesma quantidade de dias, com itens mudados, o botão vira **Refazer a lista** (volta tudo para a conta).
- Não mudam: itens **incluídos na mão** (o sistema não calculou) e itens **já marcados no carrinho** (comprado/faltou).
- O que zerou vai para "Não precisa comprar"; o que passou a precisar sai de lá. "Como calculei" mostra os dias novos.
- **Sem internet** funciona: a lista muda na hora no celular e a troca vai para a fila (é enviada na ordem, junto com as
  outras mudanças). Se o servidor recusar (ex.: a lista foi finalizada em outro celular), aparece "Não foi enviado: …" e
  a lista volta como está no servidor.
- **Orçamentos já gerados** desta lista **não mudam**: o app avisa ("o orçamento nº X continua com as quantidades
  antigas; se precisar, cancele e gere de novo").
- Itens **em aprendizado** (só 1 contagem): confira com mais cuidado, como já acontecia.
- Servidor: `POST /api/compras/listas/<codigo>/dias` (só o gestor; corpo `{dias, manter}`), que refaz as quantidades
  numa transação só (se outro celular finalizou/cancelou a lista no mesmo instante, nada muda). Coluna nova
  `CompraListaItens.QtdManual` (1 = quantidade mudada à mão), **criada sozinha** no primeiro uso; as linhas antigas ficam
  vazias e valem pela regra "diferente da conta". No log: quem trocou, de quantos para quantos dias e quantos itens mudaram.
- **A conta refeita** usa os números como o banco guarda (estoque e mínimo com 3 casas, consumo com 4) e grava a sugestão
  com 3 casas. Antes de subir para o inteiro (ou para a caixa) tira uma **folga** de 0,00005 por dia (prazo + dias) +
  0,001: sem ela, 2 picolés certinhos em 14 dias (0,1429/dia) virariam 2,001 e a lista pediria 3 ao voltar para 14 dias.
  Peso e volume (KG, L…) sem caixa não têm folga (3 casas). Celular (`folgaDias`/`pedidoRefeito`) e servidor
  (`_folga_refeita`/`_pedido_refeito`) fazem a mesma conta: o teste de paridade compara os dois em 4.000 listas sorteadas.
- **"Mudado à mão"** = a quantidade é diferente da que a conta dá com a sugestão gravada (mesma regra nos dois lados:
  `marcarAjuste`/`_ajuste_manual`; um "+1" em cima de uma sugestão redonda continua "à mão"). Nos itens que **ficam**
  (mantidos e carrinho) a marca é congelada na troca: fica 1 só se o item já era mudado à mão antes.
- Celular com lista guardada **antes da versão 46** (sem a marca): o app descobre os mudados à mão pela mesma regra do
  servidor antes de mostrar a prévia (`completarAjustes`).
- Janela **aberta** enquanto a lista chega do servidor (outro celular trocou os dias, a fila foi enviada): a prévia se refaz
  com a lista nova ("Agora · N dias" certo; quem não tinha escolhido outro número não desfaz a troca do outro). Se a lista não
  pode mais mudar (finalizada/cancelada em outro celular), a janela fecha e avisa.
- **Correção na criação da lista** (valia antes desta versão): com consumo "redondo" a conta com Decimal deixava um resto
  (ex.: 41 em 30 dias × 30 dias = 41,00000000000000000000000001) e a lista pedia **1 a mais** (19 em vez de 18). Agora
  `arredondar_pedido` tira esse resto (`_FIO`), como o celular já fazia sem internet.
- Versão **46** no rodapé do Início; cache do app `gb-compras-v59`.

## 4. Gestão de Pessoas — RH (`gestao_pessoas_main.py` — 1.800 linhas)

Dados sensíveis: fica **por último**, com a segurança já testada.

| Função | Na Web | Status |
|---|---|---|
| Onboarding: lista, documentos enviados, dados cadastrais | Gestão › RH › Admissão | ⬜ |
| Aprovar exame admissional, reiniciar processo, excluir cadastro | Gestão › RH › Admissão | ⬜ |
| 🖨️ PDF completo (dados + fotos) | Gestão › RH › Admissão (baixar) | ⬜ |
| Solicitar documentos (onboarding) | Gestão › RH › Documentos | ⬜ |
| Documentos pessoais: enviar, editar, excluir, baixar/ver | Gestão › RH › Documentos (o servidor já tem a parte de arquivos) | 🟡 |
| Comunicados: criar (com imagem), enviar no Telegram, destinatários | Gestão › RH › Comunicados | ⬜ |
| Comunicados: ver quem deu ciência, excluir, filtrar | Gestão › RH › Comunicados | ⬜ |
| Recibo PDF do comunicado | Gestão › RH › Comunicados (baixar) | ⬜ |

## 5. Agendamentos (`agendamentos_main.py` — 740 linhas)

| Função | Na Web | Status |
|---|---|---|
| Listar agendamentos | Painel › Agenda & Reservas | ✅ |
| Criar / editar / excluir | Painel › Agenda & Reservas | ✅ |
| Status do pagamento (Pago / Pendente) | Painel › Agenda & Reservas | ✅ |
| 📢 Enviar lembrete geral no Telegram | o servidor já faz; falta o **botão** na página | 🟡 |
| Login | passa a ser o login da Gestão | ⬜ |

---

## O que muda de jeito (sem perder a função)

| No PC | Na Web |
|---|---|
| Escolher arquivo/pasta no computador (XML, imagem, documento) | Botão **Enviar arquivo** (os XMLs da SEFAZ já estão no servidor) |
| Salvar Excel / PDF numa pasta | O navegador **baixa** o arquivo |
| Gráficos (matplotlib) | Gráficos desenhados na página |
| Fotos (PIL) | Fotos na página, com zoom |
| Imprimir | Imprimir pelo navegador |
| Programa conecta direto no banco (com a senha) | Só o servidor conecta no banco |
| Copiar arquivos para o PC a cada atualização | Atualiza só o servidor |

## Etapas (ordem combinada — atualizada em 10/10/2026)

0. ✅ Inventário (este arquivo).
1. 🧪 **Base** — área `/gestao` (só rede da loja; a internet continua só com `/compras`), login
   das 2 contas (senha guardada de forma segura, sessão que expira, bloqueio após tentativas
   erradas, registro de quem fez o quê). Vai junto com a Entrega 1 da Escala.
2. **Escala da Loja** — Entrega 1 (escala do dia) → Entrega 2 (cadastros e configurações) →
   Entrega 3 (pagamentos de freelancers) → uso em paralelo → desliga `escala_loja_main.py`.
3. **Agendamentos**: botão do lembrete + login → desliga `agendamentos_main.py`.
4. **Gestão de Estoque**: Catálogo → Fornecedores → Notas/Vínculos → Contagens/Valor do
   Estoque → Sugestão/Buffet → Solicitações → Consultas → Administração.
   Ordem combinada em 12/2026 (depois do layout de computador do app = etapa 1 ✅): **2** Catálogo e Fornecedores (🧪 Gestão › 📦 Estoque) →
   **3** Notas e vínculos (🧪) → **4** Contagens e 💰 Valor do estoque (🧪) → **5** Sugestão de compra, 🍦 Buffet e pedido por
   fornecedor (🧪) → **6** Consultas e 🏷️ Cadastro Franquia (🧪) → **7** ⚙️ Administração (🧪). As telas vão para a Gestão
   (`/gestao/estoque/...`, mesmas abas do programa, funcionando também no celular) com o link **📦 Estoque** no menu
   lateral do app. Ficam de fora: ☢️ Apagar tudo (só no programa do PC) e Solicitações dos líderes (desligadas).
   **Instaladas no servidor e conferidas pelo Rodrigo em 01/01/2027** (as etapas 1 a 7 de uma vez, com o `.bak136`:
   "tudo funcionando"). ✅ Usadas em paralelo com o programa do PC e **aposentado o `gestao_estoque_main.py` em
   01/2027** (abre com um aviso, instalado e conferido com o `.bak141`, e fica só para o ☢️ Apagar tudo; ver o começo
   da seção 1).
5. ~~**Painel do Gestor** (gamificação)~~ — **não migrar**: desligada em 01/2027 (a loja usa outro programa; ver a seção 2;
   instalada e conferida em 01/01/2027, com o `.bak137`).
6. **Gestão de Pessoas (RH)**.

Antes de abrir qualquer parte da Gestão **pela internet**: projeto privado no GitHub, senhas
fora do GitHub e trocadas, código pelo Telegram no login.

Cada etapa: construir → testar → usar em paralelo com o PC → marcar ✅ aqui → desligar a tela do PC.

## Como acessar a Gestão

- No computador do servidor: `http://localhost:5000/gestao`
- Nos outros computadores/celulares da loja (mesma rede): `http://IP-DO-SERVIDOR:5000/gestao`
  (o mesmo endereço do painel da TV, trocando o final por `/gestao`).
- Pelo app de compras: aba **Gestão › 🏪 Loja** (todas as telas da Web, separadas pelas 3 áreas abaixo) e, no computador,
  a lateral **Gestão da loja** (as 3 áreas); abrem direto, sem pedir o PIN de novo.
- **Menu por áreas (01/2027, aprovado pelo Rodrigo: "se eu entro em escala ... aparecer somente o que faz parte da
  escala")**: no alto de toda página da Gestão ficam só **3 áreas**; embaixo, só as telas da área aberta:
  - **👥 Equipe e escala**: 🗓️ Escala · 👥 Equipe (👔 Fixos, 👤 Freelancers, 📅 Folgas) · 💰 Pagamentos · 📊 Folha × Faturamento ·
    📨 Comunicados · 🧭 Perfil da equipe · 👔 Liderança;
  - **📦 Estoque**: 📦 Estoque (as abas de sempre: Catálogo, Notas, Vínculos, Fornecedores, Lançar, Contagens, Sugestão,
    Consultas, Franquia, Administração) · 🧊 Frente;
  - **💬 Clientes**: 📢 Clientes · 🛵 Delivery · 💬 Atendimento (abre a central `/atendimento`, como antes) · 🤖 Claude (01/2027).
  - **📣 Avisos** (vale para todas as áreas) fica no canto, junto de 📱 App e Sair; na tela dos Avisos não há a linha de baixo.
  - Clicar numa área abre a 1ª tela dela. No **celular** o alto vira uma barra de 6 botões (ícone em cima do nome: Equipe,
    Estoque, Clientes | Avisos, App, Sair) e a linha das telas rola para o lado (a tela aberta fica à vista).
  - **Uma lista só** para a Gestão e o app: `AREAS_GESTAO`/`_areas_gestao()` no `api_server.py` (vai para os modelos pelo
    `context_processor`, como `areas_gestao` e `avisos_gestao`). Tela nova da Gestão: pôr na lista (pagina = o nome que a
    rota passa em `_pagina_gestao`). O app lê a mesma lista (`AREAS_GESTAO_WEB`, versão 43 / `gb-compras-v56`).
  - Endereços de sempre: `/gestao/escala`, `/gestao/freelancers` (ou `/gestao/equipe`), `/gestao/pagamentos`, `/gestao/folha`,
    `/gestao/comunicados`, `/gestao/perfil`, `/gestao/lideranca`, `/gestao/estoque`, `/gestao/frente`, `/gestao/clientes`,
    `/gestao/delivery`, `/gestao/claude`, `/gestao/avisos`.
  - Teste: `menu_todas.js` (as 13 telas no computador, no tablet e no celular: área acesa, tela marcada e à vista, sem
    alargar a página, topo numa linha só, sem erro de JS — 195 conferências; a 13ª é a 🤖 Claude, de 01/2027).
  - **Instalado (`.bak139`) e conferido pelo Rodrigo em 01/01/2027** ("Instalei e ficou bom").
- Pela internet (fora da loja): liberado para a Gestão desde 10/2026, a pedido do Rodrigo — só gestor,
  com o login do app (nome + PIN, bloqueio após erros). Para fechar: `GESTAO_PELA_INTERNET = False` no config.py.
- Login: o mesmo do app de compras (nome + PIN); só quem é gestor no app entra.

## Resumo da contagem

| Programa | Funções | ✅ | 🧪 | 🟡 | ⬜ |
|---|---|---|---|---|---|
| Gestão de Estoque (programa do PC aposentado em 01/2027) | 48 | 47 | 0 | 0 | 1 |
| ~~Painel do Gestor~~ (gamificação desligada em 01/2027: não migrar) | 18 | — | — | — | — |
| Escala da Loja | 44 | 0 | 37 | 0 | 7 |
| Gestão de Pessoas | 8 | 0 | 0 | 1 | 7 |
| Agendamentos | 5 | 3 | 0 | 1 | 1 |
| **Total** (sem o Painel do Gestor) | **105** | **50** | **37** | **2** | **16** |

Estoque (01/2027): o ⬜ que sobrou é Solicitações dos líderes (desligadas no PC desde 10/2026); o ☢️ Apagar tudo fica
só no programa do PC (decidido) e não entra na conta. Conferido botão por botão em 01/2027 (as 9 abas, 27 janelas e ~120
botões do `gestao_estoque_main.py`): tudo o mais está na Web. "Selecionar pasta / Reprocessar pasta" virou 📤 Enviar XML
(os XML da SEFAZ já estão no servidor). Aprovado pelo Rodrigo e o programa do PC aposentado em 01/2027: as 39 linhas
🧪 viraram ✅.
