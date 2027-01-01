# -*- coding: utf-8 -*-
# ==============================================================================
# == folha_faturamento.py - Folha × Faturamento × Clima, dia a dia ===============
# ==============================================================================
# A folha de pagamento tem que ficar em até 18% do faturamento (a meta muda na tela).
# Para cada dia junta:
#   - FATURAMENTO: o que é lançado na Gamificação (Metas → "Lançar Apuração Diária");
#   - FIXOS: a folha do mês (salários + encargos + benefícios), informada uma vez por
#     mês e dividida pelos dias do mês (o fixo custa igual, trabalhando ou de folga);
#   - FREELANCERS: o valor de cada turno (o mesmo da tela de Pagamentos); [RESUMO REAL] se o gestor
#     lançou o resumo do dia de um setor (Escala › 📝 Resumo do dia: quantos vieram e o valor total),
#     ele vale no lugar da escala daquele setor (nem sempre dá para lançar todo freelancer na escala);
#   - PESSOAS e HORAS: a escala do dia (fixos e freelancers);
#   - CLIMA: máxima, mínima e chuva (clima.py).
# Folha do dia = (fixo do dia + freelancers) ÷ faturamento.
# Mês até hoje = (fixo de TODOS os dias até o último faturamento lançado + freelancers)
#                ÷ faturamento desses dias (dia sem faturamento lançado fica avisado).
# E, com o histórico: faturamento e freelancers médios por faixa de temperatura, e
# para os próximos dias (previsão) quanto se vendeu em dias parecidos.
#
# [MELHORIAS] dia ATÍPICO (feriado prolongado, evento, loja fechada…) fica fora das médias;
# comparação com o mesmo dia da semana passada e do ano passado; lançar o faturamento pela
# Web (mesma regra da Gamificação, com os pontos da meta); e os textos dos avisos (Telegram ou
# WhatsApp, ver alertas_estoque.enviar): boletim das 10h (previsão × escala), lembrete de
# faturamento e fechamento do mês.
#
# [GAMIFICAÇÃO DESLIGADA 01/2027] com a gamificação desligada (o padrão; database.gamificacao_ativa) o
# faturamento lançado pela Web não dá pontos, e quando nenhuma meta cobre o dia o sistema cria sozinho a
# do mês ("Meta MM/AAAA", com o valor da última meta, 0 pontos): ninguém precisa mais criar a meta
# no programa do PC. A meta continua servindo à Folha e à TV (Meta Faturamento Mensal).
# ==============================================================================
import calendar
import logging
import re
import threading
import time
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_UP

import clima
import database
import escala_regras as R

logger = logging.getLogger(__name__)

META_PADRAO = Decimal('18')
SUPER_META_PADRAO = Decimal('15')     # [SUGESTÃO AMANHÃ] o teto da folha para sugerir quantos freelancers chamar
CALOR_FORTE = Decimal('36')           # [SUGESTÃO AMANHÃ] máxima a partir da qual a mensagem pede para preparar a equipe
EXEMPLOS_PARECIDOS = 4                # [SUGESTÃO AMANHÃ] quantos dias parecidos aparecem na mensagem
DIAS_SEMANA = ['seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom']
NOMES_MES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']
FAIXAS = [(None, 29, 'até 29°'), (30, 31, '30° a 31°'), (32, 33, '32° a 33°'), (34, 35, '34° a 35°'), (36, None, '36° ou mais')]
PARECIDO_GRAUS = Decimal('1.5')      # "dia parecido" = mesmo tipo de dia e máxima até 1,5° de diferença
MIN_PARECIDOS = 2
PERIODOS = {'90': 90, '180': 180, '365': 365, 'tudo': None}
DIAS_PREVISAO = 7
HORA_RESUMO_HOJE = 21                # o resumo de HOJE só vai ao Telegram depois das 21h (o dia já fechou)
VALOR_MAXIMO = Decimal('10000000')

DIAS_HISTORICO_ESCALA = 180         # a dica da Escala compara com os últimos 6 meses
DIAS_HISTORICO_AVISO = 365          # o aviso antecipado compara com o último ano
QUEDA_CHUVA_AVISO = Decimal('15')   # avisa a chuva se em dias de chuva vende 15% menos (ou mais)
DIAS_ESPERA_FECHAMENTO = 5          # o fechamento do mês espera até o dia 5 pelos faturamentos atrasados
MOTIVOS_ATIPICO = ['Feriado prolongado', 'Evento na cidade', 'Loja fechada / fechou mais cedo',
                   'Problema no sistema de vendas', 'Promoção especial']
CACHE_ESCALA_SEG = 600

_tabelas_ok = False
_cache_hist = {}
_trava_meta_mes = threading.RLock()   # [GAMIFICAÇÃO DESLIGADA] dois lançamentos juntos não criam 2 metas do mês
#                                       (RLock: o 🎯 campo da meta segura a trava e cria a meta do mês dentro dela)
META_MES_MINIMA = Decimal('1000')     # [META DO MÊS] menos que isso é digitação errada ("300" no lugar de 300.000)


class ErroFolha(Exception):
    pass


# ------------------------------------------------------------------------------
# Banco
# ------------------------------------------------------------------------------
def _conexao():
    conn = database.get_db_connection()
    if not conn:
        raise ErroFolha("Sem conexão com o banco de dados.")
    return conn


def garantir_tabelas():
    global _tabelas_ok
    if _tabelas_ok:
        return
    clima.garantir_tabela()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'FolhaFixaMensal')
            CREATE TABLE FolhaFixaMensal (
                Ano INT NOT NULL,
                Mes INT NOT NULL,
                Valor DECIMAL(12, 2) NOT NULL,
                AtualizadoEm DATETIME NULL,
                AtualizadoPor NVARCHAR(150) NULL,
                PRIMARY KEY (Ano, Mes)
            )
        """)
        cur.execute("""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'DiasAtipicos')
            CREATE TABLE DiasAtipicos (
                Data DATE NOT NULL PRIMARY KEY,
                Motivo NVARCHAR(200) NULL,
                MarcadoPor NVARCHAR(150) NULL,
                MarcadoEm DATETIME NULL
            )
        """)
        cur.execute("""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'FreelasResumoDia')
            CREATE TABLE FreelasResumoDia (
                Data DATE NOT NULL,
                Setor NVARCHAR(60) NOT NULL,
                Quantidade INT NOT NULL,
                Valor DECIMAL(12, 2) NOT NULL,
                Observacao NVARCHAR(300) NULL,
                AtualizadoEm DATETIME NULL,
                AtualizadoPor NVARCHAR(150) NULL,
                PRIMARY KEY (Data, Setor)
            )
        """)
        cur.execute("""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'SugestoesFreelas')
            CREATE TABLE SugestoesFreelas (
                Data DATE NOT NULL PRIMARY KEY,
                FaturamentoMedio DECIMAL(12, 2) NULL,
                Parecidos INT NOT NULL,
                SuperMeta DECIMAL(5, 2) NOT NULL,
                Fixo DECIMAL(12, 2) NULL,
                Diaria DECIMAL(12, 2) NULL,
                Sugeridos INT NULL,
                Escalados INT NULL,
                ClimaMax DECIMAL(5, 1) NULL,
                Chuva BIT NOT NULL DEFAULT 0,
                ClimaTexto NVARCHAR(200) NULL,
                EnviadaEm DATETIME NOT NULL,
                ResultadoEm DATETIME NULL
            )
        """)
        cur.execute("""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'ParametrosFolha')
            CREATE TABLE ParametrosFolha (
                Chave VARCHAR(40) NOT NULL PRIMARY KEY,
                Valor NVARCHAR(200) NULL
            )
        """)
        conn.commit()
        _tabelas_ok = True
    finally:
        conn.close()


# ------------------------------------------------------------------------------
# Números
# ------------------------------------------------------------------------------
def _d(v):
    if v is None:
        return None
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None


def _num(v, casas=2):
    return float(Decimal(v).quantize(Decimal(1).scaleb(-casas), rounding=ROUND_HALF_UP)) if v is not None else None


def _pct(parte, total):
    if parte is None or not total:
        return None
    return (Decimal(parte) / Decimal(total) * 100).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)


def _valor(texto, nome):
    """'R$ 12.345,67' / '12345,67' / '12345.67' -> Decimal. Vazio -> None."""
    t = str(texto if texto is not None else '').strip().replace('R$', '').replace(' ', '')
    if not t:
        return None
    if ',' in t:
        t = t.replace('.', '').replace(',', '.')
    elif re.fullmatch(r'\d{1,3}(\.\d{3})+', t):
        # [DEPURAÇÃO RESUMO] '1.200' / '12.345': ponto de milhar (como se escreve no Brasil). Antes virava 1,20 / 12,35.
        t = t.replace('.', '')
    try:
        v = Decimal(t)
    except InvalidOperation:
        raise ErroFolha(f"{nome} inválido: '{texto}'.")
    if not v.is_finite() or v < 0 or v > VALOR_MAXIMO:
        raise ErroFolha(f"{nome} inválido: '{texto}'.")
    return v


def _mes(texto):
    try:
        a, m = str(texto).split('-')[:2]
        a, m = int(a), int(m)
        if 2000 <= a <= 2100 and 1 <= m <= 12:
            return a, m
    except (ValueError, AttributeError):
        pass
    raise ErroFolha(f"Mês inválido: '{texto}' (use AAAA-MM).")


def nome_mes(ano, mes):
    return f"{NOMES_MES[mes - 1]}/{str(ano)[2:]}"


def _reais(v):
    return R.fmt_reais(v if v is not None else 0)


def _reais_redondo(v):
    """Valor aproximado (média de dias parecidos): ~R$ 8.040 (de 10 em 10, sem centavos)."""
    v = (Decimal(str(v)) / 10).quantize(Decimal('1'), rounding=ROUND_HALF_UP) * 10
    return "R$ " + f"{v:,.0f}".replace(',', '.')


def _n(v):
    """Decimal sem zeros sobrando, com vírgula: 18 -> '18', 17.40 -> '17,4', 20 -> '20' (nunca '2E+1')."""
    return format(Decimal(v).normalize(), 'f').replace('.', ',')


def _pct_txt(p):
    return f"{p}".replace('.', ',') + '%' if p is not None else '—'


def _grau(v):
    return int(Decimal(v).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


# ------------------------------------------------------------------------------
# Meta e folha fixa (o que o gestor informa)
# ------------------------------------------------------------------------------
def meta():
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT Valor FROM ParametrosFolha WHERE Chave = 'meta_pct'")
        r = cur.fetchone()
    finally:
        conn.close()
    v = _d(r[0]) if r else None
    return v if v and v > 0 else META_PADRAO


def _pct_digitado(texto, nome):
    """[AUDITORIA] '15%' / '15 %' / '14,5' -> Decimal (o '%' que todo mundo digita não é mais recusado)."""
    try:
        return _valor(str(texto if texto is not None else '').replace('%', ''), nome)
    except ErroFolha:
        return None


def definir_meta(texto, usuario):
    v = _pct_digitado(texto, 'Meta')
    if v is None or v <= 0 or v >= 100:
        raise ErroFolha("A meta precisa ser um número entre 0 e 100 (ex.: 18).")
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM ParametrosFolha WHERE Chave = 'meta_pct'")
        cur.execute("INSERT INTO ParametrosFolha (Chave, Valor) VALUES ('meta_pct', ?)", format(v.normalize(), 'f'))
        conn.commit()
    finally:
        conn.close()
    logger.info(f"Folha × Faturamento: meta {v}% ({(usuario or {}).get('nome')}).")
    return {'meta': _num(v, 1)}


def super_meta():
    """[SUGESTÃO AMANHÃ] Super meta da folha (% do faturamento) usada na sugestão de freelancers. Padrão: 15%."""
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT Valor FROM ParametrosFolha WHERE Chave = 'super_meta_pct'")
        r = cur.fetchone()
    finally:
        conn.close()
    v = _d(r[0]) if r else None
    return v if v and v > 0 else SUPER_META_PADRAO


def definir_super_meta(texto, usuario):
    v = _pct_digitado(texto, 'Super meta')
    if v is None or v <= 0 or v >= 100:
        raise ErroFolha("A super meta precisa ser um número entre 0 e 100 (ex.: 15).")
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM ParametrosFolha WHERE Chave = 'super_meta_pct'")
        cur.execute("INSERT INTO ParametrosFolha (Chave, Valor) VALUES ('super_meta_pct', ?)", format(v.normalize(), 'f'))
        conn.commit()
    finally:
        conn.close()
    logger.info(f"Folha × Faturamento: super meta {v}% ({(usuario or {}).get('nome')}).")
    return {'super_meta': _num(v, 1)}


def folhas_fixas():
    """{(ano, mês): valor} informados."""
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT Ano, Mes, Valor FROM FolhaFixaMensal")
        return {(int(a), int(m)): _d(v) for a, m, v in cur.fetchall() if v is not None}
    finally:
        conn.close()


def definir_folha_fixa(mes, texto, usuario):
    """Folha fixa do mês (salários + encargos + benefícios). Vazio = apaga o valor do mês."""
    ano, m = _mes(mes)
    v = _valor(texto, 'Valor da folha')
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM FolhaFixaMensal WHERE Ano = ? AND Mes = ?", ano, m)
        if v is not None:
            cur.execute("INSERT INTO FolhaFixaMensal (Ano, Mes, Valor, AtualizadoEm, AtualizadoPor) VALUES (?, ?, ?, ?, ?)",
                        ano, m, v.quantize(Decimal('0.01')), datetime.now(), (usuario or {}).get('nome'))
        conn.commit()
    finally:
        conn.close()
    logger.info(f"Folha × Faturamento: folha fixa de {m:02d}/{ano} = {v} ({(usuario or {}).get('nome')}).")
    return {'mes': f"{ano}-{m:02d}", 'valor': _num(v)}


def _fixo_do_dia(d, folhas):
    """(valor do dia, mês de onde veio se for ESTIMADO, ou None). Mês sem valor usa o mês informado mais perto."""
    dias_mes = calendar.monthrange(d.year, d.month)[1]
    chave = (d.year, d.month)
    if chave in folhas:
        return folhas[chave] / dias_mes, None
    if not folhas:
        return None, None
    antes = [k for k in folhas if k < chave]
    k = max(antes) if antes else min(folhas)
    return folhas[k] / dias_mes, k


# ------------------------------------------------------------------------------
# Leituras do período
# ------------------------------------------------------------------------------
def primeiro_faturamento():
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT MIN(DataApuracao) FROM MetasDiariasApuracoes")
        r = cur.fetchone()
        return database._como_data(r[0]) if r else None
    finally:
        conn.close()


def _faturamento(cur, ini, fim):
    """{data: valor}. Só existe uma meta por vez; se o mesmo dia aparecer em duas, vale o maior (não soma 2x)."""
    cur.execute("SELECT DataApuracao, ValorDia FROM MetasDiariasApuracoes WHERE DataApuracao >= ? AND DataApuracao < ?",
                ini, fim + timedelta(days=1))
    por_dia = {}
    for d, v in cur.fetchall():
        d, v = database._como_data(d), _d(v)
        if d is None or v is None:
            continue
        por_dia[d] = max(por_dia.get(d, v), v)
    return por_dia


def _atipicos(cur, ini, fim):
    """{data: motivo} dos dias marcados como atípicos."""
    cur.execute("SELECT Data, Motivo FROM DiasAtipicos WHERE Data >= ? AND Data <= ?", str(ini), str(fim))
    return {database._como_data(d): (m or 'Dia atípico') for d, m in cur.fetchall()}


def _minutos(ent, sai, ini_int=None, fim_int=None, ini2=None, fim2=None):
    f = R.faixa_turno(ent, sai)
    if not f:
        return 0
    total = f[1] - f[0]
    for a, b in ((ini_int, fim_int), (ini2, fim2)):          # [2ª PAUSA] as duas pausas saem das horas
        i = R.faixa_turno(a, b)
        if i and 0 < i[1] - i[0] < total:
            total -= i[1] - i[0]
    return total


def _setor(nome):
    """
    [RESUMO REAL] setor para comparar ('Cozinha ' = 'COZINHA'). [DEPURAÇÃO RESUMO] sem acento e sem espaço repetido:
    'Salão' = 'SALAO' (antes, um setor renomeado só no acento não era substituído pelo resumo e contava em dobro).
    """
    t = unicodedata.normalize('NFD', ' '.join(str(nome or '').split()))
    return ''.join(c for c in t if unicodedata.category(c) != 'Mn').upper()


def _setor_por_posicao(cur):
    """{NOME DA POSIÇÃO: setor} para o pagamento de turno que saiu da escala (só tem o nome). Posição ativa primeiro."""
    cur.execute("SELECT NomePosicao, Setor FROM PosicoesLoja ORDER BY Ativo DESC")
    setor_posicao = {}
    for nome, setor in cur.fetchall():
        setor_posicao.setdefault(str(nome or '').strip().upper(), _setor(setor))
    return setor_posicao


def _pagos_fora_da_escala(cur, ini, fim):
    """
    [DEPURAÇÃO RESUMO] {data: {setor: {FreelancerID}}}: turno de freelancer PAGO que depois saiu da escala (a mesma regra
    da tela de Pagamentos), sem calcular os pagamentos. Para os comparativos contarem igual à Folha.
    """
    cur.execute("SELECT 1 FROM sys.tables WHERE name = 'PagamentosFreelancer'")
    if not cur.fetchone():
        return {}
    cur.execute("""SELECT P.DataEscala, P.FreelancerID, P.NomePosicao FROM PagamentosFreelancer P
                   WHERE P.Pago = 1 AND P.FreelancerID IS NOT NULL AND P.DataEscala >= ? AND P.DataEscala <= ?
                     AND NOT EXISTS (SELECT 1 FROM EscalaDiaria E WHERE E.EscalaID = P.EscalaID AND E.FreelancerID IS NOT NULL)""",
                str(ini), str(fim))
    linhas = cur.fetchall()
    if not linhas:
        return {}
    setor_posicao = _setor_por_posicao(cur)
    por_dia = {}
    for d, frid, posicao in linhas:
        setor = setor_posicao.get(str(posicao or '').strip().upper(), '')
        por_dia.setdefault(database._como_data(d), {}).setdefault(setor, set()).add(frid)
    return por_dia


def _escala(cur, ini, fim):
    """
    {data: {'fixos': {ids}, 'freelas': {ids}, 'freelas_setor': {setor: {ids}}, 'min_fixos', 'min_freelas',
            'min_freelas_setor': {setor: minutos}, 'turnos_freelas_setor': {setor: turnos}}}.
    """
    cur.execute(f"""SELECT E.DataEscala, E.FuncionarioID, E.FreelancerID, E.HorarioEntrada, E.HorarioSaida, E.InicioIntervalo,
                          E.FimIntervalo, PL.Setor, {database._colunas_pausa2('E')}
                   FROM EscalaDiaria E LEFT JOIN PosicoesLoja PL ON E.PosicaoID = PL.PosicaoID
                   WHERE E.DataEscala >= ? AND E.DataEscala <= ?""", str(ini), str(fim))
    por_dia = {}
    for d, fid, frid, ent, sai, ii, fi, setor, ii2, fi2 in cur.fetchall():
        d = database._como_data(d)
        x = por_dia.setdefault(d, {'fixos': set(), 'freelas': set(), 'freelas_setor': {}, 'min_fixos': 0, 'min_freelas': 0,
                                   'min_freelas_setor': {}, 'turnos_freelas_setor': {}})
        m = _minutos(ent, sai, ii, fi, ii2, fi2)
        if frid:
            x['freelas'].add(frid)
            x['freelas_setor'].setdefault(_setor(setor), set()).add(frid)
            x['min_freelas'] += m
            x['min_freelas_setor'][_setor(setor)] = x['min_freelas_setor'].get(_setor(setor), 0) + m
            x['turnos_freelas_setor'][_setor(setor)] = x['turnos_freelas_setor'].get(_setor(setor), 0) + 1
        elif fid:
            x['fixos'].add(fid)
            x['min_fixos'] += m
    return por_dia


def _freelancers(ini, fim):
    """
    {data: {'total': valor, 'setor': {setor: valor}, 'excluido': {setor: valor}, 'ids_excluidos': {setor: {ids}}}}
    — o mesmo cálculo da tela de Pagamentos (pagos: valor congelado; pendentes: calculado). O setor vem da posição
    do turno (turno excluído: pelo nome da posição). [DEPURAÇÃO RESUMO] 'excluido' = turno PAGO que depois saiu
    da escala: o valor sempre contou, mas o freelancer não entrava na quantidade.
    """
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("""SELECT E.EscalaID, PL.Setor FROM EscalaDiaria E LEFT JOIN PosicoesLoja PL ON E.PosicaoID = PL.PosicaoID
                       WHERE E.FreelancerID IS NOT NULL AND E.DataEscala >= ? AND E.DataEscala <= ?""", str(ini), str(fim))
        setor_turno = {r[0]: _setor(r[1]) for r in cur.fetchall()}
        setor_posicao = _setor_por_posicao(cur)
    finally:
        conn.close()
    por_dia = {}
    for i in database.listar_pagamentos_freelancers(ini, fim):
        if i.get('Data') is None:
            continue
        v = _d(i.get('Total')) or Decimal('0')
        setor = setor_turno.get(i.get('EscalaID'))
        if setor is None:
            setor = setor_posicao.get(str(i.get('Posicao') or '').strip().upper(), '')
        x = por_dia.setdefault(i['Data'], {'total': Decimal('0'), 'setor': {}, 'excluido': {}, 'ids_excluidos': {},
                                           'min_excluidos': {}})
        x['total'] += v
        x['setor'][setor] = x['setor'].get(setor, Decimal('0')) + v
        if i.get('TurnoExcluido'):
            x['excluido'][setor] = x['excluido'].get(setor, Decimal('0')) + v
            if i.get('FreelancerID'):
                x['ids_excluidos'].setdefault(setor, set()).add(i['FreelancerID'])
            x['min_excluidos'][setor] = x['min_excluidos'].get(setor, 0) + int((i.get('Calculo') or {}).get('Minutos') or 0)
    return por_dia


def _resumos(cur, ini, fim):
    """[RESUMO REAL] {data: {setor: {'setor', 'qtd', 'valor', 'obs'}}} lançados na Escala › 📝 Resumo do dia."""
    cur.execute("SELECT Data, Setor, Quantidade, Valor, Observacao FROM FreelasResumoDia WHERE Data >= ? AND Data <= ?",
                str(ini), str(fim))
    por_dia = {}
    for d, setor, qtd, valor, obs in cur.fetchall():
        por_dia.setdefault(database._como_data(d), {})[_setor(setor)] = {
            'setor': setor, 'qtd': int(qtd or 0), 'valor': _d(valor) or Decimal('0'), 'obs': obs or ''}
    return por_dia


def _freelas_do_dia(e, valores, resumo):
    """
    [RESUMO REAL] (quantos freelancers, valor) do dia: o resumo lançado vale no lugar da escala DAQUELE setor;
    os outros setores continuam pela escala.
    """
    e = e or {}
    excluidos = (valores or {}).get('ids_excluidos') or {}       # turno pago que saiu da escala: também veio
    if not resumo:
        return len(set(e.get('freelas', ())).union(*excluidos.values())), (valores or {}).get('total', Decimal('0'))
    ids = set()
    for setor, quem in list((e.get('freelas_setor') or {}).items()) + list(excluidos.items()):
        if setor not in resumo:
            ids |= quem
    valor = sum((v for setor, v in ((valores or {}).get('setor') or {}).items() if setor not in resumo), Decimal('0'))
    return len(ids) + sum(r['qtd'] for r in resumo.values()), valor + sum((r['valor'] for r in resumo.values()), Decimal('0'))


def _minutos_freelas_do_dia(e, valores, resumo, padrao_min):
    """
    [DEPURAÇÃO RESUMO] Minutos trabalhados por freelancers no dia. Antes eram SEMPRE os da escala, mesmo com o resumo
    real (ninguém veio no salão = as 8h da escala continuavam; R$/hora e "horas trabalhadas" errados). Agora: setor com
    resumo = quantos vieram × a duração média dos turnos de freelancer daquele setor na escala do dia (sem turno lá: a
    média do dia; sem nenhum: o tempo da diária longa). Os outros setores: escala + turnos pagos que saíram dela.
    """
    e, resumo = e or {}, resumo or {}
    por_setor = dict(e.get('min_freelas_setor') or {})
    turnos = e.get('turnos_freelas_setor') or {}
    for setor, m in ((valores or {}).get('min_excluidos') or {}).items():
        por_setor[setor] = por_setor.get(setor, 0) + m
    if not resumo:
        return sum(por_setor.values())
    total_t = sum(turnos.values())
    media_dia = sum((e.get('min_freelas_setor') or {}).values()) / total_t if total_t else padrao_min
    minutos = sum(m for setor, m in por_setor.items() if setor not in resumo)
    for setor, r in resumo.items():
        media = (e.get('min_freelas_setor') or {}).get(setor, 0) / turnos[setor] if turnos.get(setor) else media_dia
        minutos += r['qtd'] * media
    return minutos


def _minutos_diaria_longa():
    try:
        return int(database.buscar_config_pagamento_freelancer().get('MinutosLonga') or 0) or 480
    except Exception as e:
        logger.warning(f"Folha: tempo da diária longa indisponível (usando 8h): {e}")
        return 480


def _tipo_dia(d, feriados):
    if d in feriados:
        return 'feriado'
    return 'fds' if d.weekday() >= 5 else 'semana'


def _clima_json(c):
    if not c:
        return None
    return {'max': _num(c['max'], 1), 'min': _num(c['min'], 1), 'chuva': _num(c['chuva'], 1), 'previsao': c['previsao'],
            'chuva_tarde': _num(c.get('chuva_tarde'), 1), 'horas_chuva': c.get('horas_chuva'), 'chuvoso': clima.chuvoso(c),
            'icone': clima.icone(c), 'texto': clima.texto(c), 'texto_chuva': clima.texto_chuva(c)}


def dias(ini, fim, folhas=None, climas=None):
    """Um registro por dia do período (com ou sem faturamento). Valores em Decimal (para somar)."""
    garantir_tabelas()
    folhas = folhas_fixas() if folhas is None else folhas
    conn = _conexao()
    try:
        cur = conn.cursor()
        fat = _faturamento(cur, ini, fim)
        esc = _escala(cur, ini, fim)
        atip = _atipicos(cur, ini, fim)
        resumos = _resumos(cur, ini, fim)
    finally:
        conn.close()
    freelas = _freelancers(ini, fim)
    climas = clima.do_periodo(ini, fim) if climas is None else climas
    feriados = database._feriados_periodo(ini, fim)
    padrao_min = _minutos_diaria_longa() if resumos else 0
    lista = []
    for n in range((fim - ini).days + 1):
        d = ini + timedelta(days=n)
        e = esc.get(d) or {'fixos': set(), 'freelas': set(), 'freelas_setor': {}, 'min_fixos': 0, 'min_freelas': 0}
        fixo, estimado = _fixo_do_dia(d, folhas)
        n_freelas, freela = _freelas_do_dia(e, freelas.get(d), resumos.get(d))
        min_freelas = Decimal(str(_minutos_freelas_do_dia(e, freelas.get(d), resumos.get(d), padrao_min)))
        faturamento = fat.get(d)
        folha = (fixo or Decimal('0')) + freela
        horas = (Decimal(e['min_fixos']) + min_freelas) / 60
        lista.append({
            'data': d, 'tipo': _tipo_dia(d, feriados), 'feriado': feriados.get(d) or '', 'clima': climas.get(d),
            'atipico': atip.get(d),
            'faturamento': faturamento, 'fixo': fixo, 'fixo_estimado': estimado, 'freela': freela,
            'fixos': len(e['fixos']), 'freelas': n_freelas, 'resumo_freelas': bool(resumos.get(d)),
            'horas_fixos': Decimal(e['min_fixos']) / 60, 'horas_freelas': min_freelas / 60,
            'folha': folha if fixo is not None or freela else None,
            'pct': _pct(folha, faturamento) if fixo is not None else None,
            'por_hora': (faturamento / horas) if faturamento and horas else None})
    return lista


def _dia_json(x):
    d = x['data']
    return {'data': d.isoformat(), 'dia': DIAS_SEMANA[d.weekday()], 'tipo': x['tipo'], 'feriado': x['feriado'],
            'clima': _clima_json(x['clima']), 'faturamento': _num(x['faturamento']), 'fixo': _num(x['fixo']),
            'fixo_estimado': nome_mes(*x['fixo_estimado']) if x['fixo_estimado'] else None, 'freela': _num(x['freela']),
            'fixos': x['fixos'], 'freelas': x['freelas'], 'horas_fixos': _num(x['horas_fixos'], 1),
            'horas_freelas': _num(x['horas_freelas'], 1), 'folha': _num(x['folha']), 'pct': _num(x['pct'], 1),
            'por_hora': _num(x['por_hora']), 'atipico': x.get('atipico'), 'resumo_freelas': x.get('resumo_freelas', False)}


# ------------------------------------------------------------------------------
# Contas
# ------------------------------------------------------------------------------
def acumulado(lista, hoje=None):
    """
    Mês até o último dia com faturamento lançado: fixo de TODOS os dias até lá (folga e loja fechada também
    custam) + freelancers, ÷ faturamento. Dias sem faturamento lançado (até lá) vão em 'faltam_lancar'.
    """
    hoje = hoje or date.today()
    lancados = [x for x in lista if x['faturamento'] is not None]
    if not lancados:
        return None
    ultimo = max(x['data'] for x in lancados)
    ate = [x for x in lista if x['data'] <= ultimo]
    fat = sum((x['faturamento'] or Decimal('0') for x in ate), Decimal('0'))
    sem_fixo = any(x['fixo'] is None for x in ate)
    fixo = sum((x['fixo'] or Decimal('0') for x in ate), Decimal('0'))
    freela = sum((x['freela'] for x in ate), Decimal('0'))
    return {'ate': ultimo, 'faturamento': fat, 'fixo': None if sem_fixo else fixo, 'freela': freela,
            'folha': None if sem_fixo else fixo + freela, 'pct': None if sem_fixo else _pct(fixo + freela, fat),
            'pct_freela': _pct(freela, fat), 'dias': len(ate),
            'faltam_lancar': [x['data'] for x in ate if x['faturamento'] is None and x['data'] < hoje and not x.get('atipico')],
            'estimado': next((x['fixo_estimado'] for x in ate if x['fixo_estimado']), None)}


def _acumulado_json(a):
    if not a:
        return None
    return {'ate': a['ate'].isoformat(), 'faturamento': _num(a['faturamento']), 'fixo': _num(a['fixo']),
            'freela': _num(a['freela']), 'folha': _num(a['folha']), 'pct': _num(a['pct'], 1),
            'pct_freela': _num(a['pct_freela'], 1), 'dias': a['dias'],
            'faltam_lancar': [d.isoformat() for d in a['faltam_lancar']],
            'estimado': nome_mes(*a['estimado']) if a['estimado'] else None}


def _media(valores):
    valores = [v for v in valores if v is not None]
    return sum(valores, Decimal('0')) / len(valores) if valores else None


def _historico_valido(lista, hoje):
    """Dias que entram nas médias: com faturamento, temperatura medida (não previsão) e NÃO marcados como atípicos."""
    return [x for x in lista if x['faturamento'] and x['clima'] and x['clima']['max'] is not None
            and not x['clima']['previsao'] and x['data'] <= hoje and not x.get('atipico')]


def faixas(lista, hoje=None):
    """Médias por faixa de temperatura máxima, para 'todos', 'semana' e 'fds' (sábado, domingo e feriados)."""
    hoje = hoje or date.today()
    validos = _historico_valido(lista, hoje)
    grupos = {'todos': validos, 'semana': [x for x in validos if x['tipo'] == 'semana'],
              'fds': [x for x in validos if x['tipo'] != 'semana']}
    saida = {}
    for nome, xs in grupos.items():
        linhas = []
        for de, ate, rotulo in FAIXAS:
            sel = [x for x in xs if (de is None or _grau(x['clima']['max']) >= de) and (ate is None or _grau(x['clima']['max']) <= ate)]
            if not sel:
                continue
            com_fixo = [x for x in sel if x['fixo'] is not None]
            linhas.append({
                'faixa': rotulo, 'dias': len(sel), 'faturamento': _num(_media([x['faturamento'] for x in sel])),
                'freelas': _num(_media([Decimal(x['freelas']) for x in sel]), 1),
                'freela': _num(_media([x['freela'] for x in sel])),
                'pessoas': _num(_media([Decimal(x['fixos'] + x['freelas']) for x in sel]), 1),
                'pct': _num(_pct(sum((x['folha'] for x in com_fixo), Decimal('0')),
                                 sum((x['faturamento'] for x in com_fixo), Decimal('0'))), 1) if com_fixo else None,
                'chuva': sum(1 for x in sel if clima.chuvoso(x['clima']))})
        chuva = [x for x in xs if clima.chuvoso(x['clima'])]
        seco = [x for x in xs if clima.tem_chuva_info(x['clima']) and not clima.chuvoso(x['clima'])]
        saida[nome] = {'faixas': linhas, 'dias': len(xs),
                       'chuva': {'dias': len(chuva), 'faturamento': _num(_media([x['faturamento'] for x in chuva]))},
                       'seco': {'dias': len(seco), 'faturamento': _num(_media([x['faturamento'] for x in seco]))}}
    return saida


def parecidos(hist, d, c, feriados):
    """
    Dias do histórico do mesmo tipo (semana × fim de semana/feriado), com máxima parecida (até 1,5°) e
    o mesmo "tempo": chuva à tarde compara com dias de chuva à tarde; seco, com dias secos (senão um
    dia quente e chuvoso pediria freelancers de dia quente e seco).
    """
    if not c or c.get('max') is None:
        return None
    chuva = clima.chuvoso(c)
    sel = dias_parecidos(hist, d, c, feriados)
    if len(sel) < MIN_PARECIDOS:
        return {'dias': len(sel), 'chuva': chuva}
    return {'dias': len(sel), 'chuva': chuva, 'faturamento': _num(_media([x['faturamento'] for x in sel])),
            'freelas': _num(_media([Decimal(x['freelas']) for x in sel]), 1),
            'pessoas': _num(_media([Decimal(x['fixos'] + x['freelas']) for x in sel]), 1)}


def dias_parecidos(hist, d, c, feriados):
    """Os dias do histórico parecidos com d (a mesma regra de parecidos()), do mais recente para o mais antigo."""
    if not c or c.get('max') is None:
        return []
    fds = _tipo_dia(d, feriados) != 'semana'
    chuva = clima.chuvoso(c)
    sel = [x for x in hist if (x['tipo'] != 'semana') == fds and abs(x['clima']['max'] - c['max']) <= PARECIDO_GRAUS
           and clima.chuvoso(x['clima']) == chuva]
    return sorted(sel, key=lambda x: x['data'], reverse=True)


def proximos(hist_lista, hoje=None, climas=None):
    """Hoje e os próximos 7 dias: previsão do tempo + o que aconteceu em dias parecidos."""
    hoje = hoje or date.today()
    fim = hoje + timedelta(days=DIAS_PREVISAO)
    climas = clima.do_periodo(hoje, fim) if climas is None else climas
    feriados = database._feriados_periodo(hoje, fim)
    hist = _historico_valido(hist_lista, hoje)
    saida = []
    for n in range(DIAS_PREVISAO + 1):
        d = hoje + timedelta(days=n)
        c = climas.get(d)
        if not c:
            continue
        saida.append({'data': d.isoformat(), 'dia': DIAS_SEMANA[d.weekday()], 'tipo': _tipo_dia(d, feriados),
                      'feriado': feriados.get(d) or '', 'clima': _clima_json(c), 'parecidos': parecidos(hist, d, c, feriados)})
    return saida


def dica_escala(d, hoje=None):
    """
    [ESCALA] Para quem monta a escala do dia: o clima (previsão) e o que aconteceu em dias parecidos
    (faturamento, freelancers e pessoas). Usa só o banco (o clima é buscado pelo robô e pela tela da
    Folha); o histórico fica guardado 10 minutos (a escala é salva várias vezes seguidas).
    """
    hoje = hoje or date.today()
    d = database._como_data(d)
    c = clima.do_periodo(d, d).get(d)
    if not c:
        return None
    agora = time.monotonic()
    guardado = _cache_hist.get(hoje)
    if not guardado or agora - guardado[0] > CACHE_ESCALA_SEG:
        _cache_hist.clear()
        guardado = (agora, _historico_valido(dias(hoje - timedelta(days=DIAS_HISTORICO_AVISO), hoje), hoje))
        _cache_hist[hoje] = guardado
    # [AUDITORIA] antes a sugestão daqui usava 6 meses e a mensagem das 14h 1 ano: o mesmo dia dava números diferentes
    hist_ano = [x for x in guardado[1] if x['data'] != d]
    hist = [x for x in hist_ano if x['data'] >= hoje - timedelta(days=DIAS_HISTORICO_ESCALA)]
    feriados = database._feriados_periodo(d, d)
    sug = None
    try:                                 # [SUGESTÃO AMANHÃ] quantos freelancers cabem na super meta (o mesmo da mensagem)
        cfg_pag = database.buscar_config_pagamento_freelancer()
        r = sugestao_freelas(d, hist_ano, feriados, folhas_fixas(), cfg_pag, super_meta(), {d: c}, _escalados(d, d))
        if r and r['sugeridos'] is not None:
            sug = {'freelas': r['sugeridos'], 'super_meta': _num(r['super_meta'], 1)}
    except Exception as e:
        logger.warning(f"Escala: sugestão de freelancers indisponível ({e})")
    return {'clima': _clima_json(c), 'parecidos': parecidos(hist, d, c, feriados), 'sugestao': sug}


# ------------------------------------------------------------------------------
# [COMPARAR] mesmo dia da semana passada e do ano passado (mesmo dia da semana: 52 semanas antes)
# ------------------------------------------------------------------------------
def _leve(ini, fim):
    """{data: {'faturamento', 'clima', 'freelas', 'atipico'}} — sem o cálculo dos pagamentos (rápido)."""
    if ini > fim:
        return {}
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        fat = _faturamento(cur, ini, fim)
        esc = _escala(cur, ini, fim)
        atip = _atipicos(cur, ini, fim)
        resumos = _resumos(cur, ini, fim)
        fora = _pagos_fora_da_escala(cur, ini, fim)
    finally:
        conn.close()
    climas = clima.do_periodo(ini, fim)
    saida = {}
    for n in range((fim - ini).days + 1):
        d = ini + timedelta(days=n)
        n_freelas = _freelas_do_dia(esc.get(d), {'ids_excluidos': fora.get(d, {})}, resumos.get(d))[0]
        saida[d] = {'faturamento': fat.get(d), 'clima': climas.get(d), 'freelas': n_freelas, 'atipico': atip.get(d)}
    return saida


def _comparacao_json(d_ref, x, fat_ref):
    if not x or x['faturamento'] is None:
        return {'data': d_ref.isoformat(), 'dia': DIAS_SEMANA[d_ref.weekday()], 'faturamento': None,
                'atipico': (x or {}).get('atipico')}
    return {'data': d_ref.isoformat(), 'dia': DIAS_SEMANA[d_ref.weekday()], 'faturamento': _num(x['faturamento']),
            'clima': _clima_json(x['clima']), 'freelas': x['freelas'], 'atipico': x['atipico'],
            'var': _num(_pct(fat_ref - x['faturamento'], x['faturamento']), 1) if fat_ref is not None and x['faturamento'] else None}


def comparativos(lista):
    """{data: {'semana': ..., 'ano': ...}} para os dias da lista (semana passada = 7 dias antes; ano = 364 dias)."""
    if not lista:
        return {}
    ini, fim = min(x['data'] for x in lista), max(x['data'] for x in lista)
    sem = _leve(ini - timedelta(days=7), fim - timedelta(days=7))
    ano = _leve(ini - timedelta(days=364), fim - timedelta(days=364))
    saida = {}
    for x in lista:
        d = x['data']
        ds, da = d - timedelta(days=7), d - timedelta(days=364)
        saida[d] = {'semana': _comparacao_json(ds, sem.get(ds), x['faturamento']),
                    'ano': _comparacao_json(da, ano.get(da), x['faturamento'])}
    return saida


def _linha_comparacao(rotulo, c):
    if not c:
        return f"{rotulo}: sem faturamento lançado"
    d = date.fromisoformat(c['data'])
    quando = f"{c['dia']} {d:%d/%m}{('/' + f'{d:%y}') if rotulo.startswith('Ano') else ''}"
    if c.get('faturamento') is None:
        return f"{rotulo} ({quando}): sem faturamento lançado" + (f" (📌 {c['atipico']})" if c.get('atipico') else '')
    partes = [f"{rotulo} ({quando}): {_reais(c['faturamento'])}"]
    if c.get('clima') and c['clima'].get('max') is not None:
        partes.append(f"{c['clima']['max']:.0f}°{(' ' + c['clima']['icone']) if c['clima'].get('chuvoso') else ''}")
    partes.append(f"{c['freelas']} freela(s)")
    texto = ' · '.join(partes)
    if c.get('var') is not None:
        texto += f" → {'+' if c['var'] > 0 else ''}{_n(Decimal(str(c['var'])))}%"
    if c.get('atipico'):
        texto += f" (📌 {c['atipico']})"
    return texto


# ------------------------------------------------------------------------------
# [ATÍPICO] dia fora do normal: sai das médias e dos "dias parecidos"
# ------------------------------------------------------------------------------
def marcar_atipico(data_txt, motivo, usuario):
    """Marca (motivo) ou desmarca (motivo vazio) um dia como atípico."""
    d = database._como_data(data_txt)
    if not d:
        raise ErroFolha("Data inválida.")
    motivo = ' '.join(str(motivo or '').split())[:200]
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM DiasAtipicos WHERE Data = ?", str(d))
        if motivo:
            cur.execute("INSERT INTO DiasAtipicos (Data, Motivo, MarcadoPor, MarcadoEm) VALUES (?, ?, ?, ?)",
                        str(d), motivo, (usuario or {}).get('nome'), datetime.now())
        conn.commit()
    finally:
        conn.close()
    _cache_hist.clear()                  # a dica da Escala recalcula sem (ou com) este dia
    logger.info(f"Folha × Faturamento: {d} {'marcado como atípico (' + motivo + ')' if motivo else 'desmarcado'} "
                f"por {(usuario or {}).get('nome')}.")
    return {'data': d.isoformat(), 'atipico': motivo or None}


# ------------------------------------------------------------------------------
# [RESUMO REAL] freelancers do dia: o que aconteceu de verdade em cada setor (Escala › 📝 Resumo do dia).
# Nem sempre dá para lançar todo freelancer na escala (um falta, outro chega na hora). O resumo de um setor
# (quantos vieram + valor total do dia) vale no lugar da escala DAQUELE setor nos números da Folha.
# ------------------------------------------------------------------------------
MAX_FREELAS_SETOR = 200
VEZES_DIARIA_ALTA = 3        # [DEPURAÇÃO RESUMO] média por freelancer acima de 3 diárias longas de domingo: pergunta antes


def _limite_por_freelancer():
    try:
        cfg = database.buscar_config_pagamento_freelancer()
        maior = max(Decimal(str(cfg.get('DiariaLongaDomingo') or 0)), Decimal(str(cfg.get('DiariaLongaSemana') or 0)))
    except Exception as e:
        logger.warning(f"Folha: valores das diárias indisponíveis (usando o padrão): {e}")
        maior = Decimal(str(database.CONFIG_PAGAMENTO_PADRAO['DiariaLongaDomingo']))
    return (maior or Decimal('130')) * VEZES_DIARIA_ALTA, maior or Decimal('130')


def _data_resumo(data_txt):
    try:
        d = database._como_data(data_txt)
    except Exception:
        d = None
    if not d:
        raise ErroFolha("Data inválida.")
    return d


def resumo_freelas_dia(data_txt):
    """Por setor: freelancers e valor da escala e o real lançado; e os totais do dia (o que vai para a Folha)."""
    d = _data_resumo(data_txt)
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        esc = _escala(cur, d, d).get(d) or {}
        res = _resumos(cur, d, d).get(d) or {}
        cur.execute("SELECT DISTINCT Setor FROM PosicoesLoja WHERE Ativo = 1")
        setores_mapa = [str(r[0]).strip() for r in cur.fetchall() if str(r[0] or '').strip()]
        cur.execute("SELECT AtualizadoEm, AtualizadoPor FROM FreelasResumoDia WHERE Data = ? ORDER BY AtualizadoEm DESC", str(d))
        ultimo = cur.fetchone()
    finally:
        conn.close()
    valores = _freelancers(d, d).get(d) or {'total': Decimal('0'), 'setor': {}, 'excluido': {}, 'ids_excluidos': {}}
    excl_ids = valores.get('ids_excluidos') or {}
    nomes = {}
    for nome in setores_mapa:
        nomes.setdefault(_setor(nome), nome)
    for k, r in res.items():
        nomes.setdefault(k, r['setor'] or 'Sem setor')
    for k in list((esc.get('freelas_setor') or {})) + list(valores['setor']):
        nomes.setdefault(k, k.capitalize() if k else 'Sem setor')
    linhas = []
    for k in sorted(nomes, key=lambda x: (x == '', nomes[x].lower())):
        r = res.get(k)
        fora_valor = (valores.get('excluido') or {}).get(k, Decimal('0'))
        # [DEPURAÇÃO RESUMO] "na escala" e "pago fora da escala" separados (antes o pago fora contava "1 na escala")
        linhas.append({'setor': nomes[k] if k else '', 'nome': nomes[k],
                       'escala_qtd': len((esc.get('freelas_setor') or {}).get(k, ())),
                       'escala_valor': _num(valores['setor'].get(k, Decimal('0')) - fora_valor),
                       'fora_qtd': len(excl_ids.get(k, ())), 'fora_valor': _num(fora_valor),
                       'real': {'qtd': r['qtd'], 'valor': _num(r['valor']), 'obs': r['obs']} if r else None})
    n_real, v_real = _freelas_do_dia(esc, valores, res)
    quando = ''
    if ultimo and ultimo[0]:
        q = ultimo[0] if hasattr(ultimo[0], 'strftime') else datetime.fromisoformat(str(ultimo[0])[:19])
        quando = f"{q:%d/%m %H:%M}" + (f" por {ultimo[1]}" if ultimo[1] else '')
    return {'data': d.isoformat(), 'linhas': linhas, 'tem_resumo': bool(res), 'atualizado': quando,
            'escala': {'qtd': len(set(esc.get('freelas') or ()).union(*excl_ids.values())), 'valor': _num(valores['total'])},
            'real': {'qtd': n_real, 'valor': _num(v_real)}}


def salvar_resumo_freelas_dia(dados, usuario):
    """
    dados: {'data', 'linhas': [{'setor', 'qtd', 'valor', 'obs'}], 'confirmar': [...]}. Setor em branco (sem quantidade
    e sem valor) = vale a escala. Substitui o resumo do dia inteiro. Valor muito alto por freelancer volta como
    {'perguntas': [...]} (a página pergunta e manda de novo com 'confirmar').
    """
    d = _data_resumo(dados.get('data'))
    linhas = dados.get('linhas')
    if not isinstance(linhas, list):
        raise ErroFolha("Resumo inválido. Atualize a página.")
    gravar, vistos = [], set()
    for l in linhas:
        if not isinstance(l, dict):
            raise ErroFolha("Resumo inválido. Atualize a página.")
        setor = ' '.join(str(l.get('setor') or '').split())[:60]
        nome = setor or 'Sem setor'
        if _setor(setor) in vistos:
            raise ErroFolha(f"O setor {nome} apareceu duas vezes.")
        vistos.add(_setor(setor))
        qtd_txt = str(l.get('qtd') if l.get('qtd') is not None else '').strip()
        valor = _valor(l.get('valor'), f"Valor total de {nome}")
        obs = ' '.join(str(l.get('obs') or '').split())[:300]
        if not qtd_txt and valor is None:
            if obs:
                raise ErroFolha(f"{nome}: preencha quantos freelancers vieram e o valor total (ou apague a observação).")
            continue                                    # em branco: vale a escala
        if not qtd_txt:
            raise ErroFolha(f"{nome}: preencha quantos freelancers vieram.")
        if valor is None:
            raise ErroFolha(f"{nome}: preencha o valor total do dia (R$).")
        try:
            qtd = int(qtd_txt)
        except ValueError:
            raise ErroFolha(f"{nome}: quantidade de freelancers inválida ('{qtd_txt}').")
        if not 0 <= qtd <= MAX_FREELAS_SETOR:
            raise ErroFolha(f"{nome}: quantidade de freelancers inválida ({qtd}).")
        if qtd == 0 and valor > 0:
            raise ErroFolha(f"{nome}: tem valor mas nenhum freelancer. Confira a quantidade.")
        if qtd > 0 and valor == 0:
            # [DEPURAÇÃO RESUMO] antes aceitava (freelancers de graça puxavam a folha para baixo)
            raise ErroFolha(f"{nome}: {qtd} freelancer(s) com valor R$ 0,00. Preencha o valor total pago no dia.")
        gravar.append((setor, qtd, valor, obs))
    if gravar and d > date.today():
        # [DEPURAÇÃO RESUMO] o resumo é o que ACONTECEU: antes aceitava dia que ainda não chegou
        raise ErroFolha("Não dá para lançar o resumo de um dia que ainda não chegou.")
    if gravar and 'valor_alto' not in set(dados.get('confirmar') or []):
        # [DEPURAÇÃO RESUMO] '36000' no lugar de '360,00' ia direto para a Folha: valor alto por freelancer pergunta antes
        limite, diaria = _limite_por_freelancer()
        altos = [(s_, q, v) for s_, q, v, _ in gravar if q and v / q > limite]
        if altos:
            return {'perguntas': [{'chave': 'valor_alto', 'titulo': "Valor alto", 'texto': "\n".join(
                f"{s_ or 'Sem setor'}: {q} freelancer(s) por {_reais(v)} = {_reais(v / q)} por freelancer." for s_, q, v in altos)
                + f"\n\nA diária longa mais cara é {_reais(diaria)}. O valor está certo (com vírgula nos centavos)?"}]}
    garantir_tabelas()
    quem = str((usuario or {}).get('nome') or '?')[:150]
    conn = _conexao()
    try:
        cur = conn.cursor()
        if not gravar:
            # [DEPURAÇÃO RESUMO] salvar sem preencher nada dizia "resumo apagado" mesmo sem ter resumo
            cur.execute("SELECT COUNT(*) FROM FreelasResumoDia WHERE Data = ?", str(d))
            if not cur.fetchone()[0]:
                raise ErroFolha("Nada para salvar: preencha quantos freelancers vieram e o valor total em pelo menos "
                                "um setor (setor em branco continua pela escala).")
        cur.execute("DELETE FROM FreelasResumoDia WHERE Data = ?", str(d))
        for setor, qtd, valor, obs in gravar:
            cur.execute("INSERT INTO FreelasResumoDia (Data, Setor, Quantidade, Valor, Observacao, AtualizadoEm, AtualizadoPor) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)", str(d), setor, qtd, valor, obs or None, datetime.now(), quem)
        conn.commit()
    finally:
        conn.close()
    _cache_hist.clear()                  # a dica da Escala recalcula com o real
    logger.info(f"[GESTÃO] {quem}: resumo real dos freelancers de {d}: "
                + (", ".join(f"{s or 'sem setor'} {q} = R$ {v}" for s, q, v, _ in gravar) or "apagado (vale a escala)") + ".")
    r = resumo_freelas_dia(d.isoformat())
    r['mensagem'] = (f"📝 Resumo de {d:%d/%m} salvo: {r['real']['qtd']} freelancer(s), {_reais(Decimal(str(r['real']['valor'])))}."
                     if gravar else f"📝 Resumo de {d:%d/%m} apagado: vale a escala.")
    return r


# ------------------------------------------------------------------------------
# [LANÇAR] faturamento do dia pela Web: a MESMA regra da Gamificação (main.py e /lancar do Telegram):
# database.lancar_apuracao_diaria + database.verificar_e_premiar_meta_diaria (pontos da meta do dia,
# com estorno se o valor for corrigido para baixo).
# ------------------------------------------------------------------------------
def _meta_para(cur, d, hoje, como_no_pc=True):
    """
    Meta da apuração: (1) a do lançamento que já existe nesse dia (corrigir = mesma meta, não duplica);
    (2) a meta cujo período tem o dia (de preferência 'Ativa'); (3) a meta ativa hoje (como no PC).
    Com a gamificação desligada (como_no_pc=False) não usa a (3): um dia de um mês sem meta ganha a meta DO MÊS dele
    (_criar_meta_do_mes), senão somaria na meta do mês de hoje e a TV mostraria um valor a mais.
    Devolve (id, nome) ou None.
    """
    cur.execute("SELECT MetaPrincipalID FROM MetasDiariasApuracoes WHERE DataApuracao >= ? AND DataApuracao < ?",
                d, d + timedelta(days=1))
    ja = [r[0] for r in cur.fetchall()]
    cur.execute("SELECT MetaPrincipalID, NomeMeta, DataInicio, DataFim, Status FROM MetasPrincipais")
    metas = [(r[0], r[1] or f"Meta {r[0]}", database._como_data(r[2]), database._como_data(r[3]), r[4]) for r in cur.fetchall()]
    nomes = {m[0]: m[1] for m in metas}
    if ja:
        return ja[0], nomes.get(ja[0], f"Meta {ja[0]}")
    def cobre(m, dia):
        return m[2] and m[3] and m[2] <= dia <= m[3]
    filtros = [lambda m: cobre(m, d) and m[4] == 'Ativa', lambda m: cobre(m, d)]
    if como_no_pc:
        filtros.append(lambda m: cobre(m, hoje) and m[4] == 'Ativa')
    for filtro in filtros:
        achadas = [m for m in metas if filtro(m)]
        if achadas:
            m = max(achadas, key=lambda m: m[2])
            return m[0], m[1]
    return None


def garantir_meta_do_mes(hoje=None):
    """
    [GAMIFICAÇÃO DESLIGADA] O robô chama todo dia às 00:05 (e ao ligar): nenhuma meta cobre hoje -> cria a do mês,
    e a TV mostra a meta desde o dia 1º (sem esperar o 1º lançamento). Com a gamificação ligada não faz nada (a meta
    é a do PC). Devolve (id, nome) da meta criada, ou None.
    """
    if database.gamificacao_ativa():
        return None
    hoje = hoje or date.today()
    conn = _conexao()
    try:
        achada = _meta_para(conn.cursor(), hoje, hoje, como_no_pc=False)
    finally:
        conn.close()
    return None if achada else _criar_meta_do_mes(hoje, hoje)


def _nome_meta_mes(d):
    """Nome curto e descrição vazia, como o programa do PC grava (as colunas do banco podem ser pequenas)."""
    return f"Meta {d:%m/%Y}"


def _criar_meta_do_mes(d, hoje, valor_digitado=None):
    """
    [GAMIFICAÇÃO DESLIGADA] Nenhuma meta cobre o dia: cria a do mês do dia (1º ao último dia, sem encavalar com
    outra meta do mês), com o valor da última meta cadastrada (a TV mostra a meta mensal) e 0 pontos.
    valor_digitado: o do 🎯 campo da Folha (no lugar do copiado). Devolve (id, nome) como o _meta_para.
    """
    with _trava_meta_mes:
        conn = _conexao()
        try:
            cur = conn.cursor()
            achada = _meta_para(cur, d, hoje, como_no_pc=False)   # outro lançamento (ou o PC) pode ter criado agora
            if achada:
                return achada
            cur.execute("SELECT TOP 1 ValorMetaTotal, SetorAlvo FROM MetasPrincipais "
                        "ORDER BY DataFim DESC, MetaPrincipalID DESC")
            ultima = cur.fetchone()
            valor = float(ultima[0]) if ultima and ultima[0] else 0.0
            if valor_digitado is not None:
                valor = float(valor_digitado)
            setor = ultima[1] if ultima and ultima[1] else 'Equipe'       # as opções do PC: Equipe, Caixa, Atendimento
            ini = d.replace(day=1)
            fim = d.replace(day=calendar.monthrange(d.year, d.month)[1])
            # Não encavala com uma meta que já existe no mês (ex.: a do PC ia de 05/12 a 04/01: a nova começa em 05/01;
            # senão os dias 01 a 04/01 ficariam fora da soma da TV). Nenhuma cobre o próprio dia (conferido acima).
            cur.execute("SELECT DataInicio, DataFim FROM MetasPrincipais")
            for r in cur.fetchall():
                a, b = database._como_data(r[0]), database._como_data(r[1])
                if a and b and ini <= b < d:
                    ini = b + timedelta(days=1)
                if a and b and d < a <= fim:
                    fim = a - timedelta(days=1)
            nome = _nome_meta_mes(d)
            cur.execute("INSERT INTO MetasPrincipais (NomeMeta, Descricao, ValorMetaTotal, DataInicio, DataFim, PontosPremio, "
                        "SetorAlvo, Status) VALUES (?, ?, ?, ?, ?, 0, ?, 'Ativa'); SELECT SCOPE_IDENTITY();",
                        nome, "", valor,
                        ini.isoformat(), fim.isoformat(), setor)
            cur.nextset()
            linha = cur.fetchone()
            if not linha or linha[0] is None:
                conn.rollback()
                raise ErroFolha("O banco não confirmou a meta do mês. Tente lançar de novo.")
            novo = int(linha[0])
            conn.commit()
        finally:
            conn.close()
    logger.info(f"Folha × Faturamento: meta do mês criada sozinha: {nome} (ID {novo}, {ini:%d/%m} a {fim:%d/%m/%Y}, "
                f"valor R$ {valor:.2f} " + ("digitado na Folha)." if valor_digitado is not None else "copiado da última meta)."))
    return novo, nome


# ------------------------------------------------------------------------------
# [META DO MÊS] 🎯 valor da meta de faturamento do mês (a da TV), em Gestão › 📊 Folha › ⚙️ Folha fixa e meta.
# O programa do PC só cria metas (não edita); com a gamificação desligada a meta de cada mês nasce sozinha no dia 1º
# copiando o valor da última (_criar_meta_do_mes) — então mudar a meta deste mês já vale para os próximos.
# ------------------------------------------------------------------------------
def _metas_cadastradas(cur):
    cur.execute("SELECT MetaPrincipalID, NomeMeta, DataInicio, DataFim, Status, ValorMetaTotal FROM MetasPrincipais")
    return [{'id': int(r[0]), 'nome': r[1] or f"Meta {r[0]}", 'inicio': database._como_data(r[2]),
             'fim': database._como_data(r[3]), 'status': r[4], 'valor': _d(r[5])} for r in cur.fetchall()]


def _meta_da_tv(metas, hoje):
    """A mesma meta que a TV mostra (database.buscar_meta_principal_do_dia): cobre hoje, 'Ativa' ou 'Concluida',
    a 'Ativa' primeiro e depois a que começou por último."""
    cobrem = [m for m in metas if m['inicio'] and m['fim'] and m['inicio'] <= hoje <= m['fim']
              and m['status'] in ('Ativa', 'Concluida')]
    if not cobrem:
        return None
    return min(cobrem, key=lambda m: (m['status'] != 'Ativa', -m['inicio'].toordinal(), -m['id']))


def _meta_json(m):
    return {'id': m['id'], 'nome': m['nome'], 'inicio': m['inicio'].isoformat(), 'fim': m['fim'].isoformat(),
            'valor': _num(m['valor'])}


def meta_faturamento_hoje(hoje=None):
    """Para o ⚙️ da Folha: a meta de hoje (a da TV) ou, sem meta, o valor da última (o que o robô copiaria)."""
    hoje = hoje or date.today()
    conn = _conexao()
    try:
        metas = _metas_cadastradas(conn.cursor())
    finally:
        conn.close()
    m = _meta_da_tv(metas, hoje)
    ultima = max(metas, key=lambda x: (x['fim'] or date.min, x['id']), default=None)
    return {'mes': nome_mes(hoje.year, hoje.month), 'meta': _meta_json(m) if m else None,
            'ultima': _num(ultima['valor']) if ultima and not m else None}


def definir_meta_faturamento(texto, usuario, hoje=None):
    """
    🎯 Muda o valor da meta de hoje (a que a TV mostra) e o das metas que começam depois de hoje (se o PC já tinha
    cadastrado). Os meses seguintes nascem com este valor (_criar_meta_do_mes copia da última). Sem meta hoje: com a
    gamificação desligada cria a do mês já com o valor; ligada, a meta é a do programa do PC (recusa e explica).
    Metas de meses que já passaram nunca mudam.
    """
    hoje = hoje or date.today()
    v = _valor(texto, 'Valor da meta')
    if v is None or v == 0:
        raise ErroFolha("Digite o valor da meta de faturamento do mês (ex.: 300.000,00).")
    if v < META_MES_MINIMA:
        raise ErroFolha(f"{_reais(v)} é muito pouco para a meta do mês. Digite o valor inteiro, com os milhares "
                        "(ex.: 300.000 para 300 mil).")
    gamificacao = database.gamificacao_ativa()
    quem = str((usuario or {}).get('nome') or '?')[:150]
    with _trava_meta_mes:                  # o robô das 00:05 e os lançamentos não criam a meta do mês no meio disto
        conn = _conexao()
        try:
            metas = _metas_cadastradas(conn.cursor())
        finally:
            conn.close()
        ids_antes = {m['id'] for m in metas}
        criada = None
        if not _meta_da_tv(metas, hoje):
            if gamificacao:
                raise ErroFolha("Nenhuma meta cobre hoje. Com a Gamificação ligada, a meta do mês é cadastrada no "
                                "programa do PC (aba Metas).")
            criada = _criar_meta_do_mes(hoje, hoje, valor_digitado=v)   # ou devolve a que já cobre o dia
        conn = _conexao()
        try:
            cur = conn.cursor()
            metas = _metas_cadastradas(cur)
            alvo = _meta_da_tv(metas, hoje) or next((m for m in metas if criada and m['id'] == criada[0]), None)
            if not alvo:
                raise ErroFolha("Não achei a meta do mês depois de criar. Atualize a página e tente de novo.")
            antes = None if alvo['id'] not in ids_antes else alvo['valor']          # None = nasceu agora
            proximas = [m for m in metas if m['id'] != alvo['id'] and m['inicio'] and m['inicio'] > hoje]
            for m in [alvo] + proximas:
                cur.execute("UPDATE MetasPrincipais SET ValorMetaTotal = ? WHERE MetaPrincipalID = ?", float(v), m['id'])
            conn.commit()
        finally:
            conn.close()
    logger.info(f"[GESTÃO] {quem}: meta de faturamento do mês {alvo['nome']} (ID {alvo['id']}): "
                + (f"criada com R$ {v}" if antes is None else f"R$ {antes} -> R$ {v}")
                + (f" (e {len(proximas)} meta(s) dos próximos meses: "
                   + ", ".join(f"ID {m['id']} R$ {m['valor']}" for m in proximas) + ")" if proximas else "") + ".")
    partes = [f"🎯 Meta de faturamento de {nome_mes(hoje.year, hoje.month)} ({alvo['nome']}): {_reais(v)}"
              + (f" (antes {_reais(antes)})." if antes is not None else " (criada agora).")]
    if proximas:
        partes.append(f"Também mudei {len(proximas)} meta(s) de meses seguintes que já estavam cadastradas.")
    if not gamificacao:
        partes.append("Os próximos meses já começam com este valor.")
    return {'meta_faturamento': meta_faturamento_hoje(hoje), 'antes': _num(antes), 'valor': _num(v),
            'proximas': len(proximas), 'mensagem': " ".join(partes)}


def consultar_faturamento(data_txt, hoje=None):
    """Para a janela de lançar: o valor que já está lançado no dia e em qual meta vai entrar."""
    hoje = hoje or date.today()
    d = database._como_data(data_txt)
    if not d:
        raise ErroFolha("Data inválida.")
    gamificacao = database.gamificacao_ativa()
    conn = _conexao()
    try:
        cur = conn.cursor()
        atual = _faturamento(cur, d, d).get(d)
        meta_id = _meta_para(cur, d, hoje, como_no_pc=gamificacao)
    finally:
        conn.close()
    return {'data': d.isoformat(), 'valor': _num(atual), 'meta': meta_id[1] if meta_id else None,
            'futuro': d > hoje,
            # [GAMIFICAÇÃO DESLIGADA] sem meta no dia: a do mês é criada ao lançar (a tela avisa)
            'meta_nova': _nome_meta_mes(d) if not meta_id and not gamificacao else None}


def lancar_faturamento(data_txt, valor_txt, usuario, hoje=None, em_segundo_plano=True):
    """Lança (ou corrige) o faturamento do dia (com os pontos da meta só se a Gamificação estiver ligada)."""
    hoje = hoje or date.today()
    d = database._como_data(data_txt)
    if not d:
        raise ErroFolha("Data inválida.")
    if d > hoje:
        raise ErroFolha("Não dá para lançar o faturamento de um dia que ainda não chegou.")
    v = _valor(valor_txt, 'Faturamento')
    if v is None:
        raise ErroFolha("Digite o valor do faturamento do dia.")
    gamificacao = database.gamificacao_ativa()
    conn = _conexao()
    try:
        cur = conn.cursor()
        antes = _faturamento(cur, d, d).get(d)
        meta_id = _meta_para(cur, d, hoje, como_no_pc=gamificacao)
    finally:
        conn.close()
    if not meta_id and not gamificacao:
        meta_id = _criar_meta_do_mes(d, hoje)             # [GAMIFICAÇÃO DESLIGADA] a meta do mês nasce sozinha
    if not meta_id:
        raise ErroFolha(f"Nenhuma meta da Gamificação cobre o dia {d:%d/%m/%Y}. Cadastre ou ative a meta na "
                        "Gamificação (aba Metas) e lance de novo.")
    ok, resultado = database.lancar_apuracao_diaria(meta_id[0], d.isoformat(), float(v), (usuario or {}).get('id'))
    if not ok:
        raise ErroFolha(f"Não consegui gravar o faturamento: {resultado}")
    apuracao_id = resultado

    def premiar():
        try:
            database.verificar_e_premiar_meta_diaria(apuracao_id, d.isoformat(), float(v), meta_id[0])
        except Exception as e:
            logger.error(f"Folha × Faturamento: premiação da meta (ApuracaoID {apuracao_id}) falhou: {e}", exc_info=True)
    if not gamificacao:
        pass                                              # [GAMIFICAÇÃO DESLIGADA] sem pontos
    elif em_segundo_plano:
        threading.Thread(target=premiar, daemon=True).start()
    else:
        premiar()
    _cache_hist.clear()                  # [DEPURAÇÃO 3] a dica da Escala recalcula com este faturamento (antes: até 10 min depois)
    logger.info(f"Faturamento de {d} lançado pela Web: R$ {v} (antes: {antes}) na meta {meta_id[1]} "
                f"por {(usuario or {}).get('nome')}.")
    resultado = None
    if d < hoje or datetime.now().hour >= HORA_RESUMO_HOJE:      # [RESULTADO DA SUGESTÃO] o de hoje só com o dia fechado
        try:
            resultado = texto_resultado([d], hoje) or None
        except Exception as e:
            logger.warning(f"Resultado da sugestão de {d}: {e}")
    return {'data': d.isoformat(), 'valor': _num(v), 'antes': _num(antes), 'meta': meta_id[1], 'resultado': resultado}


# ------------------------------------------------------------------------------
# [TELEGRAM] aviso antecipado, lembrete de faturamento e fechamento do mês
# ------------------------------------------------------------------------------
def _escalados(ini, fim):
    """{data: (fixos, freelas)} pela escala lançada."""
    conn = _conexao()
    try:
        esc = _escala(conn.cursor(), ini, fim)
    finally:
        conn.close()
    return {d: (len(x['fixos']), len(x['freelas'])) for d, x in esc.items()}


def _nome_dia(d, hoje):
    if d == hoje + timedelta(days=1):
        return f"Amanhã ({DIAS_SEMANA[d.weekday()]} {d:%d/%m})"
    nomes = ['Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo']
    return f"{nomes[d.weekday()]} {d:%d/%m}"


def _queda_chuva(hist, tipo_fds):
    """(queda %, média com chuva, média seca) nos dias desse tipo — None se tem pouco dia de chuva ou seco."""
    mesmos = [x for x in hist if (x['tipo'] != 'semana') == tipo_fds and clima.tem_chuva_info(x['clima'])]
    chuva = [x['faturamento'] for x in mesmos if clima.chuvoso(x['clima'])]
    seco = [x['faturamento'] for x in mesmos if not clima.chuvoso(x['clima'])]
    if len(chuva) < 2 or len(seco) < 2:
        return None
    m_chuva, m_seco = _media(chuva), _media(seco)
    return _pct(m_seco - m_chuva, m_seco), m_chuva, m_seco


def boletim_previsao(agora=None, dias_frente=3):
    """
    [BOLETIM 10h] Todo dia: hoje e os próximos 3 dias — clima previsto, faturamento e freelancers em
    dias parecidos × freelancers já escalados. Alertas: 🔥 escala com menos freelancers do que costuma
    precisar (dia seco) e 🌧️ chuva à tarde quando nesses dias a venda cai 15% ou mais.
    """
    import html
    agora = agora or datetime.now()
    hoje = agora.date()
    alvos = [hoje + timedelta(days=n) for n in range(dias_frente + 1)]
    climas = clima.do_periodo(hoje, alvos[-1])
    if not any(climas.get(d) and climas[d].get('max') is not None for d in alvos):
        return ''
    hist = _historico_valido(dias(hoje - timedelta(days=DIAS_HISTORICO_AVISO), hoje), hoje)
    feriados = database._feriados_periodo(hoje, alvos[-1])
    escala = _escalados(hoje, alvos[-1])
    linhas, alertas, faltando = [f"🌤️ <b>Previsão e escala</b> · {clima.CIDADE}"], [], []
    for d in alvos:
        c = climas.get(d)
        if not c or c.get('max') is None:
            continue
        rotulo = ('Hoje' if d == hoje else 'Amanhã' if d == hoje + timedelta(days=1) else
                  ['Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo'][d.weekday()])
        rotulo += f" ({DIAS_SEMANA[d.weekday()]} {d:%d/%m})" + (f" 🎉 {html.escape(feriados[d])}" if d in feriados else '')
        freelas_esc = escala.get(d, (0, 0))[1]
        p = parecidos(hist, d, c, feriados)
        linha = f"• <b>{rotulo}</b>: {clima.texto(c)}"
        if p and p.get('faturamento'):
            esperado = Decimal(str(p['freelas']))
            falta = not clima.chuvoso(c) and esperado.quantize(Decimal('1'), rounding=ROUND_HALF_UP) > freelas_esc
            marca = '' if clima.chuvoso(c) else (' ⚠️' if falta else ' ✅')
            linha += (f"\n   ~{_reais_redondo(p['faturamento'])} em {p['dias']} dias parecidos · costuma {_n(esperado)} freela(s)"
                      f" · escala: {freelas_esc}{marca}")
            if falta:
                curto = 'hoje' if d == hoje else 'amanhã' if d == hoje + timedelta(days=1) else f"{DIAS_SEMANA[d.weekday()]} {d:%d/%m}"
                faltando.append(f"{curto} ({freelas_esc} de ~{_n(esperado)})")
        else:
            linha += f"\n   escala: {freelas_esc} freela(s) · poucos dias parecidos no histórico"
        if clima.chuvoso(c):
            q = _queda_chuva(hist, _tipo_dia(d, feriados) != 'semana')
            if q and q[0] is not None and q[0] >= QUEDA_CHUVA_AVISO:
                alertas.append(f"🌧️ <b>{rotulo}</b>: chuva à tarde prevista. Em dias de chuva você vendeu <b>{_n(q[0])}% menos</b> "
                               f"(~{_reais_redondo(q[1])} × ~{_reais_redondo(q[2])} sem chuva)"
                               + (f"; a escala tem {freelas_esc} freela(s): dá para chamar menos?" if freelas_esc else "."))
        linhas.append(linha)
    if faltando:
        alertas.insert(0, "🔥 <b>Escala com menos freelancers do que costuma precisar</b>: " + ", ".join(faltando) + ".")
    if alertas:
        linhas += [''] + alertas
    linhas.append("<i>Detalhes: Gestão › 📊 Folha.</i>")
    return "\n".join(linhas)


# ------------------------------------------------------------------------------
# [SUGESTÃO AMANHÃ] 14h da véspera: clima, dias parecidos e quantos freelancers chamar
#   faturamento esperado = média dos dias parecidos; teto da folha = esperado × super meta (15%);
#   sobra = teto − fixos do dia (folha fixa do mês ÷ dias do mês); freelancers = sobra ÷ diária LONGA
#   do dia (seg a sáb ou domingo/feriado, dos ⚙️ Valores dos Pagamentos), arredondado para BAIXO.
# ------------------------------------------------------------------------------
def dias_da_sugestao(hoje):
    """Para quais dias mandar a sugestão hoje: amanhã; na sexta, sábado E domingo; no sábado, nada (domingo foi na sexta)."""
    if hoje.weekday() == 4:
        return [hoje + timedelta(days=1), hoje + timedelta(days=2)]
    if hoje.weekday() == 5:
        return []
    return [hoje + timedelta(days=1)]


def _diaria_longa(d, feriados, cfg):
    """(valor, rótulo) da diária longa do dia: domingo e feriado usam o valor de domingo (como no cálculo dos pagamentos)."""
    if d in feriados or d.weekday() == 6:
        return Decimal(str(cfg['DiariaLongaDomingo'])), ('feriado' if d in feriados else 'domingo')
    return Decimal(str(cfg['DiariaLongaSemana'])), 'seg a sáb'


def sugestao_freelas(d, hist, feriados, folhas, cfg_pag, pct, climas, escalados):
    """
    Números da sugestão de UM dia. hist = _historico_valido(...). Devolve None se não há previsão do clima para o dia.
    'sugeridos' = None quando não dá para calcular ('motivo' explica).
    """
    c = climas.get(d)
    if not c or c.get('max') is None:
        return None
    sel = dias_parecidos(hist, d, c, feriados)
    diaria, rotulo_diaria = _diaria_longa(d, feriados, cfg_pag)
    fixo, estimado = _fixo_do_dia(d, folhas)
    r = {'data': d, 'clima': c, 'feriado': feriados.get(d), 'tipo': _tipo_dia(d, feriados), 'parecidos': sel,
         'super_meta': pct, 'diaria': diaria, 'rotulo_diaria': rotulo_diaria, 'fixo': fixo, 'fixo_estimado': estimado,
         'escala': escalados.get(d, (0, 0))[1], 'faturamento': None, 'teto': None, 'sobra': None, 'sugeridos': None,
         'motivo': None, 'queda_chuva': None}
    if clima.chuvoso(c):
        q = _queda_chuva(hist, r['tipo'] != 'semana')
        r['queda_chuva'] = q[0] if q and q[0] is not None else None
    if len(sel) < MIN_PARECIDOS:
        r['motivo'] = f"poucos dias parecidos no histórico ({len(sel)})"
        return r
    r['faturamento'] = _media([x['faturamento'] for x in sel])
    r['teto'] = r['faturamento'] * pct / 100
    if fixo is None:
        r['motivo'] = "falta informar a folha fixa do mês (📊 Folha › ⚙️)"
        return r
    if not diaria or diaria <= 0:
        r['motivo'] = "falta o valor da diária longa (💰 Pagamentos › ⚙️ Valores)"
        return r
    r['sobra'] = r['teto'] - fixo
    r['sugeridos'] = int((r['sobra'] / diaria).to_integral_value(rounding=ROUND_FLOOR)) if r['sobra'] > 0 else 0
    return r


def sugestoes(datas, hoje=None):
    """As sugestões dos dias pedidos (os que têm previsão do clima)."""
    hoje = hoje or date.today()
    datas = sorted(datas)
    if not datas:
        return []
    garantir_tabelas()
    climas = clima.do_periodo(datas[0], datas[-1])
    if not any(climas.get(d) and climas[d].get('max') is not None for d in datas):
        return []
    hist = _historico_valido(dias(hoje - timedelta(days=DIAS_HISTORICO_AVISO), hoje), hoje)
    feriados = database._feriados_periodo(min(hoje, datas[0]), datas[-1])
    try:
        cfg_pag = database.buscar_config_pagamento_freelancer()
    except Exception as e:
        logger.warning(f"Sugestão: valores das diárias indisponíveis (usando o padrão): {e}")
        cfg_pag = dict(database.CONFIG_PAGAMENTO_PADRAO)
    folhas, pct, escalados = folhas_fixas(), super_meta(), _escalados(datas[0], datas[-1])
    return [s_ for s_ in (sugestao_freelas(d, hist, feriados, folhas, cfg_pag, pct, climas, escalados) for d in datas) if s_]


def _rotulo_dia(d, hoje):
    nomes = ['Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo']
    return ('Amanhã' if d == hoje + timedelta(days=1) else nomes[d.weekday()]) + f" ({DIAS_SEMANA[d.weekday()]} {d:%d/%m})"


def _bloco_sugestao(r, hoje):
    import html
    c, linhas = r['clima'], []
    linhas.append(f"<b>{_rotulo_dia(r['data'], hoje)}</b>" + (f" 🎉 {html.escape(r['feriado'])}" if r['feriado'] else ''))
    linhas.append(f"🌡️ {clima.texto(c)}")
    sel = r['parecidos']
    tipo = 'fins de semana/feriados' if r['tipo'] != 'semana' else 'dias de semana'
    tempo = 'com chuva à tarde' if clima.chuvoso(c) else 'sem chuva'
    if r['faturamento'] is not None:
        linhas.append(f"📊 Em {len(sel)} {tipo} parecidos ({_grau(c['max'])}° ± {_n(PARECIDO_GRAUS)}°, {tempo}) o faturamento "
                      f"foi em média <b>{_reais_redondo(r['faturamento'])}</b>:")
        for x in sel[:EXEMPLOS_PARECIDOS]:
            linhas.append(f"   • {DIAS_SEMANA[x['data'].weekday()]} {x['data']:%d/%m} · {_grau(x['clima']['max'])}° · "
                          f"{_reais_redondo(x['faturamento'])} · {x['freelas']} freela(s)")
    if r['queda_chuva'] is not None and r['queda_chuva'] > 0:
        linhas.append(f"🌧️ Com chuva à tarde você vendeu <b>{_n(r['queda_chuva'])}% menos</b>: reduza os freelancers.")
    elif clima.chuvoso(c) and r['queda_chuva'] is not None:     # [AUDITORIA] antes dizia "costuma cair" mesmo assim
        linhas.append("🌧️ Chuva à tarde prevista, mas nos seus dias de chuva a venda não caiu.")
    elif clima.chuvoso(c):
        linhas.append("🌧️ Chuva à tarde prevista: o movimento costuma cair; chame só o necessário.")
    elif c['max'] >= CALOR_FORTE:
        linhas.append(f"🔥 <b>{_grau(c['max'])}°</b>: dia de muito movimento"
                      + (f" (~{_reais_redondo(r['faturamento'])} nos dias parecidos)" if r['faturamento'] is not None else '')
                      + ". Prepare a equipe: reposição, gelo, caixas e limpeza.")
    if r['sugeridos'] is None:
        linhas.append(f"👉 Sem sugestão de número: {r['motivo']}. Na escala: {r['escala']} freela(s).")
        return linhas
    pct = _n(r['super_meta'])
    linhas.append(f"🧮 {pct}% de {_reais(r['faturamento'])} = {_reais(r['teto'])} − fixos do dia {_reais(r['fixo'])}"
                  + (f" (folha de {nome_mes(*r['fixo_estimado'])})" if r['fixo_estimado'] else '')
                  + f" = {_reais(r['sobra'])} ÷ diária longa ({r['rotulo_diaria']}) {_reais(r['diaria'])}")
    if r['sugeridos'] == 0:
        motivo = (f"só os fixos já passam dos {pct}%" if r['sobra'] <= 0       # [AUDITORIA] antes: sempre esta frase
                  else f"sobram só {_reais(r['sobra'])}, menos que uma diária")
        linhas.append(f"👉 <b>Sugestão: nenhum freelancer</b> — {motivo}. Na escala: {r['escala']}.")
        return linhas
    diff = r['sugeridos'] - r['escala']
    comp = ('✅ a escala já está assim' if diff == 0 else f"dá para chamar mais {diff}" if diff > 0
            else f"⚠️ {-diff} a mais do que os {pct}% comportam")
    linhas.append(f"👉 <b>Sugestão: {r['sugeridos']} freelancer(s)</b> · na escala: {r['escala']} → {comp}")
    return linhas


def texto_sugestao(datas, hoje=None, lista=None):
    """[SUGESTÃO AMANHÃ] Mensagem (HTML) com a sugestão de cada dia (sexta: sábado e domingo juntos). '' sem previsão."""
    hoje = hoje or date.today()
    lista = sugestoes(datas, hoje) if lista is None else lista
    if not lista:
        return ''
    titulo = "🔮 <b>Sugestão para o fim de semana</b>" if len(lista) > 1 else "🔮 <b>Sugestão para amanhã</b>" \
        if lista[0]['data'] == hoje + timedelta(days=1) else "🔮 <b>Sugestão de freelancers</b>"
    linhas = [f"{titulo} · {clima.CIDADE}"]
    for r in lista:
        linhas += [''] + _bloco_sugestao(r, hoje)
    linhas += ['', f"<i>Super meta da folha: {_n(lista[0]['super_meta'])}% (muda em 📊 Folha › ⚙️). "
                   "Dias atípicos ficam de fora das médias.</i>"]
    return "\n".join(linhas)


# ------------------------------------------------------------------------------
# [RESULTADO DA SUGESTÃO] a sugestão das 14h × o faturamento lançado depois
# ------------------------------------------------------------------------------
DIAS_RESULTADO = 7     # sugestão cujo faturamento não foi lançado em 7 dias: não cobra mais


def _q(v, casas='0.01'):
    return Decimal(v).quantize(Decimal(casas), rounding=ROUND_HALF_UP) if v is not None else None


def guardar_sugestoes(lista, agora=None):
    """Guarda a "foto" da sugestão que FOI ENVIADA (média prevista, sugeridos, clima previsto) para comparar depois."""
    agora = agora or datetime.now()
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        for r in lista:
            c = r['clima']
            cur.execute("DELETE FROM SugestoesFreelas WHERE Data = ?", str(r['data']))
            cur.execute("INSERT INTO SugestoesFreelas (Data, FaturamentoMedio, Parecidos, SuperMeta, Fixo, Diaria, Sugeridos, "
                        "Escalados, ClimaMax, Chuva, ClimaTexto, EnviadaEm, ResultadoEm) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                        str(r['data']), _q(r['faturamento']), len(r['parecidos']), _q(r['super_meta']), _q(r['fixo']),
                        _q(r['diaria']), r['sugeridos'], r['escala'], _q(c['max'], '0.1'), 1 if clima.chuvoso(c) else 0,
                        clima.texto(c)[:200], agora.replace(microsecond=0))
        conn.commit()
    finally:
        conn.close()


def _sugestoes_guardadas(cur, ini, fim, so_pendentes=False):
    cur.execute("SELECT Data, FaturamentoMedio, Parecidos, SuperMeta, Fixo, Diaria, Sugeridos, Escalados, ClimaMax, Chuva, "
                "ClimaTexto, ResultadoEm FROM SugestoesFreelas WHERE Data >= ? AND Data <= ? AND FaturamentoMedio IS NOT NULL"
                + (" AND ResultadoEm IS NULL" if so_pendentes else ''), str(ini), str(fim))
    return {database._como_data(r[0]): {
        'faturamento': _d(r[1]), 'parecidos': r[2], 'super_meta': _d(r[3]), 'fixo': _d(r[4]), 'diaria': _d(r[5]),
        'sugeridos': r[6], 'escalados': r[7], 'max': _d(r[8]), 'chuva': bool(r[9]), 'clima_texto': r[10] or '',
        'resultado_em': r[11]} for r in cur.fetchall()}


def resultados_pendentes(agora=None, janela=DIAS_RESULTADO):
    """
    Dias com sugestão enviada e ainda sem resultado cujo faturamento JÁ foi lançado (em qualquer lugar: Gestão,
    Gamificação ou /lancar). O de hoje só depois das 21h (o dia já fechou), como o resumo da folha.
    """
    agora = agora or datetime.now()
    hoje = agora.date()
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        sug = _sugestoes_guardadas(cur, hoje - timedelta(days=janela), hoje, so_pendentes=True)
        fat = _faturamento(cur, min(sug), max(sug)) if sug else {}
    finally:
        conn.close()
    return sorted(d for d in sug if d in fat and (d < hoje or agora.hour >= HORA_RESUMO_HOJE))


def marcar_resultado(datas, agora=None):
    """Resultado avisado (ou o aviso está desligado): não manda de novo."""
    agora = agora or datetime.now()
    conn = _conexao()
    try:
        cur = conn.cursor()
        for d in datas:
            cur.execute("UPDATE SugestoesFreelas SET ResultadoEm = ? WHERE Data = ?", agora.replace(microsecond=0), str(d))
        conn.commit()
    finally:
        conn.close()


def resultados(datas):
    """A sugestão guardada de cada dia × o que aconteceu (faturamento lançado, freelancers, folha e clima medido)."""
    datas = sorted(datas)
    if not datas:
        return []
    garantir_tabelas()
    conn = _conexao()
    try:
        sug = _sugestoes_guardadas(conn.cursor(), datas[0], datas[-1])
    finally:
        conn.close()
    reais = {x['data']: x for x in dias(datas[0], datas[-1])}
    lista = []
    for d in datas:
        s, x = sug.get(d), reais.get(d)
        if not s or not x or x['faturamento'] is None:
            continue
        real, media = x['faturamento'], s['faturamento']
        fixo = x['fixo'] if x['fixo'] is not None else s['fixo']
        cabiam = None
        if fixo is not None and s['diaria'] and s['diaria'] > 0:
            sobra = real * s['super_meta'] / 100 - fixo
            cabiam = int((sobra / s['diaria']).to_integral_value(rounding=ROUND_FLOOR)) if sobra > 0 else 0
        c = x['clima']
        medido = bool(c) and not c.get('previsao') and c.get('max') is not None
        mudou = medido and (clima.chuvoso(c) != s['chuva'] or abs(c['max'] - (s['max'] or c['max'])) > PARECIDO_GRAUS)
        lista.append({'data': d, 'sugestao': s, 'dia': x, 'faturamento': real, 'media': media, 'superou': real >= media,
                      'diferenca': real - media, 'diferenca_pct': _pct(real - media, media), 'cabiam': cabiam,
                      'clima_medido': medido, 'clima_mudou': mudou,
                      'folha_ok': None if x['pct'] is None else x['pct'] <= s['super_meta']})
    return lista


def resultados_recentes(hoje=None, janela=DIAS_RESULTADO):
    """[AVISOS DE AGORA] Dias (dos últimos 7) com sugestão guardada e faturamento lançado, avisados ou não."""
    hoje = hoje or date.today()
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        sug = _sugestoes_guardadas(cur, hoje - timedelta(days=janela), hoje)
        fat = _faturamento(cur, min(sug), max(sug)) if sug else {}
    finally:
        conn.close()
    return sorted(d for d in sug if d in fat)


def ultimo_dia_lancado(hoje=None, janela=60):
    """[AVISOS DE AGORA] O dia mais recente com faturamento lançado (dos últimos 60), ou None."""
    hoje = hoje or date.today()
    conn = _conexao()
    try:
        fat = _faturamento(conn.cursor(), hoje - timedelta(days=janela), hoje)
    finally:
        conn.close()
    return max(fat) if fat else None


def _placar(ultimo):
    """(superaram, total) das sugestões do mês até 'ultimo' com faturamento lançado."""
    ini = date(ultimo.year, ultimo.month, 1)
    conn = _conexao()
    try:
        cur = conn.cursor()
        sug = _sugestoes_guardadas(cur, ini, ultimo)
        fat = _faturamento(cur, ini, ultimo)
    finally:
        conn.close()
    feitos = [d for d in sug if d in fat]
    return sum(1 for d in feitos if fat[d] >= sug[d]['faturamento']), len(feitos)


def _bloco_resultado(r):
    import html
    s, x, linhas = r['sugestao'], r['dia'], []
    pct = _n(s['super_meta'])
    linhas.append(f"💰 Faturamento: <b>{_reais(r['faturamento'])}</b> · média dos {s['parecidos']} dias parecidos: "
                  f"{_reais_redondo(r['media'])}")
    dif = f"{_reais_redondo(abs(r['diferenca']))} ({_n(abs(r['diferenca_pct']))}%)"
    if r['superou']:
        linhas.append(f"✅ <b>Superou a média!</b> {dif} a mais")
    else:
        linhas.append(f"⚠️ <b>Atenção: faturamento abaixo da média!</b> {dif} a menos")
    if r['clima_medido']:
        linhas.append(f"🌡️ {clima.texto(x['clima'])}"
                      + (f" · <b>previsto era</b> {html.escape(s['clima_texto'])}" if r['clima_mudou'] else ' (como previsto)'))
    else:
        linhas.append(f"🌡️ Previsto: {html.escape(s['clima_texto'])}")
    fr = f"👥 Freelancers: sugestão {s['sugeridos'] if s['sugeridos'] is not None else '—'} · trabalharam {x['freelas']}"
    if r['cabiam'] is not None:
        fr += f" · com o faturamento real cabiam {r['cabiam']}"
    linhas.append(fr)
    if r['folha_ok'] is not None:
        linhas.append(f"🧾 Folha do dia: <b>{_pct_txt(x['pct'])}</b> "
                      + (f"✅ dentro da super meta ({pct}%)" if r['folha_ok'] else f"⚠️ passou da super meta ({pct}%)"))
    a_mais = x['freelas'] - r['cabiam'] if r['cabiam'] is not None else 0
    if r['folha_ok'] is False:
        if a_mais > 0:
            motivo = f"{a_mais} freelancer(s) além do que cabia"
        elif not x['freelas']:
            motivo = "só os fixos já passaram dela"
        else:
            motivo = "os freelancers custaram mais do que a diária longa (horas a mais)"
    if r['superou'] and r['folha_ok'] is not False:
        concl = "A sugestão deu certo: vendeu acima da média" + (" e a folha ficou dentro da super meta. 👏" if r['folha_ok'] else ". 👏")
    elif r['superou']:
        concl = f"Vendeu acima da média, mas a folha passou da super meta: {motivo}."
    elif r['folha_ok'] is False:
        concl = f"Vendeu abaixo da média e a folha passou da super meta: {motivo}." \
            + (" Em dias assim, chame menos freelancers." if a_mais > 0 else '')
    else:
        concl = "Vendeu abaixo da média" + (", mas a folha ficou dentro da super meta." if r['folha_ok'] else ".")
    if r['clima_mudou']:
        concl += " O clima não foi o previsto, o que ajuda a explicar a diferença."
    linhas.append(f"👉 {concl}")
    if x.get('atipico'):
        linhas.append(f"📌 Dia marcado como atípico: {html.escape(x['atipico'])} (fica fora das médias)")
    return linhas


def texto_resultado(datas, hoje=None):
    """[RESULTADO DA SUGESTÃO] Mensagem (HTML): superou a média ou atenção, abaixo da média. '' sem nada para comparar."""
    lista = resultados(datas)
    if not lista:
        return ''
    if len(lista) == 1:
        d = lista[0]['data']
        linhas = [f"🎯 <b>Resultado da sugestão</b> · {DIAS_SEMANA[d.weekday()]} {d:%d/%m}"] + _bloco_resultado(lista[0])
    else:
        linhas = ["🎯 <b>Resultado das sugestões</b>"]
        for r in lista:
            linhas += ['', f"<b>{DIAS_SEMANA[r['data'].weekday()]} {r['data']:%d/%m}</b>"] + _bloco_resultado(r)
    try:
        bons, total = _placar(lista[-1]['data'])
        if total >= 2:
            linhas += ['', f"📈 Em {NOMES_MES[lista[-1]['data'].month - 1]}: {bons} de {total} dias com sugestão superaram a média."]
    except Exception as e:
        logger.warning(f"Resultado da sugestão: placar do mês indisponível: {e}")
    return "\n".join(linhas)


def dias_sem_faturamento(hoje=None, janela=7):
    """Dias (dos últimos 7, até ontem) sem faturamento lançado — sem contar os marcados como atípicos."""
    hoje = hoje or date.today()
    primeiro = primeiro_faturamento()
    if not primeiro:
        return []
    ini = max(primeiro, hoje - timedelta(days=janela))
    fim = hoje - timedelta(days=1)
    if ini > fim:
        return []
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        fat = _faturamento(cur, ini, fim)
        atip = _atipicos(cur, ini, fim)
    finally:
        conn.close()
    return [ini + timedelta(days=n) for n in range((fim - ini).days + 1)
            if ini + timedelta(days=n) not in fat and ini + timedelta(days=n) not in atip]


def texto_lembrete(faltam, hoje=None):
    hoje = hoje or date.today()
    if not faltam:
        return ''
    nomes = [("ontem" if d == hoje - timedelta(days=1) else DIAS_SEMANA[d.weekday()]) + f" {d:%d/%m}" for d in faltam]
    return ("⏰ <b>Faturamento não lançado</b>: " + ", ".join(nomes) + "\n"
            + ("Lance na Gestão › 📊 Folha (💰 Lançar faturamento), na Gamificação, ou no grupo com /lancar (só o de hoje).\n"
               if database.gamificacao_ativa() else "Lance na Gestão › 📊 Folha (💰 Lançar faturamento).\n")
            + "Loja fechada nesse dia? Marque como 📌 dia atípico na tabela do dia a dia e o lembrete para.")


def fechamento_pendente(hoje=None, ultimo_enviado=None):
    """(ano, mês) do mês anterior se o fechamento ainda não foi: do dia 1 ao 5 (espera os faturamentos atrasados)."""
    hoje = hoje or date.today()
    ant = date(hoje.year, hoje.month, 1) - timedelta(days=1)
    chave = f"{ant.year}-{ant.month:02d}"
    if ultimo_enviado == chave or hoje.day > DIAS_ESPERA_FECHAMENTO + 2:
        return None
    lista = dias(date(ant.year, ant.month, 1), ant)
    if not any(x['faturamento'] is not None for x in lista):
        return None
    faltam = [x for x in lista if x['faturamento'] is None and not x.get('atipico')]
    if faltam and hoje.day < DIAS_ESPERA_FECHAMENTO:
        return None
    return ant.year, ant.month


def fechamento(ano, mes):
    """Números do mês inteiro (para o Telegram do dia 1)."""
    ini = date(ano, mes, 1)
    fim = date(ano, mes, calendar.monthrange(ano, mes)[1])
    ini_ant = (ini - timedelta(days=1)).replace(day=1)
    lista = dias(ini_ant, fim)
    do_mes = [x for x in lista if x['data'] >= ini]
    ant = [x for x in lista if x['data'] < ini]
    a = acumulado(do_mes, fim + timedelta(days=1))
    a_ant = acumulado(ant, ini)
    validos = [x for x in do_mes if x['faturamento'] and not x.get('atipico')]
    com_clima = [x for x in do_mes if x['clima'] and x['clima'].get('max') is not None and not x['clima']['previsao']]
    return {'ano': ano, 'mes': mes, 'acumulado': a, 'anterior': a_ant, 'nome_ant': nome_mes(ini_ant.year, ini_ant.month),
            'melhor': max(validos, key=lambda x: x['faturamento']) if validos else None,
            'pior': min(validos, key=lambda x: x['faturamento']) if validos else None,
            'diarias': sum(x['freelas'] for x in do_mes),
            'max_media': _media([x['clima']['max'] for x in com_clima]),
            'dias_chuva': sum(1 for x in com_clima if clima.chuvoso(x['clima'])),
            'atipicos': [x for x in do_mes if x.get('atipico')]}


def texto_fechamento(f, hoje=None):
    hoje = hoje or date.today()
    meses = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro',
             'novembro', 'dezembro']
    a, ant, meta_pct = f['acumulado'], f['anterior'], meta()
    if not a:
        return ''
    linhas = [f"📅 <b>Fechamento de {meses[f['mes'] - 1]}/{f['ano']}</b> · Folha × Faturamento"]
    var = _pct(a['faturamento'] - ant['faturamento'], ant['faturamento']) if ant and ant['faturamento'] else None
    linhas.append(f"💰 Faturamento: <b>{_reais(a['faturamento'])}</b>"
                  + (f" ({'+' if var > 0 else ''}{_n(var)}% × {f['nome_ant']})" if var is not None else ''))
    if a['fixo'] is not None:
        linhas.append(f"🧾 Fixos {_reais(a['fixo'])}" + (f" (folha de {nome_mes(*a['estimado'])})" if a['estimado'] else '')
                      + f" · 🧑‍🍳 Freelancers {_reais(a['freela'])} ({f['diarias']} diária(s))")
        linhas.append(f"➡️ Folha do mês: {_linha_pct(a['pct'], meta_pct)} (meta {_n(meta_pct)}%)"
                      + (f" · {f['nome_ant']}: {_pct_txt(ant['pct'])}" if ant and ant['pct'] is not None else ''))
    else:
        linhas.append(f"🧑‍🍳 Freelancers {_reais(a['freela'])} ({f['diarias']} diária(s)) · informe a folha fixa para ver a %")
    for rotulo, x in (('🏆 Melhor dia', f['melhor']), ('📉 Pior dia', f['pior'])):
        if x:
            linhas.append(f"{rotulo}: {DIAS_SEMANA[x['data'].weekday()]} {x['data']:%d/%m} · {_reais(x['faturamento'])}"
                          + (f" · {clima.texto(x['clima'])}" if x['clima'] else ''))
    if f['max_media'] is not None:
        linhas.append(f"🌡️ Máxima média {_n(f['max_media'].quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))}° · "
                      f"{f['dias_chuva']} dia(s) de chuva à tarde")
    if a['faltam_lancar']:
        linhas.append(f"⚠️ Sem faturamento lançado: {', '.join(f'{d:%d/%m}' for d in a['faltam_lancar'][:8])}"
                      + ('…' if len(a['faltam_lancar']) > 8 else '') + " (a % fica maior que a real)")
    if f['atipicos']:
        linhas.append("📌 Atípicos (fora das médias): " + ", ".join(f"{x['data']:%d/%m} {x['atipico']}" for x in f['atipicos'][:5]))
    if (hoje.year, hoje.month) not in folhas_fixas():
        linhas.append(f"ℹ️ Informe a folha fixa de {meses[hoje.month - 1]} na Gestão › 📊 Folha (⚙️ Folha fixa e meta).")
    return "\n".join(linhas)


# ------------------------------------------------------------------------------
# Tela (Gestão › Folha × Faturamento)
# ------------------------------------------------------------------------------
def painel(mes=None, periodo='90', hoje=None, http=None):
    hoje = hoje or date.today()
    garantir_tabelas()
    ano, m = _mes(mes) if mes else (hoje.year, hoje.month)
    if periodo not in PERIODOS:
        periodo = '90'
    primeiro = primeiro_faturamento()
    erro_clima = clima.garantir_recente(desde=primeiro, http=http, hoje=hoje)
    ini_mes = date(ano, m, 1)
    fim_mes = min(date(ano, m, calendar.monthrange(ano, m)[1]), hoje)
    n = PERIODOS[periodo]
    ini_hist = (hoje - timedelta(days=n)) if n else (primeiro or hoje - timedelta(days=365))
    folhas = folhas_fixas()
    ini_ant = (ini_mes - timedelta(days=1)).replace(day=1)
    ini = min(ini_ant, ini_hist)
    fim = max(fim_mes, hoje)
    lista = dias(ini, fim, folhas) if ini <= fim else []
    do_mes = [x for x in lista if ini_mes <= x['data'] <= fim_mes]
    hist = [x for x in lista if x['data'] >= ini_hist]
    # mês anterior no MESMO período (dia 1 até o mesmo dia) para comparar
    a_mes = acumulado(do_mes, hoje)
    anterior = None
    if a_mes:
        ult_dia = min(a_mes['ate'].day, calendar.monthrange(ini_ant.year, ini_ant.month)[1])
        a_ant = acumulado([x for x in lista if ini_ant <= x['data'] <= ini_ant.replace(day=ult_dia)], hoje)
        if a_ant:
            anterior = {'nome': nome_mes(ini_ant.year, ini_ant.month), 'ate': a_ant['ate'].isoformat(),
                        'faturamento': _num(a_ant['faturamento']), 'pct': _num(a_ant['pct'], 1),
                        'var': _num(_pct(a_mes['faturamento'] - a_ant['faturamento'], a_ant['faturamento']), 1)}
    comp = comparativos(do_mes)
    meses = []
    if primeiro:
        a, mm = primeiro.year, primeiro.month
        while (a, mm) <= (hoje.year, hoje.month):
            meses.append(f"{a}-{mm:02d}")
            a, mm = (a + 1, 1) if mm == 12 else (a, mm + 1)
    if f"{hoje.year}-{hoje.month:02d}" not in meses:
        meses.append(f"{hoje.year}-{hoje.month:02d}")
    lista_folhas = []
    a, mm = hoje.year, hoje.month
    for _ in range(12):
        lista_folhas.append({'mes': f"{a}-{mm:02d}", 'nome': nome_mes(a, mm), 'valor': _num(folhas.get((a, mm)))})
        a, mm = (a - 1, 12) if mm == 1 else (a, mm - 1)
    return {'mes': f"{ano}-{m:02d}", 'nome_mes': nome_mes(ano, m), 'meses': meses[-24:], 'periodo': periodo,
            'meta': _num(meta(), 1), 'super_meta': _num(super_meta(), 1), 'cidade': clima.CIDADE, 'erro_clima': erro_clima,
            'dias': [dict(_dia_json(x), comparar=comp.get(x['data'])) for x in reversed(do_mes)],
            'acumulado': _acumulado_json(a_mes), 'anterior': anterior, 'motivos_atipico': MOTIVOS_ATIPICO,
            'faixas': faixas(hist, hoje), 'proximos': proximos(lista, hoje),
            'folhas': lista_folhas, 'tem_folha': bool(folhas),
            'folha_do_mes': _num(folhas.get((ano, m))), 'meta_faturamento': _meta_faturamento_seguro(hoje)}


def _meta_faturamento_seguro(hoje):
    """[META DO MÊS] erro ao ler as metas não derruba a tela da Folha (o ⚙️ avisa)."""
    try:
        return meta_faturamento_hoje(hoje)
    except Exception as e:
        logger.warning(f"Folha × Faturamento: não consegui ler a meta do mês para o ⚙️: {e}")
        return None


def resumo(hoje=None, http=None):
    """Para o card do app: último dia com faturamento lançado + mês até ele + previsão de hoje/amanhã."""
    hoje = hoje or date.today()
    garantir_tabelas()
    erro_clima = clima.garantir_recente(http=http, hoje=hoje)
    ini = date(hoje.year, hoje.month, 1) - timedelta(days=31)
    lista = dias(min(ini, hoje - timedelta(days=90)), hoje)
    lancados = [x for x in lista if x['faturamento'] is not None]
    ultimo = lancados[-1] if lancados else None
    do_mes = [x for x in lista if ultimo and x['data'].year == ultimo['data'].year and x['data'].month == ultimo['data'].month]
    prox = proximos(lista, hoje)
    return {'meta': _num(meta(), 1), 'dia': _dia_json(ultimo) if ultimo else None,
            'acumulado': _acumulado_json(acumulado(do_mes, hoje)) if ultimo else None,
            'hoje': prox[0] if prox and prox[0]['data'] == hoje.isoformat() else None,
            'amanha': next((p for p in prox if p['data'] == (hoje + timedelta(days=1)).isoformat()), None),
            'erro_clima': erro_clima}


# ------------------------------------------------------------------------------
# Telegram: o resumo chega quando o faturamento do dia é lançado
# ------------------------------------------------------------------------------
def dias_para_avisar(enviados, agora=None, janela=7):
    """Dias (dos últimos 7) com faturamento lançado e ainda sem resumo. O de hoje só depois das 21h."""
    agora = agora or datetime.now()
    hoje = agora.date()
    garantir_tabelas()
    conn = _conexao()
    try:
        fat = _faturamento(conn.cursor(), hoje - timedelta(days=janela), hoje)
    finally:
        conn.close()
    enviados = set(enviados or [])
    return sorted(d for d in fat if d.isoformat() not in enviados and (d < hoje or agora.hour >= HORA_RESUMO_HOJE))


def _linha_pct(p, meta_pct):
    if p is None:
        return '—'
    return f"<b>{_pct_txt(p)}</b> {'✅' if p <= meta_pct else '⚠️'}"


def texto_telegram(datas, agora=None):
    """
    Mensagem (HTML) com o dia mais recente em detalhe e os outros em uma linha cada. No fim, a previsão
    do próximo dia de trabalho: amanhã (se já é noite) ou hoje (resumo de ontem que chegou de manhã).
    """
    import html
    agora = agora if isinstance(agora, datetime) else datetime.combine(agora or date.today(), datetime.now().time())
    hoje = agora.date()
    datas = sorted(datas)
    if not datas:
        return ''
    ultimo = datas[-1]
    ini = min(datas[0], date(ultimo.year, ultimo.month, 1))
    folhas = folhas_fixas()
    lista = dias(min(ini, hoje - timedelta(days=90)), max(ultimo, hoje), folhas)
    por_data = {x['data']: x for x in lista}
    meta_pct = meta()
    x = por_data[ultimo]
    a = acumulado([y for y in lista if y['data'].year == ultimo.year and y['data'].month == ultimo.month and y['data'] <= ultimo], hoje)
    linhas = [f"📊 <b>Folha × Faturamento</b> · {DIAS_SEMANA[ultimo.weekday()]} {ultimo:%d/%m}"
              + (f" ({html.escape(x['feriado'])})" if x['feriado'] else '')]
    if x['clima']:
        linhas.append(f"🌡️ {clima.texto(x['clima'])}")
    linhas.append(f"💰 Faturamento: <b>{_reais(x['faturamento'])}</b>")
    horas = x['horas_fixos'] + x['horas_freelas']
    linhas.append(f"👥 {x['fixos']} fixo(s) + {x['freelas']} freelancer(s)" + (f" · {R.fmt_horas(horas=horas)} trabalhadas" if horas else ''))
    if x['fixo'] is not None:
        linhas.append(f"🧾 Fixos {_reais(x['fixo'])} · Freelancers {_reais(x['freela'])}")
        linhas.append(f"➡️ Folha do dia: {_linha_pct(x['pct'], meta_pct)} (meta {_n(meta_pct)}%)")
    else:
        linhas.append(f"🧾 Freelancers {_reais(x['freela'])} ({_pct_txt(_pct(x['freela'], x['faturamento']))} do faturamento)")
        linhas.append("ℹ️ Informe a folha fixa do mês na Gestão › Folha × Faturamento para ver a % da folha.")
    if a and a['pct'] is not None:
        linhas.append(f"📅 Mês até {ultimo:%d/%m}: {_linha_pct(a['pct'], meta_pct)}"
                      + (f" (folha de {nome_mes(*a['estimado'])})" if a['estimado'] else ''))
    if a and a['faltam_lancar']:
        faltam = ', '.join(f"{d:%d/%m}" for d in a['faltam_lancar'][:6]) + ('…' if len(a['faltam_lancar']) > 6 else '')
        linhas.append(f"⚠️ Falta lançar o faturamento de: {faltam}")
    comp = comparativos([x]).get(ultimo) or {}
    if comp.get('semana', {}).get('faturamento') is not None or comp.get('ano', {}).get('faturamento') is not None:
        linhas.append("↔️ " + _linha_comparacao('Semana passada', comp.get('semana')))
        if comp.get('ano', {}).get('faturamento') is not None:
            linhas.append("↔️ " + _linha_comparacao('Ano passado', comp.get('ano')))
    if x.get('atipico'):
        linhas.append(f"📌 Dia atípico: {html.escape(x['atipico'])} (fora das médias)")
    outros = [por_data[d] for d in datas[:-1] if d in por_data]
    if outros:
        linhas.append("Também lançados: " + " · ".join(
            f"{DIAS_SEMANA[y['data'].weekday()]} {y['data']:%d/%m} {_reais(y['faturamento'])}"
            + (f" ({_pct_txt(y['pct'])})" if y['pct'] is not None else '') for y in outros))
    alvo, rotulo = (hoje + timedelta(days=1), 'Amanhã') if agora.hour >= HORA_RESUMO_HOJE else (hoje, 'Hoje')
    prox = next((p for p in proximos(lista, hoje) if p['data'] == alvo.isoformat()), None)
    if prox and prox['clima']:
        p = prox['parecidos'] or {}
        linhas.append(f"🔮 {rotulo} ({prox['dia']}): {prox['clima']['texto']}"
                      + (f" · em dias parecidos: ~{_reais_redondo(p['faturamento'])} e "
                         f"{_n(Decimal(str(p['freelas'])))} freelancer(s)" if p.get('faturamento') else ''))
    return "\n".join(linhas)
