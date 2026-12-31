# ==============================================================================
# == gestao_notas.py - [GESTÃO WEB] 🧾 Notas: a entrada das notas fiscais (XML) no estoque
# ==============================================================================
# A aba "Importação XML" do programa do PC (gestao_estoque_main.py) no navegador: Gestão › 📦 Estoque › 🧾 Notas
# (só gestor, mesmo login do app de compras). As notas são os XMLs da pasta da SEFAZ (os que o robô baixa e os que
# você envia pela página), a mesma pasta do botão "Notas baixadas da SEFAZ" do programa e do App › Receber.
#
# As REGRAS são as do programa (e do App › Receber), com as mesmas funções do database.py e do nota_xml.py:
#   - custo de cada item = o do XML com ST, FCP-ST, IPI, frete, seguro e outras despesas (o que vem só no TOTAL da
#     nota é dividido entre os itens); bonificação entra com custo zero; comodato/remessa e nota de devolução ficam fora;
#   - nota conferida no app de compras entra com a quantidade que CHEGOU;
#   - o item é reconhecido pelo vínculo (DE/PARA): descrição, código do fornecedor ou EAN (buscar_vinculo_inteligente);
#   - quantidade no estoque = quantidade da nota x Qtd/Cx; custo por unidade = custo da nota / Qtd/Cx;
#   - nota salva INCOMPLETA fica "faltam N itens" e volta só com os itens que faltam (eles entram na MESMA nota);
#   - fornecedor que ainda não existe é cadastrado com o nome do XML quando o 1º item é vinculado.
#
# O que a Web faz a mais (para não estragar dados sem querer):
#   - item com vínculo SEM produto do estoque (ou com produto apagado) não entra calado: fica para arrumar o vínculo;
#   - ao salvar, confere se a nota mudou desde que a tela abriu (outro vínculo, outro Qtd/Cx, conferência terminada
#     no app): se mudou, não grava e mostra de novo;
#   - o 'Sem vínculo' da lista conta só os itens que entram no estoque (sem comodato e sem o que não chegou);
#   - XML enviado pela página: só NF-e com chave de 44 números e sem DOCTYPE/ENTITY (proteção contra XML malicioso);
#     ele é guardado com o nome da chave (o nome do arquivo enviado não é usado para nada);
#   - "Recalcular custos" usa a quantidade que entrou no estoque (a conferida no app, quando é o caso), não a da nota
#     inteira (o programa aumentava o custo de nota conferida com falta).
# ==============================================================================
import base64
import binascii
import copy
import hashlib
import io
import json
import logging
import math
import os
import re
import threading
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

import database
import gestao_estoque as GE
import nota_xml
from gestao_estoque import ErroEstoque
from texto_produto import sugerir_nome_limpo

logger = logging.getLogger(__name__)

RE_ARQUIVO = re.compile(r'(\d{44})\.xml')
MAX_ARQUIVOS = 50                    # por envio (a página manda em lotes menores)
MAX_BYTES_XML = 3 * 1024 * 1024      # uma NF-e tem poucos KB; 3 MB é folga para nota com centenas de itens
MAX_NOTAS = 200
MAX_ITENS_CUSTO = 5000
LIMITE_ALERTA = Decimal('40')        # 🧮 ajuste pelo valor da nota: acima disso provavelmente não é só imposto
LIMITE_NUMERO = Decimal('1E12')      # nenhum valor ou quantidade de NF-e chega perto disso
PERIODOS = {'3m': 3, '12m': 12, 'tudo': None}
NOMES_RATEIO = {'vST': 'ST', 'vFCPST': 'FCP-ST', 'vFrete': 'frete', 'vSeg': 'seguro', 'vOutro': 'outras despesas',
                'vIPI': 'IPI', 'vDesc': 'desconto'}
MSG_BANCO = "Sem conexão com o banco de dados. Tente de novo em alguns segundos."
MSG_SUMIU = ("O XML desta nota não está mais na lista (foi salva ou tirada da lista em outra tela ou no programa do PC). "
             "Atualize a lista.")

_trava_vinculo = threading.Lock()    # dois toques em "Vincular" não criam dois vínculos
_trava_custos = threading.Lock()
_trava_local = threading.Lock()      # se o recebimento.py não carregar (o App › Receber usa a mesma trava para lançar)
_trava_cache = threading.Lock()
_cache = {}                          # caminho -> ((mtime, tamanho), (cabeçalho, itens) ou None, erro)


class _Ilegivel(Exception):
    pass


# ------------------------------------------------------------------------------
# Pasta e arquivos
# ------------------------------------------------------------------------------
def _trava_salvar():
    try:
        import recebimento
        return recebimento._trava_lancamento
    except Exception:
        return _trava_local


def _colunas_ou_503():
    """As colunas das notas (ItensPendentes, ChaveAcesso...) conferidas. Sem isso o database.notas_incompletas() devolve
    vazio e o 'já lançada' compara só pelo número: a lista tiraria da pasta as notas salvas INCOMPLETAS."""
    try:
        database._garantir_colunas_estoque()
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] colunas das notas não conferidas: {e}")
        raise ErroEstoque(MSG_BANCO, 503)


def _pasta():
    pasta = GE._pasta_xml_sefaz()
    try:
        os.makedirs(os.path.join(pasta, 'importadas'), exist_ok=True)
    except OSError as e:
        logger.error(f"[ESTOQUE WEB] pasta das notas {pasta}: {e}")
        raise ErroEstoque("Não consegui abrir a pasta das notas (XML) no servidor. Veja o log.", 500)
    return pasta


def _chave(valor):
    c = str(valor if valor is not None else '').strip()
    if not re.fullmatch(r'\d{44}', c):
        raise ErroEstoque("Nota inválida. Atualize a lista.")
    return c


def _arquivo(pasta, chave):
    """(caminho, está na pasta principal = na lista) do XML da nota, ou (None, False)."""
    for sub, principal in (('', True), ('importadas', False)):
        caminho = os.path.join(pasta, sub, f"{chave}.xml")
        if os.path.isfile(caminho):
            return caminho, principal
    return None, False


def _numeros_ok(obj):
    """False se o XML tem um número estranho (NaN, infinito ou gigante): a nota vira 'XML com defeito' (antes um arquivo
    assim derrubava a lista inteira)."""
    if isinstance(obj, Decimal):
        return obj.is_finite() and abs(obj) < LIMITE_NUMERO
    if isinstance(obj, float):
        return math.isfinite(obj) and abs(obj) < float(LIMITE_NUMERO)
    if isinstance(obj, dict):
        return all(_numeros_ok(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return all(_numeros_ok(v) for v in obj)
    return True


def _ler(caminho, guardar=True):
    """(cabeçalho, itens) do nota_xml.ler_xml_nota_fiscal, guardados enquanto o arquivo não muda (cópia a cada uso).
    guardar=False: usa o que já está guardado, mas não guarda (o 🧾 Recalcular de 'todas as datas' lê milhares de XMLs)."""
    st = os.stat(caminho)
    marca = (st.st_mtime_ns, st.st_size)
    with _trava_cache:
        guardado = _cache.get(caminho)
    if guardado and guardado[0] == marca:
        if guardado[1] is None:
            raise _Ilegivel(guardado[2])
        return copy.deepcopy(guardado[1])
    try:                                 # arquivo preso (antivírus, o robô gravando): erro passageiro, não fica guardado
        with open(caminho, 'rb') as f:   # como 'com defeito'
            f.read(1)
    except FileNotFoundError:            # acabou de sair da pasta (salva em outra tela ou no programa do PC)
        raise
    except OSError as e:
        logger.warning(f"[ESTOQUE WEB] não consegui abrir o XML {os.path.basename(caminho)}: {e.strerror or type(e).__name__}")
        raise _Ilegivel("não consegui abrir o arquivo agora (tente de novo daqui a pouco)")
    try:
        dados = nota_xml.ler_xml_nota_fiscal(caminho)
        erro = None
        if not _numeros_ok(dados):
            logger.warning(f"[ESTOQUE WEB] XML {os.path.basename(caminho)}: número inválido (NaN, infinito ou gigante).")
            dados, erro = None, "o XML tem um número inválido (arquivo alterado ou com defeito)"
    except Exception:                    # o nota_xml já escreveu o erro no log (uma vez por versão do arquivo)
        dados, erro = None, "o XML está com defeito (não abre)"
    if guardar or dados is None:
        with _trava_cache:
            if len(_cache) > 5000:
                _cache.clear()
            _cache[caminho] = (marca, copy.deepcopy(dados) if dados else None, erro)
    if dados is None:
        raise _Ilegivel(erro)
    return dados


def _arquivar(pasta, chave):
    """O XML sai da lista: vai para a subpasta 'importadas' (como o programa e o App › Receber fazem)."""
    origem = os.path.join(pasta, f"{chave}.xml")
    if not os.path.isfile(origem):
        return False
    try:
        os.replace(origem, os.path.join(pasta, 'importadas', f"{chave}.xml"))
    except OSError as e:
        logger.warning(f"[ESTOQUE WEB] não deu para mover {chave}.xml para 'importadas': {e}")
        return False
    try:
        import recebimento
        recebimento._cache_xml.pop(origem, None)
    except Exception:
        pass
    return True


# ------------------------------------------------------------------------------
# Banco: uma conexão para a nota (ou a lista) inteira
# ------------------------------------------------------------------------------
def _vinculo_inteligente(cur, fornecedor_id, descricao_xml, cprod=None, ean=None):
    """O database.buscar_vinculo_inteligente (a MESMA busca, com as MESMAS regras) num cursor já aberto: o programa abria
    uma conexão por item. 1) descrição exata; 2) código do fornecedor; 3) EAN (2 e 3 só se apontam para UM produto e UM
    Qtd/Cx). Devolve {'ProdutoFornecedorID', 'ProdutoID', 'Fator', 'Como'} ou None."""
    cur.execute("SELECT ProdutoFornecedorID, ProdutoID, FatorConversao FROM ProdutosFornecedor "
                "WHERE FornecedorID = ? AND DescricaoXML = ?", (fornecedor_id, descricao_xml))
    linha = cur.fetchone()
    if linha:
        return {'ProdutoFornecedorID': linha[0], 'ProdutoID': linha[1], 'Fator': linha[2], 'Como': 'descricao'}
    tentativas = []
    codigo = database._codigo_valido(cprod)
    if codigo:
        tentativas.append(('codigo', "CodigoFornecedor = ?", codigo))
    ean_ok = database._ean_valido(ean)
    if ean_ok:
        tentativas.append(('ean', "EAN = ?", ean_ok))
    for como, condicao, valor in tentativas:
        cur.execute(f"SELECT ProdutoFornecedorID, ProdutoID, FatorConversao FROM ProdutosFornecedor "
                    f"WHERE FornecedorID = ? AND ProdutoID IS NOT NULL AND {condicao}", (fornecedor_id, valor))
        achados = cur.fetchall()
        if not achados:
            continue
        produtos = {a[1] for a in achados}
        fatores = {database._dec(a[2]) if a[2] is not None else Decimal('1') for a in achados}
        if len(produtos) == 1 and len(fatores) == 1:
            mais_novo = max(achados, key=lambda a: a[0])
            return {'ProdutoFornecedorID': mais_novo[0], 'ProdutoID': mais_novo[1], 'Fator': mais_novo[2], 'Como': como}
    return None


class _Banco:
    def __init__(self, cur):
        self.cur = cur
        self._forn, self._nomes, self._vinc, self._prod = {}, {}, {}, {}

    def fornecedor(self, cnpj):
        """O database.buscar_fornecedor_por_cnpj (mesma consulta); erro do banco SOBE (lá virava 'fornecedor novo')."""
        if not cnpj:
            return None
        if cnpj not in self._forn:
            self.cur.execute("SELECT FornecedorID FROM Fornecedores WHERE CNPJ = ?", (cnpj,))
            r = self.cur.fetchone()
            self._forn[cnpj] = r[0] if r else None
        return self._forn[cnpj]

    def nome_fornecedor(self, fornecedor_id):
        if fornecedor_id not in self._nomes:
            self.cur.execute("SELECT NomeFantasia FROM Fornecedores WHERE FornecedorID = ?", (fornecedor_id,))
            r = self.cur.fetchone()
            self._nomes[fornecedor_id] = ' '.join(str(r[0] or '').split()) if r else ''
        return self._nomes[fornecedor_id]

    def vinculo(self, fornecedor_id, descricao, cprod, ean):
        chave = (fornecedor_id, descricao, cprod, ean)
        if chave not in self._vinc:
            self._vinc[chave] = _vinculo_inteligente(self.cur, fornecedor_id, descricao, cprod, ean)
        return self._vinc[chave]

    def produto(self, produto_id):
        """{'id', 'nome', 'unidade', 'inativo'} ou None (produto apagado)."""
        if produto_id not in self._prod:
            try:
                self.cur.execute("SELECT NomeProduto, UnidadeMedida, Ativo FROM ProdutosEstoque WHERE ProdutoID = ?",
                                 (produto_id,))
                r = self.cur.fetchone()
                ativo = r[2] if r else None
            except Exception:            # banco antigo, sem a coluna Ativo
                self.cur.execute("SELECT NomeProduto, UnidadeMedida FROM ProdutosEstoque WHERE ProdutoID = ?", (produto_id,))
                r = self.cur.fetchone()
                ativo = None
            self._prod[produto_id] = ({'id': produto_id, 'nome': r[0] or f"Produto {produto_id}",
                                       'unidade': (r[1] or 'UN').strip() or 'UN', 'inativo': ativo is not None and not ativo}
                                      if r else None)
        return self._prod[produto_id]


def _conferencias(chaves):
    """Conferências do app (o programa: _conferencia_da_nota). Sem resposta do banco a nota NÃO pode entrar com a
    quantidade da nota em vez da que chegou: o erro sobe."""
    try:
        return database.conferencias_recebimento([c for c in chaves if c], levantar_erro=True)
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] conferências do app: {e}")
        raise ErroEstoque(MSG_BANCO, 503)


def _faltam_na_nota(banco, nota_id, fornecedor_id, itens):
    """O _itens_que_faltam_na_nota do programa: os itens do XML que ainda NÃO entraram numa nota já salva, ou None
    (nada falta, ou não dá para saber sem chutar). Nota nova: pelo número do item (NItem); antiga: só se a conta fecha."""
    cur = banco.cur
    cur.execute("SELECT ItensPendentes FROM NotasFiscaisEntrada WHERE NotaID = ?", (nota_id,))
    if not cur.fetchone():
        return None
    cur.execute("SELECT NItem, ProdutoFornecedorID, Quantidade FROM ItensNotaFiscalEntrada WHERE NotaID = ?", (nota_id,))
    gravados = [{'NItem': database._nitem(r[0]), 'ProdutoFornecedorID': r[1], 'Quantidade': database._dec(r[2])}
                for r in cur.fetchall()]
    if gravados and all(g['NItem'] for g in gravados):
        feitos = {g['NItem'] for g in gravados}
        faltam = [it for it in itens if int(it.get('NItem') or 0) not in feitos]
    else:
        if len(itens) <= len(gravados):
            return None
        restantes, faltam = list(gravados), []
        for it in itens:
            v = banco.vinculo(fornecedor_id, it['DescricaoXML'], it.get('cProd'), it.get('cEAN')) if fornecedor_id else None
            par = next((g for g in restantes if v and g['ProdutoFornecedorID'] == v['ProdutoFornecedorID']), None)
            if par:
                restantes.remove(par)
            else:
                faltam.append(it)
        if restantes or len(faltam) != len(itens) - len(gravados):
            logger.warning(f"[ESTOQUE WEB] nota {nota_id}: antiga com itens de fora, mas não dá para saber com certeza quais. "
                           "Fica como já importada.")
            return None
    return faltam or None


# ------------------------------------------------------------------------------
# Uma nota: as regras do processar_arquivos_xml do programa
# ------------------------------------------------------------------------------
def _fator_do_vinculo(v):
    f = database._dec(v.get('Fator')) if v.get('Fator') is not None else Decimal('1')
    return f if f > 0 else Decimal('1')


def _dica_fator(it):
    """'a nota diz 1 CX = 12 UN' (a quantidade 'tributável' do XML): uma pista para o Qtd/Cx."""
    try:
        q_com, q_trib = Decimal(str(it.get('Quantidade') or 0)), Decimal(str(it.get('qTrib') or 0))
        u_com, u_trib = str(it.get('uCom') or '').strip().upper(), str(it.get('uTrib') or '').strip().upper()
        if not q_com.is_finite() or not q_trib.is_finite() or q_com <= 0 or q_trib <= 0 or not u_trib or u_com == u_trib:
            return None
        razao = q_trib / q_com
        if razao <= 1 or razao > GE.MAX_FATOR:
            return None
        inteiro = razao.quantize(Decimal('1'), rounding=ROUND_HALF_UP)
        if abs(razao - inteiro) > Decimal('0.001'):
            return None
    except (ArithmeticError, ValueError, TypeError):
        return None
    return {'fator': str(int(inteiro)), 'unidade': u_trib, 'embalagem': u_com or 'embalagem',
            'texto': f"a nota diz 1 {u_com or 'embalagem'} = {int(inteiro)} {u_trib}"}


def _preparar(banco, caminho, conferencias, chave_arquivo):
    """Tudo o que a tela e o 'Salvar' precisam de uma nota (nada é gravado). Os itens ficam na ordem do XML, cada um
    com o estado: vinculado, pendente (sem vínculo), sem_produto (vínculo sem produto do estoque), ignorado (comodato/
    remessa), nao_chegou (conferência do app), ja_entrou (nota salva incompleta) ou devolucao."""
    cab, itens = _ler(caminho)
    cnpj = GE._so_digitos(cab.get('FornecedorCNPJ'))
    if not cnpj or not itens:
        raise _Ilegivel("O XML não tem o CNPJ do fornecedor ou a lista de itens.")
    chave = GE._so_digitos(cab.get('ChaveAcesso'))
    chave = chave if len(chave) == 44 else chave_arquivo
    forn_id = banco.fornecedor(cnpj)
    nome_xml = ' '.join(str(cab.get('FornecedorNome') or '').split())
    n = {'arquivo': chave_arquivo, 'chave': chave, 'numero': str(cab.get('NumeroNF') or ''), 'serie': str(cab.get('Serie') or ''),
         'cnpj': cnpj, 'fornecedor_xml': nome_xml, 'fornecedor_id': forn_id,
         'fornecedor': (banco.nome_fornecedor(forn_id) if forn_id else '') or nome_xml or cnpj,
         'emissao': GE._iso(cab.get('DataEmissao')), 'valor': database._dec(cab.get('ValorTotalNF')),
         'devolucao': cab.get('Finalidade') == '4', 'ja_salva': False, 'completar': None, 'nada_entra': None,
         'conferencia': None, 'rateio': cab.get('AjustesRateados') or {}, 'valor_fora': Decimal('0'),
         'itens': [], 'prontos': [], 'pendentes': 0, 'fechar': False, '_cab': cab, '_xml': itens}
    pares = []
    for it in itens:
        tipo = nota_xml.tipo_item_por_cfop(it.get('CFOP'))
        qtd = Decimal(str(it.get('Quantidade') or 0))
        d = {'n': it.get('NItem'), 'descricao': ' '.join(str(it.get('DescricaoXML') or '').split()),
             '_desc': it.get('DescricaoXML') or '', 'cprod': str(it.get('cProd') or '').strip(),
             'ean': str(it.get('cEAN') or '').strip(), 'ncm': str(it.get('NCM') or '').strip(), 'cfop': it.get('CFOP') or '',
             'unidade': (it.get('uCom') or '').strip().upper(), 'tipo': tipo, 'qtd_nota': qtd, 'qtd': qtd,
             'custo': Decimal('0') if tipo == 'bonificacao' else Decimal(str(it.get('PrecoCustoUnitario') or 0)),
             'estado': None, 'vinculo': None, 'qtd_estoque': None, 'custo_estoque': None, 'dica': _dica_fator(it)}
        n['itens'].append(d)
        pares.append((it, d))
    if n['devolucao']:                              # nota de devolução não é compra: fica de fora
        for d in n['itens']:
            d['estado'] = 'devolucao'
        return n
    filtrados = []
    for it, d in pares:                              # comodato/remessa saem; bonificação entra com custo zero
        if d['tipo'] == 'ignorar':
            n['valor_fora'] += it.get('ValorItemNota', Decimal('0'))
            d['estado'] = 'ignorado'
            continue
        if d['tipo'] == 'bonificacao':
            n['valor_fora'] += it.get('ValorItemNota', Decimal('0'))
            it = dict(it, PrecoCustoUnitario=Decimal('0'))
        filtrados.append((it, d))
    if not filtrados:
        n['nada_entra'] = 'comodato'
        return n
    conf = conferencias.get(chave)
    nao_chegaram = []
    if conf:                                         # conferida no app: entra o que CHEGOU (item a item, mesma regra)
        n['conferencia'] = {'status': conf.get('status'), 'por': conf.get('por')}
        novos = []
        for it, d in filtrados:
            lista, a_menos = nota_xml.aplicar_conferencia([it], conf['itens'])
            n['valor_fora'] += a_menos
            if lista:
                d['qtd'] = Decimal(str(lista[0]['Quantidade']))
                novos.append((lista[0], d))
            else:
                d['qtd'] = Decimal('0')
                d['estado'] = 'nao_chegou'
                nao_chegaram.append((it, d))
        filtrados = novos
        if not filtrados:
            nota_id = database._nota_ja_salva(banco.cur, cab.get('NumeroNF'), forn_id or 0, cab.get('Serie'), cab.get('ChaveAcesso'))
            nunca = _fechar(banco, nota_id, forn_id, nao_chegaram) if nota_id else []
            if nunca:
                ids = {id(it) for it in nunca}
                for it, d in nao_chegaram:
                    if id(it) not in ids:
                        d['estado'] = 'ja_entrou'      # entrou quando a nota foi salva (antes da conferência)
                n['completar'], n['fechar'] = nota_id, True
                return n
            n['nada_entra'] = 'nao_chegou'
            return n
    cab['ValorForaDoEstoque'] = n['valor_fora']
    nota_id = database._nota_ja_salva(banco.cur, cab.get('NumeroNF'), forn_id or 0, cab.get('Serie'), cab.get('ChaveAcesso'))
    if nota_id:                                      # já salva: volta só com os itens que faltam (ou nada)
        faltam = _faltam_na_nota(banco, nota_id, forn_id, [it for it, _ in filtrados])
        ids = {id(it) for it in (faltam or [])}
        for it, d in filtrados:
            if id(it) not in ids:
                d['estado'] = 'ja_entrou'
        if not faltam:
            if _fechar(banco, nota_id, forn_id, nao_chegaram):
                n['completar'], n['fechar'] = nota_id, True
                return n
            n['ja_salva'] = True
            return n
        filtrados = [(it, d) for it, d in filtrados if id(it) in ids]
        n['completar'] = nota_id
    for it, d in filtrados:
        v = banco.vinculo(forn_id, it['DescricaoXML'], it.get('cProd'), it.get('cEAN')) if forn_id else None
        if not v:
            d['estado'] = 'pendente'
            n['pendentes'] += 1
            continue
        fator = _fator_do_vinculo(v)
        p = banco.produto(v['ProdutoID']) if v['ProdutoID'] is not None else None
        d['vinculo'] = {'id': v['ProdutoFornecedorID'], 'produto_id': v['ProdutoID'], 'fator': fator, 'como': v['Como'],
                        'produto': p['nome'] if p else None, 'unidade': p['unidade'] if p else None,
                        'inativo': bool(p and p['inativo'])}
        if not p:
            d['estado'] = 'sem_produto'
            n['pendentes'] += 1
            continue
        d['estado'] = 'vinculado'
        d['qtd_estoque'] = nota_xml.qtd_estoque(it, fator)
        d['custo_estoque'] = Decimal(str(it['PrecoCustoUnitario'])) / fator
        n['prontos'].append({'ProdutoFornecedorID': v['ProdutoFornecedorID'], 'Quantidade': d['qtd_estoque'],
                             'PrecoCustoUnitario': d['custo_estoque'], 'FatorUsado': fator, 'NCM': it.get('NCM'),
                             'NItem': it.get('NItem'), 'cEAN': it.get('cEAN'), 'cEANTrib': it.get('cEANTrib')})
    return n


def _fechar(banco, nota_id, fornecedor_id, nao_chegaram):
    """[NOVO NA WEB] Nota salva INCOMPLETA cujo item que faltava NÃO CHEGOU (a conferência do app veio depois): não há
    mais nada para entrar, mas ela ficaria 'incompleta' para sempre (e fora do 🧮 Ajustar). Fica 'pronta para completar':
    salvar zera os itens que faltam e o valor do que não chegou vai para o 'fora do estoque'.
    nao_chegaram: pares (item do XML, item da tela). Devolve os itens do XML que nunca entraram ([] = não é o caso)."""
    if not nao_chegaram:
        return []
    banco.cur.execute("SELECT ItensPendentes FROM NotasFiscaisEntrada WHERE NotaID = ?", (nota_id,))
    r = banco.cur.fetchone()
    if not r or r[0] is None or int(r[0]) <= 0:
        return []
    return _faltam_na_nota(banco, nota_id, fornecedor_id, [it for it, _ in nao_chegaram]) or []


def _assinatura(n):
    """Muda se o que vai ser gravado mudar (vínculo, Qtd/Cx, quantidade conferida, itens que faltam)."""
    base = [n['completar'], n['pendentes'], bool(n['ja_salva']), n['nada_entra'], bool(n['fechar']),
            [[p['NItem'], p['ProdutoFornecedorID'], str(p['FatorUsado']), str(p['Quantidade']), str(p['PrecoCustoUnitario'])]
             for p in n['prontos']]]
    return hashlib.sha1(json.dumps(base, default=str).encode('utf-8')).hexdigest()[:16]


def _situacao(n):
    """(cor, texto) da coluna Situação: as do programa + as notas que não entram."""
    if n['devolucao']:
        return 'fora', "devolução: não entra no estoque"
    if n['fechar']:
        return 'pronta', "pronta para completar: o que faltava não chegou"
    if n['ja_salva']:
        return 'fora', "já está no estoque"
    if n['nada_entra'] == 'comodato':
        return 'fora', "só comodato/remessa: nada entra"
    if n['nada_entra'] == 'nao_chegou':
        return 'fora', "nada chegou (conferência do app)"
    pend = n['pendentes']
    if n['completar']:
        if not pend:
            return 'pronta', f"pronta para completar ({len(n['prontos'])} item(ns) que faltavam)"
        return 'incompleta', f"salva INCOMPLETA: falta vincular {pend} item(ns)"
    if not pend:
        return 'pronta', "pronta para salvar"
    if not n['fornecedor_id']:
        return 'pendente', "fornecedor novo"
    return 'pendente', f"falta vincular {pend} item(ns)"


def _resumo(n):
    cor, situacao = _situacao(n)
    return {'chave': n['arquivo'], 'numero': n['numero'], 'serie': n['serie'], 'fornecedor': n['fornecedor'],
            'fornecedor_xml': n['fornecedor_xml'], 'cnpj': n['cnpj'], 'fornecedor_novo': not n['fornecedor_id'],
            'emissao': n['emissao'], 'valor': GE._num(n['valor'], 2), 'itens': len(n['itens']),
            'sem_vinculo': n['pendentes'], 'vinculados': len(n['prontos']), 'conferencia': n['conferencia'],
            'situacao': situacao, 'cor': cor, 'assinatura': _assinatura(n), 'pode_salvar': bool(n['prontos'] or n['fechar']),
            'completar': bool(n['completar']), 'devolucao': n['devolucao']}


def _avisos(n):
    """Os avisos do resumo do programa ('Leitura de XMLs concluída'), só desta nota."""
    avisos, itens = [], n['itens']
    if n['devolucao']:
        return [{'tipo': 'fora', 'texto': "↩️ Nota de DEVOLUÇÃO (não é compra): não entra no estoque. Use '🗂️ Tirar da lista'."}]
    if n['ja_salva']:
        avisos.append({'tipo': 'ok', 'texto': "✅ Esta nota JÁ está no estoque. Use '🗂️ Tirar da lista' para ela sair daqui."})
    if n['nada_entra'] == 'comodato':
        avisos.append({'tipo': 'fora', 'texto': "ℹ️ Só itens de comodato/remessa (não são compra): nada entra no estoque. "
                                                "Use '🗂️ Tirar da lista'."})
    if n['nada_entra'] == 'nao_chegou':
        avisos.append({'tipo': 'fora', 'texto': "📦 Na conferência do app não chegou nenhum item: nada entra no estoque."})
    if n['fechar']:
        avisos.append({'tipo': 'info', 'texto': "🧩 Esta nota foi salva INCOMPLETA antes e, pela conferência do app, o que faltava "
                                                "NÃO chegou. Clique em '💾 Completar a nota no estoque' para fechá-la: nada mais "
                                                "entra no estoque e o valor do que não chegou fica como 'fora do estoque'."})
    elif n['completar']:
        avisos.append({'tipo': 'info', 'texto': f"🧩 Esta nota foi salva INCOMPLETA antes: faltam {len(n['prontos']) + n['pendentes']} "
                                                "item(ns). Ao salvar, eles entram na MESMA nota (os que já entraram não entram de novo)."})
    if not n['fornecedor_id']:
        avisos.append({'tipo': 'info', 'texto': f"🏢 Fornecedor novo ({n['fornecedor_xml'] or 'sem nome'}, CNPJ {n['cnpj']}): ele é "
                                                "cadastrado sozinho quando você vincular o primeiro item."})
    if n['rateio']:
        partes = ", ".join(f"{NOMES_RATEIO.get(k, k)} {GE._reais(v)}" for k, v in n['rateio'].items())
        avisos.append({'tipo': 'info', 'texto': f"🧾 {partes} vinham só no TOTAL da nota: o valor foi dividido entre os itens e "
                                                "entrou no custo."})
    if n['conferencia']:
        c = n['conferencia']
        avisos.append({'tipo': 'info', 'texto': "📦 Conferida no app" + (f" por {c['por']}" if c.get('por') else "") + " ("
                       + ("com divergência" if c.get('status') == 'divergencia' else "confere com a nota")
                       + "): entra no estoque a quantidade que CHEGOU."})
    bonif = sum(1 for d in itens if d['tipo'] == 'bonificacao' and d['estado'] not in ('nao_chegou', 'ja_entrou'))
    if bonif:
        avisos.append({'tipo': 'info', 'texto': f"🎁 {bonif} item(ns) de BONIFICAÇÃO entram no estoque com custo zero."})
    ignorados = sum(1 for d in itens if d['estado'] == 'ignorado')
    if ignorados and n['nada_entra'] != 'comodato':
        avisos.append({'tipo': 'info', 'texto': f"ℹ️ {ignorados} item(ns) de comodato/remessa/devolução ficam de fora (não são compra)."})
    nao = sum(1 for d in itens if d['estado'] == 'nao_chegou')
    if nao and n['nada_entra'] != 'nao_chegou':
        avisos.append({'tipo': 'info', 'texto': f"📦 {nao} item(ns) não chegaram (conferência do app): não entram no estoque."})
    codigo = sum(1 for d in itens if d['vinculo'] and d['vinculo']['como'] != 'descricao')
    if codigo:
        avisos.append({'tipo': 'info', 'texto': f"🔎 {codigo} item(ns) com a descrição diferente da última nota foram reconhecidos "
                                                "pelo código do fornecedor / EAN (não precisam de vínculo novo)."})
    inativos = sum(1 for d in itens if d['estado'] == 'vinculado' and d['vinculo']['inativo'])
    if inativos:
        avisos.append({'tipo': 'info', 'texto': f"💤 {inativos} produto(s) estão INATIVOS: voltam a ser ativos quando a nota for salva."})
    sem_prod = sum(1 for d in itens if d['estado'] == 'sem_produto')
    if sem_prod:
        avisos.append({'tipo': 'erro', 'texto': f"⚠️ {sem_prod} item(ns) têm vínculo, mas SEM produto do estoque (ou o produto foi "
                                                "apagado): clique em '🔗 Arrumar o vínculo' e escolha o produto."})
    return avisos


def _item_json(d):
    v = d['vinculo']
    return {'n': d['n'], 'descricao': d['descricao'], 'nome_limpo': sugerir_nome_limpo(d['descricao']) if d['estado'] == 'pendente' else '',
            'cprod': d['cprod'], 'ean': d['ean'], 'ncm': d['ncm'], 'cfop': d['cfop'], 'unidade': d['unidade'], 'tipo': d['tipo'],
            'estado': d['estado'], 'qtd_nota': GE._num(d['qtd_nota']), 'qtd': GE._num(d['qtd']), 'custo': GE._num(d['custo'], 6),
            'total': GE._num(d['qtd'] * d['custo'], 2),
            'vinculo': {'id': v['id'], 'produto_id': v['produto_id'], 'produto': v['produto'], 'unidade': v['unidade'],
                        'fator': GE._num(v['fator']), 'fator_txt': GE._fator_txt(v['fator']), 'como': v['como'],
                        'inativo': v['inativo']} if v else None,
            'qtd_estoque': GE._num(d['qtd_estoque']), 'custo_estoque': GE._num(d['custo_estoque'], 6), 'dica': d['dica']}


def _detalhe(n, na_lista):
    r = _resumo(n)
    r.update({'avisos': _avisos(n), 'itens': [_item_json(d) for d in n['itens']], 'valor_fora': GE._num(n['valor_fora'], 2),
              'na_lista': na_lista, 'chave_xml': n['chave']})
    return r


def _estado_sefaz():
    try:
        import nfe_distribuicao as nd
        estado = nd.ler_estado()
        configurado = bool(nd.configurado())
    except Exception as e:
        logger.info(f"[ESTOQUE WEB] estado da busca na SEFAZ: {e}")
        return {'instalado': False, 'configurado': False}
    with _trava_busca:
        rodando = _busca['rodando']
    proxima = estado.get('proxima_consulta')
    try:                                     # só interessa se ainda não chegou (a regra de 1 hora da SEFAZ)
        if proxima and datetime.fromisoformat(proxima) <= datetime.now():
            proxima = None
    except (TypeError, ValueError):
        proxima = None
    return {'instalado': True, 'configurado': configurado, 'ultima_busca': estado.get('ultima_busca'),
            'proxima': proxima, 'aguardando': len(estado.get('aguardando_xml') or {}), 'rodando': rodando}


# ------------------------------------------------------------------------------
# Lista e nota
# ------------------------------------------------------------------------------
def listar_notas():
    """'Notas baixadas da SEFAZ' do programa: os XMLs da pasta que ainda não entraram no estoque. As que já foram
    lançadas (pela chave ou CNPJ + número) vão para a subpasta 'importadas'; as salvas INCOMPLETAS continuam."""
    _colunas_ou_503()
    pasta = _pasta()
    lidas, ilegiveis = [], []
    for nome in sorted(os.listdir(pasta)):
        m = RE_ARQUIVO.fullmatch(nome)
        if not m:
            continue
        try:
            cab, _ = _ler(os.path.join(pasta, nome))
        except FileNotFoundError:        # saiu da pasta agora (salva em outra tela ou no programa do PC)
            continue
        except _Ilegivel:
            ilegiveis.append(m.group(1))
            continue
        lidas.append((m.group(1), cab))
    movidas, restantes = 0, []
    if lidas:
        try:
            lancadas = database.notas_ja_lancadas([(cab.get('ChaveAcesso') or c, cab.get('FornecedorCNPJ'), cab.get('NumeroNF'),
                                                    cab.get('Serie')) for c, cab in lidas])
            incompletas = database.notas_incompletas()
        except Exception as e:
            logger.error(f"[ESTOQUE WEB] notas já lançadas: {e}")
            raise ErroEstoque(MSG_BANCO, 503)
        lancadas = {c for c in lancadas if c not in incompletas}
        for c, cab in lidas:
            if (cab.get('ChaveAcesso') or c) in lancadas:
                movidas += 1 if _arquivar(pasta, c) else 0
                continue
            restantes.append((c, cab))
    if movidas:
        logger.info(f"[ESTOQUE WEB] notas da SEFAZ: {movidas} nota(s) já lançada(s) foram para 'importadas'.")
    conferencias = _conferencias([cab.get('ChaveAcesso') or c for c, cab in restantes]) if restantes else {}
    notas = []
    if restantes:
        conn = GE._conexao()
        try:
            banco = _Banco(conn.cursor())
            for c, _cab in restantes:
                try:
                    notas.append(_resumo(_preparar(banco, os.path.join(pasta, f"{c}.xml"), conferencias, c)))
                except FileNotFoundError:
                    continue
                except _Ilegivel:
                    ilegiveis.append(c)
                except (ArithmeticError, ValueError, TypeError, KeyError, AttributeError, IndexError):
                    logger.exception(f"[ESTOQUE WEB] nota {c}: o XML tem um valor que não consegui ler (fica como XML com defeito)")
                    ilegiveis.append(c)
        finally:
            conn.close()
    notas.sort(key=lambda r: (r['emissao'] or '', GE._sem_acento(r['fornecedor']), r['numero']))
    return {'notas': notas, 'movidas': movidas, 'ilegiveis': ilegiveis, 'sefaz': _estado_sefaz()}


def _abrir(pasta, chave):
    caminho, principal = _arquivo(pasta, chave)
    if not caminho:
        raise ErroEstoque(MSG_SUMIU, 404)
    try:
        cab, _ = _ler(caminho)
    except _Ilegivel as e:
        raise ErroEstoque(f"O XML desta nota não abre: {e}. Se estiver com defeito, peça o XML de novo ao fornecedor e envie "
                          "por 📤 Enviar XML (ele entra no lugar deste).", 422)
    return caminho, principal, cab


def _nota_preparada(chave):
    """(nota preparada, está na lista) com uma conexão só."""
    pasta = _pasta()
    caminho, principal, cab = _abrir(pasta, chave)
    conferencias = _conferencias([cab.get('ChaveAcesso') or chave])
    conn = GE._conexao()
    try:
        try:
            return _preparar(_Banco(conn.cursor()), caminho, conferencias, chave), principal
        except FileNotFoundError:
            raise ErroEstoque(MSG_SUMIU, 404)
        except _Ilegivel as e:
            raise ErroEstoque(f"O XML desta nota não serve para dar entrada no estoque: {e}", 422)
        except (ArithmeticError, ValueError, TypeError, KeyError, AttributeError, IndexError):
            logger.exception(f"[ESTOQUE WEB] nota {chave}: o XML tem um valor que não consegui ler")
            raise ErroEstoque("O XML desta nota tem um valor que não consegui ler (arquivo com defeito?). Peça o XML de novo ao "
                              "fornecedor e envie por 📤 Enviar XML.", 422)
    finally:
        conn.close()


def nota(chave):
    """A nota aberta: cabeçalho, avisos e os itens com o que vai entrar no estoque."""
    chave = _chave(chave)
    GE._colunas_novas()
    n, principal = _nota_preparada(chave)
    return _detalhe(n, principal)


# ------------------------------------------------------------------------------
# Vincular item (DE/PARA) e criar produto
# ------------------------------------------------------------------------------
def _item_da_nota(n, n_item):
    d = next((d for d in n['itens'] if d['n'] == n_item), None)
    if not d:
        raise ErroEstoque("Item não encontrado nesta nota. Atualize a nota.", 409)
    if d['estado'] in ('vinculado', 'sem_produto'):
        raise ErroEstoque("Este item já está vinculado (talvez em outra tela ou no programa do PC). A nota foi atualizada.", 409)
    if d['estado'] != 'pendente':
        motivo = {'ignorado': "é de comodato/remessa (não entra no estoque)", 'nao_chegou': "não chegou (conferência do app)",
                  'ja_entrou': "já entrou no estoque", 'devolucao': "é de uma nota de devolução"}.get(d['estado'], "não entra no estoque")
        raise ErroEstoque(f"Este item {motivo}: não precisa de vínculo.")
    return d


def _ean_para_gravar(dados, d):
    """O EAN digitado (opcional); vazio ou igual ao da nota = o do XML, como veio (como no programa)."""
    digitado = ' '.join(str(dados.get('ean') or '').split())
    if not digitado or digitado == ' '.join(d['ean'].split()):
        return d['ean']
    return GE._ler_ean(digitado)


def _ean_de_outro(cur, ean, produto_id):
    """(produto, fornecedor) de OUTRO produto com este EAN num vínculo (a mesma conferência da aba 🔗 Vínculos)."""
    ean = database.ean_valido(ean)
    if not ean:
        return None
    if produto_id is None:
        cur.execute("""SELECT TOP 1 P.NomeProduto, F.NomeFantasia FROM ProdutosFornecedor PF
                       JOIN ProdutosEstoque P ON PF.ProdutoID = P.ProdutoID
                       LEFT JOIN Fornecedores F ON PF.FornecedorID = F.FornecedorID WHERE PF.EAN = ?""", (ean,))
    else:
        cur.execute("""SELECT TOP 1 P.NomeProduto, F.NomeFantasia FROM ProdutosFornecedor PF
                       JOIN ProdutosEstoque P ON PF.ProdutoID = P.ProdutoID
                       LEFT JOIN Fornecedores F ON PF.FornecedorID = F.FornecedorID
                       WHERE PF.EAN = ? AND PF.ProdutoID <> ?""", (ean, produto_id))
    r = cur.fetchone()
    return (ean, r[0] or '?', ' '.join(str(r[1] or '').split())) if r else None


def _conferir_fator(d, produto_id, nome_produto, fator):
    """O conferir_fator_com_custo_anterior do programa: o fator errado é o que mais distorce o valor do estoque."""
    custo_xml = d['custo']
    if not custo_xml:
        return None
    try:
        anterior = Decimal(str(database.ultimo_custo_real_produto(produto_id) or 0))
    except Exception:
        return None
    if anterior <= 0:
        return None
    novo = custo_xml / fator
    razao = novo / anterior
    if Decimal('0.34') < razao < Decimal('3'):
        return None
    sugerido = (custo_xml / anterior).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
    dica = f"\n\nDica: para o custo ficar parecido com o anterior, o fator seria perto de {sugerido}." if sugerido > 0 else ""
    return {'chave': 'fator', 'titulo': "Confira o fator (Itens p/ Cx)",
            'texto': f"'{d['descricao']}' → {nome_produto}\n\nCom fator {GE._qtd(fator)}, o custo vai ficar {GE._reais(novo)} por "
                     f"unidade.\nA última compra deste produto custou {GE._reais(anterior)} por unidade "
                     f"({GE._qtd(razao.quantize(Decimal('0.1')))}x de diferença).{dica}\n\n"
                     "Um fator errado distorce o VALOR DO ESTOQUE.\n\nContinuar com este fator mesmo assim?"}


def _pergunta_ean(outro, criando=False):
    ean, produto, forn = outro
    if criando:
        texto = (f"O EAN {ean} já está no vínculo do produto {produto}{' (' + forn + ')' if forn else ''}.\n\n"
                 f"Se for o MESMO produto, cancele e escolha '{produto}' na lista (não crie outro).\n\nCriar o produto novo mesmo assim?")
    else:
        texto = (f"O EAN {ean} já está no vínculo de OUTRO produto: {produto}{' (' + forn + ')' if forn else ''}.\n\n"
                 "Dois produtos com o mesmo código de barras confundem a importação das notas.\n\nUsar este EAN aqui mesmo assim?")
    return {'chave': 'ean_outro', 'titulo': "EAN de outro produto", 'texto': texto}


def _garantir_fornecedor(cur, conn, n, usuario):
    """O fornecedor da nota (o programa cadastra na leitura da pasta; aqui, só quando algo vai ser gravado)."""
    if n['fornecedor_id']:
        return n['fornecedor_id'], False
    cur.execute("SELECT FornecedorID FROM Fornecedores WHERE CNPJ = ?", (n['cnpj'],))
    r = cur.fetchone()
    if r:
        return r[0], False
    nome = (n['fornecedor_xml'] or n['cnpj'])[:GE.MAX_FORNECEDOR]
    cur.execute("INSERT INTO Fornecedores (CNPJ, NomeFantasia) VALUES (?, ?)", (n['cnpj'], nome))
    conn.commit()
    cur.execute("SELECT FornecedorID FROM Fornecedores WHERE CNPJ = ?", (n['cnpj'],))
    r = cur.fetchone()
    if not r:
        raise ErroEstoque("Não consegui cadastrar o fornecedor desta nota. Tente de novo; se continuar, veja o log.", 500)
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: fornecedor '{nome}' ({n['cnpj']}) cadastrado pela NF {n['numero']}.")
    return r[0], True


def _dados_item(chave, n_item, dados):
    chave = _chave(chave)
    try:
        n_item = int(n_item)
    except (TypeError, ValueError):
        raise ErroEstoque("Item inválido. Atualize a nota.")
    fator = GE._ler_fator(dados.get('fator'), None, "Unidades por embalagem (Qtd/Cx)")
    return chave, n_item, fator


def vincular_item(chave, n_item, dados, usuario):
    """'Vincular ao Mestre' do programa: o item da nota passa a ser o produto escolhido (vínculo DE/PARA do fornecedor)."""
    dados = dados or {}
    chave, n_item, fator = _dados_item(chave, n_item, dados)
    if dados.get('produto_id') in (None, ''):
        raise ErroEstoque("Escolha o produto do estoque: digite o nome na busca e escolha na lista.")
    produto_id = GE._id(dados.get('produto_id'), "o produto")
    GE._colunas_novas()
    with _trava_vinculo:
        n, _principal = _nota_preparada(chave)
        d = _item_da_nota(n, n_item)
        ean = _ean_para_gravar(dados, d)
        conn = GE._conexao()
        try:
            cur = conn.cursor()
            p = GE._produto_basico(cur, produto_id)
            nome_produto = p[1] or f"Produto {produto_id}"
            outro = _ean_de_outro(cur, ean, produto_id)
            perguntas = []
            if not GE._confirmou(dados, 'fator'):
                q = _conferir_fator(d, produto_id, nome_produto, fator)
                if q:
                    perguntas.append(q)
            if outro and not GE._confirmou(dados, 'ean_outro'):
                perguntas.append(_pergunta_ean(outro))
            if perguntas:
                return {'perguntas': perguntas}
            forn_id, forn_novo = _garantir_fornecedor(cur, conn, n, usuario)
            # outra tela, o programa do PC ou o App › Receber podem ter vinculado agora há pouco
            if _vinculo_inteligente(cur, forn_id, d['_desc'], d['cprod'], d['ean']):
                raise ErroEstoque("Este item acabou de ser vinculado (em outra tela ou no programa do PC). A nota foi atualizada.", 409)
        finally:
            conn.close()
        novo = database.criar_vinculo_produto_fornecedor(
            produto_id_mestre=produto_id, fornecedor_id=forn_id, descricao_xml=d['_desc'][:255], cProd=d['cprod'] or None,
            cEAN=ean or None, NCM=d['ncm'] or None, fator_conversao=fator)
        if not novo:
            raise ErroEstoque("Não consegui gravar o vínculo (nada foi mudado). Tente de novo; se continuar, veja o log.", 500)
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: vinculou '{d['descricao']}' ({n['fornecedor']}, NF {n['numero']}) ao produto "
                f"{produto_id} '{nome_produto}' com Qtd/Cx {fator} (vínculo {novo}).")
    msg = f"Vínculo criado: '{d['descricao']}' → {nome_produto}."
    if forn_novo:
        msg += f" Fornecedor '{n['fornecedor_xml'] or n['cnpj']}' cadastrado."
    return {'ok': True, 'mensagem': msg, 'vinculo_id': int(novo), 'nota': nota(chave)}


def criar_produto_e_vincular(chave, n_item, dados, usuario):
    """'Criar e Vincular' do programa: cadastra o produto (nome sugerido a partir do XML) e já faz o vínculo."""
    dados = dados or {}
    chave, n_item, fator = _dados_item(chave, n_item, dados)
    nome = GE._texto(dados.get('nome'), GE.MAX_NOME, "Nome do produto")
    unidade = GE._texto(dados.get('unidade') or 'UN', GE.MAX_UNIDADE, "Unidade").upper()
    if not nome:
        raise ErroEstoque("Digite o nome do produto novo.")
    if not unidade:
        raise ErroEstoque("Digite a unidade (UN, KG, CX...).")
    pedida = str(dados.get('categoria') or 'Geral')
    try:
        categoria = GE._categoria_valida(pedida)
    except ErroEstoque as e:
        if e.status == 409:
            raise ErroEstoque(f"A categoria '{' '.join(pedida.split())}' não está na lista de categorias. Escolha outra.")
        raise
    GE._colunas_novas()
    with _trava_vinculo:
        n, _principal = _nota_preparada(chave)
        d = _item_da_nota(n, n_item)
        ean = _ean_para_gravar(dados, d)
        try:
            iguais = GE._parecidos(nome)
        except Exception as e:
            logger.error(f"[ESTOQUE WEB] conferir nome repetido: {e}")
            raise ErroEstoque(MSG_BANCO, 503)
        if iguais:
            outro = iguais[0]
            raise ErroEstoque(f"Já existe um produto chamado '{outro[1]}' (ID {outro[0]}{', 💤 inativo' if outro[2] else ''}). "
                              "Procure por ele na busca e escolha-o na lista.")
        conn = GE._conexao()
        try:
            cur = conn.cursor()
            outro_ean = _ean_de_outro(cur, ean, None)
            perguntas = []
            if not GE._confirmou(dados, 'criar_produto'):
                perguntas.append({'chave': 'criar_produto', 'titulo': "Criar produto novo",
                                  'texto': f"Criar '{nome}' ({unidade} · {categoria} · estoque mínimo 0) e vincular "
                                           f"'{d['descricao']}' a ele (Qtd/Cx {GE._fator_txt(fator)})?"})
            if outro_ean and not GE._confirmou(dados, 'ean_outro'):
                perguntas.append(_pergunta_ean(outro_ean, criando=True))
            if perguntas:
                return {'perguntas': perguntas}
            forn_id, forn_novo = _garantir_fornecedor(cur, conn, n, usuario)
            if _vinculo_inteligente(cur, forn_id, d['_desc'], d['cprod'], d['ean']):
                raise ErroEstoque("Este item acabou de ser vinculado (em outra tela ou no programa do PC): nada foi criado. "
                                  "A nota foi atualizada.", 409)
            try:
                # numa gravação só: se der erro no meio, não fica produto solto (no programa eram duas)
                cur.execute("INSERT INTO ProdutosEstoque (NomeProduto, UnidadeMedida, EstoqueMinimo, Categoria) VALUES (?, ?, ?, ?); "
                            "SELECT SCOPE_IDENTITY();", (nome, unidade, Decimal('0'), categoria))
                cur.nextset()
                linha = cur.fetchone()
                if not linha or linha[0] is None:
                    raise RuntimeError("o banco não devolveu o ID do produto")
                produto_id = int(linha[0])
                cur.execute("INSERT INTO ProdutosFornecedor (ProdutoID, FornecedorID, DescricaoXML, CodigoFornecedor, EAN, NCM, "
                            "FatorConversao) VALUES (?, ?, ?, ?, ?, ?, ?); SELECT SCOPE_IDENTITY();",
                            (produto_id, forn_id, d['_desc'][:255], d['cprod'] or None, ean or None, d['ncm'] or None, fator))
                cur.nextset()
                linha = cur.fetchone()
                if not linha or linha[0] is None:
                    raise RuntimeError("o banco não devolveu o ID do vínculo")
                vinculo_id = int(linha[0])
                conn.commit()
            except Exception as e:
                try:
                    conn.rollback()
                except Exception:
                    pass
                logger.error(f"[ESTOQUE WEB] criar produto e vincular '{d['descricao']}': {e}", exc_info=True)
                raise ErroEstoque("Não consegui criar o produto (nada foi gravado). Tente de novo; se continuar, veja o log.", 500)
        finally:
            conn.close()
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: criou o produto {produto_id} '{nome}' ({unidade}, {categoria}) e o vínculo "
                f"{vinculo_id} '{d['descricao']}' ({n['fornecedor']}, NF {n['numero']}) com Qtd/Cx {fator}.")
    msg = (f"Produto '{nome}' criado e vinculado. É produto NOVO: mande o cadastro para a franquia na aba 🏷️ Cadastro Franquia "
           "(no programa do PC).")
    if forn_novo:
        msg += f" Fornecedor '{n['fornecedor_xml'] or n['cnpj']}' cadastrado."
    return {'ok': True, 'mensagem': msg, 'produto_id': produto_id, 'vinculo_id': vinculo_id, 'nota': nota(chave)}


# ------------------------------------------------------------------------------
# Salvar no estoque
# ------------------------------------------------------------------------------
def _escolha_incompletas(incompletas, completas, uma_so):
    exemplos = [f"NF {n['numero']} - {n['fornecedor']} ({n['pendentes']} item(ns) sem vínculo)" for n in incompletas[:10]]
    opcoes = [{'valor': 'tambem', 'rotulo': "💾 Salvar só os itens já vinculados" if uma_so else "💾 Salvar também as incompletas",
               'detalhe': "entram só os itens já vinculados; os outros ficam aguardando na lista ('faltam N itens')."}]
    if completas:
        opcoes.append({'valor': 'so_completas', 'rotulo': "Salvar só as completas",
                       'detalhe': "as incompletas ficam aguardando (vincule os itens e salve depois)."})
    return {'escolha': {
        'chave': 'incompletas', 'titulo': "Nota incompleta" if uma_so else "Notas incompletas",
        'texto': ("Esta nota ainda tem item(ns) sem vínculo:" if uma_so else
                  f"{len(incompletas)} nota(s) ainda têm itens sem vínculo:"),
        'exemplos': exemplos, 'mais': max(0, len(incompletas) - 10),
        'obs': ("Se salvar agora, entram só os itens já vinculados. Os outros NÃO se perdem: a nota fica marcada 'faltam N itens', "
                "continua na lista e, depois de vincular, é só salvar de novo que eles entram na MESMA nota."),
        'opcoes': opcoes}}


def salvar_notas(dados, usuario):
    """'4. Salvar Todas as Notas' do programa, para as notas escolhidas na página (uma ou várias). Tudo é refeito a partir
    do XML e do banco; se a nota mudou desde que a tela abriu, nada é gravado (a página mostra de novo)."""
    dados = dados or {}
    pedidas = dados.get('notas')
    if not isinstance(pedidas, list) or not pedidas:
        raise ErroEstoque("Escolha a nota para salvar.")
    if len(pedidas) > MAX_NOTAS:
        raise ErroEstoque(f"São notas demais de uma vez (no máximo {MAX_NOTAS}).")
    assinaturas = {}
    for p in pedidas:
        if not isinstance(p, dict):
            raise ErroEstoque("Lista de notas inválida. Atualize a página.")
        assinaturas.setdefault(_chave(p.get('chave')), str(p.get('assinatura') or ''))
    escolha = dados.get('incompletas')
    _colunas_ou_503()
    with _trava_salvar():
        pasta = _pasta()
        cabs = {}
        for c in assinaturas:
            caminho, principal = _arquivo(pasta, c)
            if not caminho or not principal:
                if len(assinaturas) == 1:
                    raise ErroEstoque(MSG_SUMIU, 404)
                raise ErroEstoque("Uma das notas já não está na lista (foi salva ou tirada da lista em outra tela). Atualize a lista.",
                                  409)
            try:
                cabs[c] = _ler(caminho)[0]
            except _Ilegivel:
                raise ErroEstoque("O XML de uma das notas está com defeito (não abre). Atualize a lista.", 409)
        conferencias = _conferencias([cabs[c].get('ChaveAcesso') or c for c in assinaturas])
        conn = GE._conexao()
        try:
            banco = _Banco(conn.cursor())
            notas = []
            for c in assinaturas:
                try:
                    notas.append(_preparar(banco, os.path.join(pasta, f"{c}.xml"), conferencias, c))
                except FileNotFoundError:
                    raise ErroEstoque(MSG_SUMIU if len(assinaturas) == 1 else
                                      "Uma das notas já não está na lista (foi salva ou tirada da lista em outra tela). "
                                      "Atualize a lista.", 404 if len(assinaturas) == 1 else 409)
                except _Ilegivel as e:
                    raise ErroEstoque(f"A nota {c[25:34]} não serve para dar entrada no estoque: {e}", 409)
        finally:
            conn.close()
        mudaram = [n for n in notas if _assinatura(n) != assinaturas[n['arquivo']]]
        if mudaram:
            raise ErroEstoque(("A nota mudou" if len(notas) == 1 else f"{len(mudaram)} nota(s) mudaram") +
                              " desde que você abriu (alguém vinculou um item, mudou um Qtd/Cx ou terminou a conferência no app). "
                              "Atualizei: confira e salve de novo.", 409)
        completas = [n for n in notas if not n['pendentes'] and (n['prontos'] or n['fechar'])]
        incompletas = [n for n in notas if n['pendentes'] and n['prontos']]
        para = list(completas)
        if incompletas:
            if escolha not in ('tambem', 'so_completas'):
                return _escolha_incompletas(incompletas, completas, len(notas) == 1)
            if escolha == 'tambem':
                para += incompletas
        if not para:
            if len(notas) == 1 and not notas[0]['prontos']:
                n = notas[0]
                motivo = ("é de devolução" if n['devolucao'] else "já está no estoque" if n['ja_salva'] else
                          "não tem item que entre no estoque" if n['nada_entra'] else "ainda não tem nenhum item vinculado")
                raise ErroEstoque(f"Nada para salvar: esta nota {motivo}.")
            raise ErroEstoque("Nenhuma nota pronta para salvar: vincule os itens que faltam (os que estão em laranja).")
        salvas, falhas, duplicadas, nota_ids, reativados = [], [], [], [], []
        for n in para:
            cab = dict(n['_cab'])
            cab['FornecedorID'] = n['fornecedor_id']
            cab['ValorForaDoEstoque'] = n['valor_fora'].quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            pend = int(n['pendentes'])
            qtd = len(n['prontos'])
            try:
                if n['completar']:
                    inativos = sorted({d['vinculo']['produto'] for d in n['itens'] if d['estado'] == 'vinculado'
                                       and d['vinculo']['inativo'] and d['vinculo']['produto']})
                    ok, msg, qtd = database.completar_nota_fiscal(n['completar'], n['prontos'], pend)
                    nota_id = n['completar']
                    if ok:
                        cab['ProdutosReativados'] = inativos if qtd else []
                        _refazer_fora(n, nota_id)
                else:
                    cab['ItensPendentes'] = pend
                    ok, msg = database.salvar_nota_fiscal_completa(cab, n['prontos'])
                    nota_id = cab.get('NotaID')
            except Exception as e:
                logger.error(f"[ESTOQUE WEB] salvar a NF {n['numero']}: {e}", exc_info=True)
                ok, msg, nota_id = False, '', None
            if ok:
                salvas.append({'chave': n['arquivo'], 'numero': n['numero'], 'fornecedor': n['fornecedor'], 'itens': int(qtd or 0),
                               'faltam': pend, 'completou': bool(n['completar']), 'fechou': bool(n['fechar'])})
                if nota_id:
                    nota_ids.append(int(nota_id))
                reativados += cab.get('ProdutosReativados') or []
                if not pend:
                    _arquivar(pasta, n['arquivo'])
                logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: {'completou' if n['completar'] else 'salvou'} a NF {n['numero']} "
                            f"({n['fornecedor']}) no estoque: {qtd} item(ns)" + (f", faltam {pend}" if pend else "") + ".")
            elif "já foi importada" in (msg or ''):
                duplicadas.append(n['numero'])
            else:
                falhas.append({'chave': n['arquivo'], 'numero': n['numero'], 'fornecedor': n['fornecedor'],
                               'motivo': GE._amigavel(msg, "Não consegui salvar a nota (nada dela foi gravado).")})
    aumentos, mais = [], 0                   # fora da trava: o 'Lançar' do App › Receber usa a mesma
    if nota_ids:
        try:
            lista = database.aumentos_de_preco(nota_ids=nota_ids)
            aumentos = [database.texto_aumento_preco(a) for a in lista[:15]]
            mais = max(0, len(lista) - 15)
        except Exception as e:
            logger.error(f"[ESTOQUE WEB] aumentos de preço: {e}", exc_info=True)
    linhas = [f"Notas salvas no estoque: {len(salvas)}"]
    if falhas:
        linhas.append(f"Notas com erro: {len(falhas)}")
    aguardando = len(incompletas) if escolha == 'so_completas' else 0
    if aguardando:
        linhas.append(f"Notas aguardando vínculo: {aguardando}")
    if duplicadas:
        linhas.append(f"Já existiam no estoque (ignoradas): NF {', '.join(duplicadas)}")
    if reativados:
        linhas.append(f"Voltaram para os ativos (estavam 💤 inativos): {', '.join(sorted(set(reativados))[:10])}")
    return {'ok': True, 'salvas': salvas, 'falhas': falhas, 'duplicadas': duplicadas, 'aguardando': aguardando,
            'aumentos': aumentos, 'mais_aumentos': mais, 'limite_pct': int(database.LIMITE_AUMENTO_PRECO_PCT),
            'reativados': sorted(set(reativados)), 'mensagem': "\n".join(linhas)}


def _refazer_fora(n, nota_id):
    """[NOVO NA WEB] Depois de completar: o 'valor fora do estoque' da nota refeito com o que entrou DE FATO (os itens
    gravados): comodato/remessa e bonificação + a parte de cada item que não entrou (não chegou ou chegou a menos na
    conferência do app). O completar do programa não mexia nele: a falta do item que entrou depois virava 'diferença' no
    🧮 Ajustar notas antigas (e iria para o custo dos outros itens)."""
    try:
        conn = GE._conexao()
        try:
            cur = conn.cursor()
            cur.execute("SELECT NItem, Quantidade, FatorConversaoUsado FROM ItensNotaFiscalEntrada WHERE NotaID = ?", (nota_id,))
            entrou = {}
            for r in cur.fetchall():
                k = database._nitem(r[0])
                if k is None:
                    return                   # nota antiga, sem o número do item: não dá para refazer sem chutar
                f = database._dec(r[2]) if r[2] is not None else Decimal('1')
                entrou[k] = entrou.get(k, Decimal('0')) + database._dec(r[1]) / (f if f > 0 else Decimal('1'))
            estados = {database._nitem(d['n']): d['estado'] for d in n['itens']}
            fora = Decimal('0')
            for it in n['_xml']:
                tipo = nota_xml.tipo_item_por_cfop(it.get('CFOP'))
                if tipo in ('ignorar', 'bonificacao'):
                    fora += database._dec(it.get('ValorItemNota'))
                    continue
                k = database._nitem(it.get('NItem'))
                if k not in entrou and estados.get(k) in ('pendente', 'sem_produto'):
                    continue                 # ainda vai entrar (a nota continua incompleta)
                falta = database._dec(it.get('Quantidade')) - entrou.get(k, Decimal('0'))
                fora += falta * database._dec(it.get('PrecoCustoUnitario'))
            fora = fora.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            cur.execute("UPDATE NotasFiscaisEntrada SET ValorForaDoEstoque = ? WHERE NotaID = ?", (fora, nota_id))
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"[ESTOQUE WEB] nota {nota_id}: não consegui refazer o 'valor fora do estoque': {e}")


def tirar_da_lista(dados, usuario):
    """'Já está no estoque: tirar da lista' do programa: o XML vai para 'importadas' SEM entrar no estoque."""
    dados = dados or {}
    lista = dados.get('chaves')
    if not isinstance(lista, list) or not lista:
        raise ErroEstoque("Escolha a(s) nota(s).")
    if len(lista) > MAX_NOTAS:
        raise ErroEstoque(f"São notas demais de uma vez (no máximo {MAX_NOTAS}).")
    chaves = []
    for c in lista:
        c = _chave(c)
        if c not in chaves:
            chaves.append(c)
    pasta = _pasta()
    presentes = [c for c in chaves if _arquivo(pasta, c)[1]]
    if not presentes:
        raise ErroEstoque("Estas notas já não estão na lista. Atualize a lista.", 409)
    if not GE._confirmou(dados, 'tirar'):
        nomes = []
        for c in presentes[:10]:
            try:
                cab = _ler(os.path.join(pasta, f"{c}.xml"))[0]
                nomes.append(f"  • NF {cab.get('NumeroNF')} - {' '.join(str(cab.get('FornecedorNome') or '').split())}")
            except (_Ilegivel, OSError):
                nomes.append(f"  • arquivo {c}")
        if len(presentes) > 10:
            nomes.append(f"  … e mais {len(presentes) - 10}")
        try:
            incompletas = database.notas_incompletas()
        except Exception:
            incompletas = {}
        aviso = ""
        n_inc = sum(1 for c in presentes if c in incompletas)
        if n_inc:
            aviso = (f"\n\n⚠️ Atenção: {n_inc} nota(s) desta lista foram salvas INCOMPLETAS antes. Os itens que faltam NÃO vão "
                     "entrar no estoque se você tirar da lista.")
        return {'perguntas': [{'chave': 'tirar', 'titulo': "Tirar da lista",
                               'texto': f"Tirar {len(presentes)} nota(s) da lista SEM lançar no estoque?\n\n" + "\n".join(nomes) +
                                        "\n\nUse só para nota que JÁ está no estoque (lançada de outro jeito) ou que não é compra. "
                                        f"O XML fica guardado na subpasta 'importadas'.{aviso}"}]}
    movidas = sum(1 for c in presentes if _arquivar(pasta, c))
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: tirou {movidas} nota(s) da lista sem lançar no estoque: "
                + ", ".join(presentes[:20]))
    if not movidas:
        raise ErroEstoque("Não consegui tirar as notas da lista (a pasta não deixou). Veja o log.", 500)
    return {'ok': True, 'movidas': movidas,
            'mensagem': f"{movidas} nota(s) tirada(s) da lista (o XML ficou guardado na subpasta 'importadas')."}


# ------------------------------------------------------------------------------
# Enviar XML (o "1. Selecionar Pasta" do programa: XML que veio por e-mail, download do site do fornecedor...)
# ------------------------------------------------------------------------------
def _gravar_xml(pasta_destino, chave, conteudo):
    final = os.path.join(pasta_destino, f"{chave}.xml")
    tmp = os.path.join(pasta_destino, f".envio-{chave}-{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        with open(tmp, 'wb') as f:
            f.write(conteudo)
        os.replace(tmp, final)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _chave_confere(chave, cab):
    """A chave de acesso confere com o dígito verificador e com o CNPJ/CPF do emitente, a série e o número da nota: um XML
    alterado à mão não fica guardado no lugar do verdadeiro (o robô da SEFAZ não troca um XML que já está na pasta)."""
    soma = sum(int(x) * (2 + i % 8) for i, x in enumerate(reversed(chave[:43])))
    resto = soma % 11
    if (0 if resto < 2 else 11 - resto) != int(chave[43]):
        return False
    doc = GE._so_digitos(cab.get('FornecedorCNPJ'))
    if doc and chave[6:20] != doc.zfill(14):
        return False
    numero, serie = GE._so_digitos(cab.get('NumeroNF')), GE._so_digitos(cab.get('Serie'))
    if numero and int(chave[25:34]) != int(numero):
        return False
    if serie and int(chave[22:25]) != int(serie):
        return False
    return True


def _um_arquivo(pasta, nome, conteudo, incompletas):
    """Confere e guarda UM arquivo enviado. Devolve {'situacao', 'texto', ...}."""
    if not nome.lower().endswith(('.xml', '.txt')):
        return {'situacao': 'invalido', 'texto': "não é um arquivo XML (.xml)."}
    if not conteudo:
        return {'situacao': 'invalido', 'texto': "arquivo vazio."}
    if len(conteudo) > MAX_BYTES_XML:
        return {'situacao': 'invalido', 'texto': "arquivo grande demais para ser uma nota fiscal (máximo 3 MB)."}
    if b'\x00' in conteudo:            # UTF-16/32: a NF-e é sempre UTF-8 (e assim nada escapa da conferência abaixo)
        return {'situacao': 'invalido', 'texto': "não é o XML de uma nota fiscal eletrônica (NF-e): o texto não está em UTF-8."}
    if re.search(rb'<!\s*(DOCTYPE|ENTITY)', conteudo, re.I):
        return {'situacao': 'invalido', 'texto': "XML com DOCTYPE/ENTITY não é aceito (não é uma NF-e normal)."}
    if b'infNFe' not in conteudo:      # não é NF-e (ex: o XML do boleto, um CT-e): nem tenta ler (e não suja o log)
        return {'situacao': 'invalido', 'texto': "não é o XML de uma nota fiscal eletrônica (NF-e)."}
    try:
        cab, itens = nota_xml.ler_xml_nota_fiscal(io.BytesIO(conteudo))
    except Exception:
        return {'situacao': 'invalido', 'texto': "não é uma nota fiscal eletrônica (NF-e) válida ou o arquivo está com defeito."}
    chave = GE._so_digitos(cab.get('ChaveAcesso'))
    info = {'numero': str(cab.get('NumeroNF') or ''), 'fornecedor': ' '.join(str(cab.get('FornecedorNome') or '').split())}
    if not _numeros_ok((cab, itens)):
        return dict(info, situacao='invalido', texto="o XML tem um número inválido (arquivo alterado ou com defeito).")
    if len(chave) != 44:
        return dict(info, situacao='invalido', texto="o XML não tem a chave de acesso da nota (44 números).")
    if not _chave_confere(chave, cab):
        return dict(info, situacao='invalido', texto="a chave de acesso não confere com o fornecedor e o número da nota "
                                                    "(arquivo alterado?). Peça o XML de novo ao fornecedor.")
    info['chave'] = chave
    if not cab.get('FornecedorCNPJ') or not itens:
        return dict(info, situacao='invalido', texto="o XML não tem o CNPJ do fornecedor ou os itens da nota.")
    if cab.get('Finalidade') == '4':
        return dict(info, situacao='devolucao', texto="nota de DEVOLUÇÃO (não é compra): não entra no estoque e não foi guardada.")
    caminho, principal = _arquivo(pasta, chave)
    if caminho:
        try:
            _ler(caminho)
            defeito = False
        except FileNotFoundError:
            defeito = False
        except _Ilegivel:                # o que está na pasta não abre: o enviado (que abre) entra no lugar dele
            defeito = True
        if not defeito:
            return dict(info, situacao='ja_tinha', texto=("já estava na lista." if principal else
                                                           "já estava guardada (é de uma nota que já saiu da lista)."))
        if principal:
            _gravar_xml(pasta, chave, conteudo)
            return dict(info, situacao='nova', texto="entrou na lista (no lugar do XML com defeito que estava lá).")
    try:
        lancada = chave in database.notas_ja_lancadas([(chave, cab.get('FornecedorCNPJ'), cab.get('NumeroNF'), cab.get('Serie'))])
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] enviar XML: notas já lançadas: {e}")
        raise ErroEstoque(MSG_BANCO, 503)
    if lancada and chave not in incompletas:
        _gravar_xml(os.path.join(pasta, 'importadas'), chave, conteudo)
        return dict(info, situacao='no_estoque', texto="esta nota JÁ está no estoque: o XML ficou guardado (serve para o "
                                                       "'🧾 Recalcular custos').")
    _gravar_xml(pasta, chave, conteudo)
    return dict(info, situacao='nova', texto="entrou na lista." + (" (Ela foi salva incompleta antes: faltam itens.)"
                                                                    if chave in incompletas else ""))


def enviar_xml(dados, usuario):
    """Os XMLs enviados pela página entram na pasta da SEFAZ: aparecem na lista (e no App › Receber)."""
    dados = dados or {}
    arquivos = dados.get('arquivos')
    if not isinstance(arquivos, list) or not arquivos:
        raise ErroEstoque("Escolha o(s) arquivo(s) XML da nota.")
    if len(arquivos) > MAX_ARQUIVOS:
        raise ErroEstoque(f"São arquivos demais de uma vez (no máximo {MAX_ARQUIVOS}).")
    _colunas_ou_503()
    pasta = _pasta()
    try:
        incompletas = database.notas_incompletas()
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] enviar XML: notas incompletas: {e}")
        raise ErroEstoque(MSG_BANCO, 503)
    resultados = []
    for a in arquivos:
        if not isinstance(a, dict):
            raise ErroEstoque("Envio inválido. Atualize a página.")
        nome = os.path.basename(str(a.get('nome') or 'arquivo').replace('\\', '/'))[:120] or 'arquivo'
        try:
            conteudo = base64.b64decode(str(a.get('conteudo') or ''), validate=True)
        except (binascii.Error, ValueError):
            resultados.append({'nome': nome, 'situacao': 'invalido', 'texto': "o arquivo não chegou inteiro. Envie de novo."})
            continue
        with _trava_vinculo:
            r = _um_arquivo(pasta, nome, conteudo, incompletas)
        r['nome'] = nome
        resultados.append(r)
        if r['situacao'] in ('nova', 'no_estoque'):
            logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: enviou o XML da NF {r.get('numero')} ({r.get('fornecedor')}) "
                        f"-> {'lista' if r['situacao'] == 'nova' else 'importadas (já estava no estoque)'}.")
    novas = sum(1 for r in resultados if r['situacao'] == 'nova')
    return {'ok': True, 'resultados': resultados, 'novas': novas,
            'mensagem': f"{novas} nota(s) nova(s) na lista." if novas else "Nenhuma nota nova entrou na lista."}


# ------------------------------------------------------------------------------
# Buscar na SEFAZ agora (em segundo plano: a busca pode demorar mais que a página espera)
# ------------------------------------------------------------------------------
_trava_busca = threading.Lock()
_busca = {'rodando': False, 'id': 0, 'resultado': None}


def _nfe():
    try:
        import nfe_distribuicao as nd
        return nd
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] nfe_distribuicao indisponível: {e}")
        raise ErroEstoque("A busca na SEFAZ não está instalada no servidor (falta o nfe_distribuicao.py ou uma biblioteca).", 503)


def buscar_sefaz(usuario):
    """'Buscar na SEFAZ agora' do programa (respeita a regra de 1 hora da SEFAZ). Devolve {'id'} para acompanhar."""
    nd = _nfe()
    if not nd.configurado():
        raise ErroEstoque("A busca automática na SEFAZ ainda não está configurada no servidor (falta o certificado da loja no "
                          "config.py: NFE_CERTIFICADO_PFX, NFE_CERTIFICADO_SENHA e NFE_CNPJ).")
    with _trava_busca:
        if _busca['rodando']:
            return {'rodando': True, 'id': _busca['id']}
        _busca['rodando'] = True
        _busca['id'] += 1
        _busca['resultado'] = None
        meu_id = _busca['id']
    quem = GE._quem(usuario)

    def trabalho():
        try:
            r = nd.buscar_notas()
            resultado = {'ok': True, 'texto': nd.texto_resumo(r), 'novas': len(r.get('novas') or [])}
        except nd.ErroNFe as e:
            resultado = {'ok': False, 'texto': str(e), 'novas': 0}
        except Exception as e:
            logger.error(f"[ESTOQUE WEB] busca na SEFAZ: {e}", exc_info=True)
            resultado = {'ok': False, 'texto': "A busca na SEFAZ deu erro. Tente de novo mais tarde; se continuar, veja o log.",
                         'novas': 0}
        logger.info(f"[ESTOQUE WEB] {quem}: buscou notas na SEFAZ: {resultado['texto'][:300]}")
        with _trava_busca:
            _busca['rodando'] = False
            _busca['resultado'] = dict(resultado, id=meu_id)

    threading.Thread(target=trabalho, daemon=True, name='busca-sefaz-web').start()
    return {'rodando': True, 'id': meu_id}


def estado_busca(busca_id=None):
    with _trava_busca:
        if _busca['rodando']:
            return {'rodando': True, 'id': _busca['id']}
        r = _busca['resultado']
    if r and (busca_id is None or str(r.get('id')) == str(busca_id)):
        return dict(r, rodando=False)
    return {'rodando': False, 'id': None}


# ------------------------------------------------------------------------------
# 🧾 Recalcular custos de notas já salvas (com os XMLs da pasta da SEFAZ)
# ------------------------------------------------------------------------------
def _corte(desde, hoje=None):
    if desde not in PERIODOS:
        raise ErroEstoque("Período inválido.")
    meses = PERIODOS[desde]
    if not meses:
        return None
    hoje = hoje or date.today()
    d = hoje - timedelta(days=31 * meses)
    return f"{d.year % 100:02d}{d.month:02d}"


def _montar_recalculo(desde, hoje=None):
    """O montar_recalculo_custos do programa: compara o custo que DEVERIA ter (o do XML, com ST, frete etc.) com o gravado
    nas notas que JÁ FORAM SALVAS. Não grava nada. O 'valor do XML' é o da quantidade que entrou no estoque (a da nota
    ou a conferida no app: a que bate com o que está gravado)."""
    corte = _corte(desde, hoje)
    pasta = _pasta()
    arquivos, vistos, fora = [], set(), 0
    for sub in ('', 'importadas'):
        pasta_sub = os.path.join(pasta, sub)
        if not os.path.isdir(pasta_sub):
            continue
        for nome in sorted(os.listdir(pasta_sub)):
            m = RE_ARQUIVO.fullmatch(nome)
            if not m or m.group(1) in vistos:
                continue
            vistos.add(m.group(1))
            if corte and m.group(1)[2:6] < corte:    # a chave guarda o ano e o mês da emissão (AAMM)
                fora += 1
                continue
            arquivos.append(os.path.join(pasta_sub, nome))
    resumo = {'arquivos': 0, 'notas': 0, 'nao_importadas': 0, 'sem_vinculo': 0, 'falhas': 0, 'fora_periodo': fora}
    lidas = []
    for caminho in arquivos:
        resumo['arquivos'] += 1
        try:
            cab, itens = _ler(caminho, guardar=False)
        except (_Ilegivel, OSError):
            resumo['falhas'] += 1
            continue
        if cab.get('Finalidade') == '4':
            continue
        lidas.append((cab, itens))
    conferencias = _conferencias([GE._so_digitos(cab.get('ChaveAcesso')) for cab, _ in lidas]) if lidas else {}
    alteracoes, notas_vistas = [], set()
    conn = GE._conexao()
    try:
        cur = conn.cursor()
        banco = _Banco(cur)
        for cab, itens in lidas:
            forn_id = banco.fornecedor(GE._so_digitos(cab.get('FornecedorCNPJ')))
            nota_id = (database._nota_ja_salva(cur, cab.get('NumeroNF'), forn_id, cab.get('Serie'), cab.get('ChaveAcesso'))
                       if forn_id else None)
            if not nota_id:
                resumo['nao_importadas'] += 1
                continue
            if nota_id in notas_vistas:
                continue
            notas_vistas.add(nota_id)
            resumo['notas'] += 1
            cur.execute("SELECT ItemNotaID, ProdutoFornecedorID, Quantidade, PrecoCustoUnitario, FatorConversaoUsado, NItem "
                        "FROM ItensNotaFiscalEntrada WHERE NotaID = ?", (nota_id,))
            gravados = [{'ItemNotaID': r[0], 'ProdutoFornecedorID': r[1], 'Quantidade': database._dec(r[2]),
                         'Custo': database._dec(r[3]), 'Fator': database._dec(r[4]) if r[4] is not None else None,
                         'NItem': database._nitem(r[5])} for r in cur.fetchall()]
            por_nitem = bool(gravados) and all(g['NItem'] for g in gravados)
            conf = conferencias.get(GE._so_digitos(cab.get('ChaveAcesso')))
            usados = set()
            for it in itens:
                tipo = nota_xml.tipo_item_por_cfop(it.get('CFOP'))
                if tipo == 'ignorar':
                    continue
                q_nota = Decimal(str(it['Quantidade']))
                bases = [q_nota]
                if conf and it.get('NItem') in conf['itens']:
                    chegou = Decimal(str(conf['itens'][it['NItem']]))
                    if chegou > 0 and chegou != q_nota:
                        bases.append(chegou)
                achado = banco.vinculo(forn_id, it['DescricaoXML'], it.get('cProd'), it.get('cEAN'))
                if por_nitem:
                    # nota nova (com o nº do item gravado): o item é o do MESMO número, e do mesmo vínculo quando ele existe
                    candidatos = [g for g in gravados if g['NItem'] == it.get('NItem') and g['ItemNotaID'] not in usados
                                  and (not achado or g['ProdutoFornecedorID'] == achado['ProdutoFornecedorID'])]
                elif achado:
                    candidatos = [g for g in gravados if g['ProdutoFornecedorID'] == achado['ProdutoFornecedorID']
                                  and g['ItemNotaID'] not in usados]
                else:
                    resumo['sem_vinculo'] += 1
                    continue
                fator_v = _fator_do_vinculo(achado) if achado else Decimal('1')

                def distancia(g):
                    f = g['Fator'] if g['Fator'] and g['Fator'] > 0 else fator_v
                    return min(abs(g['Quantidade'] - b * f) for b in bases)
                # prefere a linha com a mesma quantidade (o mesmo produto pode vir 2x na nota)
                candidatos.sort(key=distancia)
                if not candidatos or candidatos[0]['Quantidade'] <= 0:
                    resumo['sem_vinculo'] += 1
                    continue
                g = candidatos[0]
                usados.add(g['ItemNotaID'])
                f = g['Fator'] if g['Fator'] and g['Fator'] > 0 else fator_v
                base = min(bases, key=lambda b: abs(g['Quantidade'] - b * f))
                total_xml = Decimal('0') if tipo == 'bonificacao' else Decimal(str(it['PrecoCustoUnitario'])) * base
                novo = (total_xml / g['Quantidade']).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
                atual = g['Custo'].quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
                if abs(novo - g['Custo']) >= Decimal('0.0001'):
                    alteracoes.append({'ItemNotaID': g['ItemNotaID'], 'NotaID': nota_id, 'NF': str(cab.get('NumeroNF') or ''),
                                       'Fornecedor': banco.nome_fornecedor(forn_id) or
                                                     ' '.join(str(cab.get('FornecedorNome') or '').split()),
                                       'Data': GE._iso(cab.get('DataEmissao')), 'Descricao': it.get('DescricaoXML') or '',
                                       'Quantidade': g['Quantidade'], 'CustoAtual': atual, 'CustoNovo': novo,
                                       'Conferida': base != q_nota})
    finally:
        conn.close()
    alteracoes.sort(key=lambda a: (a['Data'] or '', a['NF'], a['ItemNotaID']))
    return alteracoes, resumo


def _texto_info(resumo, desde):
    periodo = {'3m': "dos últimos 3 meses", '12m': "dos últimos 12 meses", 'tudo': "de todas as datas"}[desde]
    return (f"{resumo['arquivos']} XML(s) {periodo} lido(s) · {resumo['notas']} nota(s) já salvas conferidas · "
            f"{resumo['nao_importadas']} ainda não importada(s)" +
            (f" · {resumo['falhas']} com defeito" if resumo['falhas'] else ""))


def recalcular(dados):
    """A prévia (nada é gravado)."""
    dados = dados or {}
    desde = str(dados.get('desde') or '12m')
    GE._colunas_novas()
    alteracoes, resumo = _montar_recalculo(desde)
    total = sum(((a['CustoNovo'] - a['CustoAtual']) * a['Quantidade'] for a in alteracoes), Decimal('0'))
    notas = len({a['NotaID'] for a in alteracoes})
    return {'itens': [{'id': a['ItemNotaID'], 'nota_id': a['NotaID'], 'nf': a['NF'], 'fornecedor': a['Fornecedor'],
                       'data': a['Data'], 'descricao': a['Descricao'], 'qtd': GE._num(a['Quantidade']),
                       'atual': GE._num(a['CustoAtual']), 'novo': GE._num(a['CustoNovo']),
                       'atual_txt': str(a['CustoAtual']), 'novo_txt': str(a['CustoNovo']), 'conferida': a['Conferida'],
                       'diferenca': GE._num((a['CustoNovo'] - a['CustoAtual']) * a['Quantidade'], 2)} for a in alteracoes],
            'notas': notas, 'total': GE._num(total, 2), 'info': _texto_info(resumo, desde), 'resumo': resumo,
            'titulo': (f"{len(alteracoes)} item(ns) em {notas} nota(s) estão com o custo diferente do XML "
                       f"(diferença total: {'+' if total >= 0 else '-'}{GE._reais(abs(total))})." if alteracoes else
                       "Nenhum custo precisa mudar. 👍"),
            'obs': f"Só o CUSTO muda (as quantidades ficam iguais). {GE.TEXTO_FECHADO}"}


def aplicar_recalculo(dados, usuario):
    """'✅ Aplicar os novos custos' nos itens marcados. A prévia é refeita: se algum custo mudou, nada é gravado."""
    dados = dados or {}
    desde = str(dados.get('desde') or '12m')
    pedidos = dados.get('itens')
    if not isinstance(pedidos, list) or not pedidos:
        raise ErroEstoque("Marque pelo menos um item.")
    if len(pedidos) > MAX_ITENS_CUSTO:
        raise ErroEstoque(f"São itens demais de uma vez (no máximo {MAX_ITENS_CUSTO}).")
    marcados = {}
    for p in pedidos:
        if not isinstance(p, dict):
            raise ErroEstoque("Lista inválida. Atualize a página.")
        marcados[GE._id(p.get('id'), "o item")] = (str(p.get('atual') or ''), str(p.get('novo') or ''))
    if not GE._confirmou(dados, 'aplicar'):
        return {'perguntas': [{'chave': 'aplicar', 'titulo': "Aplicar os novos custos",
                               'texto': f"Gravar os novos custos em {len(marcados)} item(ns)?\n\nSó o CUSTO muda (as quantidades "
                                        f"ficam iguais). {GE.TEXTO_FECHADO}"}]}
    GE._colunas_novas()
    with _trava_custos:
        alteracoes, _resumo = _montar_recalculo(desde)
        por_id = {a['ItemNotaID']: a for a in alteracoes}
        for item_id, (atual, novo) in marcados.items():
            a = por_id.get(item_id)
            if not a or str(a['CustoAtual']) != atual or str(a['CustoNovo']) != novo:
                raise ErroEstoque("Os custos mudaram desde a conferência (em outra tela ou no programa do PC): nada foi gravado. "
                                  "Clique em '🔎 Conferir' de novo.", 409)
        ok, msg = database.atualizar_custos_itens([(i, por_id[i]['CustoNovo']) for i in marcados])
    if not ok:
        raise ErroEstoque(GE._amigavel(msg, "Não consegui gravar os custos (nada foi mudado). Tente de novo; se continuar, veja o log."),
                          500)
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: recalculou o custo de {len(marcados)} item(ns) de notas já salvas pelo XML "
                f"(período {desde}).")
    return {'ok': True, 'mensagem': f"{msg} {GE.AVISO_RECALCULAR} (O 💰 Valor do Estoque ainda é no programa do PC.)"}


# ------------------------------------------------------------------------------
# 🧮 Ajustar notas antigas pelo valor total da nota (sem XML)
# ------------------------------------------------------------------------------
def _diferencas():
    """As notas do listar_notas_com_diferenca + 'Incompleta' (salva com itens de fora: a diferença é o valor deles)."""
    try:
        notas = database.listar_notas_com_diferenca(levantar_erro=True) or []
        incompletas = set()
        if notas:
            conn = GE._conexao()
            try:
                cur = conn.cursor()
                cur.execute("SELECT NotaID FROM NotasFiscaisEntrada WHERE ItensPendentes > 0")
                incompletas = {r[0] for r in cur.fetchall()}
            finally:
                conn.close()
    except ErroEstoque:
        raise
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] notas com diferença: {e}")
        raise ErroEstoque(MSG_BANCO, 503)
    for n in notas:
        n['Incompleta'] = n['NotaID'] in incompletas
    return notas


def _duvida(n):
    if n.get('Incompleta'):
        return 'incompleta'
    if n['Percentual'] > LIMITE_ALERTA:
        return 'grande'
    if n.get('ItensCustoZero') and n.get('ImportadaAntes'):
        return 'bonificacao'
    return None


def diferencas():
    """As notas com o VALOR TOTAL maior que a soma dos itens gravados (a diferença costuma ser ST/frete só no total)."""
    GE._colunas_novas()
    notas = _diferencas()
    return {'notas': [{'id': n['NotaID'], 'data': GE._iso(n['Data']), 'numero': str(n['NumeroNF'] or ''),
                       'fornecedor': ' '.join(str(n['Fornecedor'] or '?').split()), 'fornecedor_id': n['FornecedorID'],
                       'itens': n['Itens'], 'valor': GE._num(n['ValorNF'], 2), 'soma': GE._num(n['SomaItens'], 2),
                       'diferenca': GE._num(n['Diferenca'], 2), 'diferenca_txt': str(n['Diferenca'].quantize(Decimal('0.01'))),
                       'pct': GE._num(n['Percentual'], 1), 'duvida': _duvida(n)} for n in notas],
            'limite': int(LIMITE_ALERTA)}


def previa_diferenca(nota_id):
    """Como os itens da nota ficariam depois do rateio (não grava nada)."""
    nid = GE._id(nota_id, "a nota")
    conn = GE._conexao()
    try:                                     # o database.previa_rateio_nota devolve [] também quando o banco falha
        itens = database._itens_rateio(conn.cursor(), nid)[3] or []
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] prévia do ajuste da nota {nid}: {e}", exc_info=True)
        raise ErroEstoque(MSG_BANCO, 503)
    finally:
        conn.close()
    return {'itens': [{'produto': i['Produto'] or '', 'descricao': i['Descricao'] or '', 'qtd': GE._num(i['Quantidade']),
                       'atual': GE._num(i['CustoAtual']), 'novo': GE._num(i['CustoNovo']),
                       'acrescimo': GE._num((i['CustoNovo'] - i['CustoAtual']) * i['Quantidade'], 2)} for i in itens]}


def aplicar_diferenca(dados, usuario):
    """'✅ Aplicar nas notas marcadas': a diferença de cada nota é dividida entre os itens, proporcional ao valor de cada um."""
    dados = dados or {}
    pedidas = dados.get('notas')
    if not isinstance(pedidas, list) or not pedidas:
        raise ErroEstoque("Marque (✔) pelo menos uma nota.")
    if len(pedidas) > MAX_ITENS_CUSTO:
        raise ErroEstoque("São notas demais de uma vez.")
    marcadas = {}
    for p in pedidas:
        if not isinstance(p, dict):
            raise ErroEstoque("Lista inválida. Atualize a página.")
        marcadas[GE._id(p.get('id'), "a nota")] = str(p.get('diferenca') or '')
    GE._colunas_novas()
    with _trava_custos:
        por_id = {n['NotaID']: n for n in _diferencas()}
        escolhidas = []
        for nid, dif in marcadas.items():
            n = por_id.get(nid)
            if not n or str(n['Diferenca'].quantize(Decimal('0.01'))) != dif:
                raise ErroEstoque("A diferença de uma das notas mudou (alguém já ajustou ou a nota mudou): nada foi gravado. "
                                  "Atualize a lista.", 409)
            if n['Incompleta']:
                raise ErroEstoque(f"A NF {n['NumeroNF']} foi salva INCOMPLETA: a diferença é o valor dos itens que ainda não entraram. "
                                  "Vincule e salve esses itens na aba 🧾 Notas (não ajuste o custo dela aqui). Nada foi gravado.")
            escolhidas.append(n)
        total = sum((n['Diferenca'] for n in escolhidas), Decimal('0'))
        grandes = sum(1 for n in escolhidas if n['Percentual'] > LIMITE_ALERTA)
        if not GE._confirmou(dados, 'aplicar'):
            aviso = (f"\n\n⚠️ {grandes} delas têm diferença GRANDE (acima de {int(LIMITE_ALERTA)}%). Confira se é mesmo imposto."
                     if grandes else "")
            return {'perguntas': [{'chave': 'aplicar', 'titulo': "Aplicar ajuste",
                                   'texto': f"Incluir {GE._reais(total)} no custo dos itens de {len(escolhidas)} nota(s)?\n\n"
                                            f"Só o CUSTO muda (as quantidades ficam iguais). {GE.TEXTO_FECHADO}{aviso}"}]}
        ok, msg = database.ratear_diferenca_nas_notas([n['NotaID'] for n in escolhidas])
    if not ok:
        raise ErroEstoque(GE._amigavel(msg, "Não consegui gravar o ajuste (nada foi mudado). Tente de novo; se continuar, veja o log."),
                          500)
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: ajustou pelo valor total {len(escolhidas)} nota(s) "
                f"({', '.join(str(n['NotaID']) for n in escolhidas[:20])}): {msg}")
    return {'ok': True, 'mensagem': f"{msg} {GE.AVISO_RECALCULAR} (O 💰 Valor do Estoque ainda é no programa do PC.)"}
