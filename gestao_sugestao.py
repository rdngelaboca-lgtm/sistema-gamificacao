# ==============================================================================
# == gestao_sugestao.py - [GESTÃO WEB] 🛒 Sugestão de compra e 🍦 Buffet
# ==============================================================================
# A aba "5. Sugestão de Compra" do programa do PC (gestao_estoque_main.py) no navegador: Gestão › 📦 Estoque ›
# 🛒 Sugestão (só gestor, mesmo login do app de compras).
#
# As CONTAS são as do programa:
#   - database.calcular_sugestao_compra (a mesma função do programa e do app de compras): estoque de hoje, consumo
#     por dia (Ponto A → Ponto B: automático pelos últimos N dias, desde a 1ª compra, todo o histórico ou uma
#     contagem escolhida) e os fornecedores (o da última compra e o mais barato em 12 meses);
#   - linha_sugestao = a calcular_linha_sugestao do programa, copiada aqui sem mudar nada (o programa importa o
#     tkinter, que o servidor não tem): quanto pedir (arredondado para caixas do fornecedor), a situação (crítico,
#     comprar, ok, conferir, sem giro, nunca contado), quando acaba e o "🧮 Como calculei" com os mesmos textos;
#   - 📤 pedido por fornecedor (última compra, mais barato ou o do filtro), a mensagem para o WhatsApp, 📊 Excel e
#     🖨️ PDF (o mesmo sugestao_pdf.py do programa);
#   - 📜 histórico das compras do produto (a correção usa a janela ✏️ dos 🔗 Vínculos: o mesmo corrigir_compra);
#   - 🍦 Buffet: database.ranking_buffet e os arquivos do programa (config_sabores_buffet.json com os sabores
#     marcados e config_buffet_preferencias.json com os dias e as vagas), na pasta do sistema NO SERVIDOR. Se o
#     programa do PC roda nessa mesma pasta, a seleção é uma só; se roda em outro computador, cada um tem a sua
#     (os arquivos não estão no banco).
#
# Como a tela do programa, a tabela é uma "foto" do banco na hora do 🔄 Gerar: mudar os dias a cobrir ou o prazo
# refaz só a conta (o servidor guarda a foto por algumas horas; se ela se perder, a tela gera de novo sozinha).
# ==============================================================================
import importlib.util
import json
import logging
import math
import os
import secrets
import tempfile
import threading
import time
from collections import OrderedDict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import database
import gestao_estoque as GE
import planilha_xlsx
from gestao_estoque import ErroEstoque

try:
    import config
except Exception:                      # (sem o config.py só a mensagem do WhatsApp fica sem o nome da loja)
    config = None

logger = logging.getLogger(__name__)

MSG_BANCO = "Sem conexão com o banco de dados (ou ele não respondeu). Tente de novo em alguns segundos."
MSG_FOTO = ("A sugestão que estava na tela não está mais no servidor (ele reiniciou ou passou muito tempo). "
            "Clique em 🔄 Gerar sugestão de novo.")
MSG_SEM_PDF = ("O servidor ainda não tem a biblioteca que monta o PDF (fpdf2). Enquanto isso, use o 📊 Excel. "
               "Para instalar: no servidor, rode  pip install fpdf2  no ambiente do sistema e reinicie o serviço.")

# O Ponto A do programa: (chave da tela, texto do programa, valor para o database.calcular_sugestao_compra)
PONTO_A = [('auto', "🔄 AUTOMÁTICO - consumo dos últimos dias (recomendado)", None),
           ('primeira_compra', "🧾 DESDE A PRIMEIRA COMPRA (estoque zero antes da 1ª nota)", -2),
           ('historico', "⏮️ TODO O HISTÓRICO de contagens", -1)]
MOSTRAR = [('ativos', '✅ Produtos ativos (contados)'), ('comprar', '🛒 Só o que precisa comprar'),
           ('conferir', '⚠️ Conferir (conta não fecha)'), ('nunca_recente', '❔ Nunca contados, mas comprados recentemente'),
           ('parados', '💤 Parados (zerados e sem movimento)'), ('todos', 'Todos os produtos')]
# (mínimo, máximo, padrão) dos campos de dias, como no programa
LIMITES = {'cobertura': (1, 365, 30), 'prazo': (0, 60, 2), 'janela': (14, 365, 90)}
NOMES_DIAS = {'cobertura': "Comprar para cobrir", 'prazo': "Prazo de entrega", 'janela': "Últimos dias do consumo"}
BUFFET_DIAS = (1, 3650, 90)
BUFFET_VAGAS = (1, 500, 36)
MAX_IDS = 20000
MAX_TEXTO_PDF = 600

# A "foto" de cada 🔄 Gerar: código -> {'func', 'quando', 'res', ...}. Poucas e por poucas horas (cada uma tem todos os
# produtos); a mais antiga sai primeiro.
_FOTOS = OrderedDict()
_FOTOS_TRAVA = threading.Lock()
_FOTO_SEGUNDOS = 4 * 3600
_FOTOS_MAXIMO = 12

ARQUIVO_PREFS_BUFFET = os.path.join(GE.PASTA, 'config_buffet_preferencias.json')
_SABORES_TRAVA = threading.Lock()       # dois "Salvar seleção" ao mesmo tempo: o segundo vê o que o primeiro gravou
ARQUIVO_SABORES_ANTIGO = os.path.abspath('config_sabores_buffet.json')     # o do programa antigo ("pasta atual")
FIXO, ROTATIVO = "★ FIXO", "↻ ROTATIVO"


# ------------------------------------------------------------------------------
# Os formatos do programa (fmt_qtd, fmt_reais, qtd_para_pedido, fmt_data), iguais
# ------------------------------------------------------------------------------
def fmt_qtd(valor):
    """3.500 -> '3,5'   2.000 -> '2'."""
    try:
        v = Decimal(str(valor))
    except (InvalidOperation, ValueError):
        return str(valor)
    texto = f"{v:.3f}".rstrip('0').rstrip('.')
    return texto.replace('.', ',') if texto else '0'


def fmt_reais(valor):
    """1234.5 -> 'R$ 1.234,50' (arredondamento comercial)."""
    try:
        v = Decimal(str(valor or 0))
    except (InvalidOperation, ValueError):
        v = Decimal('0')
    v = v.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return "R$ " + f"{v:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')


UNIDADES_FRACIONADAS = {'KG', 'G', 'GR', 'L', 'LT', 'ML', 'M'}


def qtd_para_pedido(sugestao, unidade):
    """Unidades inteiras (UN, CX, PCT...) sobem para o próximo inteiro; peso/volume (KG, L...) ficam com até 3 casas."""
    s = Decimal(str(sugestao or 0))
    if s <= 0:
        return Decimal('0')
    if str(unidade or '').strip().upper() in UNIDADES_FRACIONADAS:
        return s.quantize(Decimal('0.001'))
    return Decimal(math.ceil(s))


def _fmt_d(d):
    return d.strftime('%d/%m/%Y') if d else '--'


def fmt_data(valor, vazio='--'):
    if valor is None or valor == '':
        return vazio
    if hasattr(valor, 'strftime'):
        return valor.strftime('%d/%m/%Y')
    texto = str(valor).strip()
    try:
        return datetime.fromisoformat(texto[:19]).strftime('%d/%m/%Y')
    except ValueError:
        return texto[:10]


def _br1(valor, casas=1):
    """O br() do Buffet do programa: 1 casa, vírgula."""
    try:
        return f"{Decimal(str(valor)):.{casas}f}".replace('.', ',')
    except (InvalidOperation, ValueError):
        return str(valor)


def _sem_acento_pc(texto):
    """O sem_acento do programa (a ordem dos fornecedores e dos itens do pedido)."""
    return GE._sem_acento(texto)


def _f(v, casas=4):
    if v is None:
        return None
    try:
        return round(float(v), casas)
    except (TypeError, ValueError):
        return None


def _iso(d):
    return d.isoformat() if isinstance(d, (date, datetime)) else None


# ------------------------------------------------------------------------------
# A decisão de compra de UM produto: a calcular_linha_sugestao do programa, sem mudar nada
# ------------------------------------------------------------------------------
def linha_sugestao(item, dias_cobertura, prazo_dias, data_ref, preferir='ultimo'):
    """
    Sugestão = consumo/dia x (prazo de entrega + dias a cobrir) + estoque mínimo - estoque hoje
    (o prazo entra porque o estoque continua saindo enquanto o pedido não chega).
    A quantidade é arredondada para CAIXAS do fornecedor escolhido (Qtd/Cx do vínculo).
    preferir: 'ultimo' = fornecedor da última compra; 'barato' = mais barato em 12 meses; ('fornecedor', id).
    """
    D0 = Decimal('0')
    cobertura, prazo = Decimal(int(dias_cobertura)), Decimal(int(prazo_dias))
    un = item['Unidade']
    minimo = item['EstoqueMinimo'] or D0
    umd = item['UsoMedioDiario'] or D0
    estoque = item['EstoqueHoje']
    if isinstance(preferir, tuple) and preferir[0] == 'fornecedor':
        forn = (item.get('PorFornecedor') or {}).get(preferir[1]) or item.get('FornecedorUltimo')
    else:
        forn = (item.get('FornecedorBarato') if preferir == 'barato' else None) or item.get('FornecedorUltimo')
    fator = forn['Fator'] if forn and forn.get('Fator') and forn['Fator'] > 0 else Decimal('1')
    nome = item['NomeProduto']
    exp = [f"{nome} ({un})"]
    comprado_recente = (item.get('ComprasJanela') or D0) > 0
    resultado = {'item': item, 'estoque': estoque, 'umd': umd, 'sugestao': D0, 'qtd_pedido': D0, 'embalagens': D0,
                 'fator': fator, 'texto_pedido': '', 'fornecedor': forn, 'custo_total': D0, 'acaba_em': None,
                 'dias_restantes': None, 'comprado_recente': comprado_recente, 'parado': False, 'explicacao': exp}

    if not item['Contado']:
        resultado.update(situacao="❔ NUNCA CONTADO", tag='nunca')
        exp.append(f"❔ Este produto NUNCA foi contado até {_fmt_d(item.get('DataUltimaContagem') or data_ref)}: "
                   "sem contagem não dá para saber o estoque nem o consumo.")
        if comprado_recente:
            exp.append(f"   Foram comprados {fmt_qtd(item['ComprasJanela'])} {un} nos últimos dias analisados. "
                       "Inclua este produto na próxima contagem.")
        resultado['colunas'] = (nome, un, "nunca", "—", "—", "—", "—", "", forn['Fornecedor'] if forn else "", "❔ NUNCA CONTADO")
        return resultado

    # ---- Estoque de hoje ----
    marca = "" if item['ContadoNoPontoB'] else "📏 "
    q_l, d_l = item['QtdUltimaContagem'], item['DataUltimaContagem']
    texto_est = f"📦 Estoque hoje ≈ {fmt_qtd(estoque)} {un}: contado {fmt_qtd(q_l)} em {_fmt_d(d_l)}"
    if item['ContagensNoDia'] > 1:
        texto_est += f" (soma de {item['ContagensNoDia']} contagens do mesmo dia)"
    if item['DiasDesdeContagem'] > 0:
        texto_est += (f" + {fmt_qtd(item['ComprasDepois'])} comprado depois - {fmt_qtd(umd * item['DiasDesdeContagem'])} "
                      f"de consumo em {item['DiasDesdeContagem']} dia(s)")
    if not item['ContadoNoPontoB']:
        texto_est += "   [📏 não foi contado no Ponto B]"
    exp.append(texto_est)

    # ---- Consumo ----
    metodo = item['MetodoConsumo']
    if metodo == 'contagens' and item.get('InicioPrimeiraCompra'):
        exp.append(f"📉 Consumo: 0 (estoque considerado ZERO antes da 1ª compra, em {_fmt_d(item['DataInicio'] + timedelta(days=1))}) "
                   f"+ {fmt_qtd(item['ComprasPeriodo'])} comprado - {fmt_qtd(q_l)} contado em {_fmt_d(d_l)} = "
                   f"{fmt_qtd(item['Consumo'])} {un} em {item['DiasPeriodo']} dias = {fmt_qtd(umd)} {un}/dia "
                   f"({fmt_qtd(umd * 30)} {un}/mês)")
    elif metodo == 'contagens':
        exp.append(f"📉 Consumo: {fmt_qtd(item['QtdInicio'])} contado em {_fmt_d(item['DataInicio'])} + {fmt_qtd(item['ComprasPeriodo'])} "
                   f"comprado - {fmt_qtd(q_l)} contado em {_fmt_d(d_l)} = {fmt_qtd(item['Consumo'])} {un} em "
                   f"{item['DiasPeriodo']} dias = {fmt_qtd(umd)} {un}/dia ({fmt_qtd(umd * 30)} {un}/mês)")
    elif metodo == 'compras':
        exp.append(f"📉 Consumo ≈ {fmt_qtd(item['ComprasPeriodo'])} {un} comprados nos últimos {item['DiasPeriodo']} dias = "
                   f"{fmt_qtd(umd)} {un}/dia. Aproximado: o produto só tem 1 contagem (com 2 contagens a conta fica exata).")
    else:
        exp.append("📉 Consumo: sem dados (só 1 contagem e nenhuma compra recente) - considerado zero.")

    if item['ConsumoNegativo']:
        exp.append(f"⚠️ A CONTA NÃO FECHA: {fmt_qtd(item['QtdInicio'])} + {fmt_qtd(item['ComprasPeriodo'])} comprado = "
                   f"{fmt_qtd(item['QtdInicio'] + item['ComprasPeriodo'])}, mas foram contados {fmt_qtd(q_l)} (sobrou mais do que tinha).")
        if item.get('InicioPrimeiraCompra'):
            exp.append("   No modo 'desde a primeira compra' isto também acontece quando JÁ havia estoque antes da "
                       "1ª nota importada (o sistema supõe zero). Nesse caso, use o modo automático.")
        exp.append("   Causas comuns: erro na contagem, nota fiscal não importada, vínculo/Qtd-Cx errado ou "
                   "o mesmo produto cadastrado 2 vezes. Confira antes de comprar.")

    # ---- Sugestão ----
    necessidade = umd * (prazo + cobertura) + minimo - estoque
    sugestao = max(necessidade, D0)
    if fator > 1 and sugestao > 0:
        embalagens = Decimal(math.ceil(sugestao / fator))
        qtd = embalagens * fator
        texto_pedido = f"{fmt_qtd(embalagens)} cx de {fmt_qtd(fator)} ({fmt_qtd(qtd)} {un})"
    else:
        qtd = qtd_para_pedido(sugestao, un)
        embalagens = qtd
        texto_pedido = f"{fmt_qtd(qtd)} {un}" if qtd > 0 else ""
    custo_total = qtd * forn['CustoUnid'] if forn and qtd > 0 else D0
    exp.append(f"🛒 Sugestão: {fmt_qtd(umd)}/dia × ({int(prazo)} de prazo + {int(cobertura)} a cobrir) + mínimo {fmt_qtd(minimo)} "
               f"- estoque {fmt_qtd(estoque)} = {fmt_qtd(necessidade)} → "
               + (f"pedir {texto_pedido}" if qtd > 0 else "não precisa comprar"))
    if forn:
        qual = "mais barato em 12 meses" if preferir == 'barato' and item.get('FornecedorBarato') else "última compra"
        roy = item.get('RoyaltiesPct')   # o custo da sugestão é o CUSTO REAL (nota + royalties)
        exp.append(f"🏪 {forn['Fornecedor']} ({qual}, {_fmt_d(forn['Data'])}): {fmt_reais(forn['CustoUnid'])}/{un}"
                   + (f" (custo real: preço da nota + {fmt_qtd(roy)}% de royalties)" if roy else "")
                   + (f" · caixa de {fmt_qtd(fator)}" if fator > 1 else "")
                   + (f" · total ≈ {fmt_reais(custo_total)}" if qtd > 0 else ""))
        barato = item.get('FornecedorBarato')
        if preferir != 'barato' and barato and barato['CustoUnid'] < forn['CustoUnid'] and barato['FornecedorID'] != forn['FornecedorID']:
            exp.append(f"   💡 Mais barato em 12 meses: {barato['Fornecedor']} a {fmt_reais(barato['CustoUnid'])}/{un} "
                       f"({_fmt_d(barato['Data'])}).")

    # ---- Duração e situação ----
    dias_restantes = (estoque / umd) if umd > 0 else None
    acaba_em = (data_ref + timedelta(days=int(dias_restantes))) if dias_restantes is not None and dias_restantes <= 3650 else None
    if item['ConsumoNegativo']:
        situacao, tag = "⚠️ CONFERIR", 'conferir'
    elif umd <= 0 and sugestao <= 0:
        situacao, tag = "⚪ SEM GIRO", 'sem_giro'
    elif (minimo > 0 and estoque <= minimo) or (dias_restantes is not None and dias_restantes < max(7, int(prazo))):
        situacao, tag = "🔴 CRÍTICO", 'critico'
    elif sugestao > 0:
        situacao, tag = "🟡 COMPRAR", 'comprar'
    else:
        situacao, tag = "🟢 OK", 'ok'
    if dias_restantes is not None and dias_restantes > 365:
        exp.append("⏳ Com o consumo atual, o estoque dura mais de 1 ano.")
    elif dias_restantes is not None:
        exp.append(f"⏳ Dura ≈ {fmt_qtd(dias_restantes.quantize(Decimal('0.1')))} dias → acaba por volta de {_fmt_d(acaba_em)}"
                   + (" (ANTES de um pedido feito hoje chegar!)" if dias_restantes < prazo else ""))
    if estoque <= 0 and umd > 0:
        texto_acaba = "Já acabou"
    elif dias_restantes is not None:
        texto_acaba = "> 1 ano" if dias_restantes > 365 else _fmt_d(acaba_em)
    else:
        texto_acaba = "—"
    parado = tag == 'sem_giro' and estoque <= 0 and not comprado_recente
    consumo_txt = ("≈ " if metodo == 'compras' else "") + fmt_qtd((umd * 30).quantize(Decimal('0.001')))
    resultado.update({
        'sugestao': sugestao, 'qtd_pedido': qtd, 'embalagens': embalagens, 'texto_pedido': texto_pedido,
        'custo_total': custo_total, 'acaba_em': acaba_em, 'dias_restantes': dias_restantes,
        'situacao': situacao, 'tag': tag, 'parado': parado,
        'colunas': (nome, un, _fmt_d(d_l), marca + fmt_qtd(estoque.quantize(Decimal('0.001'))), consumo_txt, texto_acaba,
                    fmt_qtd(sugestao.quantize(Decimal('0.001'))), texto_pedido, forn['Fornecedor'] if forn else "", situacao)})
    return resultado


def _empresa():
    return (getattr(config, 'NOME_EMPRESA', '') or '') if config is not None else ''


SEM_FORNECEDOR = "Sem fornecedor (nunca comprado)"


def texto_pedido_whatsapp(fornecedor, itens):
    """Mensagem pronta para colar no WhatsApp do fornecedor (a do programa). A mais: o grupo "Sem fornecedor" não vira
    "Olá, Sem fornecedor (nunca comprado)!"."""
    empresa = _empresa()
    linhas = [f"Olá, {fornecedor}! Tudo bem?" if fornecedor and fornecedor != SEM_FORNECEDOR else "Olá! Tudo bem?", "",
              "Gostaria de fazer o seguinte pedido:", ""]
    for i in itens:
        linhas.append(f"• {i.get('texto') or (fmt_qtd(i['qtd']) + ' ' + i['un'])} - {i['nome']}")
    linhas += ["", "Pode me confirmar a disponibilidade, o valor e o prazo de entrega?", "Obrigado!"]
    if empresa:
        linhas.append(empresa)
    return "\n".join(linhas)


# ------------------------------------------------------------------------------
# Parâmetros
# ------------------------------------------------------------------------------
def _dias(valor, chave):
    minimo, maximo, _padrao = LIMITES[chave]
    texto = str(valor if valor is not None else '').strip()
    if not texto.isdecimal() or not (minimo <= int(texto) <= maximo):
        raise ErroEstoque(f"{NOMES_DIAS[chave]}: use um número inteiro de {minimo} a {maximo} dias.")
    return int(texto)


def _ponto_a(valor):
    """'auto' / 'primeira_compra' / 'historico' / ID de uma contagem -> o valor do calcular_sugestao_compra."""
    for chave, _texto, v in PONTO_A:
        if valor == chave:
            return v
    if valor in (None, ''):
        return None
    return _id(valor, "a contagem do Ponto A")


def _id(valor, nome):
    """ID que veio da tela: número inteiro (ou texto só com dígitos). 1.5 ou true não viram 1."""
    if isinstance(valor, bool) or not (isinstance(valor, int) or (isinstance(valor, str) and valor.strip().isdecimal())):
        raise ErroEstoque(f"Identificação inválida para {nome}. Atualize a página.")
    return GE._id(valor, nome)


def _ids_lista(lista):
    if not isinstance(lista, list):
        raise ErroEstoque("Lista de produtos inválida. Atualize a página.")
    if len(lista) > MAX_IDS:
        raise ErroEstoque("São produtos demais de uma vez.")
    ids, vistos = [], set()
    for v in lista:
        n = _id(v, "o produto")
        if n not in vistos:
            vistos.add(n)
            ids.append(n)
    return ids


def _rotulo_contagem(c):
    nome = getattr(c, 'NomeContagem', None) or 'Geral'
    return f"ID: {c.ContagemID} - {fmt_data(c.DataContagem)} - {nome} ({c.NomeCompleto})"


def _contagens():
    try:
        return database.listar_contagens_cabecalho(levantar_erro=True) or []
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] sugestão: contagens: {e}")
        raise ErroEstoque(MSG_BANCO, 503)


def dados():
    """O que a tela precisa antes de gerar: as contagens (Pontos A e B), os fornecedores e as opções."""
    contagens = _contagens()
    try:
        fornecedores = database.listar_fornecedores(levantar_erro=True) or []
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] sugestão: fornecedores: {e}")
        raise ErroEstoque(MSG_BANCO, 503)
    return {
        'contagens': [{'id': int(c.ContagemID), 'data': GE._iso(c.DataContagem), 'nome': getattr(c, 'NomeContagem', None) or 'Geral',
                       'responsavel': c.NomeCompleto or '', 'rotulo': _rotulo_contagem(c)} for c in contagens],
        'fornecedores': [{'id': int(f.FornecedorID), 'nome': f.NomeFantasia or f"Fornecedor {f.FornecedorID}"} for f in fornecedores],
        'ponto_a': [{'chave': k, 'rotulo': t} for k, t, _v in PONTO_A],
        'mostrar': [{'chave': k, 'rotulo': t} for k, t in MOSTRAR],
        'limites': {k: {'min': a, 'max': b, 'padrao': p} for k, (a, b, p) in LIMITES.items()},
        'dias_minimos': database.SUGESTAO_DIAS_MINIMOS,
        'hoje': date.today().isoformat(),
    }


# ------------------------------------------------------------------------------
# A foto do 🔄 Gerar
# ------------------------------------------------------------------------------
def _funcionario(usuario):
    try:
        return int((usuario or {}).get('id'))
    except (TypeError, ValueError):
        raise ErroEstoque("Sua sessão expirou. Entre de novo.", 401)


def _guardar_foto(usuario, foto):
    codigo = secrets.token_urlsafe(18)
    foto.update({'func': _funcionario(usuario), 'quando': time.time()})
    with _FOTOS_TRAVA:
        agora = time.time()
        for k in [k for k, v in _FOTOS.items() if agora - v['quando'] > _FOTO_SEGUNDOS]:
            del _FOTOS[k]
        while len(_FOTOS) >= _FOTOS_MAXIMO:
            del _FOTOS[next(iter(_FOTOS))]
        _FOTOS[codigo] = foto
    return codigo


def _foto(dados, usuario):
    codigo = str((dados or {}).get('token') or '')
    with _FOTOS_TRAVA:
        foto = _FOTOS.get(codigo)
        if foto and time.time() - foto['quando'] > _FOTO_SEGUNDOS:
            del _FOTOS[codigo]
            foto = None
    if not foto or foto['func'] != _funcionario(usuario):
        raise ErroEstoque(MSG_FOTO, 410)
    return foto


def _produtos_por_fornecedor():
    """{FornecedorID: [ProdutoID]} pelos VÍNCULOS (o filtro 'Fornecedor' do programa: buscar_ids_produtos_por_fornecedor)."""
    conn = GE._conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT FornecedorID, ProdutoID FROM ProdutosFornecedor WHERE ProdutoID IS NOT NULL")
        saida = {}
        for fid, pid in cur.fetchall():
            if fid is not None:
                saida.setdefault(int(fid), []).append(int(pid))
        return saida
    finally:
        conn.close()


def _linha_json(l):
    it, forn = l['item'], l['fornecedor']
    return {
        'id': it['ProdutoID'], 'nome': it['NomeProduto'], 'un': it['Unidade'], 'cat': it['Categoria'],
        'tag': l['tag'], 'sit': l['situacao'], 'col': list(l['colunas']), 'exp': list(l['explicacao']),
        'qtd': _f(l['qtd_pedido']), 'pedir': l['texto_pedido'], 'forn': forn['Fornecedor'] if forn else '',
        'custo': _f(l['custo_total'], 2), 'est': _f(l['estoque']), 'cm': _f(l['umd'] * 30), 'sug': _f(l['sugestao']),
        'acaba': _iso(l['acaba_em']), 'dias': _f(l['dias_restantes'], 2), 'ult': _iso(it.get('DataUltimaContagem')),
        'recente': bool(l['comprado_recente']), 'parado': bool(l['parado']),
    }


def _linhas(foto, cobertura, prazo, preferir='ultimo', ids=None):
    res = foto['res']
    itens = res['itens']
    if ids is not None:
        por_id = {it['ProdutoID']: it for it in itens}
        itens = [por_id[i] for i in ids if i in por_id]
    return [linha_sugestao(it, cobertura, prazo, res['DataReferencia'], preferir) for it in itens]


def _res_json(foto):
    r = foto['res']
    return {'data_b': _iso(r['DataB']), 'data_ref': _iso(r['DataReferencia']), 'modo': r['Modo'], 'data_a': _iso(r.get('DataA')),
            'janela': r['JanelaDias'], 'dia': foto['dia'].isoformat(), 'fim': foto['params']['fim'], 'ini': foto['params']['ini'],
            'rotulo_fim': foto['rotulos']['fim'], 'rotulo_ini': foto['rotulos']['ini']}


def _conferir_pontos(fim, ini, datas):
    """As mesmas conferências (e textos) do calcular_sugestao_compra, antes de chamá-lo: uma escolha errada dos Pontos
    é aviso para quem escolheu, não um erro no log do servidor (o programa grava essas recusas como ERRO)."""
    if not datas.get(fim):
        raise ErroEstoque(f"Contagem Final (Ponto B) ID {fim} não encontrada.", 409)
    if ini is None or ini < 0:
        return
    if ini not in datas:
        raise ErroEstoque(f"Contagem Inicial (Ponto A) ID {ini} não encontrada.", 409)
    if ini == fim:
        raise ErroEstoque("A Contagem Inicial e a Final não podem ser a mesma. Escolha contagens diferentes "
                          "ou use o modo automático.", 409)
    if datas[ini] and datas[ini] > datas[fim]:
        raise ErroEstoque("A Contagem Inicial (Ponto A) precisa ser ANTERIOR à Contagem Final (Ponto B).", 409)


def gerar(dados, usuario):
    """🔄 Gerar sugestão: lê o banco (como o programa) e devolve a tabela para os dias a cobrir e o prazo."""
    dados = dados if isinstance(dados, dict) else {}
    fim = _id(dados.get('fim'), "a contagem final (Ponto B)")
    ini = _ponto_a(dados.get('ini'))
    janela = _dias(dados.get('janela'), 'janela')
    cobertura, prazo = _dias(dados.get('cobertura'), 'cobertura'), _dias(dados.get('prazo'), 'prazo')
    contagens = _contagens()
    _conferir_pontos(fim, ini, {int(c.ContagemID): GE._data(c.DataContagem) for c in contagens})
    try:
        res = database.calcular_sugestao_compra(fim, ini, janela)
    except Exception as e:
        texto = str(e)
        if any(p in texto for p in ("não encontrada", "não podem ser a mesma", "precisa ser ANTERIOR")):
            raise ErroEstoque(texto, 409)
        logger.error(f"[ESTOQUE WEB] sugestão de compra (Ponto B {fim}, Ponto A {ini}): {e}")
        raise ErroEstoque(MSG_BANCO, 503)
    try:
        forn_pids = _produtos_por_fornecedor()
    except ErroEstoque:
        raise
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] sugestão: produtos por fornecedor: {e}")
        raise ErroEstoque(MSG_BANCO, 503)
    rotulos = {int(c.ContagemID): _rotulo_contagem(c) for c in contagens}
    modo_a = next((k for k, _t, v in PONTO_A if v == ini), None)          # 'auto' / 'primeira_compra' / 'historico'
    foto = {'res': res, 'dia': date.today(), 'params': {'fim': fim, 'ini': modo_a or ini, 'janela': janela},
            'rotulos': {'fim': rotulos.get(fim, f"ID: {fim}"),
                        'ini': next(t for k, t, _v in PONTO_A if k == modo_a) if modo_a else rotulos.get(ini, f"ID: {ini}")}}
    token = _guardar_foto(usuario, foto)
    linhas = _linhas(foto, cobertura, prazo)
    return {'token': token, 'res': _res_json(foto), 'linhas': [_linha_json(l) for l in linhas],
            'forn_pids': {str(k): v for k, v in forn_pids.items()},
            'categorias': sorted({it['Categoria'] for it in res['itens']}, key=GE._sem_acento)}


def linhas(dados, usuario):
    """Mudou os dias a cobrir ou o prazo: refaz só a conta, com a mesma foto do banco (como o programa)."""
    dados = dados if isinstance(dados, dict) else {}
    foto = _foto(dados, usuario)
    cobertura, prazo = _dias(dados.get('cobertura'), 'cobertura'), _dias(dados.get('prazo'), 'prazo')
    return {'res': _res_json(foto), 'linhas': [_linha_json(l) for l in _linhas(foto, cobertura, prazo)]}


# ------------------------------------------------------------------------------
# 📤 Pedido por fornecedor
# ------------------------------------------------------------------------------
def _preferir(dados):
    p = (dados or {}).get('preferir') or 'ultimo'
    if p == 'fornecedor':
        return ('fornecedor', _id(dados.get('fornecedor_id'), "o fornecedor do filtro"))
    if p not in ('ultimo', 'barato'):
        raise ErroEstoque("Escolha de quem comprar: última compra, mais barato ou o fornecedor do filtro.")
    return p


def _montar_pedido(dados, usuario):
    dados = dados if isinstance(dados, dict) else {}
    foto = _foto(dados, usuario)
    cobertura, prazo = _dias(dados.get('cobertura'), 'cobertura'), _dias(dados.get('prazo'), 'prazo')
    preferir = _preferir(dados)
    ids = _ids_lista(dados.get('ids'))
    pedido = {}
    for linha in _linhas(foto, cobertura, prazo, preferir, ids):
        if linha['qtd_pedido'] <= 0:
            continue
        forn = linha['fornecedor']
        nome_forn = forn['Fornecedor'] if forn else SEM_FORNECEDOR
        pedido.setdefault(nome_forn, []).append({
            'nome': linha['item']['NomeProduto'], 'un': linha['item']['Unidade'], 'qtd': linha['qtd_pedido'],
            'embalagens': linha['embalagens'], 'fator': linha['fator'], 'texto': linha['texto_pedido'],
            'custo': forn['CustoUnid'] if forn else Decimal('0'), 'total': linha['custo_total'],
            'situacao': linha['situacao']})
    for itens in pedido.values():
        itens.sort(key=lambda i: _sem_acento_pc(i['nome']))
    return dict(sorted(pedido.items(), key=lambda kv: (kv[0].startswith("Sem fornecedor"), _sem_acento_pc(kv[0]))))


def pedido(dados, usuario):
    p = _montar_pedido(dados, usuario)
    fornecedores, total = [], Decimal('0')
    for f, itens in p.items():
        soma = sum((i['total'] for i in itens), Decimal('0'))
        total += soma
        fornecedores.append({'nome': f, 'n': len(itens), 'total': _f(soma, 2), 'total_txt': fmt_reais(soma),
                             'texto': texto_pedido_whatsapp(f, itens),
                             'itens': [{'nome': i['nome'], 'un': i['un'], 'qtd': _f(i['qtd']), 'texto': i['texto'],
                                        'total': _f(i['total'], 2), 'situacao': i['situacao']} for i in itens]})
    return {'fornecedores': fornecedores, 'total': _f(total, 2), 'total_txt': fmt_reais(total)}


def pedido_excel(dados, usuario):
    """Excel com uma aba de resumo e uma aba para cada fornecedor (o exportar_pedido_excel do programa)."""
    p = _montar_pedido(dados, usuario)
    if not p:
        raise ErroEstoque("O pedido está vazio: pela sugestão (com os filtros da tabela), nada precisa ser comprado.", 404)
    abas = [{'nome': 'Resumo', 'colunas': [('Fornecedor', 'texto', 40), ('Qtd de itens', 'int', 12), ('Valor estimado (R$)', 'reais', 18)],
             'linhas': [[f, len(itens), sum((i['total'] for i in itens), Decimal('0'))] for f, itens in p.items()]}]
    for fornecedor, itens in p.items():
        abas.append({'nome': fornecedor,
                     'colunas': [('Produto', 'texto', 44), ('Pedir', 'texto', 26), ('Quantidade', 'qtd', 12), ('UN', 'texto', 6),
                                 ('Último custo (R$)', 'custo', 16), ('Total estimado (R$)', 'reais', 18), ('Situação', 'texto', 16)],
                     'linhas': [[i['nome'], i.get('texto') or f"{fmt_qtd(i['qtd'])} {i['un']}", i['qtd'], i['un'], i['custo'],
                                 i['total'], i['situacao']] for i in itens]})
    return planilha_xlsx.gerar(abas), f"Pedido_Compra_{date.today():%d-%m-%Y}.xlsx"


# ------------------------------------------------------------------------------
# 📊 Excel e 🖨️ PDF da tabela (o que está na tela, na ordem da tela)
# ------------------------------------------------------------------------------
def _linhas_da_tela(dados, usuario):
    dados = dados if isinstance(dados, dict) else {}
    foto = _foto(dados, usuario)
    cobertura, prazo = _dias(dados.get('cobertura'), 'cobertura'), _dias(dados.get('prazo'), 'prazo')
    ids = _ids_lista(dados.get('ids'))
    if not ids:
        raise ErroEstoque("Nenhum produto na tabela com estes filtros.", 404)
    return foto, cobertura, prazo, _linhas(foto, cobertura, prazo, 'ultimo', ids)


def excel(dados, usuario):
    _foto_, _c, _p, linhas_ = _linhas_da_tela(dados, usuario)
    linhas_xlsx = []
    for l in linhas_:
        it = l['item']
        linhas_xlsx.append([it['NomeProduto'], it['Categoria'], it['Unidade'], fmt_data(it['DataUltimaContagem'], vazio=''),
                            l['estoque'].quantize(Decimal('0.001')) if l['estoque'] is not None else None,
                            (l['umd'] * 30).quantize(Decimal('0.001')), fmt_data(l['acaba_em'], vazio=''),
                            l['sugestao'].quantize(Decimal('0.001')), l['texto_pedido'], (l['fornecedor'] or {}).get('Fornecedor', ''),
                            l['custo_total'], l['situacao'], " | ".join(l['explicacao'][1:])])
    arquivo = planilha_xlsx.gerar([{
        'nome': 'Sugestão',
        'colunas': [('Produto', 'texto', 40), ('Categoria', 'texto', 18), ('UN', 'texto', 6), ('Última contagem', 'texto', 14),
                    ('Estoque hoje', 'qtd', 12), ('Consumo por mês', 'qtd', 14), ('Acaba em', 'texto', 12), ('Sugestão (UN)', 'qtd', 13),
                    ('Pedir', 'texto', 24), ('Fornecedor', 'texto', 26), ('Custo estimado (R$)', 'reais', 16), ('Situação', 'texto', 16),
                    ('Como calculei', 'texto', 80)],
        'linhas': linhas_xlsx}])
    return arquivo, f"Sugestao_Compra_{date.today():%d-%m-%Y}.xlsx"


def _textos_cliente(lista, maximo_itens):
    if not isinstance(lista, list):
        return []
    saida = []
    for t in lista[:maximo_itens]:
        t = ' '.join(str(t if t is not None else '').split())[:MAX_TEXTO_PDF]
        if t:
            saida.append(t)
    return saida


def pdf(dados, usuario):
    """🖨️ O relatório em PDF do programa (sugestao_pdf.py): tudo da tabela ou só o que comprar, por fornecedor, com o cálculo."""
    dados = dados if isinstance(dados, dict) else {}
    foto, cobertura, prazo, linhas_ = _linhas_da_tela(dados, usuario)
    so_comprar = bool(dados.get('so_comprar'))
    if importlib.util.find_spec('fpdf') is None:         # a biblioteca do PDF (a mesma do DANFE e do recibo)
        raise ErroEstoque(MSG_SEM_PDF, 503)
    try:
        import sugestao_pdf
    except ImportError as e:
        logger.error(f"[ESTOQUE WEB] PDF da sugestão: falta o sugestao_pdf.py ({e})")
        raise ErroEstoque("Falta o arquivo sugestao_pdf.py no servidor (o mesmo do programa do PC). Use o 📊 Excel.", 503)
    linhas_pdf = [{'colunas': l['colunas'], 'tag': l['tag'], 'custo': l['custo_total'],
                   'fornecedor': (l['fornecedor'] or {}).get('Fornecedor', ''), 'explicacao': l['explicacao']}
                  for l in linhas_ if not so_comprar or l['qtd_pedido'] > 0]
    if not linhas_pdf:
        raise ErroEstoque("Nenhum produto para imprimir com essa escolha.", 404)
    p = foto['params']
    ponto_a = foto['rotulos']['ini']
    if p['ini'] == 'auto':
        ponto_a += f" (últimos {p['janela']} dias)"
    filtros = _textos_cliente(dados.get('filtros'), 8)
    if so_comprar:
        filtros.append("Só o que precisa comprar")
    cabecalho = {'titulo': 'Sugestão de Compra',
                 'parametros': [f"Contagem final (Ponto B): {foto['rotulos']['fim']}", f"Consumo (Ponto A): {ponto_a}",
                                f"Comprar para cobrir {cobertura} dias", f"Prazo de entrega: {prazo} dias"],
                 'filtros': filtros, 'avisos': _textos_cliente(dados.get('avisos'), 8)}
    empresa = _empresa()
    with tempfile.TemporaryDirectory(prefix='sugestao_pdf_') as pasta:
        caminho = os.path.join(pasta, 'sugestao.pdf')
        try:
            sugestao_pdf.gerar(caminho, cabecalho, linhas_pdf, separar_fornecedor=bool(dados.get('separar')),
                               incluir_calculo=bool(dados.get('calculo')), empresa=empresa)
        except sugestao_pdf.ErroPdf as e:
            raise ErroEstoque(MSG_SEM_PDF if 'biblioteca' in str(e) else str(e), 503)
        with open(caminho, 'rb') as f:
            conteudo = f.read()
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: PDF da sugestão ({len(linhas_pdf)} produto(s)).")
    return conteudo, f"Sugestao_Compra_{datetime.now():%Y-%m-%d_%Hh%M%S}.pdf"


# ------------------------------------------------------------------------------
# 📜 Histórico das compras do produto (duplo clique na tabela do programa)
# ------------------------------------------------------------------------------
def historico(produto_id):
    pid = GE._id(produto_id, "o produto")
    conn = GE._conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT ProdutoID, NomeProduto, UnidadeMedida FROM ProdutosEstoque WHERE ProdutoID = ?", pid)
        p = cur.fetchone()
        if not p:
            raise ErroEstoque("Este produto não existe mais (foi juntado com outro ou excluído). Gere a sugestão de novo.", 404)
        try:
            database._garantir_colunas_estoque()
            col_fator = "COALESCE(INI.FatorConversaoUsado, PF.FatorConversao)"
        except Exception:
            col_fator = "PF.FatorConversao"
        cur.execute(f"""
            SELECT NF.DataEmissao, NF.NumeroNF, F.NomeFantasia, INI.Quantidade, INI.PrecoCustoUnitario, INI.ItemNotaID,
                   {col_fator} AS FatorUsado, F.CNPJ, PF.ProdutoFornecedorID, PF.DescricaoXML
            FROM ItensNotaFiscalEntrada INI
            JOIN NotasFiscaisEntrada NF ON INI.NotaID = NF.NotaID
            JOIN ProdutosFornecedor PF ON INI.ProdutoFornecedorID = PF.ProdutoFornecedorID
            JOIN Fornecedores F ON NF.FornecedorID = F.FornecedorID
            WHERE PF.ProdutoID = ?
            ORDER BY NF.DataEmissao DESC, INI.ItemNotaID DESC
        """, pid)
        linhas_ = cur.fetchall()
    except ErroEstoque:
        raise
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] histórico de compras do produto {pid}: {e}")
        raise ErroEstoque(MSG_BANCO, 503)
    finally:
        conn.close()
    compras = []
    for c in linhas_:
        q = GE._dec(c.Quantidade)
        # o custo manual do Catálogo (nota "fantasma" de quantidade 0, fornecedor interno) não é compra
        if q <= 0 or database.e_fornecedor_interno(c.CNPJ):
            continue
        custo = GE._dec(c.PrecoCustoUnitario)
        compras.append({'item_id': int(c.ItemNotaID), 'vid': int(c.ProdutoFornecedorID), 'data': GE._iso(c.DataEmissao),
                        'nf': str(c.NumeroNF or ''), 'fornecedor': c.NomeFantasia or '', 'descricao': c.DescricaoXML or '',
                        'qtd': _f(q, 3), 'custo': _f(custo, 6), 'total': _f(q * custo, 2), 'fator': _f(c.FatorUsado or 1)})
    return {'produto': {'id': int(p.ProdutoID), 'nome': p.NomeProduto or f"Produto {pid}", 'unidade': (p.UnidadeMedida or 'UN').strip() or 'UN'},
            'compras': compras}


# ------------------------------------------------------------------------------
# 🍦 Buffet (Top Sabores): os mesmos arquivos e a mesma conta do programa
# ------------------------------------------------------------------------------
def _arquivo_sabores():
    return GE.ARQUIVO_SABORES_BUFFET


def _ler_sabores():
    """A lista de sabores marcados (o arquivo do programa; se não existir, o antigo da pasta atual)."""
    principal = _arquivo_sabores()
    for caminho in dict.fromkeys((principal, ARQUIVO_SABORES_ANTIGO)):
        if os.path.exists(caminho):
            try:
                with open(caminho, 'r', encoding='utf-8') as f:
                    dados_ = json.load(f)
                return [int(x) for x in dados_] if isinstance(dados_, list) else []
            except (OSError, ValueError, TypeError) as e:
                logger.warning(f"[ESTOQUE WEB] arquivo de sabores do buffet ilegível ({caminho}): {e}")
    return []


def _gravar_json(caminho, dados_):
    """Grava inteiro ou nada (como o programa: primeiro num arquivo .tmp, depois troca)."""
    tmp = caminho + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(dados_, f)
    os.replace(tmp, caminho)


def _ler_prefs_buffet():
    try:
        with open(ARQUIVO_PREFS_BUFFET, 'r', encoding='utf-8') as f:
            p = json.load(f)
        return int(p.get('dias', BUFFET_DIAS[2])), int(p.get('vagas', BUFFET_VAGAS[2]))
    except (OSError, ValueError, TypeError, AttributeError):
        return BUFFET_DIAS[2], BUFFET_VAGAS[2]


def _inteiro(valor, limites, nome):
    minimo, maximo, _ = limites
    texto = str(valor if valor is not None else '').strip()
    if not texto.isdecimal() or not (minimo <= int(texto) <= maximo):
        raise ErroEstoque(f"{nome}: use um número inteiro de {minimo} a {maximo}.")
    return int(texto)


def buffet(dias=None, vagas=None):
    """A tabela do 🍦 Gerenciador Inteligente de Buffet: os que MAIS SAEM ficam ★ FIXOS nas cubas e o resto ↻ RODA."""
    dias_salvos, vagas_salvas = _ler_prefs_buffet()
    dias = _inteiro(dias if dias not in (None, '') else dias_salvos, BUFFET_DIAS, "Analisar últimos (dias)")
    vagas = _inteiro(vagas if vagas not in (None, '') else vagas_salvas, BUFFET_VAGAS, "Vagas fixas")
    ids = _ler_sabores()
    base = {'dias': dias, 'vagas': vagas, 'marcados': len(ids)}
    if not ids:
        return dict(base, vazio=True, itens=[], resumo=[], semana='Litros por semana')
    try:
        r = database.ranking_buffet(dias, ids)
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] buffet: {e}")
        raise ErroEstoque("Não consegui ler o banco de dados: a tabela do buffet não está certa agora. Atualize daqui a pouco.", 503)
    try:
        _gravar_json(ARQUIVO_PREFS_BUFFET, {'dias': dias, 'vagas': vagas})     # abre do mesmo jeito da próxima vez
    except OSError as e:
        logger.warning(f"[ESTOQUE WEB] não consegui guardar dias/vagas do buffet: {e}")
    litros = r['unidade'] == 'litros'
    itens = r['itens']
    comum = None
    if litros:
        tamanhos = [it['LitrosCaixa'] for it in itens if it['Caixas'] > 0]
        comum = max(set(tamanhos), key=lambda t: (tamanhos.count(t), t)) if tamanhos else None
    n_fixos, saida = 0, []
    for pos, it in enumerate(itens, start=1):
        tem = it['Caixas'] > 0
        fixo = tem and pos <= vagas
        n_fixos += fixo
        obs = []
        if not tem:
            obs.append("sem compra no período")
        if it['Novo'] and tem:
            obs.append(f"novo: 1ª compra {it['PrimeiraCompra']:%d/%m} (medido em {it['DiasBase']} dias)")
        if litros and it['LitrosEstimado']:
            obs.append(f"o nome não diz o tamanho: considerei {_br1(it['LitrosCaixa'], 1).replace(',0', '')} L")
        elif litros and comum and it['LitrosCaixa'] != comum:
            obs.append(f"caixa de {_br1(it['LitrosCaixa'], 1).replace(',0', '')} L")
        cada = ''
        if it['CaixasDia'] > 0:
            d = 1 / it['CaixasDia']
            cada = f"{_br1(d, 1)} dias" if d >= 1 else "menos de 1 dia"
        saida.append({'id': it['ProdutoID'], 'pos': pos, 'tag': 'fixo' if fixo else 'rotativo' if tem else 'sem_compra',
                      'status': FIXO if fixo else ROTATIVO, 'sabor': it['NomeProduto'], 'categoria': it['Categoria'],
                      'caixas': fmt_qtd(it['Caixas']) if tem else '0', 'semana': _br1(it['Medida'] * 7, 1) if tem else '—',
                      'cada': cada or '—', 'obs': ' · '.join(obs)})
    com_compra = sum(1 for it in itens if it['Caixas'] > 0)
    resumo = [f"{len(itens)} sabores marcados · {vagas} vagas fixas → {n_fixos} {FIXO.split()[0]} fixos e "
              f"{len(itens) - n_fixos} {ROTATIVO.split()[0]} rotativos  ·  compras de {r['desde']:%d/%m/%Y} a "
              f"{r['ate']:%d/%m/%Y} ({r['dias']} dias)  ·  ordem: {'litros' if litros else 'caixas'} que saem por semana"]
    avisos = []
    if itens and len(itens) <= vagas:
        avisos.append(f"⚠ São {len(itens)} sabores para {vagas} vagas fixas: todos ficam fixos e não sobra rotativo. "
                      "Diminua as vagas ou marque mais sabores.")
    elif com_compra < vagas:
        avisos.append(f"⚠ Só {com_compra} sabores tiveram compra no período: {vagas - com_compra} vaga(s) fixa(s) ficaram sem sabor.")
    if len(itens) > vagas and itens[vagas - 1]['Caixas'] > 0 and round(itens[vagas - 1]['Medida'], 6) == round(itens[vagas]['Medida'], 6):
        avisos.append(f"⚖ Empate na última vaga fixa (#{vagas}): {itens[vagas - 1]['NomeProduto']} e {itens[vagas]['NomeProduto']} "
                      "saem igual. Ficou fixo o comprado por último.")
    estimados = [it for it in itens if it['LitrosEstimado']]
    if estimados:
        avisos.append(f"⚠ {len(estimados)} sabor(es) sem o tamanho da caixa no nome: considerei a caixa mais comum. "
                      "Para ficar exato, ponha o tamanho no nome (ex.: CX 10L ...).")
    if r['inativos']:
        avisos.append(f"⚠ {len(r['inativos'])} sabor(es) marcado(s) estão INATIVOS e não ocupam vaga: {', '.join(r['inativos'][:6])}"
                      + ('…' if len(r['inativos']) > 6 else '') + ". Desmarque em “Selecionar sabores”.")
    if r['inexistentes']:
        avisos.append(f"⚠ {r['inexistentes']} sabor(es) da seleção não existem mais no cadastro (foram apagados).")
    return dict(base, vazio=False, itens=saida, resumo=resumo + avisos, semana='Litros por semana' if litros else 'Caixas por semana',
                fixos=n_fixos)


def _produtos_buffet():
    try:
        return database.listar_produtos_estoque(levantar_erro=True) or []
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] buffet: produtos: {e}")
        raise ErroEstoque(MSG_BANCO, 503)


def _inativo(p):
    ativo = getattr(p, 'Ativo', None)
    return ativo is not None and not ativo


def buffet_sabores():
    """O seletor de sabores: os produtos ativos (e os inativos que estão marcados, para poder desmarcar)."""
    marcados = _ler_sabores()
    produtos = _produtos_buffet()
    existentes = {int(p.ProdutoID) for p in produtos}
    lista = sorted(({'id': int(p.ProdutoID), 'nome': (p.NomeProduto or '').strip() or f"Produto {p.ProdutoID}",
                     'categoria': getattr(p, 'Categoria', None) or 'Geral', 'inativo': _inativo(p)}
                    for p in produtos if not _inativo(p) or int(p.ProdutoID) in marcados), key=lambda x: x['nome'].lower())
    return {'produtos': lista, 'marcados': marcados, 'sumidos': len([i for i in marcados if i not in existentes]),
            'categorias': sorted({x['categoria'] for x in lista}, key=str.lower)}


def _inteiro_ou_nada(x):
    """Um ID da lista 'antes' (como a tela recebeu do arquivo, até um número estranho que o arquivo tenha)."""
    try:
        return int(str(x).strip())
    except ValueError:
        return None


def salvar_buffet_sabores(dados_, usuario):
    dados_ = dados_ if isinstance(dados_, dict) else {}
    ids = _ids_lista(dados_.get('ids'))
    antes = dados_.get('antes')
    existentes = {int(p.ProdutoID) for p in _produtos_buffet()}
    para_salvar = sorted(i for i in ids if i in existentes)
    with _SABORES_TRAVA:
        atual = _ler_sabores()
        if isinstance(antes, list) and sorted({n for n in map(_inteiro_ou_nada, antes) if n is not None}) != sorted(set(atual)):
            raise ErroEstoque("A seleção de sabores foi mudada em outro lugar (no programa do PC ou noutra tela) enquanto você marcava. "
                              "Abra o seletor de novo para ver como ela está agora.", 409)
        try:
            _gravar_json(_arquivo_sabores(), para_salvar)
        except OSError as e:
            logger.error(f"[ESTOQUE WEB] não consegui salvar os sabores do buffet: {e}")
            raise ErroEstoque("Não foi possível salvar a seleção (o arquivo do buffet não pôde ser gravado no servidor). Veja o log.", 500)
    logger.info(f"[ESTOQUE WEB] {GE._quem(usuario)}: {len(para_salvar)} sabores marcados para o buffet.")
    return {'ok': True, 'n': len(para_salvar), 'mensagem': f"{len(para_salvar)} sabores marcados para o buffet."}
