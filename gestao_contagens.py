# ==============================================================================
# == gestao_contagens.py - [GESTÃO WEB] 📝 Contagens e 💰 Valor do estoque
# ==============================================================================
# O "Histórico de Contagens Realizadas" da aba 4 do programa do PC (gestao_estoque_main.py) e a janela
# "💰 Valor do Estoque" no navegador: Gestão › 📦 Estoque › 📝 Contagens (só gestor, mesmo login do app de compras).
#
# As REGRAS e as GRAVAÇÕES são as do programa, com as mesmas funções do database.py:
#   - ver os itens de uma contagem; ✏️ editar: inserir item esquecido (se o produto já está, SOMAR ou SUBSTITUIR),
#     mudar a quantidade (aceita 3x12 e 3x12+5) e remover;
#   - 🗜️ juntar (consolidar) contagens numa só: soma os produtos iguais, avisa os que estão em mais de uma contagem e
#     as datas diferentes; a contagem nova fica com a data mais recente; tudo numa transação (consolidar_contagens);
#   - ⚠️ itens avulsos (contados sem produto do catálogo): A) é um produto do catálogo (e aprende o EAN);
#     B) é a UNIDADE de uma caixa (desmembrar: mostra antes tudo o que muda);
#   - 📊 folha de contagem (Excel) para contar no papel;
#   - 💰 valor do estoque de uma contagem: custo médio ponderado das compras dos 90 dias até a data da contagem,
#     conferência antes de fechar (não contados, avulsos, sem custo, custo suspeito, outra contagem do mesmo dia),
#     🔒 fechar (o total não muda mais) / 🔓 reabrir e Excel.
#   - contagem com o valor FECHADO não muda (editar, juntar, resolver avulso): reabra antes. Se o banco não responder
#     na hora de conferir isso, nada é alterado (como no programa).
#
# O que a Web faz a mais (para não estragar dados sem querer):
#   - a contagem junta fica com o nome de quem juntou (o programa usava sempre o gestor padrão do config.py);
#   - 🔒 fechar confere se o total mudou desde que a janela abriu (nota nova, custo): se mudou, mostra o novo e pergunta;
#   - desmembrar caixa confere se o produto mudou desde a pergunta (outra tela desmembrou antes): se mudou, pergunta de
#     novo (desmembrar 2 vezes multiplicaria tudo 2 vezes); o vínculo do custo manual não é aceito como "caixa";
#   - resolver avulso diz se o EAN foi aprendido, se ele já era de outro produto e quanto o produto ficou somado;
#   - as planilhas são feitas pelo próprio servidor (planilha_xlsx.py), sem precisar do pandas.
# ==============================================================================
import logging
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

import database
import gestao_estoque as GE
import planilha_xlsx
from gestao_estoque import ErroEstoque

logger = logging.getLogger(__name__)

MSG_BANCO = "Sem conexão com o banco de dados (ou ele não respondeu). Tente de novo em alguns segundos."
MSG_SUMIU = "Esta contagem não existe mais (foi juntada com outra ou excluída). A lista foi atualizada."
MSG_FECHADO_BANCO = ("Não foi possível conferir se esta contagem está com o valor FECHADO. Por segurança, nada foi "
                     "alterado. Tente de novo.")
MSG_ITEM_SUMIU = "Este item não está mais nesta contagem (alguém mudou em outra tela). A contagem foi atualizada."
MSG_AVULSO_SUMIU = "Este item avulso já foi resolvido (aqui ou em outra tela). A lista foi atualizada."
JANELA_DIAS = getattr(database, 'JANELA_CUSTO_MEDIO_DIAS', 90)
METODO = f"Custo médio ponderado das compras dos {JANELA_DIAS} dias até a data da contagem"
MAX_NOME_CONTAGEM = 100
MAX_JUNTAR = 50
MAX_TEXTO_QTD = 60
LIMITE_QTD = Decimal('1000000000')

# tipo do aviso do 💰 Valor do estoque: (rótulo, o que fazer) — os textos da janela do programa
AVISOS = {
    'nao_contados': ("❓ Não contado", "informe a quantidade (0 se tinha acabado)"),
    'avulsos': ("📦 Avulso", "não entra no valor: resolva o item avulso"),
    'sem_custo': ("💲 Sem custo", "vai valer R$ 0,00: informe o custo"),
    'custo_suspeito': ("🔍 Custo suspeito", "confira o Qtd/Cx nos vínculos do produto"),
    'outra_contagem_do_dia': ("📋 Outra contagem do dia", "não entra neste valor: junte as contagens do dia"),
}
ORDEM_AVISOS = ['nao_contados', 'avulsos', 'sem_custo', 'custo_suspeito', 'outra_contagem_do_dia']


# ------------------------------------------------------------------------------
# Ajudantes
# ------------------------------------------------------------------------------
def _consultar(funcao, oque):
    """Roda funcao(cursor) numa conexão própria; erro do banco -> 503 com frase clara (o erro cru vai para o log)."""
    conn = GE._conexao()
    try:
        return funcao(conn.cursor())
    except ErroEstoque:
        raise
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] contagens: {oque}: {e}", exc_info=True)
        raise ErroEstoque(MSG_BANCO, 503)
    finally:
        conn.close()


def _fechados(msg=MSG_FECHADO_BANCO):
    """{ContagemID: (valor, data)} das contagens com o valor fechado. Banco fora: 503 (nunca 'não está fechada')."""
    try:
        return database.listar_valores_estoque_fechados(levantar_erro=True)
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] contagens: valores fechados não lidos: {e}")
        raise ErroEstoque(msg, 503)


def _conferir_aberta(contagem_id, acao, fechados=None):
    """O contagem_bloqueada do programa: contagem com o valor FECHADO não muda."""
    fechados = _fechados() if fechados is None else fechados
    if contagem_id in fechados:
        raise ErroEstoque(
            f"A contagem ID {contagem_id} está com o VALOR DO ESTOQUE FECHADO ({GE._reais(fechados[contagem_id][0])}).\n\n"
            f"Para {acao}, abra '💰 Valor do estoque' desta contagem e clique em '🔓 Reabrir'.\n"
            "(Se você já lançou esse valor em outro lugar, lembre de corrigir lá também.)", 409)


def _falha(msg, padrao):
    """Erro devolvido por uma função do database.py: banco fora -> 503; o resto -> 500 com frase clara (o texto cru,
    que pode ter o erro do SQL Server, vai só para o log)."""
    texto = str(msg or '')
    if texto.startswith(('Não foi possível consultar o banco', 'Falha de conexão', 'Erro de conexão')):
        logger.error(f"[ESTOQUE WEB] contagens: {texto}")
        raise ErroEstoque(MSG_BANCO, 503)
    raise ErroEstoque(GE._amigavel(texto, padrao), 500)


def _data_br(valor):
    d = GE._data(valor)
    return d.strftime('%d/%m/%Y') if d else '?'


def _quando(valor):
    """DataFechamento (datetime do SQL Server ou texto) -> 'AAAA-MM-DDTHH:MM'."""
    if valor is None:
        return None
    if hasattr(valor, 'strftime'):
        return valor.strftime('%Y-%m-%dT%H:%M')
    return str(valor).strip().replace(' ', 'T')[:16]


def _fechado_json(fechados, cid):
    if cid not in fechados:
        return None
    valor, quando = fechados[cid]
    return {'valor': GE._num(valor, 2), 'valor_txt': GE._reais(valor), 'data': _quando(quando)}


def _cabecalho(cur, contagem_id, sumiu=MSG_SUMIU):
    cur.execute("SELECT C.ContagemID, C.DataContagem, C.NomeContagem, ISNULL(F.NomeCompleto, '(sem responsável)') "
                "FROM ContagensEstoque C LEFT JOIN Funcionarios F ON C.FuncionarioID = F.FuncionarioID "
                "WHERE C.ContagemID = ?", contagem_id)
    r = cur.fetchone()
    if not r:
        raise ErroEstoque(sumiu, 404)
    return {'id': r[0], 'data_d': GE._data(r[1]), 'data': GE._iso(r[1]), 'nome': r[2] or 'Geral', 'responsavel': r[3]}


def _produto(cur, produto_id):
    cur.execute("SELECT ProdutoID, NomeProduto, UnidadeMedida FROM ProdutosEstoque WHERE ProdutoID = ?", produto_id)
    r = cur.fetchone()
    if not r:
        raise ErroEstoque("Este produto não existe mais no catálogo (foi juntado com outro ou excluído). Atualize a página.", 404)
    return {'id': r[0], 'nome': r[1], 'unidade': r[2] or 'UN'}


def _ler_qtd(texto, nome="Quantidade"):
    """O calcular_qtd_contagem do programa (sem caixa escolhida): 36 · 3x12 · 3*12 · 3x12+5 · 2,5 (sempre na unidade
    do estoque). Até 3 casas, como a coluna QuantidadeContada."""
    bruto = str(texto if texto is not None else '').strip().lower().replace('×', 'x').replace('*', 'x').replace(' ', '')
    if not bruto:
        raise ErroEstoque("Digite a quantidade.")
    if len(bruto) > MAX_TEXTO_QTD or bruto.count('+') > 20:
        raise ErroEstoque("Quantidade comprida demais. Exemplos: 36   ou   3x12+5")
    total = Decimal('0')
    for termo in bruto.split('+'):
        if not termo:
            raise ErroEstoque("Quantidade incompleta. Exemplos: 36   ou   3x12+5")
        if 'x' in termo:
            fatores = termo.split('x')
            if len(fatores) != 2 or not all(fatores):
                raise ErroEstoque(f"Não entendi '{termo}'. Use, por exemplo, 3x12 (3 caixas de 12).")
            total += GE._decimal(fatores[0], nome) * GE._decimal(fatores[1], nome)
        else:
            total += GE._decimal(termo, nome)
    if total >= LIMITE_QTD:
        raise ErroEstoque("A quantidade está grande demais. Confira o número.")
    return total.quantize(Decimal('0.001'), rounding=ROUND_HALF_UP)


def _qtd_na_contagem(cur, contagem_id, produto_id=None, avulso=None):
    """Soma das linhas do produto (ou do avulso) na contagem; None se não está."""
    if produto_id is not None:
        cur.execute("SELECT QuantidadeContada FROM ItensContagemEstoque WHERE ContagemID = ? AND ProdutoID = ?",
                    contagem_id, produto_id)
    else:
        cur.execute("SELECT QuantidadeContada FROM ItensContagemEstoque WHERE ContagemID = ? AND ProdutoID IS NULL "
                    "AND NomeAvulso = ?", contagem_id, avulso)
    linhas = cur.fetchall()
    if not linhas:
        return None
    return sum((GE._dec(r[0]) for r in linhas), Decimal('0'))


def _qtd_json(valor):
    return GE._num(valor, 3)


def _chave_avulso(nome):
    """O item avulso como o SQL Server compara 'NomeAvulso = ?' (sem diferença de maiúsculas e sem os espaços do fim):
    'Leite', 'LEITE' e 'Leite ' são o MESMO item. A tela mostra uma linha só, com a soma, porque mudar, remover ou
    resolver um deles grava em todos."""
    return None if nome is None else nome.rstrip(' ').upper()


# ------------------------------------------------------------------------------
# Lista e itens
# ------------------------------------------------------------------------------
def listar():
    def ler(cur):
        cur.execute("SELECT C.ContagemID, C.DataContagem, C.NomeContagem, ISNULL(F.NomeCompleto, '(sem responsável)') "
                    "FROM ContagensEstoque C LEFT JOIN Funcionarios F ON C.FuncionarioID = F.FuncionarioID "
                    "ORDER BY C.DataContagem DESC, C.ContagemID DESC")
        cabs = cur.fetchall()
        cur.execute("SELECT ContagemID, COUNT(DISTINCT ProdutoID) FROM ItensContagemEstoque GROUP BY ContagemID")
        prods = {r[0]: int(r[1] or 0) for r in cur.fetchall()}
        # os avulsos contados como a janela da contagem mostra (mesma chave: _chave_avulso)
        cur.execute("SELECT DISTINCT ContagemID, NomeAvulso FROM ItensContagemEstoque WHERE ProdutoID IS NULL")
        avs = {}
        for cid, nome in cur.fetchall():
            avs.setdefault(cid, set()).add(_chave_avulso(nome))
        return cabs, {cid: (prods.get(cid, 0), len(avs.get(cid, ()))) for cid in set(prods) | set(avs)}
    cabs, qtds = _consultar(ler, "lista")
    fechados = _fechados(MSG_BANCO)
    por_dia = {}
    for c in cabs:
        dia = GE._iso(c[1])
        por_dia[dia] = por_dia.get(dia, 0) + 1
    contagens = []
    for cid, dt, nome, resp in cabs:
        itens, avulsos = qtds.get(cid, (0, 0))
        dia = GE._iso(dt)
        contagens.append({'id': cid, 'data': dia, 'nome': nome or 'Geral', 'responsavel': resp, 'itens': itens,
                          'avulsos': avulsos, 'no_dia': por_dia.get(dia, 1), 'fechado': _fechado_json(fechados, cid)})
    return {'contagens': contagens, 'avulsos': sum(c['avulsos'] for c in contagens), 'hoje': date.today().isoformat()}


def contagem(contagem_id):
    cid = GE._id(contagem_id, "a contagem")

    def ler(cur):
        cab = _cabecalho(cur, cid)
        cur.execute("SELECT IC.ProdutoID, IC.NomeAvulso, IC.EANAvulso, IC.QuantidadeContada, P.NomeProduto, P.UnidadeMedida, "
                    "P.Categoria FROM ItensContagemEstoque IC LEFT JOIN ProdutosEstoque P ON IC.ProdutoID = P.ProdutoID "
                    "WHERE IC.ContagemID = ?", cid)
        linhas = cur.fetchall()
        inativos = database.ids_produtos_inativos(cur)
        cur.execute("SELECT ContagemID, DataContagem, NomeContagem FROM ContagensEstoque")
        outras = sorted((r[0], r[2] or 'Geral') for r in cur.fetchall() if GE._data(r[1]) == cab['data_d'] and r[0] != cid)
        return cab, linhas, inativos, outras
    cab, linhas, inativos, outras = _consultar(ler, f"contagem {cid}")
    fechados = _fechados(MSG_BANCO)
    itens = {}
    for pid, avulso, ean, q, nome, un, cat in linhas:
        if pid is not None:
            it = itens.setdefault(('p', pid), {
                'produto_id': pid, 'avulso': None, 'ean': '', 'nome': nome or f"Produto {pid} (excluído do catálogo)",
                'unidade': un or 'UN', 'categoria': cat or 'Geral', 'inativo': pid in inativos, 'excluido': nome is None,
                'qtd': Decimal('0'), 'linhas': 0})
        else:
            it = itens.setdefault(('a', _chave_avulso(avulso)), {
                'produto_id': None, 'avulso': avulso, 'ean': '', 'nome': avulso or '(sem nome)', 'unidade': 'UN',
                'categoria': '', 'inativo': False, 'excluido': False, 'qtd': Decimal('0'), 'linhas': 0})
            it['ean'] = it['ean'] or (database.ean_valido(ean) or '')
        it['qtd'] += GE._dec(q)
        it['linhas'] += 1
    lista = sorted(itens.values(), key=lambda i: (i['produto_id'] is not None, GE._sem_acento(i['nome'])))
    for it in lista:
        it['qtd'] = _qtd_json(it['qtd'])
    return {'id': cid, 'data': cab['data'], 'nome': cab['nome'], 'responsavel': cab['responsavel'],
            'fechado': _fechado_json(fechados, cid), 'itens': lista,
            'avulsos': sum(1 for i in lista if i['produto_id'] is None),
            'mesmo_dia': [{'id': o, 'nome': n} for o, n in outras]}


# ------------------------------------------------------------------------------
# ✏️ Editar (inserir, mudar a quantidade, remover)
# ------------------------------------------------------------------------------
def editar_item(contagem_id, dados, usuario):
    cid = GE._id(contagem_id, "a contagem")
    dados = dados if isinstance(dados, dict) else {}
    acao = str(dados.get('acao') or '')
    acoes = {'inserir': "inserir um item nesta contagem", 'alterar': "mudar a quantidade de um item",
             'remover': "remover um item desta contagem"}
    if acao not in acoes:
        raise ErroEstoque("Ação inválida. Atualize a página.")
    qtd = _ler_qtd(dados.get('qtd')) if acao != 'remover' else None
    pid = avulso = None
    if acao == 'inserir' or dados.get('produto_id') not in (None, ''):
        pid = GE._id(dados.get('produto_id'), "o produto")
    else:
        avulso = dados.get('avulso')
        if not isinstance(avulso, str) or not avulso:
            raise ErroEstoque("Item inválido. Atualize a página.")

    def ler(cur):
        cab = _cabecalho(cur, cid)
        prod = _produto(cur, pid) if (pid is not None and acao == 'inserir') else None
        atual = _qtd_na_contagem(cur, cid, pid, avulso)
        nome = None
        if pid is not None and prod is None:
            cur.execute("SELECT NomeProduto FROM ProdutosEstoque WHERE ProdutoID = ?", pid)
            r = cur.fetchone()
            nome = r[0] if r else f"Produto {pid}"
        return cab, prod, atual, nome
    cab, prod, atual, nome = _consultar(ler, f"editar contagem {cid}")
    _conferir_aberta(cid, acoes[acao])
    quem = GE._quem(usuario)

    if acao == 'inserir':
        un = prod['unidade']
        if atual is not None:
            escolha = dados.get('repetido')
            if escolha not in ('somar', 'substituir'):
                return {'escolha': {
                    'chave': 'repetido', 'titulo': "Produto já está na contagem",
                    'texto': f"'{prod['nome']}' já tem {GE._qtd(atual)} {un} nesta contagem.",
                    'opcoes': [{'valor': 'somar', 'rotulo': f"➕ Somar: fica {GE._qtd(atual + qtd)} {un}",
                                'detalhe': f"{GE._qtd(atual)} + {GE._qtd(qtd)}"},
                               {'valor': 'substituir', 'rotulo': f"✏️ Substituir: fica {GE._qtd(qtd)} {un}",
                                'detalhe': f"troca {GE._qtd(atual)} por {GE._qtd(qtd)}"}]}}
            if escolha == 'substituir':
                ok = database.atualizar_qtd_item_contagem(cid, pid, None, qtd)
                texto = f"'{prod['nome']}': {GE._qtd(atual)} trocado por {GE._qtd(qtd)} {un}."
            else:
                ok = database.adicionar_item_contagem_existente(cid, pid, qtd)
                texto = f"'{prod['nome']}': {GE._qtd(atual)} + {GE._qtd(qtd)} = {GE._qtd(atual + qtd)} {un}."
            if not ok:
                raise ErroEstoque("Não foi possível corrigir o item (veja o log). Tente de novo.", 500)
            logger.info(f"[ESTOQUE WEB] {quem}: contagem {cid}: {escolha} {GE._qtd(qtd)} no produto {pid} (tinha {GE._qtd(atual)}).")
        else:
            if not database.adicionar_item_contagem_existente(cid, pid, qtd):
                raise ErroEstoque("Não foi possível inserir o item (veja o log). Tente de novo.", 500)
            texto = f"'{prod['nome']}' inserido: {GE._qtd(qtd)} {un}."
            logger.info(f"[ESTOQUE WEB] {quem}: contagem {cid}: inseriu o produto {pid} com {GE._qtd(qtd)}.")
    else:
        if atual is None:
            raise ErroEstoque(MSG_ITEM_SUMIU, 404)
        rotulo = avulso if avulso is not None else nome
        if acao == 'alterar':
            if not database.atualizar_qtd_item_contagem(cid, pid, avulso, qtd):
                raise ErroEstoque("Não foi possível salvar a nova quantidade (veja o log). Tente de novo.", 500)
            texto = f"'{rotulo}': {GE._qtd(atual)} → {GE._qtd(qtd)}."
            logger.info(f"[ESTOQUE WEB] {quem}: contagem {cid}: {'produto ' + str(pid) if pid else 'avulso'} "
                        f"{GE._qtd(atual)} -> {GE._qtd(qtd)}.")
        else:
            if not GE._confirmou(dados, 'remover'):
                return {'perguntas': [{'chave': 'remover', 'titulo': "Remover item",
                                       'texto': f"Tem certeza que deseja remover o item '{rotulo}' ({GE._qtd(atual)}) "
                                                "desta contagem?"}]}
            try:
                ok = database.remover_item_contagem(cid, pid, avulso)
            except Exception as e:
                logger.error(f"[ESTOQUE WEB] remover item da contagem {cid}: {e}", exc_info=True)
                ok = False
            if not ok:
                raise ErroEstoque("Não foi possível remover o item (veja o log). Tente de novo.", 500)
            texto = f"'{rotulo}' removido da contagem."
            logger.info(f"[ESTOQUE WEB] {quem}: contagem {cid}: removeu {'o produto ' + str(pid) if pid else 'o avulso'} "
                        f"({GE._qtd(atual)}).")
    return {'ok': True, 'mensagem': texto, 'contagem': contagem(cid)}


# ------------------------------------------------------------------------------
# 🗜️ Juntar (consolidar)
# ------------------------------------------------------------------------------
def _ids_contagens(dados):
    lista = (dados or {}).get('ids') if isinstance(dados, dict) else None
    if not isinstance(lista, list):
        raise ErroEstoque("Marque as contagens na lista.")
    ids = []
    for v in lista:
        n = GE._id(v, "a contagem")
        if n not in ids:
            ids.append(n)
    if len(ids) < 2:
        raise ErroEstoque("Marque pelo menos duas contagens no histórico para juntar.")
    if len(ids) > MAX_JUNTAR:
        raise ErroEstoque(f"São contagens demais de uma vez (no máximo {MAX_JUNTAR}).")
    return ids


def _dados_juntar(ids):
    def ler(cur):
        cabs = [_cabecalho(cur, cid, f"A contagem ID {cid} não existe mais (foi juntada com outra ou excluída). "
                                     "A lista foi atualizada: marque de novo.") for cid in ids]
        marcas = ", ".join("?" for _ in ids)
        cur.execute(f"SELECT IC.ContagemID, IC.ProdutoID, IC.NomeAvulso, IC.QuantidadeContada, P.NomeProduto, P.UnidadeMedida "
                    f"FROM ItensContagemEstoque IC LEFT JOIN ProdutosEstoque P ON IC.ProdutoID = P.ProdutoID "
                    f"WHERE IC.ContagemID IN ({marcas})", *ids)
        return cabs, cur.fetchall()
    cabs, linhas = _consultar(ler, f"juntar {ids}")
    nomes = {c['id']: c['nome'] for c in cabs}
    itens_por = {c['id']: set() for c in cabs}
    por_produto = {}
    for cid, pid, avulso, q, nome, un in linhas:
        if pid is not None:
            chave, rotulo = ('p', pid), (nome or f"Produto {pid} (excluído do catálogo)")
        else:
            chave, rotulo = ('a', (avulso or '').strip().upper()), f"{avulso or '(sem nome)'} [AVULSO]"
        itens_por[cid].add(chave)
        p = por_produto.setdefault(chave, {'nome': rotulo, 'unidade': un or 'UN', 'partes': {}})
        p['partes'][cid] = p['partes'].get(cid, Decimal('0')) + GE._dec(q)
    repetidos = []
    for p in sorted(por_produto.values(), key=lambda x: GE._sem_acento(x['nome'])):
        if len(p['partes']) > 1:
            total = sum(p['partes'].values(), Decimal('0'))
            repetidos.append({'nome': p['nome'], 'unidade': p['unidade'], 'total': _qtd_json(total),
                              'partes': [{'contagem': f"ID {cid} - {nomes[cid]}", 'qtd': _qtd_json(q)}
                                         for cid, q in sorted(p['partes'].items())]})
    datas = {c['data_d'] for c in cabs if c['data_d']}
    data_junta = max(datas) if datas else date.today()
    nomes_dist = {c['nome'] for c in cabs}
    return {'contagens': [{'id': c['id'], 'data': c['data'], 'nome': c['nome'], 'responsavel': c['responsavel'],
                           'itens': len(itens_por[c['id']])} for c in cabs],
            'data': data_junta.isoformat(), 'datas_diferentes': len(datas) > 1, 'repetidos': repetidos,
            'itens_juntos': len(por_produto), 'nome_sugerido': nomes_dist.pop() if len(nomes_dist) == 1 else ''}


def previa_juntar(dados):
    ids = _ids_contagens(dados)
    previa = _dados_juntar(ids)
    fechados = _fechados()
    for cid in ids:
        _conferir_aberta(cid, "juntar esta contagem com outras", fechados)
    return previa


def juntar(dados, usuario):
    ids = _ids_contagens(dados)
    nome = GE._texto(dados.get('nome'), MAX_NOME_CONTAGEM, "Nome da contagem junta")
    if not nome:
        raise ErroEstoque("Digite um nome para a contagem junta (ex: Balanço Consolidado).")
    previa = _dados_juntar(ids)
    fechados = _fechados()
    for cid in ids:
        _conferir_aberta(cid, "juntar esta contagem com outras", fechados)
    try:
        funcionario = int((usuario or {}).get('id'))
    except (TypeError, ValueError):
        raise ErroEstoque("Sua sessão expirou. Entre de novo.", 401)
    try:
        ok, msg, novo_id = database.consolidar_contagens(ids, previa['data'], funcionario, nome)
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] consolidar {ids}: {e}", exc_info=True)
        ok, msg, novo_id = False, '', None
    if not ok:
        if 'FECHADO' in str(msg):
            raise ErroEstoque(str(msg), 409)
        if str(msg).startswith('Selecione'):
            raise ErroEstoque(str(msg))
        _falha(msg, "Não foi possível juntar as contagens (nada foi alterado). Tente de novo; se continuar, veja o log.")
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: juntou as contagens {ids} na {novo_id} '{nome}' ({previa['data']}).")
    return {'ok': True, 'novo_id': novo_id,
            'mensagem': f"{msg} Data: {_data_br(previa['data'])} (ID {novo_id})."}


# ------------------------------------------------------------------------------
# ⚠️ Itens avulsos
# ------------------------------------------------------------------------------
def avulsos():
    def ler(cur):
        cur.execute("SELECT IC.ContagemID, C.DataContagem, C.NomeContagem, IC.NomeAvulso, IC.QuantidadeContada, IC.EANAvulso "
                    "FROM ItensContagemEstoque IC JOIN ContagensEstoque C ON IC.ContagemID = C.ContagemID "
                    "WHERE IC.ProdutoID IS NULL ORDER BY C.DataContagem DESC, IC.ContagemID DESC")
        linhas = cur.fetchall()
        eans = sorted({database.ean_valido(r[5]) for r in linhas} - {None})
        donos = {}
        for lote in GE._lotes(eans):
            marcas = ", ".join("?" for _ in lote)
            cur.execute(f"SELECT PF.EAN, PF.ProdutoID, P.NomeProduto FROM ProdutosFornecedor PF "
                        f"JOIN ProdutosEstoque P ON PF.ProdutoID = P.ProdutoID WHERE PF.EAN IN ({marcas})", *lote)
            for ean, pid, nome in cur.fetchall():
                donos.setdefault(str(ean or '').strip(), {'id': pid, 'nome': nome})
        return linhas, donos
    linhas, donos = _consultar(ler, "avulsos")
    fechados = _fechados(MSG_BANCO)
    grupos = {}
    for cid, dt, nome_cont, nome, q, ean in linhas:
        g = grupos.setdefault((cid, _chave_avulso(nome)), {'contagem_id': cid, 'data': GE._iso(dt), 'contagem': nome_cont or 'Geral',
                                            'nome': nome, 'qtd': Decimal('0'), 'ean': '', 'fechada': cid in fechados})
        g['qtd'] += GE._dec(q)
        g['ean'] = g['ean'] or (database.ean_valido(ean) or '')
    lista = []
    for g in grupos.values():
        g['qtd'] = _qtd_json(g['qtd'])
        g['ean_produto'] = donos.get(g['ean']) if g['ean'] else None
        g['sem_nome'] = g['nome'] is None
        lista.append(g)
    return {'avulsos': lista}


def _texto_desmembrar(previa, ean, qtd_caixa, qtd):
    """A confirmação do programa (DEPURAÇÃO 2): tudo o que muda antes de desmembrar."""
    mult = previa['Multiplicador']
    if mult == 1:
        return (f"'{previa['Produto']}' já está em unidades (Qtd/Cx {GE._qtd(previa['FatorAtual'])}).\n\n"
                f"Só será criado o vínculo do EAN {ean} e lançadas {GE._qtd(qtd)} UN na contagem.")
    m = GE._qtd(mult)
    alerta = ''
    if GE._dec(previa['FatorAtual']) > 1 or mult < 1:
        alerta = (f"⚠️ ATENÇÃO: este cadastro de caixa já tem Qtd/Cx {GE._qtd(previa['FatorAtual'])} (o produto parece já "
                  f"estar em unidades). Confira se a caixa tem mesmo {GE._qtd(qtd_caixa)} unidades: se o produto já está "
                  "em unidades, desmembrar de novo multiplica tudo outra vez.\n\n")
    texto = alerta + (f"O produto '{previa['Produto']}' passa a ser contado em UNIDADES (cada caixa = {GE._qtd(qtd_caixa)} UN).\n\n"
             f"Vai mudar (multiplicando por {m}):\n"
             f"  • {previa['Compras']} compra(s) já importada(s) (quantidade × {m}, custo ÷ {m})\n"
             f"  • o Qtd/Cx de {previa['Vinculos']} vínculo(s) deste produto\n"
             f"  • {previa['Contagens'] - previa['Fechadas']} contagem(ns) (quantidade × {m})")
    if previa['Fechadas']:
        texto += f"\n  • {previa['Fechadas']} contagem(ns) com valor FECHADO NÃO mudam"
    if previa.get('EstoqueMinimo'):
        texto += (f"\n  • o estoque mínimo: {GE._qtd(previa['EstoqueMinimo'])} → "
                  f"{GE._qtd(previa['EstoqueMinimo'] * mult)} UN")
    if previa.get('CodigosApp'):
        texto += f"\n  • {previa['CodigosApp']} código(s) de barras do App de Compras (cada bip vale × {m})"
    texto += ("\n  • o nome ganha '(UNIDADE)' e a unidade vira UN\n\n"
              f"Depois, o item avulso entra na contagem com {GE._qtd(qtd)} UN.\n"
              "O valor total de cada compra não muda. Faça backup antes se tiver dúvida.")
    return texto


def resolver_avulso(dados, usuario):
    dados = dados if isinstance(dados, dict) else {}
    cid = GE._id(dados.get('contagem_id'), "a contagem")
    nome = dados.get('nome')
    if not isinstance(nome, str) or not nome:
        raise ErroEstoque("Item avulso inválido. Atualize a página.")
    opcao = dados.get('opcao')
    if opcao not in ('produto', 'caixa'):
        raise ErroEstoque("Escolha como resolver: produto do catálogo ou desmembrar caixa.")
    pid = GE._id(dados.get('produto_id'), "o produto") if opcao == 'produto' else None
    vid = GE._id(dados.get('vinculo_id'), "o cadastro da caixa") if opcao == 'caixa' else None
    qtd_caixa = GE._decimal(dados.get('qtd_caixa'), "Unidades na caixa", permitir_zero=False) if opcao == 'caixa' else None
    qtd = _ler_qtd(dados.get('qtd'))

    def ler(cur):
        _cabecalho(cur, cid)
        cur.execute("SELECT QuantidadeContada, EANAvulso FROM ItensContagemEstoque WHERE ContagemID = ? AND ProdutoID IS NULL "
                    "AND NomeAvulso = ?", cid, nome)
        linhas = cur.fetchall()
        if not linhas:
            raise ErroEstoque(MSG_AVULSO_SUMIU, 404)
        ean = next((database.ean_valido(r[1]) for r in linhas if database.ean_valido(r[1])), None)
        info = {'ean': ean}
        if opcao == 'produto':
            info['prod'] = _produto(cur, pid)
            info['ja_tinha'] = _qtd_na_contagem(cur, cid, pid)
            if ean:
                cur.execute("SELECT PF.ProdutoID, P.NomeProduto FROM ProdutosFornecedor PF LEFT JOIN ProdutosEstoque P "
                            "ON PF.ProdutoID = P.ProdutoID WHERE PF.EAN = ?", ean)
                info['donos'] = [(r[0], r[1]) for r in cur.fetchall()]
        else:
            cur.execute("SELECT F.CNPJ FROM ProdutosFornecedor PF JOIN Fornecedores F ON PF.FornecedorID = F.FornecedorID "
                        "WHERE PF.ProdutoFornecedorID = ?", vid)
            r = cur.fetchone()
            info['interno'] = bool(r and database.e_fornecedor_interno(r[0]))
        return info
    info = _consultar(ler, f"avulso da contagem {cid}")
    _conferir_aberta(cid, "resolver este item avulso")
    ean = info['ean']
    quem = GE._quem(usuario)

    if opcao == 'produto':
        prod = info['prod']
        aprender = bool(dados.get('aprender_ean')) and bool(ean)
        if not database.vincular_item_avulso_inteligente(cid, nome, pid, qtd, ean or '', aprender):
            raise ErroEstoque("Não foi possível gravar (veja o log). Tente de novo.", 500)
        ja = info.get('ja_tinha')
        texto = f"'{nome}' agora é '{prod['nome']}' nesta contagem: {GE._qtd(qtd)} {prod['unidade']}"
        texto += (f" (somado aos {GE._qtd(ja)} que já havia: fica {GE._qtd(ja + qtd)})." if ja else ".")
        if aprender:
            donos = info.get('donos') or []
            outros = [n for p, n in donos if p != pid]
            if any(p == pid for p, _ in donos):
                texto += " O EAN já estava cadastrado neste produto."
            elif donos:
                texto += f" O EAN {ean} já é de '{outros[0] or 'um vínculo sem produto'}': não foi aprendido."
            else:
                def conferir(cur):
                    cur.execute("SELECT COUNT(*) FROM ProdutosFornecedor WHERE EAN = ? AND ProdutoID = ?", ean, pid)
                    return int(cur.fetchone()[0] or 0) > 0
                try:
                    aprendeu = _consultar(conferir, "conferir EAN aprendido")
                except ErroEstoque:
                    aprendeu = None
                if aprendeu:
                    texto += " EAN aprendido: na próxima contagem ele já é reconhecido."
                elif aprendeu is False:
                    texto += (" O EAN não foi aprendido: este produto ainda não tem vínculo com fornecedor (ele ganha um "
                              "quando chegar uma nota dele).")
        logger.info(f"[ESTOQUE WEB] {quem}: contagem {cid}: avulso '{nome}' -> produto {pid} ({GE._qtd(qtd)})"
                    + (f", aprender EAN {ean}" if aprender else "") + ".")
        return {'ok': True, 'mensagem': texto}

    if not ean:
        raise ErroEstoque("Para desmembrar uma caixa, o item avulso precisa ter um código de barras válido (bipado no "
                          "celular). Use a opção A (produto do catálogo).")
    if info.get('interno'):
        raise ErroEstoque("Este é o cadastro do CUSTO MANUAL do produto, não uma caixa de fornecedor. Escolha o vínculo da "
                          "caixa (como ela vem na nota).")
    previa = database.previa_desmembrar_caixa(vid, qtd_caixa)
    if not previa:
        raise ErroEstoque("Este cadastro de caixa não existe mais, está sem produto ou o banco não respondeu. Busque de novo.", 404)
    assinatura = "|".join(str(previa.get(k)) for k in ('ProdutoID', 'FatorAtual', 'Multiplicador', 'Vinculos', 'Compras',
                                                         'Contagens', 'Fechadas', 'EstoqueMinimo', 'CodigosApp'))
    if not GE._confirmou(dados, 'desmembrar') or dados.get('assinatura') != assinatura:
        texto = _texto_desmembrar(previa, ean, qtd_caixa, qtd)
        if GE._confirmou(dados, 'desmembrar'):
            texto = "⚠️ O produto mudou desde a pergunta anterior (em outra tela?). Confira de novo:\n\n" + texto
        return {'perguntas': [{'chave': 'desmembrar', 'titulo': "Confirmar: desmembrar caixa", 'texto': texto + "\n\nContinuar?"}],
                'assinatura': assinatura}
    ok, msg = database.resolver_avulso_fracionando_caixa(cid, nome, vid, ean, qtd_caixa, qtd)
    if not ok:
        if str(msg).startswith('Cadastro origem'):
            raise ErroEstoque("Este cadastro de caixa não existe mais (foi excluído em outra tela). Busque de novo.", 404)
        _falha(msg, "Não foi possível desmembrar (nada foi alterado). Tente de novo; se continuar, veja o log.")
    logger.info(f"[ESTOQUE WEB] {quem}: contagem {cid}: avulso '{nome}' resolvido desmembrando o vínculo {vid} "
                f"(caixa de {GE._qtd(qtd_caixa)}, x{GE._qtd(previa['Multiplicador'])}), {GE._qtd(qtd)} UN.")
    return {'ok': True, 'mensagem': msg, 'mudou_produto': previa['Multiplicador'] != 1}


# ------------------------------------------------------------------------------
# 📊 Folha de contagem (Excel)
# ------------------------------------------------------------------------------
def folha_contagem(hoje=None):
    hoje = hoje or date.today()
    try:
        dados = database.buscar_produtos_para_folha_contagem(levantar_erro=True)
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] folha de contagem: {e}", exc_info=True)
        raise ErroEstoque(MSG_BANCO, 503)
    if not dados:
        raise ErroEstoque("Nenhum produto ativo no catálogo para a folha de contagem.", 404)
    embalagens = database.embalagens_por_produto() or {}
    linhas = [[it['Categoria'], it['ProdutoID'], it['NomeProduto'], it['UnidadeMedida'] or 'UN',
               GE._dec(it['UltimoCusto']).quantize(Decimal('0.0001')),
               " / ".join(GE._qtd(c['Fator']) for c in (embalagens.get(it['ProdutoID']) or [])[:3]),
               '__________', '__________'] for it in dados]
    arquivo = planilha_xlsx.gerar([{
        'nome': 'Folha de contagem',
        'colunas': [('Categoria', 'texto', 20), ('ID', 'int', 7), ('Nome do Produto Mestre', 'texto', 46), ('UN', 'texto', 6),
                    ('Custo real (nota + impostos + royalties)', 'custo', 16), ('Caixa de (UN)', 'texto', 14),
                    ('CAIXAS fechadas', 'texto', 16), ('UNIDADES (soltas ou total)', 'texto', 18)],
        'linhas': linhas}])
    return arquivo, f"Folha_Contagem_Manual_{hoje.strftime('%d-%m-%Y')}.xlsx"


# ------------------------------------------------------------------------------
# 💰 Valor do estoque
# ------------------------------------------------------------------------------
def _calcular(cid):
    try:
        d = database.calcular_valor_estoque(cid)
    except Exception as e:
        texto = str(e)
        if 'não encontrada' in texto:
            raise ErroEstoque(MSG_SUMIU, 404)
        if 'sem data válida' in texto:
            raise ErroEstoque(f"A contagem {cid} está sem data válida: não dá para calcular o valor do estoque.", 422)
        logger.error(f"[ESTOQUE WEB] valor do estoque da contagem {cid}: {e}", exc_info=True)
        raise ErroEstoque("Não foi possível calcular o valor do estoque agora (banco de dados). Tente de novo.", 503)
    # O banco lista cada linha do avulso (o mesmo item lançado 2 vezes, ou 'Leite' e 'LEITE'); a Web mostra UM aviso
    # com a soma, como a janela da contagem e a lista de ⚠️ Itens avulsos (o total não muda: avulso não entra no valor).
    av = d.get('avisos') or {}
    if av.get('avulsos'):
        grupos = {}
        for a in av['avulsos']:
            chave = _chave_avulso(a.get('NomeProduto'))
            if chave in grupos:
                grupos[chave]['Quantidade'] = GE._dec(grupos[chave].get('Quantidade')) + GE._dec(a.get('Quantidade'))
            else:
                grupos[chave] = dict(a)
        av['avulsos'] = list(grupos.values())
    return d


def _total_txt(total):
    return f"{GE._dec(total).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}".replace('.', ',')


def _detalhe_aviso(tipo, a):
    if tipo == 'avulsos':
        return f"{GE._qtd(a.get('Quantidade'))} contado(s) sem produto do catálogo"
    if tipo == 'sem_custo':
        return f"{GE._qtd(a.get('Quantidade'))} {a.get('Unidade') or 'UN'} contado(s), sem compra nem custo manual"
    return a.get('Detalhe') or ''


def _avisos_json(av):
    lista = []
    for tipo in ORDEM_AVISOS + [t for t in av if t not in ORDEM_AVISOS]:
        rotulo, acao = AVISOS.get(tipo, ("⚠️ Aviso", ""))
        for a in av.get(tipo) or []:
            lista.append({'tipo': tipo, 'rotulo': rotulo, 'acao': acao, 'produto_id': a.get('ProdutoID'),
                          'nome': a.get('NomeProduto') or '', 'unidade': a.get('Unidade') or 'UN',
                          'detalhe': _detalhe_aviso(tipo, a)})
    return lista


def valor(contagem_id):
    cid = GE._id(contagem_id, "a contagem")
    d = _calcular(cid)
    total = GE._dec(d['total'])
    cats = []
    for cat, v in d['por_categoria'].items():
        v = GE._dec(v)
        cats.append({'nome': cat or 'Geral', 'valor': GE._num(v, 2),
                     'pct': GE._num(v / total * 100, 1) if total > 0 else 0.0})
    av = d['avisos']
    info = d['contagem']
    fech = d['fechado']
    return {
        'contagem': {'id': info['id'], 'data': GE._iso(info['data']), 'nome': info['nome']},
        'fechado': {'data': _quando(fech['data']), 'total': GE._num(fech['total'], 2)} if fech else None,
        'total': GE._num(total, 2), 'total_txt': _total_txt(total), 'total_reais': GE._reais(total),
        'itens': [{'produto_id': it['ProdutoID'], 'nome': it['NomeProduto'], 'categoria': it.get('Categoria') or 'Geral',
                   'unidade': it.get('Unidade') or 'UN', 'qtd': _qtd_json(it['Quantidade']),
                   'custo': GE._num(it['CustoUnitario'], 4), 'valor': GE._num(it['ValorTotal'], 2),
                   'origem': it.get('OrigemCusto') or ''} for it in d['itens']],
        'categorias': cats, 'avisos': _avisos_json(av),
        'contagem_avisos': {t: len(av.get(t) or []) for t in ORDEM_AVISOS},
        'outras_do_dia': [{'id': o['id'], 'nome': o['nome']} for o in d.get('outras_do_dia') or []],
        'metodo': METODO,
    }


def fechar_valor(contagem_id, dados, usuario):
    cid = GE._id(contagem_id, "a contagem")
    dados = dados if isinstance(dados, dict) else {}
    d = _calcular(cid)
    if d['fechado']:
        raise ErroEstoque("Esta contagem já está com o valor fechado (em outra tela?). A janela foi atualizada.", 409)
    total_txt = _total_txt(d['total'])
    if not GE._confirmou(dados, 'fechar') or dados.get('assinatura') != total_txt:
        av = d['avisos']
        n = sum(len(v) for v in av.values())
        texto = (f"Fechar o valor do estoque desta contagem em {GE._reais(d['total'])}?\n\n"
                 "Depois de fechado, o total NÃO muda mais (nem com notas novas).\nVocê poderá reabrir se precisar corrigir.")
        if n:
            texto = (f"⚠️ Ainda há {n} aviso(s) na conferência:\n"
                     f"  • {len(av.get('nao_contados') or [])} produto(s) não contado(s)\n"
                     f"  • {len(av.get('avulsos') or [])} item(ns) avulso(s)\n"
                     f"  • {len(av.get('sem_custo') or [])} produto(s) sem custo\n"
                     f"  • {len(av.get('custo_suspeito') or [])} custo(s) suspeito(s)\n"
                     + (f"  • {len(av['outra_contagem_do_dia'])} produto(s) contado(s) só em OUTRA contagem do dia "
                        "(não entram neste valor)\n" if av.get('outra_contagem_do_dia') else "") + "\n") + texto
        visto = dados.get('assinatura')
        if visto and visto != total_txt:
            texto = (f"⚠️ O valor mudou desde que a janela abriu: era R$ {visto}, agora é {GE._reais(d['total'])} "
                     "(nota nova, custo ou contagem mudou).\n\n") + texto
        return {'perguntas': [{'chave': 'fechar', 'titulo': "Fechar valor do estoque", 'texto': texto}],
                'assinatura': total_txt}
    ok, msg, total = database.fechar_valor_estoque(cid)
    if not ok:
        if 'já está com o valor fechado' in str(msg):
            raise ErroEstoque("Esta contagem já está com o valor fechado (em outra tela?). A janela foi atualizada.", 409)
        if 'não encontrada' in str(msg):
            raise ErroEstoque(MSG_SUMIU, 404)
        _falha(msg, "Não foi possível fechar o valor (nada foi gravado). Tente de novo; se continuar, veja o log.")
    info = d['contagem']
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: fechou o valor do estoque da contagem {cid} em {GE._reais(total)}.")
    return {'ok': True, 'mensagem': f"Valor do estoque fechado: {GE._reais(total)} (contagem {info['nome']} de "
                                    f"{_data_br(info['data'])})."}


def reabrir_valor(contagem_id, dados, usuario):
    cid = GE._id(contagem_id, "a contagem")
    dados = dados if isinstance(dados, dict) else {}
    _consultar(lambda cur: _cabecalho(cur, cid), f"reabrir {cid}")
    fechados = _fechados(MSG_BANCO)
    if cid not in fechados:
        raise ErroEstoque("Esta contagem não está com o valor fechado (já foi reaberta?). A janela foi atualizada.", 409)
    valor_txt = GE._reais(fechados[cid][0])
    if not GE._confirmou(dados, 'reabrir'):
        return {'perguntas': [{'chave': 'reabrir', 'titulo': "Reabrir valor",
                               'texto': f"Reabrir o valor desta contagem (hoje fechado em {valor_txt})?\n\n"
                                        "Ele será recalculado com os custos e quantidades ATUAIS e pode mudar.\n"
                                        "Se você já lançou esse valor em outro lugar, lembre de corrigir lá também."}]}
    if not database.reabrir_valor_estoque(cid):
        raise ErroEstoque("Não foi possível reabrir (veja o log). Tente de novo.", 500)
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: reabriu o valor do estoque da contagem {cid} (era {valor_txt}).")
    return {'ok': True, 'mensagem': "Valor do estoque reaberto."}


def informar_quantidade(contagem_id, dados, usuario):
    """Aviso 'não contado': lança a quantidade que havia na data da contagem (0 se tinha acabado)."""
    cid = GE._id(contagem_id, "a contagem")
    dados = dados if isinstance(dados, dict) else {}
    pid = GE._id(dados.get('produto_id'), "o produto")
    qtd = _ler_qtd(dados.get('qtd'))

    def ler(cur):
        _cabecalho(cur, cid)
        return _produto(cur, pid)
    prod = _consultar(ler, f"informar quantidade {cid}")
    _conferir_aberta(cid, "informar a quantidade")
    if not database.adicionar_item_contagem_existente(cid, pid, qtd):
        raise ErroEstoque("Não foi possível adicionar o item à contagem (veja o log). Tente de novo.", 500)
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: contagem {cid}: não contado {pid} informado com {GE._qtd(qtd)}.")
    return {'ok': True, 'mensagem': f"{prod['nome']}: {GE._qtd(qtd)} {prod['unidade']} adicionado à contagem."}


def custo_manual(dados, usuario):
    """Aviso 'sem custo': grava o custo manual do produto (o mesmo do Catálogo; vale enquanto não houver compra paga)."""
    dados = dados if isinstance(dados, dict) else {}
    pid = GE._id(dados.get('produto_id'), "o produto")
    custo = GE._decimal(dados.get('custo'), "Custo", permitir_zero=False)
    if custo >= Decimal('1000000'):
        raise ErroEstoque("O custo está grande demais. Confira o número.")
    prod = _consultar(lambda cur: _produto(cur, pid), f"custo manual {pid}")
    if not database.atualizar_custo_manual_produto(pid, custo):
        raise ErroEstoque("Não foi possível gravar o custo (veja o log). Tente de novo.", 500)
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: custo manual do produto {pid} = {custo} (aviso do valor do estoque).")
    return {'ok': True, 'mensagem': f"Custo de {prod['nome']} gravado: {GE._reais(custo)}."}


def valor_excel(contagem_id):
    cid = GE._id(contagem_id, "a contagem")
    d = _calcular(cid)
    info = d['contagem']
    data_br = _data_br(info['data'])
    total = GE._dec(d['total'])
    resumo = [['Contagem', f"{info['nome']} ({data_br})"],
              ['Situação do valor', "FECHADO" if d['fechado'] else "EM ABERTO (pode mudar)"],
              ['Método de custo', METODO],
              ['VALOR TOTAL DO ESTOQUE (R$)', total]]
    resumo += [[f"Categoria: {c}", GE._dec(v)] for c, v in d['por_categoria'].items()]
    itens = [[it.get('Categoria') or 'Geral', it['NomeProduto'], GE._dec(it['Quantidade']), it.get('Unidade') or 'UN',
              GE._dec(it['CustoUnitario']), GE._dec(it['ValorTotal']), it.get('OrigemCusto') or ''] for it in d['itens']]
    itens += [['', '', None, '', None, None, ''], ['TOTAL', '', None, '', None, total, '']]
    abas = [{'nome': 'Resumo', 'colunas': [('Item', 'texto', 34), ('Valor', 'reais', 60)], 'linhas': resumo, 'negrito': {3}},
            {'nome': 'Itens', 'colunas': [('Categoria', 'texto', 18), ('Produto', 'texto', 44), ('Quantidade', 'qtd', 12),
                                          ('UN', 'texto', 6), ('Custo Unitário (R$)', 'custo', 16), ('Valor (R$)', 'reais', 14),
                                          ('Origem do custo', 'texto', 60)],
             'linhas': itens, 'negrito': {len(itens) - 1}}]
    avisos = [[a['rotulo'], a['nome'], a['detalhe']] for a in _avisos_json(d['avisos'])]
    if avisos:
        abas.append({'nome': 'Avisos', 'colunas': [('Tipo', 'texto', 24), ('Produto', 'texto', 44), ('Detalhe', 'texto', 80)],
                     'linhas': avisos})
    nome = planilha_xlsx.nome_arquivo(f"Valor_Estoque_{info['nome']}_{data_br.replace('/', '-')}")
    return planilha_xlsx.gerar(abas), nome
