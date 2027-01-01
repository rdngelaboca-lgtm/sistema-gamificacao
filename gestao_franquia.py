# ==============================================================================
# == gestao_franquia.py - [GESTÃO WEB] 🏷️ Cadastro Franquia
# ==============================================================================
# A aba "🏷️ Cadastro Franquia" do programa do PC (gestao_estoque_main.py) no navegador: Gestão › 📦 Estoque ›
# 🏷️ Franquia (só gestor, mesmo login do app de compras).
#
# As REGRAS são as do cadastro_franquia.py (o mesmo arquivo que o programa usa): a lista com as sugestões do sistema
# (nome limpo, código de barras da UNIDADE, NCM, custo da nota que está chegando ou da última compra, markup padrão
# da categoria e preço de venda = custo × markup terminando em ,90), gravar o que o gestor digitou (só os campos que
# mudaram, como o programa: o preço que é só "custo × markup" continua automático), a situação de cada produto
# (para enviar / enviado / cadastrado / não vende), o markup por categoria e os códigos de barras das notas antigas.
#
# Diferenças da tela do programa, por ser Web:
#   - a planilha para a franquia sai pelo planilha_xlsx (o servidor não precisa do openpyxl), com as mesmas 5 colunas
#     (código de barras e NCM como TEXTO, para o Excel não virar 7,89E+12);
#   - marcar como ENVIADO ou CADASTRADO grava os valores que estavam NA TELA: se a lista mudou no servidor desde que a
#     tela carregou (chegou nota nova, alguém mexeu no programa do PC ou em outra tela), o servidor recusa e a tela
#     carrega de novo (cada linha leva uma "assinatura" dos valores);
#   - o "⚙️ Markup por categoria" confere todos os valores antes de gravar (o programa gravava até o primeiro erro);
#   - "🔎 Códigos de barras das notas antigas" roda em segundo plano (pode levar minutos) e a tela acompanha.
# ==============================================================================
import hashlib
import json
import logging
import os
import threading
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation

import cadastro_franquia as cf
import database
import gestao_estoque as GE
import planilha_xlsx
from gestao_estoque import ErroEstoque

logger = logging.getLogger(__name__)

VALOR_MAXIMO = Decimal('1000000000')     # o mesmo limite do catálogo (GE._decimal)
MSG_BANCO = "Sem conexão com o banco de dados (ou ele não respondeu). Tente de novo em alguns segundos."
MSG_GRAVAR = "Não consegui gravar no banco de dados. Tente de novo em alguns segundos; se continuar, veja o log."
MSG_MUDOU = ("A lista mudou no servidor desde que esta tela carregou (chegou nota nova ou alguém mexeu no programa do "
             "PC ou em outra tela). Carreguei de novo: confira e clique outra vez.")
MSG_SEM_PRODUTO = ("Produto não encontrado (pode ter sido apagado ou juntado com outro em outra tela). Carreguei a lista "
                   "de novo.")
MOSTRAR = [('pendente', '📝 Para enviar'), ('chegando', '🚚 Chegando nas notas novas'),
           ('enviado', '📤 Enviados (aguardando a franquia)'), ('cadastrado', '✅ Cadastrados'),
           ('nao_vende', '🚫 Não vende'), ('todos', 'Todos')]
CAMPOS = ('nome', 'ean', 'ncm', 'custo', 'markup', 'venda')
MAX_CAMPO = 300
COLUNAS_PLANILHA = [(cf.COLUNAS_PLANILHA[0], 'texto', 48), (cf.COLUNAS_PLANILHA[1], 'texto', 18),
                    (cf.COLUNAS_PLANILHA[2], 'texto', 12), (cf.COLUNAS_PLANILHA[3], 'reais', 15),
                    (cf.COLUNAS_PLANILHA[4], 'reais', 15)]

_trava = threading.Lock()            # as gravações da Web uma de cada vez (conferir e gravar juntos)
_trava_codigos = threading.Lock()
_codigos = {'rodando': False, 'id': 0, 'i': 0, 'total': 0, 'resultados': {}}     # resultados: {id: resultado}


class ErroComDados(ErroEstoque):
    """Erro que leva junto a lista nova (a tela redesenha sem outra viagem ao servidor)."""
    def __init__(self, mensagem, status, dados):
        super().__init__(mensagem, status)
        self.dados = dados


# ------------------------------------------------------------------------------
# Ajudantes
# ------------------------------------------------------------------------------
def _preparar():
    """A tabela CadastroFranquia e o markup padrão das categorias (o programa cria na 1ª vez)."""
    try:
        cf.garantir_tabelas()
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] franquia: não consegui preparar o banco: {e}")
        raise ErroEstoque(MSG_BANCO, 503)


def _chamar(funcao, *args, **kw):
    """Chama o cadastro_franquia: erro de validação vira a mensagem dele; erro do banco vira mensagem amigável."""
    _preparar()
    try:
        return funcao(*args, **kw)
    except ErroEstoque:
        raise
    except cf.ErroCadastro as e:
        texto = str(e)
        if texto.startswith(("Sem conexão", "Não deu para preparar")):
            logger.error(f"[ESTOQUE WEB] franquia ({funcao.__name__}): {texto}")
            raise ErroEstoque(MSG_BANCO, 503)
        raise ErroEstoque(texto, 400)
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] franquia ({funcao.__name__}): {e}", exc_info=True)
        raise ErroEstoque(MSG_GRAVAR, 503)


def _texto_editor(chave, valor):
    """O _franq_texto do programa: o que aparece no campo do editor (custo com até 4 casas, venda com 2)."""
    if valor is None:
        return ''
    if chave in ('custo', 'venda'):
        texto = f"{Decimal(str(valor)):.{2 if chave == 'venda' else 4}f}"
        inteiro, dec = texto.split('.')
        return f"{inteiro},{dec[:2] + dec[2:].rstrip('0')}"
    if chave == 'markup':
        return GE._qtd(valor)
    return str(valor)


def _canon(v):
    if v is None:
        return ''
    try:
        return format(Decimal(str(v)).normalize(), 'f')
    except (InvalidOperation, ValueError):
        return str(v)


def _assinatura(l):
    """Os valores que a planilha e o "marcar" gravam: se mudarem no servidor, a tela está velha. Começa pela situação
    ('pendente.…'): 🚫 Não vende e 📝 Para enviar só mudam a situação, então só ela precisa continuar igual."""
    base = json.dumps([l['Status'], l['Nome'] or '', l['EAN'] or '', l['NCM'] or '', _canon(l['Custo']),
                       _canon(l['Markup']), _canon(l['PrecoVenda'])], ensure_ascii=False)
    return f"{l['Status']}.{hashlib.sha1(base.encode('utf-8')).hexdigest()[:16]}"


def _linha(l):
    chegando = l.get('Chegando')
    return {
        'id': int(l['ProdutoID']), 'produto': l['Produto'], 'un': l['Unidade'], 'categoria': l['Categoria'],
        'status': l['Status'], 'status_txt': l['TextoStatus'],
        'situacao': l['TextoStatus'] + (" 🚚" if chegando and l['Status'] == cf.PENDENTE else ""),
        'nome': l['Nome'] or '', 'ean': l['EAN'] or '—', 'ncm': l['NCM'] or '—',
        'custo': GE._reais(l['Custo']) if l['Custo'] else '—',
        'markup': GE._qtd(l['Markup']) if l['Markup'] else '—',
        'venda': GE._reais(l['PrecoVenda']) if l['PrecoVenda'] else '—',
        'origem': l['OrigemCusto'] or '', 'origem_ean': l.get('OrigemEAN') or '', 'avisos': list(l['Avisos'] or []),
        'markup_padrao': GE._qtd(l['MarkupPadrao']) if l.get('MarkupPadrao') else None,
        'chegando': ({'nf': str(chegando.get('nf') or ''), 'fornecedor': chegando.get('fornecedor') or ''}
                     if chegando else None),
        'ed': {'nome': _texto_editor('nome', l['Nome']), 'ean': _texto_editor('ean', l['EAN']),
               'ncm': _texto_editor('ncm', l['NCM']), 'custo': _texto_editor('custo', l['Custo']),
               'markup': _texto_editor('markup', l['Markup']), 'venda': _texto_editor('venda', l['PrecoVenda'])},
        'busca': GE._sem_acento(f"{l['Nome']} {l['Produto']} {l['EAN'] or ''} {l['ProdutoID']}"),
        'ass': _assinatura(l)}


def _listar_cf():
    _preparar()
    try:
        return cf.listar(pasta=GE._pasta_xml_sefaz())
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] franquia: lista: {e}", exc_info=True)
        raise ErroEstoque(MSG_BANCO, 503)


def _resposta_lista(d):
    linhas = d['linhas']
    ordenadas = sorted(linhas, key=lambda l: (l['Chegando'] is None, GE._sem_acento(l['Nome'])))
    contagem = Counter(l['Status'] for l in linhas)
    sem = d.get('sem_produto') or []
    aviso = None
    if sem:
        notas = sorted({f"NF {s.get('nf')}" for s in sem})
        aviso = (f"⚠️ {len(sem)} item(ns) das notas novas ({', '.join(notas[:4])}" + ("…" if len(notas) > 4 else "")
                 + ") ainda não têm produto no estoque: crie/vincule na aba 🧾 Notas e eles aparecem aqui para mandar "
                   "ao cadastro.")
    return {'linhas': [_linha(l) for l in ordenadas],
            'categorias': sorted({l['Categoria'] for l in linhas}, key=GE._sem_acento),
            'contagem': {'pendente': contagem.get(cf.PENDENTE, 0), 'enviado': contagem.get(cf.ENVIADO, 0),
                         'cadastrado': contagem.get(cf.CADASTRADO, 0), 'nao_vende': contagem.get(cf.NAO_VENDE, 0),
                         'chegando': sum(1 for l in linhas if l['Status'] == cf.PENDENTE and l['Chegando'])},
            'aviso_novos': aviso, 'mostrar': [{'chave': k, 'rotulo': t} for k, t in MOSTRAR]}


def _depois(mensagem):
    """A resposta de uma gravação: a mensagem e a lista nova (se a lista não vier, a gravação já foi feita)."""
    try:
        return dict(_resposta_lista(_listar_cf()), ok=True, mensagem=mensagem)
    except ErroEstoque:
        return {'ok': True, 'mensagem': mensagem + " (Não consegui carregar a lista de novo: clique em 🔄.)",
                'recarregar': True}


def _ids(dados):
    return GE._ids((dados or {}).get('ids'), "os produtos")


def _assinaturas(dados):
    a = (dados or {}).get('ass')
    if not isinstance(a, dict):
        return {}
    return {str(k): str(v)[:40] for k, v in list(a.items())[:GE.MAX_IDS]}


def _faltando(ids):
    """Os IDs que não estão mais no catálogo (apagados ou juntados com outro depois que a tela carregou): gravar para
    eles criaria uma linha solta no CadastroFranquia."""
    conn = GE._conexao()
    try:
        cur = conn.cursor()
        achados = set()
        for i in range(0, len(ids), 500):
            parte = ids[i:i + 500]
            cur.execute(f"SELECT ProdutoID FROM ProdutosEstoque WHERE ProdutoID IN ({', '.join('?' for _ in parte)})", *parte)
            achados.update(int(r[0]) for r in cur.fetchall())
        return [i for i in ids if i not in achados]
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] franquia: conferir os produtos: {e}", exc_info=True)
        raise ErroEstoque(MSG_BANCO, 503)
    finally:
        conn.close()


def _recusar_se_faltar(ids, mensagem):
    if _faltando(ids):
        raise ErroComDados(mensagem, 409, _resposta_lista(_listar_cf()))


def _conferir(ids, assinaturas, so_situacao=False):
    """As linhas de agora dos produtos escolhidos; se algum sumiu ou mudou desde a tela, erro 409 com a lista nova.
    so_situacao: basta a situação continuar a mesma (o resto pode ter mudado: chegou nota, leram um código de barras)."""
    atual = _listar_cf()
    por_id = {int(l['ProdutoID']): l for l in atual['linhas']}

    def igual(i):
        a = assinaturas.get(str(i))
        if so_situacao:
            return isinstance(a, str) and a.split('.', 1)[0] == por_id[i]['Status']
        return a == _assinatura(por_id[i])
    if any(i not in por_id or not igual(i) for i in ids):
        raise ErroComDados(MSG_MUDOU, 409, _resposta_lista(atual))
    return [por_id[i] for i in ids]


# ------------------------------------------------------------------------------
# A lista
# ------------------------------------------------------------------------------
def lista():
    return _resposta_lista(_listar_cf())


# ------------------------------------------------------------------------------
# O editor do produto (Enter = salvar)
# ------------------------------------------------------------------------------
def _textos(valor, nome):
    if not isinstance(valor, dict):
        raise ErroEstoque(f"Dados inválidos ({nome}). Atualize a página.")
    saida = {}
    for c in CAMPOS:
        v = valor.get(c)
        if v is None:
            v = ''
        if not isinstance(v, (str, int, float)) or isinstance(v, bool):
            raise ErroEstoque(f"Dados inválidos ({nome}). Atualize a página.")
        saida[c] = str(v)[:MAX_CAMPO]
    return saida


def salvar(produto_id, dados, usuario):
    """O salvar_editor_franquia do programa: grava só o que mudou desde que o produto foi aberto."""
    pid = GE._id(produto_id, "o produto")
    dados = dados if isinstance(dados, dict) else {}
    antes = _textos(dados.get('antes'), "antes")
    novos = {c: v.strip() for c, v in _textos(dados.get('novos'), "novos").items()}
    mudou = {c for c in CAMPOS if novos[c] != antes[c]}
    if not mudou:
        return {'ok': True, 'mensagem': "Nada mudou.", 'nada': True}
    try:
        custo = cf.numero(novos['custo'], 'Custo')
        markup = cf.numero(novos['markup'], 'Markup')
        venda = cf.numero(novos['venda'], 'Preço de venda')
    except cf.ErroCadastro as e:
        raise ErroEstoque(str(e), 400)
    for campo, nome_campo, valor in (('custo', 'Custo', custo), ('markup', 'Markup', markup),
                                     ('venda', 'Preço de venda', venda)):
        if campo in mudou and valor is not None and abs(valor) >= VALOR_MAXIMO:
            raise ErroEstoque(f"O campo '{nome_campo}' está grande demais. Confira o número.", 400)
    # o preço que é só "custo × markup" continua automático (acompanha o custo da próxima nota);
    # preço digitado diferente da conta fica gravado como está
    try:
        venda_auto = venda is not None and venda == cf.preco_venda_sugerido(custo, markup)
    except ArithmeticError:
        raise ErroEstoque("Custo × markup deu um número grande demais. Confira os números.", 400)
    with _trava:
        _recusar_se_faltar([pid], MSG_SEM_PRODUTO)
        _chamar(cf.salvar, pid,
                nome=novos['nome'] if 'nome' in mudou else None,
                ean=novos['ean'].replace('—', '') if 'ean' in mudou else None,
                ncm=novos['ncm'].replace('—', '') if 'ncm' in mudou else None,
                custo=novos['custo'] if 'custo' in mudou else None,
                markup=novos['markup'] if ('markup' in mudou or 'venda' in mudou) else None,
                venda=('' if venda_auto else novos['venda']) if mudou & {'venda', 'markup', 'custo'} else None)
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: franquia: produto {pid} gravado ({', '.join(sorted(mudou))}).")
    return dict(_depois(f"{novos['nome'] or antes['nome'] or f'Produto {pid}'}: gravado."), produto_id=pid)


def voltar_sugestao(dados, usuario):
    """↺ Voltar à sugestão: apaga custo, markup e preço digitados (só dos que estão 'Para enviar')."""
    ids = _ids(dados)
    with _trava:
        _chamar(cf.voltar_para_sugestao, ids)
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: franquia: {len(ids)} produto(s) voltaram para a sugestão.")
    return _depois(f"{len(ids)} produto(s): custo, markup e preço voltaram para a sugestão do sistema.")


# ------------------------------------------------------------------------------
# Ações nos selecionados
# ------------------------------------------------------------------------------
def aplicar_markup(dados, usuario):
    """Markup: [ ] Aplicar aos selecionados (o preço de venda é refeito; enviados/cadastrados não mudam)."""
    ids = _ids(dados)
    markup = (dados or {}).get('markup')
    if markup is not None and (not isinstance(markup, (str, int, float)) or isinstance(markup, bool)):
        raise ErroEstoque("Markup inválido.")
    with _trava:
        _recusar_se_faltar(ids, MSG_MUDOU)
        msg = _chamar(cf.aplicar_markup, ids, str(markup if markup is not None else '')[:MAX_CAMPO])
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: franquia: {msg}")
    return _depois(msg)


def marcar(dados, usuario):
    """✅ Já cadastrado / 🚫 Não vende / 📝 Voltar para 'Para enviar' / 📤 enviados (depois da planilha)."""
    dados = dados if isinstance(dados, dict) else {}
    status = dados.get('status')
    if status not in cf.STATUS:
        raise ErroEstoque("Situação inválida. Atualize a página.")
    ids = _ids(dados)
    with _trava:
        # ✅ grava os valores da tela (têm de ser os de agora); 🚫 e 📝 só mudam a situação
        linhas = _conferir(ids, _assinaturas(dados), so_situacao=status in (cf.NAO_VENDE, cf.PENDENTE))
        _chamar(cf.marcar, linhas, status)
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: franquia: {len(ids)} produto(s) marcado(s) como {status}.")
    return _depois(f"{len(ids)} produto(s) marcado(s): {cf.TEXTO_STATUS[status]}.")


def planilha(dados, usuario):
    """📤 Gerar planilha para a franquia: as 5 colunas, com os valores que estão na tela (na ordem da tela)."""
    dados = dados if isinstance(dados, dict) else {}
    ids = _ids(dados)
    linhas = _conferir(ids, _assinaturas(dados))
    conteudo = planilha_xlsx.gerar([{'nome': 'Cadastro', 'colunas': COLUNAS_PLANILHA, 'linhas': [
        [l.get('Nome') or '', l.get('EAN') or '', l.get('NCM') or '',
         l['Custo'] if l.get('Custo') else None, l['PrecoVenda'] if l.get('PrecoVenda') else None] for l in linhas]}])
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: franquia: planilha com {len(linhas)} produto(s).")
    return conteudo, f"Cadastro_Franquia_{date.today():%Y-%m-%d}.xlsx"


# ------------------------------------------------------------------------------
# ⚙️ Markup por categoria
# ------------------------------------------------------------------------------
def _markups_agora():
    _preparar()
    try:
        return database.listar_categorias_produto(levantar_erro=True) or [], cf.markups_por_categoria()
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] franquia: markup das categorias: {e}", exc_info=True)
        raise ErroEstoque(MSG_BANCO, 503)


def markups():
    categorias, atuais = _markups_agora()
    return {'categorias': [{'categoria': c, 'markup': GE._qtd(atuais[c]) if c in atuais else ''} for c in categorias]}


def salvar_markups(dados, usuario):
    """Grava os markups que mudaram: confere TODOS antes e grava todos juntos (um valor errado, uma categoria que
    sumiu agora ou o banco caindo no meio = nada gravado)."""
    mudancas = (dados or {}).get('mudancas') if isinstance(dados, dict) else None
    if not isinstance(mudancas, list) or len(mudancas) > 2000:
        raise ErroEstoque("Dados inválidos. Atualize a página.")
    with _trava:
        categorias, atuais = _markups_agora()
        existentes = set(categorias)
        gravar = []
        for m in mudancas:
            if not isinstance(m, dict) or not isinstance(m.get('categoria'), str):
                raise ErroEstoque("Dados inválidos. Atualize a página.")
            cat = m['categoria']
            antes = m.get('antes') if isinstance(m.get('antes'), str) else ''
            novo = (m.get('novo') if isinstance(m.get('novo'), str) else '').strip()[:MAX_CAMPO]
            if novo == antes.strip():
                continue
            if cat not in existentes:
                raise ErroComDados(f"A categoria '{cat}' não existe mais (foi renomeada ou excluída). Abra de novo.", 409,
                                   markups())
            if (GE._qtd(atuais[cat]) if cat in atuais else '') != antes:
                raise ErroComDados(f"O markup de {cat} foi mudado (no programa do PC ou em outra tela) enquanto você "
                                   "editava. Confira e salve de novo.", 409, markups())
            try:
                valor = cf.numero(novo, 'Markup')
            except cf.ErroCadastro as e:
                raise ErroEstoque(f"{cat}: {e}")
            if valor is not None and (valor < 0 or valor > cf.MARKUP_MAXIMO):
                raise ErroEstoque(f"{cat}: Markup precisa estar entre 0 e {cf.MARKUP_MAXIMO} (ex.: 2,5 = custo × 2,5).")
            gravar.append((cat, novo))
        if gravar:
            try:
                _chamar(cf.definir_markups_categorias, gravar)
            except ErroEstoque as e:
                if e.status == 400:     # renomearam ou excluíram a categoria no programa do PC agora há pouco
                    raise ErroComDados(f"{e} Nada foi gravado: confira e salve de novo.", 409, markups())
                raise
    if gravar:
        logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: franquia: markup padrão de "
                    + ", ".join(f"{c} = {n or '(sem)'}" for c, n in gravar))
    return _depois(f"Markup padrão atualizado em {len(gravar)} categoria(s).")


# ------------------------------------------------------------------------------
# 🔎 Códigos de barras das notas antigas (em segundo plano: pode levar minutos)
# ------------------------------------------------------------------------------
def codigos_iniciar(usuario):
    _preparar()
    with _trava_codigos:
        if _codigos['rodando']:
            return {'rodando': True, 'id': _codigos['id'], 'i': _codigos['i'], 'total': _codigos['total']}
        _codigos.update(rodando=True, i=0, total=0)
        _codigos['id'] += 1
        meu_id = _codigos['id']
    quem = GE._quem(usuario)

    def progresso(i, total):
        with _trava_codigos:
            _codigos['i'], _codigos['total'] = i, total

    def trabalho():
        try:
            base = GE._pasta_xml_sefaz()
            lidos, novos = cf.aprender_codigos_das_notas(pastas=[base, os.path.join(base, 'importadas')],
                                                         progresso=progresso)
            resultado = {'ok': True, 'lidos': lidos, 'novos': novos,
                         'texto': f"Li {lidos} nota(s) e achei o código da unidade de {novos} produto(s) comprado(s) "
                                  "em caixa."}
        except Exception as e:
            logger.error(f"[ESTOQUE WEB] franquia: códigos das notas antigas: {e}", exc_info=True)
            resultado = {'ok': False, 'texto': "Não consegui ler as notas antigas agora. Tente de novo mais tarde; se "
                                               "continuar, veja o log."}
        logger.info(f"[ESTOQUE WEB] {quem}: franquia: códigos de barras das notas antigas: {resultado['texto']}")
        with _trava_codigos:
            _codigos['rodando'] = False
            _codigos['resultados'][meu_id] = dict(resultado, id=meu_id)
            for velho in sorted(_codigos['resultados'])[:-5]:      # guarda só os últimos
                del _codigos['resultados'][velho]

    threading.Thread(target=trabalho, daemon=True, name='franquia-codigos-web').start()
    return {'rodando': True, 'id': meu_id, 'i': 0, 'total': 0}


def codigos_estado(codigo_id=None):
    """A leitura pedida (ou a última): rodando, ou o resultado dela. Uma leitura que acabou continua com o resultado
    mesmo se outra começou depois (a tela que acompanhava a 1ª mostra o dela)."""
    try:
        pedido = int(codigo_id) if codigo_id not in (None, '') else None
    except (TypeError, ValueError):
        pedido = -1
    with _trava_codigos:
        atual = _codigos['id']
        if _codigos['rodando'] and pedido in (None, atual):
            return {'rodando': True, 'id': atual, 'i': _codigos['i'], 'total': _codigos['total']}
        r = _codigos['resultados'].get(atual if pedido is None else pedido)
    if r:
        return dict(r, rodando=False)
    return {'rodando': False, 'id': None}
