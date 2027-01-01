# ==============================================================================
# == gestao_consultas.py - [GESTÃO WEB] 🔎 Consultas (produto e nota fiscal)
# ==============================================================================
# A aba "🔎 Consultas" do programa do PC (gestao_estoque_main.py) no navegador: Gestão › 📦 Estoque › 🔎 Consultas
# (só gestor, mesmo login do app de compras). SÓ LEITURA: nada aqui muda o banco.
#
#   📦 Produto: histórico de preços: os 4 cartões (último preço pago, menor preço e média ponderada no período,
#      quanto foi comprado), a comparação por fornecedor (o mais barato primeiro) e o histórico de compras, em
#      CUSTO REAL (preço da nota + % de royalties da categoria), como o programa; 💾 Excel com as duas tabelas.
#   🧾 Nota Fiscal: itens da nota: a lista das notas (a busca acha o número, o fornecedor, o CNPJ ou um produto
#      que veio na nota), os itens, o 📊 resumo por categoria (com royalties) e o 📄 DANFE.
#
# As contas são as do programa: database.historico_compras_detalhado, resumo_precos_por_fornecedor,
# listar_notas_para_consulta, itens_da_nota e resumo_categorias_nota (as mesmas funções). Os textos dos cartões,
# da coluna "vs. mais barato", da participação de cada categoria e da linha do total também são os do programa.
# ==============================================================================
import logging
import re
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

import database
import gestao_estoque as GE
import planilha_xlsx
from gestao_estoque import ErroEstoque

logger = logging.getLogger(__name__)

MSG_BANCO = "Sem conexão com o banco de dados (ou ele não respondeu). Tente de novo em alguns segundos."
MSG_SEM_PRODUTO = "Produto não encontrado (pode ter sido apagado ou juntado com outro). Atualize a lista."
MSG_SEM_NOTA = "Nota não encontrada (pode ter sido excluída). Atualize a lista."

# (chave da tela, texto do programa, dias); None = todo o histórico
PERIODOS = [('90', 'Últimos 90 dias', 90), ('183', 'Últimos 6 meses', 183), ('365', 'Últimos 12 meses', 365),
            ('tudo', 'Todo o histórico', None)]
PERIODOS_NOTA = [('30', 'Últimos 30 dias', 30)] + PERIODOS
PERIODO_PRODUTO, PERIODO_NOTA = '365', 'tudo'
CARTOES = (('ultimo', 'Último preço pago'), ('menor', 'Menor preço no período'),
           ('media', 'Média ponderada no período'), ('comprado', 'Comprado no período'))

# os textos do danfe.py (a tela diz o motivo antes de abrir uma aba vazia)
DANFE_SEM_CHAVE = ("Esta nota está sem a chave de acesso no sistema (foi lançada à mão ou com um XML antigo): "
                   "não tenho o XML para montar o DANFE.")
DANFE_SEM_XML = ("O XML desta nota não está no servidor. Só as notas baixadas da SEFAZ pelo robô têm o XML guardado "
                 "(se ela foi importada de outra pasta, o DANFE sai pelo site da SEFAZ).")
DANFE_SEM_MODULO = "O gerador de DANFE não está instalado no servidor."


# ------------------------------------------------------------------------------
# Ajudantes (os formatos do programa: fmt_reais, fmt_qtd e dd/mm/aaaa)
# ------------------------------------------------------------------------------
def _reais(v):
    return GE._reais(v)


def _qtd(v):
    return GE._qtd(v)


def _dbr(d, vazio='?'):
    return d.strftime('%d/%m/%Y') if d else vazio


def _texto_busca(texto):
    """O texto que a busca do programa procura (sem acento, minúsculas), com cada palavra uma vez só: a busca
    procura cada palavra digitada DENTRO de uma palavra do texto, então repetir palavras não muda nada."""
    return ' '.join(dict.fromkeys(GE._sem_acento(texto).split()))


def _desde(periodo, opcoes, hoje=None):
    """Primeiro dia do período (hoje − dias) ou None (todo o histórico)."""
    achado = next((p for p in opcoes if p[0] == str(periodo)), None)
    if achado is None:
        raise ErroEstoque("Período inválido. Atualize a página.")
    hoje = GE._data(hoje) or date.today()
    return (hoje - timedelta(days=achado[2])) if achado[2] else None


def _periodos(opcoes):
    return [{'chave': k, 'rotulo': t} for k, t, _ in opcoes]


def _nome_de(p):
    return (p.NomeProduto or '').strip() or f"Produto {p.ProdutoID}"


def _unidade(p):
    return (p.UnidadeMedida or 'UN').strip() or 'UN'


def _nomes():
    """{ProdutoID: (nome na lista, unidade, ativo)}: o nome da lista do programa (dois ATIVOS com o mesmo nome levam
    o ID: 'Leite (ID: 5)')."""
    GE._colunas_novas()
    try:
        todos = database.listar_produtos_estoque(levantar_erro=True) or []
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] consultas: lista de produtos: {e}", exc_info=True)
        raise ErroEstoque(MSG_BANCO, 503)
    ativos = [p for p in todos if not GE._inativo(p)]
    repetidos = Counter(_nome_de(p) for p in ativos)
    nomes = {}
    for p in todos:
        ativo = not GE._inativo(p)
        nome = _nome_de(p)
        if ativo and repetidos[nome] > 1:
            nome = f"{nome} (ID: {p.ProdutoID})"
        nomes[int(p.ProdutoID)] = (nome, _unidade(p), ativo)
    return nomes


# ------------------------------------------------------------------------------
# 📦 Produto: histórico de preços
# ------------------------------------------------------------------------------
def produtos():
    """"1. Escolha o produto": os produtos ATIVOS (a busca é na tela: nome ou ID, como no programa)."""
    lista = [{'id': pid, 'nome': nome, 'un': un, 'chave': GE._sem_acento(nome)}
             for pid, (nome, un, ativo) in _nomes().items() if ativo]
    lista.sort(key=lambda x: x['nome'])          # o sorted() do programa (letra a letra)
    return {'produtos': lista, 'periodos': _periodos(PERIODOS), 'periodo': PERIODO_PRODUTO}


def _calcular_produto(produto_id, periodo, hoje):
    pid = GE._id(produto_id, "o produto")
    periodo = str(periodo or PERIODO_PRODUTO)
    desde = _desde(periodo, PERIODOS, hoje)
    info = _nomes().get(pid)
    if not info:
        raise ErroEstoque(MSG_SEM_PRODUTO, 404)
    try:
        # [F-29] custo real (nota + royalties), igual ao Catálogo e ao Valor do Estoque
        historico = database.historico_compras_detalhado(pid, levantar_erro=True, com_royalties=True) or []
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] consultas: histórico do produto {pid}: {e}", exc_info=True)
        raise ErroEstoque(MSG_BANCO, 503)
    nome, un, ativo = info
    no_periodo = [r for r in historico if not desde or (r['Data'] and r['Data'] >= desde)]
    return {'id': pid, 'nome': nome, 'un': un, 'ativo': ativo, 'periodo': periodo, 'desde': desde,
            'historico': historico, 'no_periodo': no_periodo,
            'resumo': database.resumo_precos_por_fornecedor(historico, desde)}


def produto(produto_id, periodo=None, hoje=None):
    """Os cartões, a comparação por fornecedor e o histórico de compras do produto (o mostrar_consulta_produto)."""
    c = _calcular_produto(produto_id, periodo, hoje)
    pid, un, historico, periodo_l = c['id'], c['un'], c['historico'], c['no_periodo']
    nome = c['nome'] if c['ativo'] else f"{c['nome']} (inativo)"
    roy = next((r.get('RoyaltiesPct') for r in historico if r.get('RoyaltiesPct')), None)
    pagos = [r for r in periodo_l if r['CustoUnitario'] > 0]

    cartoes = {}
    # [DEPURAÇÃO 2] último preço PAGO (bonificação de custo 0 mostrava "R$ 0,00")
    pagos_todos = [r for r in historico if r['CustoUnitario'] > 0]
    if pagos_todos:
        u = pagos_todos[0]
        cartoes['ultimo'] = (f"{_reais(u['CustoUnitario'])} /{un}", f"{u['Fornecedor'][:28]} · {_dbr(u['Data'])}")
    else:
        cartoes['ultimo'] = ("—", "nunca comprado por nota")
    if pagos:
        m = min(pagos, key=lambda r: r['CustoUnitario'])
        cartoes['menor'] = (f"{_reais(m['CustoUnitario'])} /{un}", f"{m['Fornecedor'][:28]} · {_dbr(m['Data'])}")
    else:
        cartoes['menor'] = ("—", "sem compras no período")
    qtd = sum((r['Quantidade'] for r in periodo_l), Decimal('0'))
    valor = sum((r['Total'] for r in periodo_l), Decimal('0'))
    cartoes['media'] = (f"{_reais(valor / qtd)} /{un}" if qtd > 0 else "—", f"{len(periodo_l)} compra(s)")
    cartoes['comprado'] = (f"{_qtd(qtd)} {un}", f"total pago {_reais(valor)}")

    fornecedores = []
    resumo = c['resumo']
    mais_barato = next((r['CustoMedio'] for r in resumo if r['CustoMedio'] > 0), None)
    for n, r in enumerate(resumo):
        if mais_barato and r['CustoMedio'] > 0:
            dif = (r['CustoMedio'] / mais_barato - 1) * 100
            comparacao = "⭐ mais barato" if n == 0 else f"+{dif:.0f}%".replace('.', ',')
        else:
            comparacao = "bonificação" if r['CustoMedio'] <= 0 else "—"
        fornecedores.append({
            'fornecedor': r['Fornecedor'], 'compras': r['Compras'], 'qtd': f"{_qtd(r['Quantidade'])} {un}",
            'media': _reais(r['CustoMedio']), 'menor': _reais(r['Menor']), 'maior': _reais(r['Maior']),
            'ultimo': _reais(r['Ultimo']), 'ultima': _dbr(r['UltimaData'], '—'), 'vs': comparacao,
            'mais_barato': bool(n == 0 and mais_barato)})

    menor = min((r['CustoUnitario'] for r in pagos), default=None)
    maior = max((r['CustoUnitario'] for r in pagos), default=None)
    linhas = []
    for r in periodo_l:
        tag = None
        if menor is not None and maior is not None and menor != maior:
            tag = 'menor' if r['CustoUnitario'] == menor else 'maior' if r['CustoUnitario'] == maior else None
        linhas.append({
            'item_id': r['ItemNotaID'], 'nota_id': r['NotaID'], 'data': _dbr(r['Data']), 'nf': str(r['NumeroNF'] or ''),
            'fornecedor': r['Fornecedor'], 'descricao': r['DescricaoXML'], 'embalagens': _qtd(r['Embalagens']),
            'custo_emb': _reais(r['CustoEmbalagem']), 'qtd': _qtd(r['Quantidade']), 'custo': _reais(r['CustoUnitario']),
            'total': _reais(r['Total']), 'tag': tag})

    return {'id': pid, 'nome': nome, 'un': un, 'ativo': c['ativo'], 'periodo': c['periodo'],
            'titulo': f"📦 {nome}  (ID {pid}, {un})",
            'royalties': f"custo real = preço da nota + {_qtd(roy)}% de royalties" if roy else None,
            'cartoes': [{'chave': k, 'titulo': t, 'valor': cartoes[k][0], 'detalhe': cartoes[k][1]} for k, t in CARTOES],
            'fornecedores': fornecedores, 'historico': linhas, 'compras': len(historico)}


def produto_excel(produto_id, periodo=None, hoje=None):
    """💾 Exportar Excel: as abas 'Por fornecedor' e 'Histórico' do programa (o histórico do período escolhido)."""
    c = _calcular_produto(produto_id, periodo, hoje)
    por_fornecedor = [[r['Fornecedor'], r['Compras'], r['Quantidade'], r['CustoMedio'], r['Menor'], r['Maior'],
                       r['Ultimo'], _dbr(r['UltimaData'], '')] for r in c['resumo']]
    historico = [[_dbr(r['Data'], ''), str(r['NumeroNF'] or ''), r['Fornecedor'], r['DescricaoXML'], r['Embalagens'],
                  r['CustoEmbalagem'], r['Quantidade'], r['CustoUnitario'], r['Total']] for r in c['no_periodo']]
    conteudo = planilha_xlsx.gerar([
        {'nome': 'Por fornecedor', 'linhas': por_fornecedor,
         'colunas': [('Fornecedor', 'texto', 34), ('Compras', 'int', 10), ('Qtd comprada', 'qtd', 14),
                     ('Custo médio/unid.', 'custo', 17), ('Menor', 'custo', 12), ('Maior', 'custo', 12),
                     ('Último', 'custo', 12), ('Última compra', 'texto', 14)]},
        {'nome': 'Histórico', 'linhas': historico,
         'colunas': [('Data', 'texto', 11), ('NF', 'texto', 10), ('Fornecedor', 'texto', 30),
                     ('Descrição na nota', 'texto', 44), ('Embalagens', 'qtd', 12), ('Custo embalagem', 'custo', 16),
                     ('Quantidade', 'qtd', 12), ('Custo/unid.', 'custo', 13), ('Total', 'reais', 13)]},
    ])
    return conteudo, planilha_xlsx.nome_arquivo(f"Historico_Precos_{c['nome']}")


# ------------------------------------------------------------------------------
# 🧾 Nota Fiscal: itens da nota
# ------------------------------------------------------------------------------
def notas(hoje=None):
    """A lista das notas (a mais nova primeiro) com o texto da busca; o período e a busca filtram na tela."""
    try:
        lista = database.listar_notas_para_consulta(levantar_erro=True) or []
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] consultas: lista de notas: {e}", exc_info=True)
        raise ErroEstoque(MSG_BANCO, 503)
    hoje = GE._data(hoje) or date.today()
    saida = []
    for n in lista:
        saida.append({
            'id': int(n['NotaID']), 'nf': str(n['NumeroNF'] or ''), 'data': GE._iso(n['Data']), 'data_br': _dbr(n['Data']),
            'fornecedor': n['Fornecedor'], 'itens': n['Itens'], 'valor': _reais(n['ValorNF'] or n['TotalItens']),
            'busca': _texto_busca(f"{n['NumeroNF']} {n['Fornecedor']} {n['CNPJ']} {n['TextoItens']}")})
    cortes = {k: ((hoje - timedelta(days=d)).isoformat() if d else None) for k, _, d in PERIODOS_NOTA}
    return {'notas': saida, 'periodos': _periodos(PERIODOS_NOTA), 'periodo': PERIODO_NOTA, 'cortes': cortes}


def _danfe(chave):
    """Se o DANFE sai (o XML da nota está no servidor) ou o motivo, antes de abrir a aba do PDF."""
    digitos = re.sub(r'\D', '', chave or '')
    if len(digitos) != 44:
        return {'ok': False, 'motivo': DANFE_SEM_CHAVE}
    try:
        import danfe
        achou = danfe.localizar_xml(digitos)
    except Exception as e:
        logger.warning(f"[ESTOQUE WEB] consultas: não consegui procurar o XML da nota para o DANFE ({e})")
        return {'ok': False, 'motivo': DANFE_SEM_MODULO}
    if not achou:
        return {'ok': False, 'motivo': DANFE_SEM_XML}
    return {'ok': True, 'chave': digitos}


def _nota_basica(nota_id):
    conn = GE._conexao()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT NF.NotaID, NF.NumeroNF, NF.DataEmissao, NF.ValorTotalNF, F.NomeFantasia, F.CNPJ
            FROM NotasFiscaisEntrada NF
            LEFT JOIN Fornecedores F ON NF.FornecedorID = F.FornecedorID
            WHERE NF.NotaID = ?
        """, nota_id)
        r = cur.fetchone()
        if not r or (r[5] or '').strip() == database.CNPJ_FORNECEDOR_INTERNO:
            raise ErroEstoque(MSG_SEM_NOTA, 404)
        chave = ''
        cur.execute("SELECT * FROM NotasFiscaisEntrada WHERE 1 = 0")        # [DANFE] a coluna é das versões novas
        if 'chaveacesso' in {d[0].lower() for d in (cur.description or [])}:
            cur.execute("SELECT ChaveAcesso FROM NotasFiscaisEntrada WHERE NotaID = ?", nota_id)
            k = cur.fetchone()
            chave = ((k[0] if k else '') or '').strip()
        return {'NotaID': r[0], 'NumeroNF': r[1] or '', 'Data': database._como_data(r[2]), 'ValorNF': GE._dec(r[3]),
                'Fornecedor': r[4] or '?', 'ChaveAcesso': chave}
    except ErroEstoque:
        raise
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] consultas: nota {nota_id}: {e}", exc_info=True)
        raise ErroEstoque(MSG_BANCO, 503)
    finally:
        conn.close()


def nota(nota_id):
    """Os itens da nota, o resumo por categoria e as partes da linha do total (o mostrar_itens_nota_consulta)."""
    nid = GE._id(nota_id, "a nota")
    n = _nota_basica(nid)
    try:
        itens = database.itens_da_nota(nid, levantar_erro=True) or []
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] consultas: itens da nota {nid}: {e}", exc_info=True)
        raise ErroEstoque(MSG_BANCO, 503)
    try:
        percentuais = database.custos_adicionais_categorias() if hasattr(database, 'custos_adicionais_categorias') else {}
    except Exception as e:
        logger.warning(f"[ESTOQUE WEB] consultas: royalties das categorias não lidos: {e}")
        percentuais = {}
    resumo = database.resumo_categorias_nota(itens, percentuais)

    maior = max((r['Percentual'] for r in resumo), default=Decimal('0'))
    categorias = []
    for r in resumo:
        blocos = int((r['Percentual'] / maior * 20).to_integral_value(rounding=ROUND_HALF_UP)) if maior > 0 else 0
        categorias.append({
            'categoria': r['Categoria'], 'itens': r['Itens'], 'valor': _reais(r['Valor']),
            'pct': f"{r['Percentual']:.1f}%".replace('.', ','),
            'blocos': max(0, min(20, max(blocos, 1 if r['Valor'] > 0 else 0))),
            'royalties': (f"{_reais(r['ValorComRoyalties'])} (+{_qtd(r['RoyaltyPct'])}%)" if r['RoyaltyPct'] else ""),
            'filtro': f"Mostrando só {r['Categoria']}: {r['Itens']} item(ns), {_reais(r['Valor'])}"})

    total = sum((it['Total'] for it in itens), Decimal('0'))
    com_roy = sum((r['ValorComRoyalties'] for r in resumo), Decimal('0'))
    tem_roy = any(r['RoyaltyPct'] for r in resumo)
    valor_nf = None
    if n['ValorNF'] and abs(n['ValorNF'] - total) >= Decimal('0.05'):
        valor_nf = (f"Valor da nota: {_reais(n['ValorNF'])} (a diferença são itens ignorados, como comodato, "
                    "ou itens não salvos)")
    return {
        'id': nid, 'nf': str(n['NumeroNF']), 'fornecedor': n['Fornecedor'], 'data_br': _dbr(n['Data']),
        'titulo': f"🧾 NF {n['NumeroNF']} — {n['Fornecedor']} — {_dbr(n['Data'])} — {len(itens)} item(ns)",
        'itens': [{'item_id': it['ItemNotaID'], 'produto_id': it['ProdutoID'], 'produto': it['NomeProduto'],
                   'descricao': it['DescricaoXML'], 'embalagens': _qtd(it['Embalagens']), 'fator': _qtd(it['Fator']),
                   'custo_emb': _reais(it['CustoEmbalagem']), 'qtd': _qtd(it['Quantidade']), 'un': it['Unidade'],
                   'custo': _reais(it['CustoUnitario']), 'total': _reais(it['Total']), 'categoria': it['Categoria'],
                   'busca': GE._sem_acento(f"{it['NomeProduto']} {it['DescricaoXML']}")} for it in itens],
        'categorias': categorias, 'com_royalties': tem_roy,
        'total': f"Total dos itens: {_reais(total)}",
        'total_royalties': f"Custo real com royalties: {_reais(com_roy)}" if tem_roy else None,
        'valor_nf': valor_nf,
        'danfe': _danfe(n['ChaveAcesso'])}
