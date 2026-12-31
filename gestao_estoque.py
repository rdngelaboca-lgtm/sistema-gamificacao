# ==============================================================================
# == gestao_estoque.py - [GESTÃO WEB] 📦 Estoque: Catálogo, Fornecedores e Vínculos
# ==============================================================================
# As abas "1. Catálogo Mestre" e "2. Fornecedores" do programa do PC (gestao_estoque_main.py) e a janela
# "Vínculos e Auditoria de Cadastros" (🛠️ Gerenciar / Corrigir Vínculos) no navegador (Gestão › 📦 Estoque,
# só gestor, mesmo login do app de compras).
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


def _fator_txt(valor):
    """Qtd/Cx com até 4 casas, a escala da coluna (FatorConversao e FatorConversaoUsado são DECIMAL(18,4)): 0,0833 não
    vira 0,083, e o texto que a tela manda de volta é o valor exato."""
    v = _dec(valor).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
    texto = f"{v:.4f}".rstrip('0').rstrip('.')
    return texto.replace('.', ',') if texto else '0'


def _amigavel(msg, padrao):
    """As funções do database.py às vezes devolvem o erro cru do banco ('Erro ao gravar: [ODBC...]'): esse texto vai só
    para o log; a tela recebe uma frase clara."""
    msg = str(msg or '')
    if (not msg or msg.startswith(('Erro ao', 'Erro de banco', 'Não foi possível preparar o banco')) or 'ODBC' in msg
            or 'SQL Server' in msg):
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
        vinculos = {v[0]: {'id': v[0], 'fornecedor': (v[1] or '(fornecedor apagado)').strip(), 'interno': database.e_fornecedor_interno(v[2]),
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


# ==============================================================================
# 🔗 VÍNCULOS (etapa 3): a janela "Vínculos e Auditoria de Cadastros" do programa do PC
# ==============================================================================
# Vínculo = como um item vem na nota de um fornecedor ("LEITE COND 395G CX 27") e para qual produto do estoque ele vai,
# com quantas unidades vêm em cada embalagem (Qtd/Cx). A lista, os filtros de problema, a troca de produto, o Qtd/Cx
# (com a correção das compras antigas), "Corrigir quantidade / preço" das compras e "Juntar duplicados" seguem o
# programa (database.listar_vinculos_com_resumo, atualizar_vinculo_existente, corrigir_compra, juntar_vinculos...).
# A Web confere antes de gravar o que a janela do programa não conferia:
#   - o vínculo / a compra / o produto ainda existem e não mudaram enquanto a pessoa editava (senão: "atualize");
#   - a compra corrigida é mesmo deste vínculo e a quantidade não vira zero no arredondamento;
#   - "Criar produto novo" cria o produto e liga o vínculo numa gravação só (sem produto solto se der erro no meio);
#   - EAN/NCM digitados têm o formato certo; avisa se o EAN já está no vínculo de OUTRO produto;
#   - o vínculo do custo manual (fornecedor interno) não muda de produto: o custo manual iria junto para o outro produto.
FILTROS_VINCULO = [
    ('todos', 'Todos os vínculos'),
    ('qualquer', 'Precisa de atenção (duplicado, fator/custo suspeito, sem produto)'),
    ('duplicado', 'Duplicados'),
    ('suspeito', 'Fator suspeito'),
    ('custo_errado', 'Custo maior que a nota inteira'),
    ('sem_ean', 'Sem EAN'),
    ('sem_compras', 'Sem compras'),
    ('orfao', 'Sem produto / produto excluído'),
]
# Só estes contam como "precisa de atenção". Sem EAN / sem compras são informativos (frutas e frios vendidos por KG
# não têm código de barras).
PROBLEMAS_GRAVES = ('duplicado', 'suspeito', 'custo_errado', 'orfao')
MAX_FATOR = Decimal('100000')
TEXTO_FECHADO = "Contagens com o valor do estoque já FECHADO não mudam."
AVISO_RECALCULAR = "Se houver contagem em aberto no '💰 Valor do Estoque', clique em '🔄 Recalcular' para ver o efeito."
MAX_GRUPOS = 500
MSG_MUDOU = ("Este vínculo foi mudado (em outra tela ou no programa do PC) enquanto você editava. "
             "Abra de novo para ver como ficou.")
MSG_INTERNO = ("Este vínculo guarda o CUSTO MANUAL do produto (o do Catálogo) e não muda de produto: o custo iria junto para "
               "o outro produto. Para mudar o custo manual, abra o produto no Catálogo.")


def _fmt_preco(valor):
    """Preço para um campo de digitação: 2 casas (4 se tiver centavos quebrados), com vírgula (o _fmt_preco do programa)."""
    v = _dec(valor)
    casas = Decimal('0.01') if v == v.quantize(Decimal('0.01')) else Decimal('0.0001')
    return f"{v.quantize(casas, rounding=ROUND_HALF_UP):f}".replace('.', ',')


def _data_br(d):
    d = _data(d)
    return d.strftime('%d/%m/%Y') if d else None


def _problemas(v):
    """As chaves de problema de um vínculo (filtro 'Mostrar' e coluna 'Problemas'), na ordem do programa."""
    lista = []
    if v.get('Duplicado'):
        lista.append('duplicado')
    if v.get('Suspeito'):
        lista.append('suspeito')
    if v.get('CustoErrado'):
        lista.append('custo_errado')
    if v.get('SemEAN'):
        lista.append('sem_ean')
    if v.get('SemCompras'):
        lista.append('sem_compras')
    if v.get('Orfao') or v.get('SemProduto'):
        lista.append('orfao')
    return lista


def _lotes(lista, tamanho=500):
    for i in range(0, len(lista), tamanho):
        yield lista[i:i + tamanho]


def vinculos():
    """A lista da janela de vínculos (todos, com o resumo das compras e os problemas) + produtos para trocar."""
    _colunas_novas()
    try:
        lista = database.listar_vinculos_com_resumo(levantar_erro=True)
        produtos = database.listar_produtos_estoque(levantar_erro=True) or []
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] lista de vínculos: {e}", exc_info=True)
        raise ErroEstoque("Sem conexão com o banco de dados. Tente de novo em alguns segundos.", 503)
    unidade = {p.ProdutoID: (p.UnidadeMedida or 'UN').strip() or 'UN' for p in produtos}

    # Grupos de duplicados com número que não muda a cada leitura (o do database.py segue a ordem do banco)
    por_grupo = {}
    for v in lista:
        if v.get('Grupo'):
            por_grupo.setdefault(v['Grupo'], []).append(v)
    ordenados = sorted(por_grupo.values(), key=lambda g: (_sem_acento(g[0]['Fornecedor']), _sem_acento(g[0]['NomeMestre']),
                                                          min(x['ID'] for x in g)))
    grupos, numero = [], {}
    for n, g in enumerate(ordenados, start=1):
        g.sort(key=lambda x: x['ID'])
        manter = max(g, key=lambda x: (x['UltimaData'] or date.min, x['QtdCompras'], x['ID']))   # o do programa
        for x in g:
            numero[x['ID']] = n
        grupos.append({'n': n, 'ids': [x['ID'] for x in g], 'manter': manter['ID'],
                       'fatores_iguais': len({x['Fator'] for x in g}) == 1,
                       'fornecedor': str(g[0]['Fornecedor']).strip(), 'produto': str(g[0]['NomeMestre'])})

    saida = []
    for v in lista:
        tem_produto = bool(v['ProdutoID']) and not v['Orfao']
        saida.append({
            'id': v['ID'], 'fornecedor': str(v['Fornecedor']).strip(), 'fornecedor_id': v['FornecedorID'],
            'descricao': str(v['DescricaoXML']), 'nome_limpo': sugerir_nome_limpo(v['DescricaoXML'] or ''),
            'produto_id': v['ProdutoID'], 'produto': str(v['NomeMestre']), 'tem_produto': tem_produto,
            'unidade': unidade.get(v['ProdutoID'], 'UN'),
            'ean': str(v['EAN'] or ''), 'ncm': str(v['NCM'] or ''), 'codigo': str(v['Codigo'] or ''),
            'fator': _num(v['Fator']), 'fator_txt': _fator_txt(v['Fator']), 'interno': bool(v['Interno']),
            'compras': v['QtdCompras'], 'ultima': _iso(v['UltimaData']),
            'ultima_qtd': _num(v['UltimaQtd']), 'custo_un': _num(v['UltimoCustoUnid'], 6),
            'fator_ultima': _num(v['UltimoFator']), 'so_bonificacao': bool(v['SoBonificacao']),
            'outro_fator': v['ComprasOutroFator'], 'custo_ref': _num(v.get('CustoReferencia'), 6),
            'custo_errado': bool(v['CustoErrado']), 'motivo': v.get('MotivoSuspeito') or '',
            'problemas': _problemas(v), 'grupo': numero.get(v['ID']),
        })
    return {'vinculos': saida, 'grupos': grupos,
            'filtros': [{'chave': k, 'rotulo': r} for k, r in FILTROS_VINCULO], 'graves': list(PROBLEMAS_GRAVES),
            'produtos': [{'id': p.ProdutoID, 'nome': p.NomeProduto or f"Produto {p.ProdutoID}",
                          'unidade': unidade[p.ProdutoID], 'categoria': p.Categoria or 'Geral', 'ativo': not _inativo(p)}
                         for p in produtos],
            'categorias': _categorias()}


def _vinculo_linha(cur, vinculo_id):
    """O vínculo como está no banco agora (ou 409 se não existe mais)."""
    cur.execute("""
        SELECT PF.ProdutoFornecedorID, PF.ProdutoID, PF.FornecedorID, PF.DescricaoXML, PF.EAN, PF.NCM, PF.FatorConversao,
               PF.CodigoFornecedor, F.NomeFantasia, F.CNPJ, P.NomeProduto, P.UnidadeMedida
        FROM ProdutosFornecedor PF
        LEFT JOIN Fornecedores F ON PF.FornecedorID = F.FornecedorID
        LEFT JOIN ProdutosEstoque P ON PF.ProdutoID = P.ProdutoID
        WHERE PF.ProdutoFornecedorID = ?
    """, (int(vinculo_id),))
    r = cur.fetchone()
    if not r:
        raise ErroEstoque("Vínculo não encontrado (pode ter sido juntado com outro ou excluído). Atualize a lista.", 409)
    existe = r[1] is not None and r[10] is not None
    return {'id': r[0], 'produto_id': r[1], 'fornecedor_id': r[2], 'descricao': r[3] or 'Sem Descrição',
            'ean': (r[4] or '').strip(), 'ncm': (r[5] or '').strip(), 'fator': database._fator_item(None, r[6]),
            'codigo': (r[7] or '').strip(), 'fornecedor': (r[8] or 'FORNECEDOR DELETADO').strip(),
            'interno': database.e_fornecedor_interno(r[9]), 'produto_existe': existe,
            'produto': r[10] if existe else ('PRODUTO DELETADO (ÓRFÃO)' if r[1] else 'SEM PRODUTO'),
            'unidade': ((r[11] or 'UN').strip() or 'UN') if existe else 'UN'}


def _conferir_antes(v, dados):
    """A página manda como o vínculo estava quando ela abriu: se mudou no meio tempo, não grava por cima."""
    antes = dados.get('antes')
    if not isinstance(antes, dict):
        return
    produto_antes = antes.get('produto_id')
    if (str(produto_antes) if produto_antes not in (None, '') else '') != (str(v['produto_id']) if v['produto_id'] else '') \
            or ('fator' in antes and str(antes.get('fator') or '').strip() != _fator_txt(v['fator'])):
        raise ErroEstoque(MSG_MUDOU, 409)


def _previa_fator(cur, vinculo_id, fator_novo):
    """As compras que mudam se o Qtd/Cx virar fator_novo (a previa_recalculo_vinculo do programa, mas sem esconder erro).
    Cada compra é lida com o Qtd/Cx com que FOI importada."""
    cur.execute("SELECT FatorConversao FROM ProdutosFornecedor WHERE ProdutoFornecedorID = ?", (int(vinculo_id),))
    linha = cur.fetchone()
    fator_vinculo = database._fator_item(None, linha[0] if linha else None)
    cur.execute("""
        SELECT NF.NumeroNF, NF.DataEmissao, INI.Quantidade, INI.PrecoCustoUnitario, INI.FatorConversaoUsado
        FROM ItensNotaFiscalEntrada INI
        JOIN NotasFiscaisEntrada NF ON INI.NotaID = NF.NotaID
        WHERE INI.ProdutoFornecedorID = ? AND INI.Quantidade > 0
        ORDER BY NF.DataEmissao DESC
    """, (int(vinculo_id),))
    itens = []
    for nf, dt, qtd, custo, usado in cur.fetchall():
        q, c = _dec(qtd), _dec(custo)
        antigo = database._fator_item(usado, fator_vinculo)
        if fator_novo <= 0 or antigo == fator_novo:
            continue
        itens.append({'nf': nf, 'data': _data(dt), 'qtd': q, 'custo': c, 'antigo': antigo,
                      'qtd_nova': (q * fator_novo / antigo).quantize(Decimal('0.001')),
                      'custo_novo': (c * antigo / fator_novo).quantize(Decimal('0.0001'))})
    return itens


def _frase_total(previa, padrao):
    """'O total não muda' só é verdade se o arredondamento do banco (quantidade 3 casas, custo 4) não mexer nos centavos;
    com Qtd/Cx quebrado (ex: 0,0833) pode mexer: aí a frase diz quanto."""
    dif = max((abs(p['qtd'] * p['custo'] - p['qtd_nova'] * p['custo_novo']) for p in previa), default=Decimal('0'))
    return padrao if dif < Decimal('0.02') else f"O total de cada compra muda no máximo {_reais(dif)} (arredondamento da quantidade)."


def _ler_fator(texto, atual, nome="Qtd/Cx (fator)"):
    """Qtd/Cx digitado. O texto igual ao que a tela mostrou vale o valor EXATO gravado."""
    if atual is not None and str(texto if texto is not None else '').strip() == _fator_txt(atual):
        return atual
    try:
        fator = _decimal(texto, nome, permitir_zero=False)
    except ErroEstoque:
        raise ErroEstoque(f"{nome} inválido. Use um número maior que 0.")
    fator = fator.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)      # a coluna guarda 4 casas
    if fator <= 0:
        raise ErroEstoque(f"{nome} inválido. Use um número maior que 0.")
    if fator > MAX_FATOR:
        raise ErroEstoque(f"{nome} grande demais (no máximo 100.000 unidades por embalagem). Confira o número.")
    return fator


def _ler_ean(texto):
    t = ' '.join(str(texto or '').split())
    if not t:
        return ''
    if t.upper() == 'SEM GTIN':
        return 'SEM GTIN'
    if not re.fullmatch(r'\d{8,14}', t) or set(t) == {'0'}:
        raise ErroEstoque("EAN inválido: use só os números do código de barras (8 a 14 números) ou deixe vazio.")
    return t


def _ler_ncm(texto):
    t = str(texto or '').strip()
    if not t:
        return ''
    digitos = _so_digitos(t)
    if len(digitos) != 8 or re.sub(r'[\d.\s]', '', t):
        raise ErroEstoque("NCM inválido: são 8 números (ex: 2105.00.10) ou deixe vazio.")
    return digitos


def salvar_vinculo(vinculo_id, dados, usuario):
    """'Salvar alterações' da janela de vínculos: produto do estoque, Qtd/Cx, EAN e NCM. Se o Qtd/Cx muda e já há compras
    com outro Qtd/Cx, a página escolhe: corrigir também essas compras ou mudar só para as próximas notas."""
    dados = dados or {}
    vid = _id(vinculo_id, "o vínculo")
    _colunas_novas()
    perguntas = []
    conn = _conexao()
    try:
        cur = conn.cursor()
        v = _vinculo_linha(cur, vid)
        _conferir_antes(v, dados)
        if dados.get('produto_id') not in (None, ''):
            produto_id = _id(dados.get('produto_id'), "o produto")
            p = _produto_basico(cur, produto_id)
            nome_novo = p[1] or f"Produto {produto_id}"
        elif v['produto_existe'] or dados.get('manter_produto') is True:
            # manter_produto: o 'Próximas notas' da correção de compra só muda o Qtd/Cx e regrava o mesmo produto, mesmo
            # se ele foi apagado (como o programa faz); no 'Salvar alterações' o vínculo sem produto precisa escolher um
            produto_id, nome_novo = v['produto_id'], v['produto']
        else:
            raise ErroEstoque("Escolha o produto do estoque: digite o nome na busca e escolha na lista.")
        fator = _ler_fator(dados.get('fator'), v['fator']) if 'fator' in dados else v['fator']
        # EAN e NCM só são gravados se a pessoa MUDOU o campo (comparando com o que a tela mostrou ao abrir): a importação
        # das notas regrava o NCM, e uma tela aberta há tempo não pode voltar o valor antigo
        antes = dados.get('antes') if isinstance(dados.get('antes'), dict) else {}
        norm = lambda x: ' '.join(str(x or '').split()).upper()
        ean = ncm = None                                         # None = não mexe
        if 'ean' in dados:
            base = norm(antes['ean']) if 'ean' in antes else norm(v['ean'])
            if norm(dados.get('ean')) != base:
                if 'ean' in antes and base != norm(v['ean']):
                    raise ErroEstoque(MSG_MUDOU, 409)
                ean = _ler_ean(dados.get('ean'))
                if ean == v['ean']:
                    ean = None
        if 'ncm' in dados:
            base = norm(antes['ncm']) if 'ncm' in antes else norm(v['ncm'])
            if norm(dados.get('ncm')) != base:
                if 'ncm' in antes and base != norm(v['ncm']):
                    raise ErroEstoque(MSG_MUDOU, 409)
                ncm = _ler_ncm(dados.get('ncm'))
                if ncm == v['ncm']:
                    ncm = None
        cur.execute("SELECT COUNT(*) FROM ItensNotaFiscalEntrada WHERE ProdutoFornecedorID = ? AND Quantidade > 0", (vid,))
        compras = int(cur.fetchone()[0] or 0)
        outro_ean = None
        if ean and database.ean_valido(ean):
            cur.execute("""
                SELECT TOP 1 P.NomeProduto, F.NomeFantasia
                FROM ProdutosFornecedor PF
                JOIN ProdutosEstoque P ON PF.ProdutoID = P.ProdutoID
                LEFT JOIN Fornecedores F ON PF.FornecedorID = F.FornecedorID
                WHERE PF.EAN = ? AND PF.ProdutoFornecedorID <> ? AND PF.ProdutoID <> ?
            """, (ean, vid, produto_id))
            outro_ean = cur.fetchone()
        previa = _previa_fator(cur, vid, fator) if compras and fator != v['fator'] else []
    finally:
        conn.close()

    desc = v['descricao']
    muda_produto = produto_id != v['produto_id']
    if muda_produto and v['interno']:
        raise ErroEstoque(MSG_INTERNO)
    if muda_produto and compras and not _confirmou(dados, 'trocar_produto'):
        perguntas.append({'chave': 'trocar_produto', 'titulo': "Trocar o produto do estoque",
                          'texto': f"'{desc}' vai passar de\n  {v['produto'] if v['produto_existe'] else '(sem produto)'}\npara\n"
                                   f"  {nome_novo}\n\nAs {compras} compra(s) deste vínculo vão junto. Confirmar?"})
    if outro_ean and not _confirmou(dados, 'ean_outro'):
        perguntas.append({'chave': 'ean_outro', 'titulo': "EAN de outro produto",
                          'texto': f"O EAN {ean} já está no vínculo de OUTRO produto: {outro_ean[0]}"
                                   f"{' (' + outro_ean[1].strip() + ')' if outro_ean[1] else ''}.\n\n"
                                   "Dois produtos com o mesmo código de barras confundem a importação das notas.\n\n"
                                   "Usar este EAN aqui mesmo assim?"})
    if perguntas:
        return {'perguntas': perguntas}
    recalcular = False
    if previa:
        escolha = dados.get('compras_antigas')
        if escolha not in ('corrigir', 'manter'):
            exemplos = [f"NF {p['nf']} ({_data_br(p['data']) or '?'}): {_qtd(p['qtd'])} a {_reais(p['custo'])}  →  "
                        f"{_qtd(p['qtd_nova'])} a {_reais(p['custo_novo'])}" for p in previa[:5]]
            return {'escolha': {
                'chave': 'compras_antigas', 'titulo': "Corrigir também as compras já importadas?",
                'texto': f"O Qtd/Cx vai mudar de {_fator_txt(v['fator'])} para {_fator_txt(fator)}. Existem {len(previa)} "
                         "compra(s) já importada(s) com outro Qtd/Cx:",
                'exemplos': exemplos, 'mais': max(0, len(previa) - 5), 'obs': "Obs.: " + TEXTO_FECHADO,
                'opcoes': [{'valor': 'corrigir', 'rotulo': "✅ Corrigir também essas compras",
                            'detalhe': "Recomendado se o Qtd/Cx estava ERRADO. " +
                                       _frase_total(previa, "O valor total de cada nota não muda.")},
                           {'valor': 'manter', 'rotulo': "➡️ Mudar só para as PRÓXIMAS notas",
                            'detalhe': "As compras já importadas ficam como estão."}]}}
        recalcular = escolha == 'corrigir'

    if not database.atualizar_vinculo_existente(vid, produto_id, fator, recalcular_compras=recalcular, novo_ean=ean, novo_ncm=ncm):
        raise ErroEstoque("Não consegui salvar o vínculo (nada foi mudado). Tente de novo; se continuar, veja o log.", 500)
    outras, sumiu = 0, False
    try:          # o vínculo foi juntado/excluído entre a conferência e a gravação? (a gravação não acha a linha e não avisa)
        conn = _conexao()
        try:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM ProdutosFornecedor WHERE ProdutoFornecedorID = ?", (vid,))
            sumiu = not int(cur.fetchone()[0] or 0)
            if not sumiu and compras and not recalcular:
                outras = len(_previa_fator(cur, vid, fator))
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"[ESTOQUE WEB] conferir o vínculo {vid} depois de salvar: {e}")
    if sumiu:
        raise ErroEstoque("Vínculo não encontrado (foi juntado com outro ou excluído enquanto você editava): nada foi salvo. "
                          "Atualize a lista.", 409)
    mudancas = []
    if muda_produto:
        mudancas.append(f"produto {v['produto_id']} -> {produto_id}")
    if fator != v['fator']:
        mudancas.append(f"Qtd/Cx {v['fator']} -> {fator}" + (f" (+{len(previa)} compra(s) antigas corrigidas)" if recalcular else ""))
    if ean is not None:
        mudancas.append(f"EAN '{v['ean']}' -> '{ean}'")
    if ncm is not None:
        mudancas.append(f"NCM '{v['ncm']}' -> '{ncm}'")
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: salvou o vínculo {vid} '{desc}' ({v['fornecedor']}): "
                f"{', '.join(mudancas) or 'sem mudanças'}.")
    return {'ok': True, 'outras': outras,
            'mensagem': f"Vínculo '{desc}' salvo (Qtd/Cx {_fator_txt(fator)}{' e compras antigas corrigidas' if recalcular else ''})."}


def criar_produto_do_vinculo(vinculo_id, dados, usuario):
    """'Criar produto novo' da janela de vínculos: cria o produto (nome sugerido do XML) e liga o vínculo a ele."""
    dados = dados or {}
    vid = _id(vinculo_id, "o vínculo")
    nome = _texto(dados.get('nome'), MAX_NOME, "Nome do produto")
    unidade = _texto(dados.get('unidade') or 'UN', MAX_UNIDADE, "Unidade").upper()
    if not nome:
        raise ErroEstoque("Digite o nome do produto novo.")
    if not unidade:
        raise ErroEstoque("Digite a unidade (UN, KG, CX...).")
    pedida = str(dados.get('categoria') or 'Geral')
    _colunas_novas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        v = _vinculo_linha(cur, vid)
        _conferir_antes(v, dados)
        if v['interno']:
            raise ErroEstoque(MSG_INTERNO)
        cur.execute("SELECT COUNT(*) FROM ItensNotaFiscalEntrada WHERE ProdutoFornecedorID = ? AND Quantidade > 0", (vid,))
        compras = int(cur.fetchone()[0] or 0)
        cat_atual = None
        if v['produto_existe']:
            cur.execute("SELECT Categoria FROM ProdutosEstoque WHERE ProdutoID = ?", (v['produto_id'],))
            r = cur.fetchone()
            cat_atual = (r[0] or 'Geral') if r else None
    finally:
        conn.close()
    # a tela já vem com a categoria do produto atual: ela vale mesmo se não está mais na lista (como no Catálogo)
    if cat_atual is not None and ' '.join(pedida.split()) == ' '.join(str(cat_atual).split()):
        categoria = cat_atual
    else:
        try:
            categoria = _categoria_valida(pedida)
        except ErroEstoque as e:
            if e.status == 409:
                raise ErroEstoque(f"A categoria '{' '.join(pedida.split())}' não está na lista de categorias. Escolha outra.")
            raise
    try:
        iguais = _parecidos(nome)
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] conferir nome repetido: {e}")
        raise ErroEstoque("Sem conexão com o banco de dados. Tente de novo em alguns segundos.", 503)
    if iguais:
        outro = iguais[0]
        raise ErroEstoque(f"Já existe um produto chamado '{outro[1]}' (ID {outro[0]}{', 💤 inativo' if outro[2] else ''}). "
                          "Procure por ele na busca e escolha-o na lista.")
    desc = v['descricao']
    if not _confirmou(dados, 'criar_produto'):
        aviso = (f"\n\nAs {compras} compra(s) deste vínculo passam para o produto novo (as contagens antigas continuam "
                 "no produto atual)." if compras else "")
        return {'perguntas': [{'chave': 'criar_produto', 'titulo': "Criar produto novo",
                               'texto': f"Criar '{nome}' ({unidade} · {categoria}) e ligar este vínculo a ele?{aviso}"}]}
    conn = _conexao()
    try:
        cur = conn.cursor()
        # numa gravação só: se der erro no meio, não fica produto solto (no programa eram duas)
        cur.execute("INSERT INTO ProdutosEstoque (NomeProduto, UnidadeMedida, EstoqueMinimo, Categoria) VALUES (?, ?, ?, ?); "
                    "SELECT SCOPE_IDENTITY();", (nome, unidade, Decimal('0'), categoria))
        cur.nextset()
        linha = cur.fetchone()
        if not linha or linha[0] is None:
            raise RuntimeError("o banco não devolveu o ID do produto")
        novo_id = int(linha[0])
        # só se o vínculo ainda está com o mesmo produto (mudou ou sumiu no meio tempo: não cria nada)
        if v['produto_id'] is None:
            cur.execute("UPDATE ProdutosFornecedor SET ProdutoID = ? WHERE ProdutoFornecedorID = ? AND ProdutoID IS NULL",
                        (novo_id, vid))
        else:
            cur.execute("UPDATE ProdutosFornecedor SET ProdutoID = ? WHERE ProdutoFornecedorID = ? AND ProdutoID = ?",
                        (novo_id, vid, v['produto_id']))
        if cur.rowcount == 0:
            conn.rollback()
            raise ErroEstoque("Este vínculo foi mudado ou excluído (em outra tela ou no programa do PC) enquanto você editava: "
                              "nada foi criado. Abra de novo para ver como ficou.", 409)
        conn.commit()
    except ErroEstoque:
        raise
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        logger.error(f"[ESTOQUE WEB] criar produto para o vínculo {vid}: {e}", exc_info=True)
        raise ErroEstoque("Não consegui criar o produto (nada foi gravado). Tente de novo; se continuar, veja o log.", 500)
    finally:
        conn.close()
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: criou o produto {novo_id} '{nome}' ({unidade}, {categoria}) e ligou o vínculo "
                f"{vid} '{desc}' ({v['fornecedor']}) a ele (antes: produto {v['produto_id']}; {compras} compra(s) foram junto).")
    return {'ok': True, 'produto_id': novo_id, 'mensagem': f"Produto '{nome}' criado e ligado ao vínculo '{desc}'."}


def _em_grupo_de_duplicados(cur, v):
    """O vínculo tem um repetido (mesmo fornecedor e produto, mesmo código ou EAN)? É a regra do 'Juntar duplicados'."""
    if not v['produto_id'] or v['interno']:
        return False
    cur.execute("SELECT ProdutoFornecedorID, CodigoFornecedor, EAN FROM ProdutosFornecedor WHERE FornecedorID = ? AND ProdutoID = ?",
                (v['fornecedor_id'], v['produto_id']))
    lista = [{'ID': r[0], 'Codigo': r[1], 'EAN': r[2], 'FornecedorID': v['fornecedor_id'], 'ProdutoID': v['produto_id'],
              'Interno': False} for r in cur.fetchall()]
    return any(v['id'] in {x['ID'] for x in g} for g in database._agrupar_duplicados(lista))


def excluir_vinculo(vinculo_id, dados, usuario):
    """'Excluir vínculo': só o que não tem compra nem custo manual (na próxima nota o item pede vínculo de novo)."""
    dados = dados or {}
    vid = _id(vinculo_id, "o vínculo")
    conn = _conexao()
    try:
        cur = conn.cursor()
        v = _vinculo_linha(cur, vid)
        cur.execute("SELECT COUNT(*) FROM ItensNotaFiscalEntrada WHERE ProdutoFornecedorID = ?", (vid,))
        itens = int(cur.fetchone()[0] or 0)
        cur.execute("SELECT COUNT(*) FROM ItensNotaFiscalEntrada WHERE ProdutoFornecedorID = ? AND Quantidade > 0", (vid,))
        compras = int(cur.fetchone()[0] or 0)
        duplicado = _em_grupo_de_duplicados(cur, v) if compras else False
    finally:
        conn.close()
    desc = v['descricao']
    if not compras and itens:
        raise ErroEstoque(f"'{desc}' guarda o CUSTO MANUAL do produto (cadastrado no Catálogo).\n\nExcluir apagaria esse custo.")
    if compras:
        dica = ("Se for um DUPLICADO, use '🧹 Juntar duplicados'." if duplicado else
                "Se o produto está errado, escolha outro na busca (ou '➕ Criar produto novo') e clique em '💾 Salvar alterações'.")
        raise ErroEstoque(f"'{desc}' já tem {compras} compra(s) registrada(s).\n\nExcluir apagaria a ligação dessas compras "
                          f"com o estoque.\n{dica}")
    if not _confirmou(dados, 'excluir'):
        return {'perguntas': [{'chave': 'excluir', 'titulo': "Excluir",
                               'texto': f"Deseja excluir o vínculo para '{desc}'?\n\n"
                                        "Na próxima importação, o sistema pedirá para vincular novamente."}]}
    if not database.excluir_vinculo_existente(vid):
        raise ErroEstoque("Não consegui excluir o vínculo (ele pode ter recebido uma compra agora). Atualize a lista e "
                          "tente de novo; se continuar, veja o log.", 500)
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: excluiu o vínculo {vid} '{desc}' ({v['fornecedor']}, produto {v['produto_id']}, "
                f"Qtd/Cx {v['fator']}, EAN '{v['ean']}').")
    return {'ok': True, 'mensagem': f"Vínculo '{desc}' excluído."}


# ---------------------------------------------------------------- ✏️ Corrigir quantidade / preço das compras
def _compras_linhas(cur, vid, item_id=None):
    sql = """
        SELECT INI.ItemNotaID, NF.NotaID, NF.NumeroNF, NF.DataEmissao, INI.Quantidade, INI.PrecoCustoUnitario,
               NF.ValorTotalNF, INI.FatorConversaoUsado, NF.ChaveAcesso
        FROM ItensNotaFiscalEntrada INI
        JOIN NotasFiscaisEntrada NF ON INI.NotaID = NF.NotaID
        WHERE INI.ProdutoFornecedorID = ? AND INI.Quantidade > 0"""
    params = [int(vid)]
    if item_id is not None:
        sql += " AND INI.ItemNotaID = ?"
        params.append(int(item_id))
    cur.execute(sql, tuple(params))
    return cur.fetchall()


def _monta_compras(cur, v, linhas):
    """O listar_compras_do_vinculo do programa (mesmos campos e regras), lendo os outros itens das notas de uma vez."""
    notas = sorted({r[1] for r in linhas})
    soma_nota = {}
    for parte in _lotes(notas):
        cur.execute(f"SELECT NotaID, Quantidade, PrecoCustoUnitario FROM ItensNotaFiscalEntrada WHERE NotaID IN "
                    f"({','.join('?' * len(parte))})", tuple(parte))
        for nota_id, q, c in cur.fetchall():
            soma_nota[nota_id] = soma_nota.get(nota_id, Decimal('0')) + _dec(q) * _dec(c)
    referencia = database._custo_referencia_produto(cur, v['produto_id']) if linhas and v['produto_id'] else None
    compras = []
    for item_id, nota_id, nf, dt, qtd, custo, total_nf, usado, chave in linhas:
        q, c = _dec(qtd), _dec(custo)
        total_nota = _dec(total_nf) if total_nf is not None else Decimal('0')
        compras.append({'ItemNotaID': item_id, 'NotaID': nota_id, 'NF': nf, 'Data': _data(dt), 'Quantidade': q, 'Custo': c,
                        'TotalItem': q * c, 'TotalNota': total_nota, 'SomaOutrosItens': soma_nota.get(nota_id, q * c) - q * c,
                        'MaiorQueNota': database._item_maior_que_nota(q * c, total_nota),
                        'Fator': database._fator_item(usado, v['fator']), 'ChaveAcesso': (chave or '').strip(),
                        'Bonificacao': c <= 0, 'Referencia': referencia,
                        'ForaDoNormal': bool(referencia) and database._fora_do_normal(c, referencia),
                        'Multiplicador': database.sugestao_qtd_cx(c, referencia) if referencia else None})
    compras.sort(key=lambda r: (r['Data'] or date.min, r['ItemNotaID'] or 0), reverse=True)
    return compras, referencia


def _textos_compra(c):
    """O que a tela preenche: embalagens, Qtd/Cx e preço de 1 embalagem (como na nota)."""
    f = c['Fator']
    return {'emb': _qtd(c['Quantidade'] / f), 'qtd_cx': _fator_txt(f), 'preco': _fmt_preco(c['Custo'] * f)}


def _alerta_compra(c, fator_vinculo):
    if c['MaiorQueNota']:
        return "💸 Mais caro que a nota inteira!", 'errado'
    if c['Bonificacao']:
        return "bonificação (custo zero)", ''
    if c['ForaDoNormal'] and c.get('Referencia'):
        razao = c['Custo'] / c['Referencia']
        vezes = (f"{_qtd(razao.quantize(Decimal('0.1')))}x o normal" if razao >= 1 else
                 f"{_qtd((1 / razao).quantize(Decimal('0.1')))}x menor que o normal")
        return f"⚠️ custo {vezes}: Qtd/Cx errado?", 'errado'
    if c['Fator'] != fator_vinculo:
        return f"entrou com Qtd/Cx {_fator_txt(c['Fator'])} (o vínculo usa {_fator_txt(fator_vinculo)})", 'diferente'
    return "", ''


def _dica_compra(c, fator_vinculo, unidade):
    """💡 A ajuda do programa: pelo total da nota (item mais caro que a nota) ou pelo custo ~N vezes o normal (Qtd/Cx)."""
    f = c['Fator']
    emb = c['Quantidade'] / f
    if c['MaiorQueNota'] and c['TotalNota'] > 0 and emb > 0:
        sobra = c['TotalNota'] - c['SomaOutrosItens']
        if sobra > 0:
            preco = (sobra / emb).quantize(Decimal('0.01'))
            return {'texto': f"💡 Pelo total da nota ({_reais(c['TotalNota'])}) menos os outros itens "
                             f"({_reais(c['SomaOutrosItens'])}), sobram {_reais(sobra)} para este item = ~{_reais(preco)} por "
                             "embalagem. Confira no DANFE.",
                    'preco': _fmt_preco(preco)}
    elif c.get('Multiplicador'):
        k = c['Multiplicador']
        nova_qtd, novo_custo = c['Quantidade'] * k, c['Custo'] / k
        emb_b, f_b = emb, f * k                                    # mantém as embalagens (Qtd/Cx x k)
        emb_a, f_a = nova_qtd / fator_vinculo, fator_vinculo       # ou usa o Qtd/Cx do vínculo

        def inteiro(x):
            return abs(x - x.to_integral_value()) < Decimal('0.001')
        emb_s, f_s = (emb_b, f_b) if inteiro(emb_b) and inteiro(f_b) else (emb_a, f_a)
        return {'texto': f"💡 O custo desta compra ({_reais(c['Custo'])} por {unidade}) está "
                         f"~{_qtd((c['Custo'] / c['Referencia']).quantize(Decimal('0.1')))}x o normal deste produto "
                         f"({_reais(c['Referencia'])}): parece que entrou com o Qtd/Cx errado. Sugestão: {_qtd(emb_s)} "
                         f"embalagem(ns) × {_fator_txt(f_s)} = {_qtd(nova_qtd)} {unidade} a {_reais(novo_custo)} cada (o total não muda).",
                'emb': _qtd(emb_s), 'qtd_cx': _fator_txt(f_s), 'preco': _fmt_preco(novo_custo * f_s)}
    return None


def compras_do_vinculo(vinculo_id):
    """A janela 'Corrigir quantidade e preço': todas as compras do vínculo, da mais nova para a mais antiga."""
    vid = _id(vinculo_id, "o vínculo")
    _colunas_novas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        v = _vinculo_linha(cur, vid)
        compras, referencia = _monta_compras(cur, v, _compras_linhas(cur, vid))
    finally:
        conn.close()
    un, fv = v['unidade'], v['fator']
    saida = []
    for c in compras:
        f = c['Fator']
        alerta, nivel = _alerta_compra(c, fv)
        emb = c['Quantidade'] / f
        saida.append({
            'item_id': c['ItemNotaID'], 'nf': c['NF'], 'data': _iso(c['Data']), 'qtd': _num(c['Quantidade'], 3),
            'custo': _num(c['Custo'], 6), 'fator': _num(f), 'emb': _num(emb, 3), 'preco_emb': _num(c['Custo'] * f, 4),
            'total_item': _num(c['TotalItem'], 2), 'total_nota': _num(c['TotalNota'], 2),
            'maior': c['MaiorQueNota'], 'bonificacao': c['Bonificacao'], 'fora': c['ForaDoNormal'],
            'alerta': alerta, 'nivel': nivel, 'textos': _textos_compra(c), 'dica': _dica_compra(c, fv, un),
            'tem_chave': len(_so_digitos(c['ChaveAcesso'])) == 44,
            'como_esta': f"Como está:  NF {c['NF']} de {_data_br(c['Data']) or '?'}  —  {_qtd(emb)} embalagem(ns) × {_fator_txt(f)} = "
                         f"{_qtd(c['Quantidade'])} {un} a {_reais(c['Custo'])} cada  (total do item {_reais(c['TotalItem'])})",
        })
    return {'vinculo': {'id': v['id'], 'descricao': v['descricao'], 'fornecedor': v['fornecedor'], 'produto': v['produto'],
                        'produto_id': v['produto_id'], 'unidade': un, 'fator': _num(fv), 'fator_txt': _fator_txt(fv)},
            'referencia': _num(referencia, 6), 'compras': saida,
            'diferentes': sum(1 for c in compras if c['Fator'] != fv)}


def _pasta_xml_sefaz():
    """A pasta dos XMLs baixados da SEFAZ (a mesma do programa e do app de compras)."""
    try:
        import nfe_distribuicao
        return nfe_distribuicao.pasta_xml()
    except Exception as e:
        logger.info(f"[ESTOQUE WEB] nfe_distribuicao indisponível ({e}); usando a pasta configurada.")
        import config
        pasta = getattr(config, 'NFE_PASTA_XML', None) or 'notas_xml_sefaz'
        return pasta if os.path.isabs(pasta) else os.path.join(PASTA, pasta)


def _item_no_xml(v, compra):
    """O _item_da_compra_no_xml do programa: acha, no XML da nota (pasta da SEFAZ), o item desta compra.
    Devolve {'Quantidade' (a da conferência do app, se houver), 'QuantidadeNota', 'Preco', 'Bonificacao', 'Conferida'},
    None (XML não está na pasta / não achou o item) ou 'sem_conferencia' (o banco não respondeu)."""
    chave = _so_digitos(compra.get('ChaveAcesso'))
    if len(chave) != 44:
        return None
    pasta = _pasta_xml_sefaz()
    caminho = next((c for c in (os.path.join(pasta, f"{chave}.xml"), os.path.join(pasta, 'importadas', f"{chave}.xml"))
                    if os.path.isfile(c)), None)
    if not caminho:
        return None
    import nota_xml
    try:
        _cab, itens = nota_xml.ler_xml_nota_fiscal(caminho)
    except Exception as e:
        logger.warning(f"[ESTOQUE WEB] XML {chave} ilegível: {e}")
        return None
    desc = v['descricao'].strip() if v['descricao'] != 'Sem Descrição' else ''
    cod, ean = v['codigo'], v['ean']

    def pontos(it):
        p = 0
        if desc and (it.get('DescricaoXML') or '').strip() == desc:
            p += 4
        if cod and str(it.get('cProd') or '').strip() == cod:
            p += 2
        if ean and (it.get('cEAN') or '').strip() == ean:
            p += 1
        return p
    candidatos = [it for it in itens if pontos(it) > 0]
    if not candidatos:
        return None
    bonif = bool(compra.get('Bonificacao'))
    total = compra['Quantidade'] * compra['Custo']
    it = min(candidatos, key=lambda it: (
        -pontos(it), (nota_xml.tipo_item_por_cfop(it.get('CFOP')) == 'bonificacao') != bonif,
        abs(Decimal(str(it['Quantidade'])) * Decimal(str(it['PrecoCustoUnitario'])) - total)))
    qtd_nota = Decimal(str(it['Quantidade']))
    try:
        conf = database.conferencias_recebimento([chave], levantar_erro=True).get(chave)
    except Exception as e:
        logger.warning(f"[ESTOQUE WEB] conferência da nota {chave}: {e}")
        return 'sem_conferencia'
    chegou = conf['itens'].get(it.get('NItem')) if conf else None
    return {'Quantidade': chegou if chegou is not None else qtd_nota, 'QuantidadeNota': qtd_nota,
            'Preco': Decimal(str(it['PrecoCustoUnitario'])),
            'Bonificacao': nota_xml.tipo_item_por_cfop(it.get('CFOP')) == 'bonificacao', 'Conferida': chegou is not None}


def xml_da_compra(vinculo_id, item_id):
    """📄 'No XML da nota: ...' e os valores para o botão 'Usar valores do XML'."""
    vid, iid = _id(vinculo_id, "o vínculo"), _id(item_id, "a compra")
    _colunas_novas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        v = _vinculo_linha(cur, vid)
        linhas = _compras_linhas(cur, vid, iid)
        if not linhas:
            raise ErroEstoque("Compra não encontrada (pode ter sido apagada ou mudada de vínculo). Atualize a lista.", 409)
        compra = _monta_compras(cur, v, linhas)[0][0]
    finally:
        conn.close()
    try:
        x = _item_no_xml(v, compra)
    except Exception as e:
        logger.warning(f"[ESTOQUE WEB] XML da compra {iid}: {e}", exc_info=True)
        x = None
    if x == 'sem_conferencia':
        return {'achou': False, 'texto': "📄 Não consegui ler a conferência desta nota no app agora: confira no DANFE (papel da nota)."}
    if not x:
        return {'achou': False, 'texto': "📄 O XML desta nota não está na pasta da SEFAZ: confira no DANFE (papel da nota)."}
    extra = (f"  (na conferência do app chegaram {_qtd(x['Quantidade'])} de {_qtd(x['QuantidadeNota'])})"
             if x['Conferida'] and x['Quantidade'] != x['QuantidadeNota'] else "")
    return {'achou': True,
            'texto': f"📄 No XML da nota: {_qtd(x['QuantidadeNota'])} embalagem(ns) × {_reais(x['Preco'])} = "
                     f"{_reais(x['QuantidadeNota'] * x['Preco'])}{' (bonificação)' if x['Bonificacao'] else ''}{extra}",
            'emb': _qtd(x['Quantidade']), 'preco': _fmt_preco(Decimal('0') if compra['Bonificacao'] else x['Preco'])}


def _valor_campo(texto, mostrado, exato, nome, permitir_zero):
    """Número digitado; o campo que ficou como a tela preencheu vale o valor EXATO gravado (sem o arredondamento da tela)."""
    if str(texto if texto is not None else '').strip() == mostrado:
        return exato
    return _decimal(texto, nome, permitir_zero=permitir_zero)


def corrigir_compra(vinculo_id, item_id, dados, usuario):
    """'💾 Salvar esta compra': digita como está na NOTA (embalagens × Qtd/Cx × preço de 1 embalagem)."""
    dados = dados or {}
    vid, iid = _id(vinculo_id, "o vínculo"), _id(item_id, "a compra")
    _colunas_novas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        v = _vinculo_linha(cur, vid)
        linhas = _compras_linhas(cur, vid, iid)
        if not linhas:
            raise ErroEstoque("Compra não encontrada (pode ter sido apagada ou mudada de vínculo). Atualize a lista.", 409)
        c = _monta_compras(cur, v, linhas)[0][0]
    finally:
        conn.close()
    textos = _textos_compra(c)
    antes = dados.get('antes')
    if isinstance(antes, dict) and any(str(antes.get(k) or '') != textos[k] for k in ('emb', 'qtd_cx', 'preco')):
        raise ErroEstoque("Esta compra foi mudada (em outra tela ou no programa do PC) enquanto você editava. "
                          "Atualize a lista para ver como ficou.", 409)
    f0, un, fv = c['Fator'], v['unidade'], v['fator']
    emb = _valor_campo(dados.get('emb'), textos['emb'], c['Quantidade'] / f0, "Embalagens", False)
    f = _valor_campo(dados.get('qtd_cx'), textos['qtd_cx'], f0, "Unidades por embalagem", False)
    preco = _valor_campo(dados.get('preco'), textos['preco'], c['Custo'] * f0, "Preço de 1 embalagem", True)
    if f != f0:
        f = f.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)       # a coluna guarda 4 casas
        if f <= 0:
            raise ErroEstoque("O campo 'Unidades por embalagem' deve ser maior que zero.")
        if f > MAX_FATOR:
            raise ErroEstoque("Unidades por embalagem: número grande demais (no máximo 100.000). Confira o número.")
    qtd, custo = emb * f, preco / f
    if abs(qtd - c['Quantidade']) < Decimal('0.0005') and abs(custo - c['Custo']) < Decimal('0.00005') and f == f0:
        raise ErroEstoque("Nada mudou: os valores são os mesmos que já estão gravados.")
    qtd_g, custo_g = qtd.quantize(Decimal('0.001')), custo.quantize(Decimal('0.0001'))   # como o corrigir_compra grava
    if qtd_g <= 0:
        raise ErroEstoque("A quantidade fica zero (menos de 0,001) depois de arredondar. Confira os números.")
    total = qtd_g * custo_g                 # o total do item como vai ficar gravado (o TotalItem é quantidade × custo)
    if not _confirmou(dados, 'corrigir_compra'):
        aviso = (f"\n\n⚠️ O TOTAL do item muda de {_reais(c['TotalItem'])} para {_reais(total)}. Confira no DANFE."
                 if abs(total - c['TotalItem']) >= Decimal('0.02') else "")
        return {'perguntas': [{'chave': 'corrigir_compra', 'titulo': "Corrigir esta compra",
                               'texto': f"NF {c['NF']} — {v['descricao']}\n\nComo está:  {_qtd(c['Quantidade'])} {un} a "
                                        f"{_reais(c['Custo'])}\nVai ficar:  {_qtd(emb)} × {_fator_txt(f)} = {_qtd(qtd_g)} {un} a "
                                        f"{_reais(custo_g)}{aviso}\n\n{TEXTO_FECHADO}\n\nConfirmar?"}]}
    ok, msg = database.corrigir_compra(iid, qtd, custo, f)
    if not ok:
        status = (409 if 'não encontrada' in msg else 503 if 'conexão' in msg else
                  400 if msg.startswith(('A quantidade', 'O custo', 'O Qtd/Cx', 'Este item')) else 500)
        raise ErroEstoque(_amigavel(msg, "Não consegui gravar a correção (nada foi mudado). Tente de novo; se continuar, veja o log."),
                          status)
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: corrigiu a compra {iid} da NF {c['NF']} (vínculo {vid} '{v['descricao']}'): "
                f"qtd {c['Quantidade']} -> {qtd_g}, custo {c['Custo']} -> {custo_g}, Qtd/Cx {f0} -> {f}.")
    return {'ok': True, 'mensagem': f"Compra corrigida: NF {c['NF']} • {v['descricao']} → {_qtd(qtd_g)} {un} a {_reais(custo_g)}.",
            'aviso': AVISO_RECALCULAR, 'fator_diferente': f != fv, 'fator_compra': _fator_txt(f), 'fator_vinculo': _fator_txt(fv),
            'unidade': un}


def fator_em_todas(vinculo_id, dados, usuario):
    """'Usar o Qtd/Cx do vínculo em todas as compras': as compras que entraram com outro Qtd/Cx passam para o do vínculo
    (quantidade × novo/antigo e custo × antigo/novo: o total de cada compra não muda)."""
    dados = dados or {}
    vid = _id(vinculo_id, "o vínculo")
    _colunas_novas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        v = _vinculo_linha(cur, vid)
        if 'fator' in dados and str(dados.get('fator') or '').strip() != _fator_txt(v['fator']):
            raise ErroEstoque("O Qtd/Cx deste vínculo mudou (em outra tela ou no programa do PC) enquanto você editava. "
                              "Atualize a lista.", 409)
        previa = _previa_fator(cur, vid, v['fator'])
    finally:
        conn.close()
    fator, un = v['fator'], v['unidade']
    if not previa:
        raise ErroEstoque(f"Nada a mudar: todas as compras já estão com Qtd/Cx {_fator_txt(fator)}.")
    if not _confirmou(dados, 'usar_em_todas'):
        exemplos = "\n".join(f"  • NF {p['nf']}: {_qtd(p['qtd'])} a {_reais(p['custo'])}  →  {_qtd(p['qtd_nova'])} a "
                             f"{_reais(p['custo_novo'])}" for p in previa[:6])
        mais = f"\n  ... e mais {len(previa) - 6}" if len(previa) > 6 else ""
        return {'perguntas': [{'chave': 'usar_em_todas', 'titulo': "Usar o Qtd/Cx em todas as compras",
                               'texto': f"{len(previa)} compra(s) entraram com outro Qtd/Cx e vão passar para {_fator_txt(fator)} "
                                        f"{un} por embalagem:\n{exemplos}{mais}\n\n"
                                        f"{_frase_total(previa, 'O total de cada compra não muda.')} Confirmar?"}]}
    if not database.atualizar_vinculo_existente(vid, v['produto_id'], fator, recalcular_compras=True):
        raise ErroEstoque("Não consegui corrigir as compras (nada foi mudado). Tente de novo; se continuar, veja o log.", 500)
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: passou {len(previa)} compra(s) do vínculo {vid} '{v['descricao']}' para o "
                f"Qtd/Cx {fator}.")
    return {'ok': True, 'aviso': AVISO_RECALCULAR,
            'mensagem': f"{len(previa)} compra(s) de '{v['descricao']}' passaram para Qtd/Cx {_fator_txt(fator)}."}


# ---------------------------------------------------------------- 🧹 Juntar vínculos duplicados
def juntar_vinculos(dados, usuario):
    """Junta grupos de vínculos repetidos: as compras dos outros passam para o que FICA e os outros são apagados.
    dados = {'grupos': [{'manter': id, 'juntar': [ids], 'numero': n}], 'confirmar': [...]}. Vários grupos = 'Juntar os
    grupos com o mesmo Qtd/Cx' (um de cada vez no banco: se um falhar, os outros continuam juntados)."""
    dados = dados or {}
    pedidos_brutos = dados.get('grupos')
    if not isinstance(pedidos_brutos, list) or not pedidos_brutos:
        raise ErroEstoque("Escolha o grupo que quer juntar.")
    if len(pedidos_brutos) > MAX_GRUPOS:
        raise ErroEstoque(f"São grupos demais de uma vez (no máximo {MAX_GRUPOS}).")
    pedidos, vistos = [], set()
    for g in pedidos_brutos:
        if not isinstance(g, dict):
            raise ErroEstoque("Lista inválida. Atualize a página.")
        manter = _id(g.get('manter'), "o vínculo que fica")
        lista = g.get('juntar')
        if not isinstance(lista, list):
            raise ErroEstoque("Lista inválida. Atualize a página.")
        juntar = []
        for x in lista:
            n = _id(x, "o vínculo")
            if n != manter and n not in juntar:
                juntar.append(n)
        if not juntar:
            raise ErroEstoque("Nada para juntar: o grupo precisa de pelo menos um cadastro repetido.")
        if vistos & ({manter} | set(juntar)):
            raise ErroEstoque("O mesmo vínculo apareceu em dois grupos. Atualize a página.")
        vistos |= {manter} | set(juntar)
        try:
            numero = int(g.get('numero')) if g.get('numero') not in (None, '') else None
        except (TypeError, ValueError):
            numero = None
        pedidos.append((manter, juntar, numero))
    _colunas_novas()          # antes: o juntar_vinculos do programa prepara a coluna no meio da gravação
    info = {}
    conn = _conexao()
    try:
        cur = conn.cursor()
        for parte in _lotes(sorted(vistos)):
            cur.execute(f"""
                SELECT PF.ProdutoFornecedorID, PF.FornecedorID, PF.ProdutoID, PF.DescricaoXML, PF.FatorConversao, F.CNPJ
                FROM ProdutosFornecedor PF LEFT JOIN Fornecedores F ON PF.FornecedorID = F.FornecedorID
                WHERE PF.ProdutoFornecedorID IN ({','.join('?' * len(parte))})""", tuple(parte))
            for r in cur.fetchall():
                info[r[0]] = {'forn': r[1], 'prod': r[2], 'desc': r[3] or 'Sem Descrição',
                              'fator': database._fator_item(None, r[4]), 'interno': database.e_fornecedor_interno(r[5])}
    finally:
        conn.close()
    for manter, juntar, numero in pedidos:
        ids = [manter] + juntar
        if any(i not in info for i in ids):
            raise ErroEstoque("Algum vínculo não foi encontrado (a lista pode estar desatualizada). Atualize a página.", 409)
        if any(info[i]['interno'] for i in ids):
            raise ErroEstoque("O vínculo do custo manual (fornecedor interno) não é juntado.")
        if info[manter]['prod'] is None or len({(info[i]['forn'], info[i]['prod']) for i in ids}) != 1:
            raise ErroEstoque("Só é possível juntar vínculos do MESMO fornecedor e do MESMO produto.")

    def fatores(manter, juntar):
        return sorted({info[i]['fator'] for i in [manter] + juntar})
    if len(pedidos) > 1:
        revisar = [p for p in pedidos if len(fatores(p[0], p[1])) > 1]
        if revisar:
            raise ErroEstoque("Grupos com Qtd/Cx DIFERENTES precisam ser revistos e juntados um por um "
                              f"({', '.join('Grupo ' + str(p[2]) for p in revisar if p[2]) or 'confira a lista'}).")
    if not _confirmou(dados, 'juntar'):
        if len(pedidos) == 1:
            manter, juntar, numero = pedidos[0]
            fs = fatores(manter, juntar)
            aviso = (f"\n\n⚠️ Os Qtd/Cx são diferentes ({', '.join(_fator_txt(f) for f in fs)}). Depois de juntar, as PRÓXIMAS "
                     f"notas usarão o Qtd/Cx {_fator_txt(info[manter]['fator'])} do vínculo mantido. As compras já gravadas não mudam."
                     if len(fs) > 1 else "")
            texto = (f"Juntar os {len(juntar) + 1} cadastros do {'Grupo ' + str(numero) if numero else 'grupo'} no ID {manter} "
                     f"('{info[manter]['desc']}')?{aviso}")
            titulo = "Juntar grupo"
        else:
            texto = (f"Juntar {len(pedidos)} grupo(s)? {sum(len(p[1]) for p in pedidos)} cadastro(s) repetido(s) serão unidos ao "
                     "cadastro marcado como MANTER de cada grupo.\n\nNenhuma compra é perdida e nenhuma quantidade ou custo muda.")
            titulo = "Juntar duplicados"
        return {'perguntas': [{'chave': 'juntar', 'titulo': titulo, 'texto': texto}]}

    feitos, erros, ultima = 0, [], ''
    for manter, juntar, numero in pedidos:
        ok, msg = database.juntar_vinculos(manter, juntar)
        nome = f"Grupo {numero}" if numero else f"ID {manter}"
        if ok:
            feitos += 1
            ultima = msg
            logger.info(f"[ESTOQUE WEB] {_quem(usuario)}: juntou os vínculos {juntar} no vínculo {manter} '{info[manter]['desc']}'.")
        else:
            erros.append((nome, msg))
            logger.warning(f"[ESTOQUE WEB] juntar vínculos {juntar} em {manter}: {msg}")
    if len(pedidos) == 1:
        if not feitos:
            msg = erros[0][1]
            status = 409 if 'não foi encontrado' in msg else 503 if 'conexão' in msg else 400 if msg.startswith('Só é possível') else 500
            raise ErroEstoque(_amigavel(msg, "Não consegui juntar (nada foi mudado; veja o log). Tente de novo."), status)
        return {'ok': True, 'mensagem': ultima}
    return {'ok': True, 'mensagem': f"{feitos} grupo(s) de duplicados juntado(s).",
            'erros': [f"{n}: {_amigavel(m, 'erro no banco de dados (veja o log).')}" for n, m in erros[:10]]}
