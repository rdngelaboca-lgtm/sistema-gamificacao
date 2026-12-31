# ==============================================================================
# == gestao_estoque.py - [GESTÃO WEB] 📦 Estoque: Catálogo e Fornecedores =======
# ==============================================================================
# As abas "1. Catálogo Mestre" e "2. Fornecedores" do programa do PC (gestao_estoque_main.py) no
# navegador (Gestão › 📦 Estoque, só gestor, mesmo login do app de compras).
#
# As REGRAS e as GRAVAÇÕES são as mesmas do programa: este arquivo chama as funções do database.py que o
# programa usa (criar/editar/excluir produto, inativar, editar vários, renomear, juntar duplicados,
# categorias e % de royalties, gráfico, fornecedores). Aqui ficam só a leitura do que vem da página, as
# conferências que o programa fazia na tela (campos obrigatórios, números, "tem certeza?") e o registro de
# quem fez cada coisa no log.
#
# O que a Web faz a mais que o programa (para não estragar dados sem querer):
#   - avisa antes de criar/renomear um produto com o nome de OUTRO produto (vira duplicado);
#   - fornecedor com notas ou produtos vinculados não é apagado (as notas ficariam sem fornecedor);
#   - o fornecedor interno (CNPJ 00000000000000, o do custo manual) não muda de CNPJ nem é apagado;
#   - avisa quando o CNPJ/CPF tem os dígitos verificadores errados (a nota do fornecedor não seria reconhecida).
# ==============================================================================
import json
import logging
import os
import re
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import database
from texto_produto import sugerir_nome_limpo

logger = logging.getLogger(__name__)

PASTA = os.path.dirname(os.path.abspath(__file__))
ARQUIVO_SABORES_BUFFET = os.path.join(PASTA, 'config_sabores_buffet.json')

# Os mesmos filtros "Mostrar" do Catálogo do programa do PC (FILTROS_CATALOGO)
FILTROS = [
    ('todos', 'Todos os produtos'),
    ('minimo_zero', 'Estoque mínimo zerado'),
    ('sem_compra_90', 'Sem compra há mais de 90 dias'),
    ('nunca_comprado', 'Nunca comprado por nota'),
    ('sem_custo', 'Sem custo (vale R$ 0 no estoque)'),
    ('custo_manual', 'Com custo manual'),
    ('inativos', '💤 Inativos (não trabalho mais)'),
]
MAX_NOME = 200
MAX_UNIDADE = 10
MAX_CATEGORIA = 100
MAX_FORNECEDOR = 150
MAX_IDS = 5000


class ErroEstoque(Exception):
    def __init__(self, mensagem, status=400):
        super().__init__(mensagem)
        self.status = status


# ------------------------------------------------------------------------------
# Ajudantes
# ------------------------------------------------------------------------------
def _quem(usuario):
    return (usuario or {}).get('nome') or '?'


def _sem_acento(texto):
    t = unicodedata.normalize('NFKD', str(texto or ''))
    return ''.join(c for c in t if not unicodedata.combining(c)).lower()


def _so_digitos(texto):
    return re.sub(r'\D', '', str(texto or ''))


def _texto(valor, maximo, nome):
    t = ' '.join(str(valor if valor is not None else '').split())
    if len(t) > maximo:
        raise ErroEstoque(f"{nome}: muito comprido (no máximo {maximo} letras).")
    return t


def _decimal(texto, nome_campo, permitir_zero=True):
    """O para_decimal do programa do PC: aceita 10 / 10,5 / 10.5 / R$ 1.234,56 / 1,234.56."""
    bruto = str(texto if texto is not None else '').replace('R$', '').replace(' ', '').strip()
    if not bruto:
        raise ErroEstoque(f"O campo '{nome_campo}' está vazio.")
    if ',' in bruto and '.' in bruto:
        if bruto.rfind(',') > bruto.rfind('.'):
            bruto = bruto.replace('.', '').replace(',', '.')
        else:
            bruto = bruto.replace(',', '')
    else:
        bruto = bruto.replace(',', '.')
    try:
        valor = Decimal(bruto)
    except InvalidOperation:
        raise ErroEstoque(f"O campo '{nome_campo}' deve ser um número (ex: 15,50).")
    if not valor.is_finite():
        raise ErroEstoque(f"O campo '{nome_campo}' deve ser um número (ex: 15,50).")
    if valor < 0:
        raise ErroEstoque(f"O campo '{nome_campo}' não pode ser negativo.")
    if valor == 0 and not permitir_zero:
        raise ErroEstoque(f"O campo '{nome_campo}' deve ser maior que zero.")
    if valor >= Decimal('1000000000'):
        raise ErroEstoque(f"O campo '{nome_campo}' está grande demais. Confira o número.")
    return valor


def _id(valor, nome="o produto"):
    try:
        n = int(valor)
    except (TypeError, ValueError):
        raise ErroEstoque(f"Identificação inválida para {nome}. Atualize a página.")
    if n <= 0:
        raise ErroEstoque(f"Identificação inválida para {nome}. Atualize a página.")
    return n


def _ids(lista, nome="os produtos", minimo=1):
    if not isinstance(lista, list):
        raise ErroEstoque(f"Lista inválida para {nome}. Atualize a página.")
    ids = []
    for v in lista:
        n = _id(v, nome)
        if n not in ids:
            ids.append(n)
    if len(ids) < minimo:
        raise ErroEstoque("Marque os produtos na lista." if minimo == 1 else f"Marque pelo menos {minimo} produtos.")
    if len(ids) > MAX_IDS:
        raise ErroEstoque(f"São produtos demais de uma vez (no máximo {MAX_IDS}).")
    return ids


def _dec(v):
    try:
        return Decimal(str(v)) if v is not None else Decimal('0')
    except (InvalidOperation, ValueError):
        return Decimal('0')


def _num(v, casas=4):
    """Decimal/float do banco -> número para a página (None continua None)."""
    if v is None:
        return None
    try:
        return round(float(v), casas)
    except (TypeError, ValueError):
        return None


def _data(v):
    if v is None or v == '':
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return datetime.strptime(str(v).strip()[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


def _iso(v):
    d = _data(v)
    return d.isoformat() if d else None


def _reais(valor):
    v = _dec(valor).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return "R$ " + f"{v:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')


def _qtd(valor):
    """3.500 -> '3,5' (o fmt_qtd do programa)."""
    texto = f"{_dec(valor):.3f}".rstrip('0').rstrip('.')
    return texto.replace('.', ',') if texto else '0'


def _amigavel(msg, padrao):
    """As funções do database.py às vezes devolvem o erro cru do banco ('Erro ao gravar: [ODBC...]'): esse texto vai só
    para o log; a tela recebe uma frase clara."""
    msg = str(msg or '')
    if not msg or msg.startswith(('Erro ao', 'Erro de banco')) or 'ODBC' in msg or 'SQL Server' in msg:
        logger.error(f"[ESTOQUE WEB] {padrao} | {msg}")
        return padrao
    return msg


def _confirmou(dados, chave):
    return chave in (dados.get('confirmar') or [])


def _conexao():
    conn = database.get_db_connection()
    if not conn:
        raise ErroEstoque("Sem conexão com o banco de dados. Tente de novo em alguns segundos.", 503)
    return conn


def _colunas_novas():
    """Ativo/InativadoEm (produto inativo) e as outras colunas que o programa do PC cria na 1ª vez."""
    try:
        database._garantir_colunas_estoque()
    except Exception as e:
        logger.warning(f"[ESTOQUE WEB] colunas novas do estoque não conferidas agora: {e}")


def _inativo(p):
    ativo = getattr(p, 'Ativo', None)
    return ativo is not None and not ativo


def _produto_basico(cur, produto_id):
    """(ID, Nome, Unidade, EstoqueMinimo, Categoria) ou erro 409 se não existe mais."""
    cur.execute("SELECT ProdutoID, NomeProduto, UnidadeMedida, EstoqueMinimo, Categoria FROM ProdutosEstoque WHERE ProdutoID = ?",
                (int(produto_id),))
    r = cur.fetchone()
    if not r:
        raise ErroEstoque("Produto não encontrado (pode ter sido apagado ou juntado com outro). Atualize a página.", 409)
    return r


def _categorias():
    try:
        return database.listar_categorias_produto(levantar_erro=True) or []
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] categorias: {e}")
        raise ErroEstoque("Sem conexão com o banco de dados. Tente de novo em alguns segundos.", 503)


def _chave_categoria(nome):
    """Para comparar nomes de categoria: sem acento, sem maiúsculas e com os espaços arrumados."""
    return ' '.join(_sem_acento(nome).split())


def _categoria_existente(nome, lista=None):
    """O nome EXATO como está no banco (a tela pode mandar com espaços a mais ou a menos); None se não existe.
    Igual primeiro; senão, igual só nos espaços (ex: 'Material de  Limpeza' gravado com 2 espaços)."""
    lista = _categorias() if lista is None else lista
    nome = str(nome if nome is not None else '')
    if nome in lista:
        return nome
    achadas = [c for c in lista if ' '.join(str(c).split()) == ' '.join(nome.split())]
    return achadas[0] if len(achadas) == 1 else None


def _categoria_valida(nome):
    if not str(nome or '').strip():
        raise ErroEstoque("Escolha a categoria.")
    achada = _categoria_existente(nome)
    if achada is None:
        raise ErroEstoque(f"A categoria '{' '.join(str(nome).split())}' não existe mais. Atualize a página.", 409)
    return achada


def _tem_compra_paga(produto_id):
    """Comprado por nota com preço (não só bonificação): o custo vem das notas e não é digitado no Catálogo."""
    return bool(database.ultimos_precos_pagos([int(produto_id)]).get(int(produto_id)))


def _situacoes(minimo, r, hoje):
    """O situacao_produto do programa do PC (coluna 'Situação' e o filtro 'Mostrar')."""
    sit = []
    if r.get('CustoAtual') is None or r.get('CustoAtual') <= 0:
        sit.append('sem_custo')
    elif not r.get('TemNota'):
        sit.append('custo_manual')
    if not r.get('TemNota'):
        sit.append('nunca_comprado')
    elif r.get('UltimaCompra') and (hoje - r['UltimaCompra']).days > 90:
        sit.append('sem_compra_90')
    try:
        if Decimal(str(minimo if minimo is not None else 0)) <= 0:
            sit.append('minimo_zero')
    except (InvalidOperation, ValueError):
        sit.append('minimo_zero')
    return sit


# ------------------------------------------------------------------------------
# Catálogo
# ------------------------------------------------------------------------------
def catalogo(hoje=None):
    """Tudo o que a aba Catálogo mostra: produtos (com custo, compras, contagem e situação) e categorias."""
    hoje = _data(hoje) or date.today()
    _colunas_novas()
    try:
        produtos = database.listar_produtos_estoque(levantar_erro=True) or []
        resumo = database.resumo_catalogo(levantar_erro=True) or {}
        pcts = database.custos_adicionais_categorias()
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] catálogo: {e}", exc_info=True)
        raise ErroEstoque("Não consegui ler o catálogo no banco de dados. Tente de novo em alguns segundos.", 503)
    categorias = _categorias() or ['Geral']
    lista = []
    for p in produtos:
        r = resumo.get(p.ProdutoID, {})
        cont = None
        if r.get('UltContagemData') and r.get('UltContagemQtd') is not None:
            cont = {'data': _iso(r['UltContagemData']), 'qtd': _num(r['UltContagemQtd'], 3), 'varias': int(r.get('UltContagemVarias') or 0)}
        barato = None
        if r.get('MaisBaratoFornecedor') and (r.get('QtdFornecedores') or 0) > 1:
            barato = {'fornecedor': r['MaisBaratoFornecedor'], 'custo': _num(r.get('MaisBaratoCusto'))}
        lista.append({
            'id': p.ProdutoID, 'nome': p.NomeProduto or '', 'unidade': (p.UnidadeMedida or 'UN').strip() or 'UN',
            'categoria': getattr(p, 'Categoria', None) or 'Geral', 'minimo': _num(p.EstoqueMinimo, 3),
            'ativo': not _inativo(p), 'inativado_em': _iso(getattr(p, 'InativadoEm', None)),
            'custo': _num(r.get('CustoAtual')) if r.get('CustoAtual') else None, 'origem': r.get('OrigemCusto'),
            'tem_nota': bool(r.get('TemNota')), 'ultima_compra': _iso(r.get('UltimaCompra')),
            'fornecedor_ultimo': r.get('FornecedorUltimo'), 'barato': barato,
            'contagem': cont, 'situacoes': _situacoes(p.EstoqueMinimo, r, hoje),
        })
    return {'produtos': lista, 'categorias': categorias,
            'custos_adicionais': {k: _num(v) for k, v in pcts.items()},
            'filtros': [{'chave': k, 'rotulo': t} for k, t in FILTROS]}


def produto(produto_id):
    """Ficha do produto para editar: campos, custo (editável ou das notas), fornecedores vinculados e histórico."""
    produto_id = _id(produto_id)
    _colunas_novas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        r = _produto_basico(cur, produto_id)
        cur.execute("SELECT * FROM ProdutosEstoque WHERE ProdutoID = ?", (produto_id,))
        completo = cur.fetchone()
        cur.execute("""
            SELECT PF.ProdutoFornecedorID, F.NomeFantasia, F.CNPJ, PF.DescricaoXML, PF.EAN, PF.FatorConversao
            FROM ProdutosFornecedor PF LEFT JOIN Fornecedores F ON PF.FornecedorID = F.FornecedorID
            WHERE PF.ProdutoID = ?
        """, (produto_id,))
        vinculos = {v[0]: {'fornecedor': (v[1] or '(fornecedor apagado)').strip(), 'interno': database.e_fornecedor_interno(v[2]),
                           'descricao': (v[3] or '').strip(), 'ean': database.ean_valido(v[4]),
                           'fator': _num(v[5] if v[5] is not None and _dec(v[5]) > 0 else 1, 3),
                           'compras': 0, 'ultima': None, 'custo_un': None, '_ordem': None}
                    for v in cur.fetchall()}
        cur.execute("""
            SELECT INI.ProdutoFornecedorID, NF.DataEmissao, NF.NotaID, INI.ItemNotaID, INI.PrecoCustoUnitario
            FROM ItensNotaFiscalEntrada INI
            JOIN NotasFiscaisEntrada NF ON INI.NotaID = NF.NotaID
            JOIN ProdutosFornecedor PF ON INI.ProdutoFornecedorID = PF.ProdutoFornecedorID
            WHERE PF.ProdutoID = ? AND INI.Quantidade > 0
        """, (produto_id,))
        for pf, dt, nota_id, item_id, custo in cur.fetchall():
            v = vinculos.get(pf)
            if not v:
                continue
            v['compras'] += 1
            ordem = (_data(dt) or date.min, nota_id or 0, item_id or 0)
            if v['_ordem'] is None or ordem > v['_ordem']:
                v['_ordem'], v['ultima'], v['custo_un'] = ordem, _iso(dt), _num(custo)
        cur.execute("SELECT COUNT(DISTINCT ContagemID) FROM ItensContagemEstoque WHERE ProdutoID = ?", (produto_id,))
        contagens = int(cur.fetchone()[0] or 0)
    finally:
        conn.close()
    lista_v = []
    for v in sorted(vinculos.values(), key=lambda x: (x['interno'], x['_ordem'] is None, x['fornecedor'].upper())):
        v.pop('_ordem', None)
        lista_v.append(v)
    compras = sum(v['compras'] for v in lista_v if not v['interno'])
    try:
        paga = _tem_compra_paga(produto_id)
        if paga:
            info = database.custos_atuais().get(produto_id) or {}
            custo = {'editavel': False, 'valor': _num(info.get('custo')), 'rotulo': 'Custo atual (das notas)',
                     'info': f"{info.get('origem') or 'Das notas fiscais'}. Este é o custo usado no Valor do Estoque. "
                             "Para corrigir, ajuste a nota ou o vínculo (Qtd/Cx)."}
        else:
            valor = database.buscar_ultimo_custo_por_produto(produto_id)
            custo = {'editavel': True, 'valor': _num(valor), 'rotulo': 'Custo manual (R$)',
                     'info': ("Só recebido em BONIFICAÇÃO (custo 0): informe aqui o custo para o Valor do Estoque."
                              if compras else "Produto nunca comprado por nota: este custo manual é o usado no Valor do Estoque.")}
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] custo do produto {produto_id}: {e}", exc_info=True)
        raise ErroEstoque("Não consegui ler o custo do produto. Tente de novo em alguns segundos.", 503)
    return {'id': r[0], 'nome': r[1] or '', 'unidade': (r[2] or 'UN').strip() or 'UN', 'minimo': _num(r[3], 3),
            'categoria': r[4] or 'Geral', 'ativo': not _inativo(completo),
            'inativado_em': _iso(getattr(completo, 'InativadoEm', None)), 'custo': custo, 'vinculos': lista_v,
            'historico': {'compras': compras, 'contagens': contagens}}


def _parecidos(nome, menos_id=None):
    """Outros produtos com o mesmo nome (sem acento, sem maiúsculas, sem espaços repetidos): [(id, nome, inativo)]."""
    alvo = ' '.join(_sem_acento(nome).split())
    achados = []
    for p in database.listar_produtos_estoque(levantar_erro=True) or []:
        if p.ProdutoID != menos_id and ' '.join(_sem_acento(p.NomeProduto).split()) == alvo:
            achados.append((p.ProdutoID, p.NomeProduto or '', _inativo(p)))
    return achados


def salvar_produto(produto_id, dados, usuario):
    """Cria (produto_id None) ou atualiza um produto, como o 'Salvar Novo' / 'Atualizar Produto' do programa."""
    dados = dados or {}
    nome = _texto(dados.get('nome'), MAX_NOME, "Nome do produto")
    unidade = _texto(dados.get('unidade'), MAX_UNIDADE, "Unidade").upper()
    if not nome or not unidade:
        raise ErroEstoque("Nome e Unidade são obrigatórios.")
    categoria_pedida = str(dados.get('categoria') or 'Geral')
    minimo = _decimal(dados.get('minimo') if str(dados.get('minimo') or '').strip() else '0', "Estoque mínimo")
    custo_texto = str(dados.get('custo') if dados.get('custo') is not None else '').strip()
    custo = _decimal(custo_texto, "Custo") if custo_texto else Decimal('0.00')
    _colunas_novas()
    nome_antes = categoria_antes = None
    if produto_id is not None:
        produto_id = _id(produto_id)
        conn = _conexao()
        try:
            atual = _produto_basico(conn.cursor(), produto_id)
            nome_antes, categoria_antes = atual[1] or '', atual[4] or 'Geral'
        finally:
            conn.close()
    # a categoria tem de existir; só a que o produto JÁ tem passa mesmo se ela não está mais na lista (como no programa)
    if categoria_antes is not None and ' '.join(categoria_pedida.split()) == ' '.join(categoria_antes.split()):
        categoria = categoria_antes
    else:
        categoria = _categoria_valida(categoria_pedida)
    mudou_nome = nome_antes is None or ' '.join(_sem_acento(nome_antes).split()) != ' '.join(_sem_acento(nome).split())
    try:
        parecidos = _parecidos(nome, produto_id) if mudou_nome else []
    except ErroEstoque:
        raise
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] conferir nome repetido: {e}")
        raise ErroEstoque("Sem conexão com o banco de dados. Tente de novo em alguns segundos.", 503)

    if produto_id is None:
        # [PRODUTO INATIVO] já existe com esse nome, só que inativo: reativar em vez de criar outro igual
        inativo = next((p for p in parecidos if p[2]), None)
        if inativo and dados.get('inativo') not in ('reativar', 'criar'):
            return {'inativo_igual': {'id': inativo[0], 'nome': inativo[1]}}
        if inativo and dados.get('inativo') == 'reativar':
            try:
                database.definir_produtos_ativos([inativo[0]], True)
            except Exception as e:
                logger.error(f"[ESTOQUE WEB] reativar {inativo[0]}: {e}", exc_info=True)
                raise ErroEstoque("Não foi possível reativar (veja o log). Tente de novo.", 500)
            logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: reativou o produto {inativo[0]} ({inativo[1]}) ao cadastrar '{nome}'.")
            return {'ok': True, 'id': inativo[0], 'reativado': True, 'mensagem': f"'{inativo[1]}' reativado."}
        parecidos = [p for p in parecidos if not p[2]]          # o inativo já foi perguntado acima
    if parecidos and not _confirmou(dados, 'nome_repetido'):
        outro = parecidos[0]
        return {'perguntas': [{'chave': 'nome_repetido', 'titulo': "Nome repetido",
                               'texto': f"Já existe o produto '{outro[1]}' (ID {outro[0]}{', 💤 inativo' if outro[2] else ''}) "
                                        "com esse nome.\n\nDois produtos com o mesmo nome confundem a contagem e as compras. "
                                        "Se é o mesmo produto, use o que já existe (ou junte os dois em '🔗 Juntar').\n\n"
                                        "Salvar assim mesmo?"}]}

    if produto_id is None:
        novo_id = database.criar_produto_manual_com_custo(nome, unidade, minimo, categoria, custo)
        if not novo_id:
            raise ErroEstoque("Não consegui criar o produto no banco de dados (veja o log). Tente de novo.", 500)
        novo_id = int(novo_id)
        logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: criou o produto {novo_id} '{nome}' ({unidade}, {categoria}, mín. {minimo}"
                    + (f", custo inicial {custo}" if custo > 0 else "") + ").")
        return {'ok': True, 'id': novo_id,
                'mensagem': f"Produto '{nome}' criado." + (" Custo inicial salvo." if custo > 0 else "")}

    try:
        database.atualizar_produto_estoque(produto_id, nome, unidade, minimo, categoria)
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] atualizar produto {produto_id}: {e}", exc_info=True)
        raise ErroEstoque("Não consegui salvar o produto no banco de dados (veja o log). Tente de novo.", 500)
    aviso = ''
    mudou_custo = False
    # Só grava o custo manual se o produto NÃO tem compra paga por nota e se o valor mudou de verdade
    # (gravar sem mudar criava uma "nota manual" com a data de hoje no programa antigo).
    if custo_texto and not _tem_compra_paga(produto_id):
        antigo = database.buscar_ultimo_custo_por_produto(produto_id)
        if _dec(antigo) != custo:
            if database.atualizar_custo_manual_produto(produto_id, custo):
                mudou_custo = True
            else:
                aviso = " Atenção: o CUSTO não pôde ser gravado (veja o log)."
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: atualizou o produto {produto_id} '{nome}' ({unidade}, {categoria}, mín. {minimo}"
                + (f", custo manual {custo}" if mudou_custo else "") + ").")
    return {'ok': True, 'id': produto_id, 'aviso': bool(aviso),
            'mensagem': ("Produto e custo atualizados." if mudou_custo else "Produto atualizado.") + aviso}


def excluir_produto(produto_id, usuario):
    produto_id = _id(produto_id)
    conn = _conexao()
    try:
        r = _produto_basico(conn.cursor(), produto_id)
    finally:
        conn.close()
    try:
        database.excluir_produto_estoque(produto_id)
    except database.ProdutoComHistorico as e:
        texto = (str(e).replace("selecione os dois no Catálogo (Ctrl + clique) e use", "marque os dois na lista do Catálogo e use")
                 .replace("'🔗 Juntar produtos duplicados'", "'🔗 Juntar'"))
        raise ErroEstoque(texto, 409)
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] excluir produto {produto_id}: {e}", exc_info=True)
        raise ErroEstoque("Não foi possível excluir o produto. Confira se ele está em notas fiscais ou contagens.", 500)
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: excluiu o produto {produto_id} '{r[1]}'.")
    return {'ok': True, 'mensagem': f"Produto '{r[1]}' excluído."}


def definir_ativos(dados, usuario):
    """💤 Inativar (ativo False) ou ✅ Reativar (True) vários produtos."""
    dados = dados or {}
    ids = _ids(dados.get('ids'))
    ativo = bool(dados.get('ativo'))
    try:
        n = database.definir_produtos_ativos(ids, ativo)
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] {'reativar' if ativo else 'inativar'} {ids[:20]}: {e}", exc_info=True)
        raise ErroEstoque(f"Não foi possível {'reativar' if ativo else 'inativar'} (veja o log). Tente de novo.", 500)
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: {n} produto(s) {'reativado(s)' if ativo else 'inativado(s)'} {ids[:50]}.")
    return {'ok': True, 'mudaram': n,
            'mensagem': f"{n} produto(s) {'reativado(s)' if ativo else 'inativado(s)'}."
                        + ("" if ativo else " Para ver: Mostrar › 💤 Inativos.")}


def editar_em_massa(dados, usuario):
    """Categoria, unidade e/ou estoque mínimo de VÁRIOS produtos de uma vez (o que não vier fica como está)."""
    dados = dados or {}
    ids = _ids(dados.get('ids'))
    categoria = unidade = minimo = None
    if dados.get('mudar_categoria'):
        categoria = _categoria_valida(dados.get('categoria'))
    if dados.get('mudar_unidade'):
        unidade = _texto(dados.get('unidade'), MAX_UNIDADE, "Unidade").upper()
        if not unidade:
            raise ErroEstoque("Digite a unidade (ex: UN, KG).")
    if dados.get('mudar_minimo'):
        if not str(dados.get('minimo') or '').strip():
            raise ErroEstoque("Digite o estoque mínimo (ou desmarque a opção).")
        minimo = _decimal(dados.get('minimo'), "Estoque mínimo")
    if categoria is None and unidade is None and minimo is None:
        raise ErroEstoque("Marque pelo menos um campo para mudar.")
    if unidade is not None and not _confirmou(dados, 'unidade'):
        return {'perguntas': [{'chave': 'unidade', 'titulo': "Mudar a unidade",
                               'texto': "Atenção: a unidade é a forma como você CONTA o produto. Se mudar de UN para KG, "
                                        "confira também o Qtd/Cx dos vínculos (fornecedores) desses produtos.\n\nContinuar?"}]}
    ok, msg = database.atualizar_produtos_em_massa(ids, categoria=categoria, unidade=unidade, estoque_min=minimo)
    if not ok:
        raise ErroEstoque(_amigavel(msg, "Não consegui gravar no banco de dados (veja o log). Tente de novo."), 500)
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: edição em massa de {len(ids)} produto(s) {ids[:50]} -> "
                f"categoria={categoria} unidade={unidade} mínimo={minimo}.")
    return {'ok': True, 'mensagem': msg}


def sugerir_nomes(dados):
    """Nomes limpos sugeridos (o mesmo sugerir_nome_limpo do programa) para os produtos pedidos."""
    ids = set(_ids((dados or {}).get('ids')))
    sugestoes = []
    for p in database.listar_produtos_estoque(levantar_erro=True) or []:
        if p.ProdutoID not in ids:
            continue
        novo = sugerir_nome_limpo(p.NomeProduto)
        if novo and novo != (p.NomeProduto or '').strip():
            sugestoes.append({'id': p.ProdutoID, 'atual': p.NomeProduto or '', 'novo': novo})
    return {'sugestoes': sugestoes}


def renomear(dados, usuario):
    lista = (dados or {}).get('nomes')
    if not isinstance(lista, list) or not lista:
        raise ErroEstoque("Nenhum nome marcado.")
    if len(lista) > MAX_IDS:
        raise ErroEstoque(f"São nomes demais de uma vez (no máximo {MAX_IDS}).")
    existem = {p.ProdutoID for p in database.listar_produtos_estoque(levantar_erro=True) or []}
    pares, erros = [], []
    for item in lista:
        item = item if isinstance(item, dict) else {}
        pid = _id(item.get('id'))
        nome = _texto(item.get('nome'), MAX_NOME, "Nome do produto")
        if pid not in existem:
            erros.append(f"ID {pid}: o produto não existe mais (atualize a página)")
            continue
        pares.append((pid, nome))
    ok_n, erros_banco = database.renomear_produtos(pares) if pares else (0, [])
    erros += [_amigavel(e, "Não consegui gravar no banco de dados (veja o log).") for e in erros_banco]
    if ok_n:
        logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: renomeou {ok_n} produto(s) ({[p for p, _ in pares][:50]}).")
    return {'ok': True, 'renomeados': ok_n, 'erros': erros[:30],
            'mensagem': f"{ok_n} produto(s) renomeado(s)." + (f" {len(erros)} não mudaram." if erros else "")}


def _contar_uso(ids):
    """{ProdutoID: (compras por nota, vínculos)} para os produtos pedidos."""
    if not ids:
        return {}
    conn = _conexao()
    try:
        cur = conn.cursor()
        marcas = ", ".join("?" for _ in ids)
        cur.execute(f"SELECT ProdutoID, COUNT(*) FROM ProdutosFornecedor WHERE ProdutoID IN ({marcas}) GROUP BY ProdutoID", tuple(ids))
        vinculos = {r[0]: int(r[1] or 0) for r in cur.fetchall()}
        cur.execute(f"""SELECT PF.ProdutoID, COUNT(*) FROM ItensNotaFiscalEntrada INI
                        JOIN ProdutosFornecedor PF ON INI.ProdutoFornecedorID = PF.ProdutoFornecedorID
                        WHERE PF.ProdutoID IN ({marcas}) AND INI.Quantidade > 0 GROUP BY PF.ProdutoID""", tuple(ids))
        compras = {r[0]: int(r[1] or 0) for r in cur.fetchall()}
    finally:
        conn.close()
    return {i: (compras.get(i, 0), vinculos.get(i, 0)) for i in ids}


def duplicados(dados):
    """
    Grupos de produtos que parecem ser o MESMO. Com 2+ produtos marcados na lista, um grupo só com eles;
    sem marcados, o sistema procura (mesmo nome ou mesmo EAN), como o programa do PC.
    """
    dados = dados or {}
    try:
        inativos = database.ids_produtos_inativos()
    except Exception:
        inativos = set()
    if dados.get('ids'):
        ids = _ids(dados.get('ids'), minimo=2)
        produtos = {p.ProdutoID: p for p in database.listar_produtos_estoque(levantar_erro=True) or []}
        faltam = [i for i in ids if i not in produtos]
        if faltam:
            raise ErroEstoque("Algum produto marcado não existe mais. Atualize a página.", 409)
        uso = _contar_uso(ids)
        lista = [{'ProdutoID': i, 'NomeProduto': produtos[i].NomeProduto or '', 'UnidadeMedida': (produtos[i].UnidadeMedida or 'UN').strip() or 'UN',
                  'Categoria': getattr(produtos[i], 'Categoria', None) or 'Geral', 'Compras': uso[i][0], 'Vinculos': uso[i][1]}
                 for i in sorted(ids)]
        manter = max(lista, key=lambda p: (p['Compras'], p['Vinculos'], -p['ProdutoID']))
        grupos = [{'Grupo': 1, 'Motivo': 'marcados por você', 'Produtos': lista, 'ManterID': manter['ProdutoID']}]
    else:
        try:
            grupos = database.listar_produtos_duplicados(levantar_erro=True)
        except Exception as e:
            logger.error(f"[ESTOQUE WEB] duplicados: {e}", exc_info=True)
            raise ErroEstoque("Não consegui procurar os duplicados no banco de dados. Tente de novo.", 503)
    saida = []
    for g in grupos:
        saida.append({'grupo': g['Grupo'], 'motivo': g['Motivo'], 'manter': g['ManterID'],
                      'produtos': [{'id': p['ProdutoID'], 'nome': p['NomeProduto'] or '', 'unidade': (p['UnidadeMedida'] or 'UN').strip() or 'UN',
                                    'categoria': p['Categoria'], 'compras': p['Compras'], 'vinculos': p['Vinculos'],
                                    'ativo': p['ProdutoID'] not in inativos} for p in g['Produtos']]})
    return {'grupos': saida}


def _atualizar_buffet_apos_juntar(manter_id, removidos):
    """Se algum produto juntado estava na lista de sabores do Buffet (arquivo do programa), troca pelo mantido."""
    try:
        if not os.path.exists(ARQUIVO_SABORES_BUFFET):
            return
        with open(ARQUIVO_SABORES_BUFFET, 'r', encoding='utf-8') as f:
            ids = json.load(f)
        if not isinstance(ids, list) or not any(int(i) in removidos for i in ids):
            return
        novos = []
        for i in ids:
            i = manter_id if int(i) in removidos else int(i)
            if i not in novos:
                novos.append(i)
        with open(ARQUIVO_SABORES_BUFFET, 'w', encoding='utf-8') as f:
            json.dump(novos, f)
    except (OSError, ValueError, TypeError) as e:
        logger.warning(f"[ESTOQUE WEB] não foi possível atualizar a lista de sabores do buffet: {e}")


def juntar(dados, usuario):
    """Junta produtos duplicados no 'manter': vínculos/compras passam para ele e as contagens são SOMADAS."""
    dados = dados or {}
    manter = _id(dados.get('manter'), "o produto a manter")
    outros = [i for i in _ids(dados.get('outros')) if i != manter]
    if not outros:
        raise ErroEstoque("Nada para juntar: escolha os produtos que vão para dentro do que fica.")
    produtos = {p.ProdutoID: p for p in database.listar_produtos_estoque(levantar_erro=True) or []}
    if manter not in produtos or any(i not in produtos for i in outros):
        raise ErroEstoque("Algum desses produtos não existe mais (já foi juntado ou apagado). Atualize a página.", 409)
    unidades = {(produtos[i].UnidadeMedida or 'UN').strip().upper() or 'UN' for i in [manter] + outros}
    if len(unidades) > 1 and not _confirmou(dados, 'unidades'):
        un = (produtos[manter].UnidadeMedida or 'UN').strip() or 'UN'
        return {'perguntas': [{'chave': 'unidades', 'titulo': "Unidades diferentes",
                               'texto': f"As unidades são diferentes ({', '.join(sorted(unidades))}). As quantidades das contagens "
                                        f"serão SOMADAS como se fossem {un}. Confira antes!\n\nJuntar assim mesmo?"}]}
    ok, msg = database.juntar_produtos(manter, outros)
    if not ok:
        raise ErroEstoque(_amigavel(msg, "Não consegui juntar no banco de dados (nada foi mudado; veja o log). Tente de novo."), 500)
    _atualizar_buffet_apos_juntar(manter, outros)
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: juntou {outros} no produto {manter} '{produtos[manter].NomeProduto}'.")
    return {'ok': True, 'mensagem': f"{len(outros)} produto(s) juntado(s) em '{produtos[manter].NomeProduto}' (ID {manter})."}


def grafico(produto_id, meses=12, hoje=None):
    """📈 Preço pago por fornecedor, estoque contado e comprado × consumido por mês (o gráfico do programa)."""
    produto_id = _id(produto_id)
    try:
        meses = int(meses)
    except (TypeError, ValueError):
        meses = 12
    if meses not in (6, 12, 24):
        meses = 12
    try:
        h = database.historico_grafico_produto(produto_id, meses=meses, hoje=hoje)
    except ValueError:
        raise ErroEstoque("Produto não encontrado. Atualize a página.", 404)
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] gráfico do produto {produto_id}: {e}", exc_info=True)
        raise ErroEstoque("Não consegui montar o gráfico. Tente de novo em alguns segundos.", 503)
    un = h['unidade']
    pagas = [c for c in h['compras'] if not c['bonificacao']]
    linhas = []
    if pagas:
        ult = pagas[-1]
        menor = min(pagas, key=lambda c: c['custo'])
        txt = f"Último preço: {_reais(ult['custo'])}/{un} ({ult['fornecedor']}, {ult['data']:%d/%m/%y})"
        if menor is not ult and menor['custo'] < ult['custo']:
            txt += f" · menor no período: {_reais(menor['custo'])} ({menor['fornecedor']}, {menor['data']:%d/%m/%y})"
        if len(pagas) > 1 and pagas[0]['custo'] > 0:
            var = (ult['custo'] / pagas[0]['custo'] - 1) * 100
            txt += f" · variação no período: {var:+.0f}%"
        linhas.append(txt)
    calc = [m['consumido'] for m in h['meses'] if m['consumido'] is not None]
    if calc:
        media = sum(calc) / len(calc)
        linhas.append(f"Consumo médio: {_qtd(media)} {un}/mês (meses com contagem) · "
                      f"comprado no período: {_qtd(sum(m['comprado'] for m in h['meses']))} {un}")
    elif not h['contagens']:
        linhas.append("Sem contagens no período: o consumo por mês aparece quando houver pelo menos 2 contagens.")
    return {'produto': h['produto'], 'unidade': un, 'meses': meses, 'estoque_minimo': _num(h['estoque_minimo'], 3),
            'inicio': _iso(h['inicio']), 'resumo': linhas,
            'compras': [{'data': _iso(c['data']), 'custo': _num(c['custo']), 'qtd': _num(c['qtd'], 3), 'fornecedor': c['fornecedor'],
                         'bonificacao': bool(c['bonificacao'])} for c in h['compras']],
            'contagens': [{'data': _iso(c['data']), 'qtd': _num(c['qtd'], 3)} for c in h['contagens']],
            'por_mes': [{'mes': _iso(m['mes'])[:7], 'comprado': _num(m['comprado'], 3), 'consumido': _num(m['consumido'], 3)}
                        for m in h['meses']]}


# ------------------------------------------------------------------------------
# Categorias (o ⚙️ do Catálogo) e % de custo adicional (royalties)
# ------------------------------------------------------------------------------
def categorias():
    nomes = _categorias()
    pcts = database.custos_adicionais_categorias()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT Categoria, COUNT(*) FROM ProdutosEstoque GROUP BY Categoria")
        uso = {(r[0] or 'Geral'): int(r[1] or 0) for r in cur.fetchall()}
    finally:
        conn.close()
    return {'categorias': [{'nome': n, 'produtos': uso.get(n, 0), 'pct': _num(pcts.get(n))} for n in nomes]}


def _nome_categoria(valor):
    nome = _texto(valor, MAX_CATEGORIA, "Nome da categoria")
    if not nome:
        raise ErroEstoque("Digite o nome da categoria.")
    return nome


def criar_categoria(dados, usuario):
    nome = _nome_categoria((dados or {}).get('nome'))
    if any(_chave_categoria(c) == _chave_categoria(nome) for c in _categorias()):
        raise ErroEstoque("Já existe uma categoria com este nome.")
    ok, msg = database.criar_categoria_produto(nome)
    if not ok:
        if 'Já existe' in msg:
            raise ErroEstoque("Já existe uma categoria com este nome.", 409)
        raise ErroEstoque(_amigavel(msg, "Não consegui criar a categoria no banco de dados (veja o log)."), 500)
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: criou a categoria '{nome}'.")
    return {'ok': True, 'mensagem': f"Categoria '{nome}' criada."}


def renomear_categoria(dados, usuario):
    dados = dados or {}
    pedido = str(dados.get('antigo') or '')
    novo = _nome_categoria(dados.get('novo'))
    lista = _categorias()
    antigo = _categoria_existente(pedido, lista)
    if antigo is None:
        raise ErroEstoque(f"A categoria '{' '.join(pedido.split())}' não existe mais. Atualize a página.", 409)
    if novo == antigo:
        return {'ok': True, 'mensagem': "Nada mudou."}
    if any(_chave_categoria(c) == _chave_categoria(novo) and c != antigo for c in lista):
        raise ErroEstoque("Já existe outra categoria com este nome.")
    ok, msg = database.atualizar_categoria_produto(antigo, novo)
    if not ok:
        if 'Já existe' in msg:
            raise ErroEstoque("Já existe outra categoria com este nome.", 409)
        raise ErroEstoque(_amigavel(msg, "Não consegui renomear a categoria no banco de dados (nada foi mudado; veja o log)."), 500)
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: renomeou a categoria '{antigo}' para '{novo}' (e os produtos dela).")
    return {'ok': True, 'mensagem': f"Categoria '{antigo}' agora é '{novo}' (os produtos dela foram junto)."}


def excluir_categoria(dados, usuario):
    pedido = str((dados or {}).get('nome') or '')
    nome = _categoria_existente(pedido)
    if nome is None:
        raise ErroEstoque(f"A categoria '{' '.join(pedido.split())}' não existe mais. Atualize a página.", 409)
    ok, msg = database.excluir_categoria_produto(nome)
    if not ok:
        raise ErroEstoque(_amigavel(msg, "Não consegui excluir a categoria no banco de dados (veja o log)."), 409)
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: excluiu a categoria '{nome}'.")
    return {'ok': True, 'mensagem': f"Categoria '{nome}' excluída."}


def custo_categoria(dados, usuario):
    dados = dados or {}
    pedido = str(dados.get('nome') or '')
    nome = _categoria_existente(pedido)
    if nome is None:
        raise ErroEstoque(f"A categoria '{' '.join(pedido.split())}' não existe mais. Atualize a página.", 409)
    bruto = str(dados.get('pct') if dados.get('pct') is not None else '').replace('%', '').strip() or '0'
    valor = _decimal(bruto, "Custo adicional (%)")
    if valor > 500:
        raise ErroEstoque("O custo adicional deve ficar entre 0 e 500%.")
    pct = format(valor.normalize(), 'f')                 # '10' (e não '1E+1')
    ok, msg = database.definir_custo_adicional_categoria(nome, pct)
    if not ok:
        raise ErroEstoque(_amigavel(msg, "Não consegui gravar o percentual no banco de dados (veja o log)."), 500)
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: custo adicional da categoria '{nome}' = {pct}%.")
    texto = (f"{nome}: custo real = custo da nota + {pct.replace('.', ',')}%." if valor > 0 else f"{nome}: sem custo adicional.")
    return {'ok': True, 'mensagem': texto + " Contagens do Valor do Estoque que já estão abertas: use '🔄 Recalcular' "
                                            "para pegar o custo novo (as fechadas não mudam)."}


# ------------------------------------------------------------------------------
# Fornecedores
# ------------------------------------------------------------------------------
def _documento_valido(digitos):
    """Dígitos verificadores do CNPJ (14) ou do CPF de produtor (11)."""
    if len(set(digitos)) == 1:
        return False
    if len(digitos) == 14:
        def dv(base, pesos):
            s = sum(int(d) * p for d, p in zip(base, pesos)) % 11
            return '0' if s < 2 else str(11 - s)
        p1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
        d1 = dv(digitos[:12], p1)
        d2 = dv(digitos[:12] + d1, [6] + p1)
        return digitos[12:] == d1 + d2
    if len(digitos) == 11:
        def dv(base):
            s = sum(int(d) * p for d, p in zip(base, range(len(base) + 1, 1, -1))) % 11
            return '0' if s < 2 else str(11 - s)
        d1 = dv(digitos[:9])
        return digitos[9:] == d1 + dv(digitos[:9] + d1)
    return False


def fornecedores():
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT FornecedorID, NomeFantasia, CNPJ FROM Fornecedores")
        lista = cur.fetchall()
        cur.execute("SELECT FornecedorID, COUNT(*), MAX(DataEmissao) FROM NotasFiscaisEntrada GROUP BY FornecedorID")
        notas = {r[0]: (int(r[1] or 0), r[2]) for r in cur.fetchall()}
        cur.execute("SELECT FornecedorID, COUNT(*) FROM ProdutosFornecedor GROUP BY FornecedorID")
        vinculos = {r[0]: int(r[1] or 0) for r in cur.fetchall()}
    finally:
        conn.close()
    saida = [{'id': f[0], 'nome': (f[1] or '').strip(), 'cnpj': _so_digitos(f[2]), 'interno': database.e_fornecedor_interno(f[2]),
              'notas': notas.get(f[0], (0, None))[0], 'ultima_nota': _iso(notas.get(f[0], (0, None))[1]),
              'vinculos': vinculos.get(f[0], 0)} for f in lista]
    saida.sort(key=lambda f: (_sem_acento(f['nome']), f['id']))
    return {'fornecedores': saida}


def salvar_fornecedor(fornecedor_id, dados, usuario):
    dados = dados or {}
    nome = _texto(dados.get('nome'), MAX_FORNECEDOR, "Nome fantasia")
    # Só os números: "12.345.678/0001-90" digitado à mão não era reconhecido na importação do XML
    cnpj = _so_digitos(dados.get('cnpj'))
    if not nome or not cnpj:
        raise ErroEstoque("Nome fantasia e CNPJ são obrigatórios.")
    if len(cnpj) not in (11, 14):
        raise ErroEstoque("O CNPJ deve ter 14 números (ou 11, se for CPF de produtor).")
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT FornecedorID, NomeFantasia, CNPJ FROM Fornecedores")
        todos = {r[0]: ((r[1] or '').strip(), _so_digitos(r[2])) for r in cur.fetchall()}
    finally:
        conn.close()
    if fornecedor_id is not None:
        fornecedor_id = _id(fornecedor_id, "o fornecedor")
        if fornecedor_id not in todos:
            raise ErroEstoque("Fornecedor não encontrado (pode ter sido apagado). Atualize a página.", 409)
        if database.e_fornecedor_interno(todos[fornecedor_id][1]) and not database.e_fornecedor_interno(cnpj):
            raise ErroEstoque("Este é o fornecedor interno do sistema (custo manual do Catálogo): o CNPJ dele não muda. "
                              "Você pode mudar só o nome.")
    if database.e_fornecedor_interno(cnpj) and not (fornecedor_id and database.e_fornecedor_interno(todos[fornecedor_id][1])):
        raise ErroEstoque("Este CNPJ (só zeros) é reservado para o custo manual do sistema.")
    igual = next(((fid, n) for fid, (n, c) in todos.items() if c == cnpj and fid != fornecedor_id), None)
    if igual:
        raise ErroEstoque(f"Já existe o fornecedor '{igual[1]}' (ID {igual[0]}) com este CNPJ.")
    if not database.e_fornecedor_interno(cnpj) and not _documento_valido(cnpj) and not _confirmou(dados, 'cnpj_invalido'):
        tipo = 'CNPJ' if len(cnpj) == 14 else 'CPF'
        return {'perguntas': [{'chave': 'cnpj_invalido', 'titulo': f"{tipo} com número errado?",
                               'texto': f"Os dígitos verificadores do {tipo} {cnpj} não batem (algum número foi digitado errado).\n\n"
                                        "Com o número errado, as notas desse fornecedor não serão reconhecidas.\n\nSalvar assim mesmo?"}]}
    try:
        if fornecedor_id:
            database.atualizar_fornecedor(fornecedor_id, cnpj, nome)
        else:
            database.criar_fornecedor(cnpj, nome)
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] salvar fornecedor {fornecedor_id}: {e}", exc_info=True)
        raise ErroEstoque("Não foi possível salvar o fornecedor (veja o log). Confira se o CNPJ já não está cadastrado.", 500)
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: fornecedor {'atualizado' if fornecedor_id else 'criado'} '{nome}' ({cnpj}).")
    return {'ok': True, 'mensagem': f"Fornecedor '{nome}' {'atualizado' if fornecedor_id else 'criado'}."}


def excluir_fornecedor(fornecedor_id, usuario):
    fornecedor_id = _id(fornecedor_id, "o fornecedor")
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT NomeFantasia, CNPJ FROM Fornecedores WHERE FornecedorID = ?", (fornecedor_id,))
        r = cur.fetchone()
        if not r:
            raise ErroEstoque("Fornecedor não encontrado (pode ter sido apagado). Atualize a página.", 409)
        if database.e_fornecedor_interno(r[1]):
            raise ErroEstoque("Este é o fornecedor interno do sistema (guarda o custo manual dos produtos do Catálogo): "
                              "ele não pode ser apagado.", 409)
        cur.execute("SELECT COUNT(*) FROM NotasFiscaisEntrada WHERE FornecedorID = ?", (fornecedor_id,))
        notas = int(cur.fetchone()[0] or 0)
        cur.execute("SELECT COUNT(*) FROM ProdutosFornecedor WHERE FornecedorID = ?", (fornecedor_id,))
        vinculos = int(cur.fetchone()[0] or 0)
    finally:
        conn.close()
    if notas or vinculos:
        partes = [t for t in (f"{notas} nota(s) fiscal(is)" if notas else "", f"{vinculos} produto(s) vinculado(s)" if vinculos else "") if t]
        raise ErroEstoque(f"'{(r[0] or '').strip()}' tem {' e '.join(partes)}. Apagar deixaria as notas e os vínculos sem "
                          "fornecedor (o histórico de compras e o custo dos produtos ficariam errados).\n\n"
                          "Só dá para apagar um fornecedor sem nenhuma nota e sem produtos vinculados.", 409)
    try:
        database.excluir_fornecedor(fornecedor_id)
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] excluir fornecedor {fornecedor_id}: {e}", exc_info=True)
        raise ErroEstoque("Não foi possível excluir o fornecedor (veja o log).", 500)
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: excluiu o fornecedor {fornecedor_id} '{r[0]}'.")
    return {'ok': True, 'mensagem': f"Fornecedor '{(r[0] or '').strip()}' excluído."}
