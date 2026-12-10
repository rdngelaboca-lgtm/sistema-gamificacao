# ==============================================================================
# == escala_regras.py  -  Regras da escala da loja (usadas pelo PC E pela Web) ==
# ==============================================================================
# Antes estas regras ficavam dentro do escala_loja_main.py (programa do PC). Com a
# migração para a Web (Gestão › Escala) elas vieram para cá, para as DUAS versões
# conferirem exatamente igual: conflitos, folga, jornada, intervalo, cores do mapa,
# gráfico do fluxo, mensagens do WhatsApp e o texto do valor do freelancer.
# Nada aqui usa a tela; só as funções marcadas "(banco)" usam o banco de dados.
# ==============================================================================
import re
import logging
from datetime import datetime, date, timedelta, time as dt_time
from decimal import Decimal, InvalidOperation

logger = logging.getLogger(__name__)

# [DEPURAÇÃO] Padrão de horário aceito nos campos (00:00 até 23:59)
PADRAO_HORA = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')


def hora_ou_none(texto):
    """
    Devolve 'HH:MM' válido ou None se o campo estiver vazio.
    Lança ValueError se o texto estiver preenchido com formato errado.

    [DEPURAÇÃO] Antes o texto vazio '' ia direto para o banco. No SQL Server,
    '' convertido para TIME vira 00:00 (MEIA-NOITE): um intervalo apagado virava
    "intervalo de 00:00 às 00:00" e bagunçava o gráfico e as mensagens.
    """
    texto = (texto or "").strip()
    if not texto:
        return None
    if not PADRAO_HORA.match(texto):
        raise ValueError(texto)
    return texto


def normalizar_folga(valor):
    """Converte o dia de folga (1=Dom..7=Sáb) para número. None/0/texto inválido = sem folga."""
    try:
        valor = int(valor)
    except (TypeError, ValueError):
        return None
    return valor if valor > 0 else None  # 0 = "sem folga definida"


def folga_do_funcionario(func):
    """
    [DEPURAÇÃO] O código procurava o campo 'DiaFolga', mas a coluna do banco se chama
    'DiaDeFolga'. Resultado: o aviso "[FOLGA]" no mapa NUNCA aparecia. Esta função
    lê o nome certo (e aceita o antigo, por segurança).
    """
    valor = getattr(func, 'DiaDeFolga', None)
    if valor is None:
        valor = getattr(func, 'DiaFolga', None)
    return normalizar_folga(valor)


def formatar_hora_curta(v):
    """HH:MM a partir de time/datetime/texto; '' se vazio."""
    if not v:
        return ""
    return v.strftime('%H:%M') if hasattr(v, 'strftime') else str(v)[:5]


# ------------------------------------------------------------------------------
# [AUDITORIA ESCALA] Regras do dia (conflitos, folga, jornada, intervalo)
# Funções "puras" (não usam a tela nem o banco): dá para testar sozinhas.
# ------------------------------------------------------------------------------
SETOR_TODOS = "Todos os setores"
LIMITE_JORNADA_DIA_MIN = 10 * 60      # CLT: 8h normais + no máximo 2h extras por dia
TURNO_EXIGE_INTERVALO_MIN = 6 * 60    # CLT art. 71: acima de 6h precisa de intervalo


def minutos_do_horario(v):
    """time / datetime / timedelta / 'HH:MM[:SS[.fração]]' -> minutos desde 00:00 (ou None)."""
    if v is None or v == "":
        return None
    if isinstance(v, timedelta):
        return int(v.total_seconds() // 60) % 1440
    if hasattr(v, 'hour') and hasattr(v, 'minute'):
        return v.hour * 60 + v.minute
    m = re.match(r'^\s*(\d{1,2}):(\d{2})', str(v))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def faixa_turno(ent, sai):
    """(início, fim) em minutos; turno que vira a meia-noite ganha +24h no fim. None se faltar horário."""
    a, b = minutos_do_horario(ent), minutos_do_horario(sai)
    if a is None or b is None:
        return None
    if b <= a:
        b += 1440
    return a, b


def sobrepoe(f1, f2):
    return f1[0] < f2[1] and f2[0] < f1[1]


def hm(minutos):
    """570 -> '9h30'."""
    return fmt_horas(minutos=minutos)


def problema_intervalo(ent, sai, ini, fim):
    """Texto do problema do intervalo (fora do turno / fim antes do início) ou None se estiver certo/vazio."""
    if not ini and not fim:
        return None
    if not ini or not fim:
        return "intervalo só com início ou só com fim"
    turno = faixa_turno(ent, sai)
    if turno is None:
        return None
    a, b = minutos_do_horario(ini), minutos_do_horario(fim)
    if a is None or b is None:
        return "intervalo com horário inválido"
    # coloca o intervalo dentro da régua do turno (pode ter virado a meia-noite)
    if a < turno[0]:
        a += 1440
    if b < a:
        b += 1440
    if b == a:
        return "intervalo com início igual ao fim"
    if a < turno[0] or b > turno[1]:
        return "intervalo fora do horário do turno"
    return None


# [2ª PAUSA] cada turno pode ter um 2º intervalo (InicioIntervalo2/FimIntervalo2). Sem a coluna no banco
# (programa antigo) ou sem preencher, tudo funciona como antes, com 1 intervalo só.
def faixa_pausa(ent, sai, ini, fim):
    """(início, fim) do intervalo em minutos, na mesma régua do turno (que pode virar a meia-noite); None se vazio/inválido."""
    turno = faixa_turno(ent, sai)
    a, b = minutos_do_horario(ini), minutos_do_horario(fim)
    if turno is None or a is None or b is None:
        return None
    if a < turno[0]:
        a += 1440
    if b < a:
        b += 1440
    return (a, b) if b > a else None


def problema_segunda_pausa(ent, sai, ini, fim, ini2, fim2):
    """Problema do 2º intervalo (fora do turno, só início/fim, cruza com o 1º) ou None se estiver certo/vazio."""
    prob = problema_intervalo(ent, sai, ini2, fim2)
    if prob:
        return prob.replace('intervalo', '2º intervalo', 1)
    if ini2 and fim2 and ini and fim:
        a, b = faixa_pausa(ent, sai, ini, fim), faixa_pausa(ent, sai, ini2, fim2)
        if a and b and sobrepoe(a, b):
            return "2º intervalo cruza com o 1º intervalo"
    return None


def pausas_do_turno(turno):
    """[(início, fim)] dos intervalos preenchidos do turno (1º e 2º)."""
    saida = []
    for a, b in (('InicioIntervalo', 'FimIntervalo'), ('InicioIntervalo2', 'FimIntervalo2')):
        ini, fim = getattr(turno, a, None), getattr(turno, b, None)
        if ini and fim:
            saida.append((ini, fim))
    return saida


def minutos_trabalhados(ent, sai, pausas=()):
    """Minutos do turno sem os intervalos (cada intervalo só conta se cabe no turno)."""
    f = faixa_turno(ent, sai)
    if not f:
        return 0
    total = f[1] - f[0]
    for ini, fim in pausas:
        p = faixa_pausa(ent, sai, ini, fim)
        if p and f[0] <= p[0] and p[1] <= f[1]:
            total -= p[1] - p[0]
    return max(total, 0)


def texto_pausas(int_ini, int_fim, int2_ini=None, int2_fim=None, fmt=None):
    """'15:00 às 16:00' ou '15:00 às 16:00 e 19:00 às 19:30' ('' sem intervalo)."""
    fmt = fmt or formatar_hora_curta
    partes = [f"{fmt(a)} às {fmt(b)}" for a, b in ((int_ini, int_fim), (int2_ini, int2_fim)) if a and b]
    return ' e '.join(partes)


def chave_pessoa(turno):
    """Identifica a pessoa do turno: ('func', id) / ('free', id) / None (turno sem ninguém)."""
    if getattr(turno, 'FuncionarioID', None):
        return ('func', turno.FuncionarioID)
    if getattr(turno, 'FreelancerID', None):
        return ('free', turno.FreelancerID)
    return None


def analisar_escala_do_dia(escala, posicoes, indisponivel=None):
    """
    Confere a escala do dia e devolve a lista de alertas [(nivel, texto)], nivel = 'erro' | 'aviso' | 'info'.
      escala: {PosicaoID: [turnos]}  (como database.buscar_escala_do_dia)
      posicoes: linhas (PosicaoID, Nome, X, Y, Ativo, Setor) das posições ATIVAS do mapa
      indisponivel: função(funcionario_id) -> motivo (texto) ou None
    """
    nomes_pos = {p[0]: p[1] for p in posicoes}
    alertas = []
    por_pessoa = {}
    sem_intervalo = []
    for pos_id, turnos in escala.items():
        nome_pos = nomes_pos.get(pos_id)
        for t in turnos:
            pessoa = chave_pessoa(t)
            nome = t.NomePessoa or "?"
            ent, sai = formatar_hora_curta(t.HorarioEntrada), formatar_hora_curta(t.HorarioSaida)
            onde = f"{nome_pos or 'posição removida do mapa'} {ent}-{sai}"
            if nome_pos is None:
                alertas.append(('aviso', f"{nome} está numa posição que foi REMOVIDA do mapa ({ent}-{sai}): "
                                         "não aparece no mapa, mas vai no Telegram/WhatsApp."))
            if pessoa is None:
                alertas.append(('aviso', f"Turno SEM pessoa em {onde} (freelancer excluído?). Exclua ou escale alguém."))
                continue
            faixa = faixa_turno(t.HorarioEntrada, t.HorarioSaida)
            if faixa is None:
                alertas.append(('aviso', f"{nome} está sem horário de entrada/saída ({nome_pos or 'posição removida'})."))
                continue
            por_pessoa.setdefault(pessoa, []).append((faixa, nome, onde))
            prob = problema_intervalo(t.HorarioEntrada, t.HorarioSaida, t.InicioIntervalo, t.FimIntervalo)
            if prob:
                alertas.append(('erro', f"{nome}: {prob} ({onde}, intervalo "
                                        f"{formatar_hora_curta(t.InicioIntervalo) or '?'}-{formatar_hora_curta(t.FimIntervalo) or '?'})."))
            elif faixa[1] - faixa[0] > TURNO_EXIGE_INTERVALO_MIN and not pausas_do_turno(t):
                sem_intervalo.append(nome)
            ini2, fim2 = getattr(t, 'InicioIntervalo2', None), getattr(t, 'FimIntervalo2', None)
            prob2 = problema_segunda_pausa(t.HorarioEntrada, t.HorarioSaida, t.InicioIntervalo, t.FimIntervalo, ini2, fim2)
            if prob2 and not prob:
                alertas.append(('erro', f"{nome}: {prob2} ({onde}, 2º intervalo "
                                        f"{formatar_hora_curta(ini2) or '?'}-{formatar_hora_curta(fim2) or '?'})."))
            if pessoa[0] == 'func' and indisponivel:
                motivo = indisponivel(pessoa[1])
                if motivo:
                    motivo = str(motivo).replace('⚠️', '').strip().rstrip('!')
                    alertas.append(('erro', f"{nome} está escalado(a) mas está de FOLGA/AFASTADO(A) ({motivo}) – {onde}."))

    for pessoa, lista in por_pessoa.items():
        lista.sort()
        nome = lista[0][1]
        for i in range(len(lista)):
            for j in range(i + 1, len(lista)):
                if sobrepoe(lista[i][0], lista[j][0]):
                    alertas.append(('erro', f"{nome} está em DOIS lugares ao mesmo tempo: {lista[i][2]} e {lista[j][2]}."))
        total = sum(f[1] - f[0] for f, _, _ in lista)
        if total > LIMITE_JORNADA_DIA_MIN:
            alertas.append(('aviso', f"{nome} soma {hm(total)} no dia ({' + '.join(o for _, _, o in lista)}): "
                                     f"passa do limite de {hm(LIMITE_JORNADA_DIA_MIN)} (8h + 2h extras)."))
    if sem_intervalo:
        nomes = sorted(set(sem_intervalo))
        alertas.append(('info', f"☕ Turno com mais de 6h ainda SEM intervalo ({len(nomes)} pessoa(s)): {', '.join(nomes)}. "
                                "Ponha pelo '⏱️ Gerenciar Intervalos' ou pela 📊 Linha do tempo da Gestão (clique na barra ou "
                                "🪄 Espalhar descansos)."))
    ordem = {'erro': 0, 'aviso': 1, 'info': 2}
    alertas.sort(key=lambda a: ordem.get(a[0], 3))
    return alertas


def conflitos_ao_salvar(escala, escala_id, pessoa, ent, sai, nome_pessoa="Esta pessoa", nomes_pos=None):
    """
    Antes de salvar um turno: (erros, avisos).
      erros  = impedem salvar (pessoa em dois lugares ao mesmo tempo)
      avisos = pedem confirmação (jornada do dia acima de 10h)
    """
    nomes_pos = nomes_pos or {}
    faixa = faixa_turno(ent, sai)
    erros, avisos = [], []
    if faixa is None or pessoa is None:
        return erros, avisos
    total = faixa[1] - faixa[0]
    for pos_id, turnos in escala.items():
        for t in turnos:
            if escala_id and str(t.EscalaID) == str(escala_id):
                continue          # é o próprio turno que está sendo editado
            if chave_pessoa(t) != pessoa:
                continue
            f2 = faixa_turno(t.HorarioEntrada, t.HorarioSaida)
            if f2 is None:
                continue
            total += f2[1] - f2[0]
            if sobrepoe(faixa, f2):
                erros.append(f"{nome_pessoa} já está escalado(a) em {nomes_pos.get(pos_id, 'outra posição')} "
                             f"das {formatar_hora_curta(t.HorarioEntrada)} às {formatar_hora_curta(t.HorarioSaida)}.")
    if total > LIMITE_JORNADA_DIA_MIN:
        avisos.append(f"{nome_pessoa} vai somar {hm(total)} de trabalho neste dia "
                      f"(limite: {hm(LIMITE_JORNADA_DIA_MIN)} = 8h + 2h extras).")
    return erros, avisos


def conflito_na_posicao(escala, pos_id, escala_id, ent, sai):
    """
    [DEPURAÇÃO WEB] Outro turno da MESMA posição, no mesmo dia, que cruza o horário. A conferência
    do banco compara as horas direto e não enxergava turno que passa da meia-noite: deixava salvar
    23:00–02:00 em cima de 22:00–06:00, ou 15:00–01:00 em cima de 08:00–16:00.
    (01:00–05:00 e 22:00–06:00 do MESMO dia não se cruzam: um é de madrugada, o outro à noite.)
    Devolve o turno que atrapalha ou None.
    """
    faixa = faixa_turno(ent, sai)
    if faixa is None:
        return None
    for t in escala.get(pos_id, []):
        if escala_id and str(t.EscalaID) == str(escala_id):
            continue
        f2 = faixa_turno(t.HorarioEntrada, t.HorarioSaida)
        if f2 is not None and sobrepoe(faixa, f2):
            return t
    return None


# ------------------------------------------------------------------------------
# [MELHORIA ESCALA] Formatação de dinheiro / horas / datas
# ------------------------------------------------------------------------------
DIAS_SEMANA = ['segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira', 'sexta-feira', 'sábado', 'domingo']
DIAS_CURTOS = ['seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom']


def fmt_reais(valor):
    """1234.5 -> 'R$ 1.234,50' (e '-R$ 10,00' para negativos)."""
    try:
        v = Decimal(str(valor or 0))
    except (InvalidOperation, ValueError):
        v = Decimal('0')
    texto = f"{abs(v):,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')
    return ("-R$ " if v < 0 else "R$ ") + texto


def para_decimal_br(texto, nome_campo="valor", permitir_negativo=False):
    """'120' / '120,50' / 'R$ 1.200,50' / '-10' -> Decimal. ValueError com mensagem clara."""
    bruto = str(texto or '').replace('R$', '').replace(' ', '').strip()
    if not bruto:
        return Decimal('0')
    if ',' in bruto:
        bruto = bruto.replace('.', '').replace(',', '.')
    try:
        v = Decimal(bruto)
    except InvalidOperation:
        raise ValueError(f"'{texto}' não é um valor válido para {nome_campo} (ex: 120,00).")
    if not v.is_finite() or (v < 0 and not permitir_negativo):
        raise ValueError(f"{nome_campo} não pode ser negativo.")
    return v


def fmt_horas(horas=None, minutos=None):
    """9.5 h (ou 570 min) -> '9h30'; 8 -> '8h'."""
    if minutos is None:
        minutos = int((Decimal(str(horas or 0)) * 60).to_integral_value())
    minutos = int(minutos)
    h, m = divmod(abs(minutos), 60)
    return f"{'-' if minutos < 0 else ''}{h}h{m:02d}" if m else f"{'-' if minutos < 0 else ''}{h}h"


def fmt_data_br(d, com_dia=False):
    if not d:
        return "--"
    if isinstance(d, str):
        try:
            d = datetime.strptime(d[:10], '%Y-%m-%d').date()
        except ValueError:
            return d
    texto = d.strftime('%d/%m/%Y')
    return f"{texto} ({DIAS_CURTOS[d.weekday()]})" if com_dia else texto


def nome_tipo_dia(calc):
    """'longa de domingo' / 'curta (seg a sáb)' / 'longa de feriado'."""
    tipo = calc.get('Tipo') or ''
    dia = calc.get('Dia') or ''
    sufixo = {'Domingo': ' de domingo', 'Feriado': ' de feriado'}.get(dia, ' (seg a sáb)' if dia else '')
    return f"{tipo}{sufixo}"


def texto_calculo(calc):
    """Explica o valor de um turno numa linha (usado no painel, na correção e no recibo)."""
    if not calc:
        return ""
    if calc.get('Proporcional'):
        texto = (f"{fmt_horas(minutos=calc['Minutos'])} de {fmt_horas(minutos=calc['MinutosDiaria'])} da diária "
                 f"{nome_tipo_dia(calc)} ({fmt_reais(calc['DiariaCheia'])}) = {fmt_reais(calc['ValorDiaria'])} (proporcional)")
    else:
        texto = f"{fmt_horas(minutos=calc['Minutos'])}: diária {nome_tipo_dia(calc)} {fmt_reais(calc['ValorDiaria'])}"
        if calc.get('MinutosExtras'):
            texto += f" + {fmt_horas(minutos=calc['MinutosExtras'])} extra {fmt_reais(calc['ValorExtras'])}"
        sobra = (calc.get('MinutosExtrasBrutos') or 0) - (calc.get('MinutosExtras') or 0)
        if sobra:
            texto += f" ({sobra} min não fecham bloco de {calc['BlocoMinutos']})"
    if calc.get('Ajuste'):
        texto += f" {'+' if calc['Ajuste'] > 0 else ''}{fmt_reais(calc['Ajuste'])} ajuste"
    elif calc.get('Proporcional'):
        return texto      # [DEPURAÇÃO WEB] já termina com "= valor (proporcional)": não repete o total
    return f"{texto} = {fmt_reais(calc['Total'])}"


# ------------------------------------------------------------------------------
# [GESTÃO WEB] Partes que antes ficavam dentro da tela do PC
# ------------------------------------------------------------------------------
SETORES_MAPA = ["Varanda", "Frente Loja", "Salão", "Caixa", "Buffet", "Cozinha", "Limpeza", "Camara Fria"]

# Cores das bolinhas do mapa (as mesmas do programa do PC)
COR_VAZIO = "#ff4444"       # vermelho: ninguém escalado
COR_ESCALADO = "#00C851"    # verde
COR_FOLGA = "#FF8800"       # laranja: escalado, mas de folga/férias/afastado
COR_SEM_PESSOA = "#FFBB33"  # amarelo: turno sem pessoa (freelancer excluído?)
COR_FIXO = "#33b5e5"        # azul: vazio, mas o funcionário fixo da posição está disponível

# Tamanho em que a imagem do mapa é desenhada no PC (o fundo fica sempre assim)
MAPA_IMAGEM_LARGURA = 1180
MAPA_IMAGEM_ALTURA = 600

# Quem está numa posição destes setores recebe a diretriz de outro setor no WhatsApp
MAPA_FUNCAO_DIRETRIZ = {
    'Frente Loja': 'Atendimento',
    'Recepção': 'Atendimento',
}


def parse_horario(valor):
    """string / datetime / time / timedelta -> datetime.time (ou None)."""
    if valor is None:
        return None
    if isinstance(valor, timedelta):
        total = int(valor.total_seconds())
        return (datetime.min + timedelta(hours=total // 3600, minutes=(total % 3600) // 60)).time()
    if isinstance(valor, datetime):
        return valor.time()
    if isinstance(valor, dt_time):
        return valor
    if isinstance(valor, str):
        try:
            v = valor.strip().split('.')[0]
            fmt = "%H:%M:%S" if len(v.split(':')) == 3 else "%H:%M"
            return datetime.strptime(v, fmt).time()
        except ValueError:
            return None
    return None


def dia_semana_banco(dia):
    """date -> dia da semana no padrão do banco: 1=Dom, 2=Seg ... 7=Sáb."""
    return (dia.isoweekday() % 7) + 1


def rotulo_e_cor_posicao(nome_pos, turnos, folgas, indisponivel, dia_db, fixo=None, modo_edicao=False,
                         escalados=None):
    """
    Cor da bolinha e texto embaixo dela (o mesmo do PC).
      turnos: lista de turnos da posição (linhas do buscar_escala_do_dia)
      folgas: {FuncionarioID: dia de folga fixa (1=Dom..7=Sáb) ou None}
      indisponivel: função(funcionario_id) -> motivo (texto) ou None
      fixo: (FuncionarioID, Nome, DiaDeFolga) do funcionário fixo da posição, ou None
      escalados: FuncionarioIDs já escalados no dia (o fixo que está em OUTRA posição não fica azul)
    Devolve (cor, [linhas]); a 1ª linha é o nome da posição.
    """
    linhas = [nome_pos]
    cor = COR_VAZIO
    if turnos:
        cor = COR_ESCALADO
        for t in turnos:
            nome_p = t.NomePessoa if t.NomePessoa else "?"
            if t.FuncionarioID:
                if indisponivel(t.FuncionarioID):       # [5x2] o motivo já inclui a folga do dia (folgas.py)
                    nome_p = f"⚠️ {nome_p} [FOLGA]"
                    cor = COR_FOLGA
            h_ent = str(formatar_hora_curta(t.HorarioEntrada))[:5]
            h_sai = str(formatar_hora_curta(t.HorarioSaida))[:5]
            if not t.NomePessoa:
                cor = COR_SEM_PESSOA
            tipo_d = getattr(t, 'TipoDiaria', None) if getattr(t, 'FreelancerID', None) else None
            linhas.append(f"{nome_p} ({h_ent}-{h_sai})" + (f" [{tipo_d}]" if tipo_d in ('curta', 'longa') else ""))
    elif not modo_edicao and fixo:
        f_id, f_nome = fixo[0], fixo[1]      # fixo[2] (folga do cadastro) não é mais usado: [5x2]
        if escalados and f_id in escalados:
            # [DEPURAÇÃO WEB] o fixo já trabalha em outra posição hoje: não está "disponível" aqui
            linhas.append("(Vazio)")
        elif not indisponivel(f_id):                # [5x2] idem (antes olhava também a folga antiga do cadastro)
            linhas.append(f"{f_nome} (Fixo)")
            cor = COR_FIXO
        else:
            linhas.append("(Vazio)")
    else:
        linhas.append("(Vazio)")
    return cor, linhas


HORAS_FLUXO = list(range(7, 24))     # 07:00 às 23:00


def fluxo_por_hora(horarios, setor_filtro=SETOR_TODOS):
    """
    Pessoas trabalhando em cada hora cheia (7h..23h), sem contar quem está no intervalo.
    horarios: linhas (Entrada, Saída, InícioIntervalo, FimIntervalo, Setor[, InícioIntervalo2, FimIntervalo2]).
    """
    contagem = []
    for h in HORAS_FLUXO:
        momento = dt_time(h, 0)
        qtd = 0
        for row in horarios:
            ent, sai = parse_horario(row[0]), parse_horario(row[1])
            ini, fim = parse_horario(row[2]), parse_horario(row[3])
            if setor_filtro and setor_filtro != SETOR_TODOS and row[4] != setor_filtro:
                continue
            if not ent or not sai:
                continue
            no_turno = (ent <= momento < sai) if ent <= sai else (momento >= ent or momento < sai)
            if not no_turno:
                continue
            no_intervalo = False
            pausas = [(ini, fim)]
            if len(row) > 6:                          # [2ª PAUSA]
                pausas.append((parse_horario(row[5]), parse_horario(row[6])))
            for ini, fim in pausas:
                if ini and fim and ((ini <= momento < fim) if ini <= fim else (momento >= ini or momento < fim)):
                    no_intervalo = True
            if not no_intervalo:
                qtd += 1
        contagem.append(qtd)
    return contagem


def pessoas_para_intervalos(escala, posicoes, dia):
    """
    Monta a entrada da calculadora de intervalos (calculadora_logica) a partir da escala do dia.
    Devolve (pessoas, dados_por_turno). Cada pessoa é identificada pelo ID do TURNO (EscalaID).
    """
    pessoas, dados_por_turno = [], {}
    for pos_id, turnos in escala.items():
        setor = next((p[5] for p in posicoes if p[0] == pos_id), "Geral")
        for dados in turnos:
            if not (dados.HorarioEntrada and dados.HorarioSaida and dados.NomePessoa):
                continue
            t_ent, t_sai = parse_horario(dados.HorarioEntrada), parse_horario(dados.HorarioSaida)
            if not (t_ent and t_sai):
                logger.warning(f"Horário inválido ignorado na posição {pos_id}: {dados.NomePessoa}")
                continue
            dt_entrada = datetime.combine(dia, t_ent)
            dt_saida = datetime.combine(dia, t_sai)
            if dt_saida <= dt_entrada:
                dt_saida += timedelta(days=1)      # turno que vira a meia-noite
            pessoas.append({'id_posicao': dados.EscalaID, 'nome': dados.NomePessoa, 'setor': setor,
                            'entrada': dt_entrada, 'saida': dt_saida})
            dados_por_turno[dados.EscalaID] = dados
    return pessoas, dados_por_turno


def gravar_intervalos(sugestoes):
    """(banco) Grava {EscalaID: (inicio, fim)} numa única transação. True/False."""
    import database
    conn = database.get_db_connection()
    if not conn:
        return False
    try:
        cursor = conn.cursor()
        for escala_id, (ini, fim) in sugestoes.items():
            cursor.execute("UPDATE EscalaDiaria SET InicioIntervalo = ?, FimIntervalo = ? WHERE EscalaID = ?",
                           ini.strftime('%H:%M'), fim.strftime('%H:%M'), escala_id)
        conn.commit()
        logger.info(f"{len(sugestoes)} intervalo(s) gravado(s).")
        return True
    except Exception as e:
        logger.error(f"Erro ao gravar intervalos em lote: {e}", exc_info=True)
        conn.rollback()
        return False
    finally:
        conn.close()


def setor_da_diretriz(setor):
    """Setor cuja diretriz vai no WhatsApp (Frente Loja/Recepção recebem a de Atendimento)."""
    return MAPA_FUNCAO_DIRETRIZ.get(setor, setor)


def mensagem_confirmacao_escala(nome, data_escala, posicao, entrada, saida, int_ini=None, int_fim=None, link=None,
                                int2_ini=None, int2_fim=None):
    """Mensagem de confirmação de escala para o WhatsApp de uma pessoa (link = ✅ confirmar presença)."""
    fmt = lambda v: v.strftime('%H:%M') if hasattr(v, 'strftime') else str(v)[:5]
    dia = datetime.strptime(str(data_escala)[:10], '%Y-%m-%d')
    data_fmt = f"{dia:%d/%m} ({DIAS_SEMANA[dia.weekday()]})"      # 17/10 (sábado)
    pausas = [f"*{fmt(a)} às {fmt(b)}*" for a, b in ((int_ini, int_fim), (int2_ini, int2_fim)) if a and b]
    intervalo = f"\n☕ {'Intervalos' if len(pausas) > 1 else 'Intervalo'}: {' e '.join(pausas)}" if pausas else ""
    return (f"Olá, *{nome}*! 👋\n"
            f"Confirmação de Escala:\n"
            f"📅 Data: *{data_fmt}*\n"
            f"📍 Posição: *{posicao}*\n"
            f"⏰ Horário: *{fmt(entrada)} às {fmt(saida)}*{intervalo}\n\n"
            + (f"👉 *Toque para confirmar sua presença:*\n{link}\n\n" if link else "")
            + "Bom trabalho!")


# [INTERVALOS NO WHATSAPP] aviso que vai no fim da mensagem do intervalo (e no rodapé da escala impressa)
AVISO_INTERVALO = ("⚠️ *Importante:* respeite o horário do seu intervalo. Sair antes, voltar depois ou trocar sem combinar "
                   "deixa o setor descoberto e *prejudica a operação da loja*. Se precisar mudar, fale antes com a gerência.")
LIMITE_AVISO_INTERVALO = 600


def mensagem_intervalo(nome, data_escala, posicao, int_ini, int_fim, aviso=None, int2_ini=None, int2_fim=None):
    """Só o(s) horário(s) de intervalo do dia, para o WhatsApp de uma pessoa (+ o aviso de que é para seguir o horário)."""
    fmt = lambda v: v.strftime('%H:%M') if hasattr(v, 'strftime') else str(v)[:5]
    dia = datetime.strptime(str(data_escala)[:10], '%Y-%m-%d')
    aviso = (aviso or '').strip() or AVISO_INTERVALO
    pausas = [f"⏰ *{fmt(a)} às {fmt(b)}*" for a, b in ((int_ini, int_fim), (int2_ini, int2_fim)) if a and b]
    return (f"Olá, *{nome}*! ☕\n"
            f"{'Seus intervalos' if len(pausas) > 1 else 'Seu intervalo'} de {DIAS_SEMANA[dia.weekday()]}, {dia:%d/%m}:\n"
            + "\n".join(pausas) + "\n"
            f"📍 {posicao}\n\n"
            f"{aviso}\n\n"
            "Bom trabalho!")


def enviar_intervalos_whatsapp(lista, data_escala, enviar, aviso=None, esperar=None, progresso=None):
    """Manda o horário de intervalo para cada pessoa da lista (itens de lista_envio_whatsapp com intervalo). (enviados, erros)"""
    import time
    esperar = esperar or time.sleep
    enviados = erros = 0
    for item in lista:
        try:
            ok, resp = enviar(item['telefone'], mensagem_intervalo(item['nome'], data_escala, item['posicao'],
                                                                  item['int_ini'], item['int_fim'], aviso,
                                                                  item.get('int2_ini'), item.get('int2_fim')))
            if ok:
                enviados += 1
            else:
                logger.error(f"[WPP] Falha ao enviar o intervalo para {item['nome']}: {resp}")
                erros += 1
            esperar(1.5)
        except Exception as e:
            logger.error(f"[WPP] Erro ao enviar o intervalo para {item['nome']}: {e}", exc_info=True)
            erros += 1
        if progresso:
            progresso(enviados, erros)
    return enviados, erros


def mensagem_diretriz(setor, descricao):
    return f"🎯 *Diretrizes do Setor ({setor}):*\n\n{descricao}"


# Para quem mandar a confirmação de escala (os funcionários aparecem como [Fixo] na escala)
QUEM_ENVIO = {'todos': "Todos", 'fixos': "Só os fixos (funcionários)", 'freelancers': "Só os freelancers"}


def filtrar_envio(lista, quem):
    """Só os fixos (funcionários), só os freelancers ou todos (quem = chave de QUEM_ENVIO)."""
    if quem == 'fixos':
        return [i for i in lista if i.get('tipo') != 'freelancer']
    if quem == 'freelancers':
        return [i for i in lista if i.get('tipo') == 'freelancer']
    return list(lista)


def lista_envio_whatsapp(escala, posicoes):
    """Pessoas da escala do dia com telefone: [{'escala_id','nome','telefone','tipo','posicao','setor','entrada','saida',
    'int_ini','int_fim'}] (tipo = 'funcionario' ou 'freelancer')."""
    lista = []
    for pos_id, turnos in escala.items():
        pos = next((p for p in posicoes if p[0] == pos_id), None)
        for t in turnos:
            if t.NomePessoa and getattr(t, 'TelefonePessoa', None):
                if not (t.HorarioEntrada and t.HorarioSaida):
                    # [DEPURAÇÃO WEB] mandava "Horário: None às None"
                    logger.warning(f"[WPP] {t.NomePessoa} está sem horário na escala: confirmação não enviada.")
                    continue
                lista.append({'escala_id': getattr(t, 'EscalaID', None), 'nome': t.NomePessoa, 'telefone': t.TelefonePessoa,
                              'tipo': 'freelancer' if getattr(t, 'FreelancerID', None) else 'funcionario',
                              'posicao': pos[1] if pos else "Posição", 'setor': pos[5] if pos else None,
                              'entrada': t.HorarioEntrada, 'saida': t.HorarioSaida,
                              'int_ini': t.InicioIntervalo, 'int_fim': t.FimIntervalo,
                              'int2_ini': getattr(t, 'InicioIntervalo2', None), 'int2_fim': getattr(t, 'FimIntervalo2', None)})
    return lista


def enviar_confirmacoes_whatsapp(lista, data_escala, enviar, buscar_diretriz, esperar=None, progresso=None, links=None):
    """
    Manda a confirmação de escala e a diretriz do setor para cada pessoa da lista.
      enviar(telefone, texto) -> (ok, resposta); buscar_diretriz(setor) -> texto ou None
      esperar(segundos): pausa entre mensagens (anti-spam); progresso(enviados, erros): a cada pessoa
      links: {EscalaID: link do ✅ confirmar presença} (confirmacoes.preparar_escala)
    Devolve (enviados, erros).
    """
    import time
    esperar = esperar or time.sleep
    enviados = erros = 0
    for item in lista:
        try:
            ok, resp = enviar(item['telefone'], mensagem_confirmacao_escala(
                item['nome'], data_escala, item['posicao'], item['entrada'], item['saida'], item['int_ini'], item['int_fim'],
                (links or {}).get(item.get('escala_id')), item.get('int2_ini'), item.get('int2_fim')))
            if ok:
                enviados += 1
                if item['setor']:
                    setor_busca = setor_da_diretriz(item['setor'])
                    try:
                        descricao = buscar_diretriz(setor_busca)
                        if descricao and descricao.strip():
                            esperar(2)          # a diretriz chega DEPOIS da confirmação
                            ok_d, resp_d = enviar(item['telefone'], mensagem_diretriz(setor_busca, descricao))
                            if not ok_d:
                                logger.error(f"[WPP] Falha ao enviar diretriz para {item['nome']}: {resp_d}")
                        else:
                            logger.warning(f"[WPP] Sem diretriz cadastrada para '{setor_busca}'.")
                    except Exception as e_d:
                        logger.error(f"[WPP] Erro na diretriz de {item['nome']}: {e_d}")
            else:
                logger.error(f"[WPP] Falha ao enviar para {item['nome']}: {resp}")
                erros += 1
            esperar(1.5)
        except Exception as e:
            logger.error(f"[WPP] Erro ao processar envio para {item['nome']}: {e}", exc_info=True)
            erros += 1
        if progresso:
            progresso(enviados, erros)
    return enviados, erros


# ------------------------------------------------------------------------------
# [GESTÃO WEB] Freelancers e pagamentos: textos e contas IGUAIS no PC e na Web
# (antes ficavam dentro das janelas do escala_loja_main.py)
# ------------------------------------------------------------------------------
FORMAS_PAGAMENTO = ["Pix", "Dinheiro", "Transferência", "Outro"]
STATUS_PAGAMENTO = [('pendentes', '⏳ Pendentes'), ('pagos', '✅ Pagos'), ('todos', 'Todos')]
PERIODOS_PAGAMENTO = [('semana', "Esta semana"), ('semana_passada', "Semana passada"),
                      ('mes', "Este mês"), ('tudo', "Tudo até hoje")]
# Ordem das colunas da lista de pagamentos (a do PC)
COLUNAS_PAGAMENTO = ('data', 'nome', 'posicao', 'escala', 'real', 'horas', 'diaria', 'valor_diaria', 'extras',
                     'valor_extras', 'ajuste', 'total', 'situacao')
TITULOS_PAGAMENTO = ('Data', 'Freelancer', 'Posição', 'Escala', 'Real', 'Horas', 'Diária', 'Valor diária', 'Extras',
                     'Valor extras', 'Ajuste', 'Total', 'Situação')


def periodo_rapido(chave, hoje=None):
    """'semana' (segunda até hoje), 'semana_passada' (seg a dom), 'mes' (dia 1 até hoje), 'tudo' (até hoje)."""
    h = hoje or date.today()
    if chave == 'semana':
        return h - timedelta(days=h.weekday()), h
    if chave == 'semana_passada':
        ini = h - timedelta(days=h.weekday() + 7)
        return ini, ini + timedelta(days=6)
    if chave == 'mes':
        return h.replace(day=1), h
    return date(2000, 1, 1), h


def texto_valores_pagamento(cfg):
    """Linha com os valores atuais (aparece em cima da lista de pagamentos)."""
    return (f"Longa ({fmt_horas(minutos=cfg['MinutosLonga'])}): {fmt_reais(cfg['DiariaLongaSemana'])} seg-sáb · "
            f"{fmt_reais(cfg['DiariaLongaDomingo'])} dom/feriado     "
            f"Curta ({fmt_horas(minutos=cfg['MinutosCurta'])}): {fmt_reais(cfg['DiariaCurtaSemana'])} · "
            f"{fmt_reais(cfg['DiariaCurtaDomingo'])}     Extra: {fmt_reais(cfg['HoraExtraSemana'])}/h · "
            f"{fmt_reais(cfg['HoraExtraDomingo'])}/h dom/fer, blocos de {cfg['BlocoExtraMinutos']} min")


def colunas_pagamento(it):
    """Textos de UMA linha da lista de pagamentos + a cor ('pago' / 'pendente' / 'problema')."""
    c = it['Calculo'] or {}
    if it['Pago']:
        sit = f"✅ Pago {fmt_data_br(it['DataPagamento'])}" + (f" ({it['FormaPagamento']})" if it['FormaPagamento'] else "")
        if it['TurnoExcluido']:
            sit += " · turno excluído"
        tag = 'pago'
    elif it['SemHorario']:
        sit, tag = "⚠️ Turno sem horário", 'problema'
    else:
        extras_sit = [t for t, cond in (("horário corrigido", it['Corrigido']),
                                         ("proporcional", c.get('Proporcional')),
                                         ("diária trocada", it.get('TipoForcado'))) if cond]
        sit, tag = "⏳ Pendente" + "".join(f" · {t}" for t in extras_sit), 'pendente'
    return {
        'data': fmt_data_br(it['Data'], True) + (" 🎉" if it.get('Feriado') else ""),
        'nome': it['Nome'], 'posicao': it['Posicao'],
        'escala': f"{it['EntradaEscala'] or '?'}–{it['SaidaEscala'] or '?'}",
        'real': f"{it['EntradaReal']}–{it['SaidaReal']}" if it['Corrigido'] else "= escala",
        'horas': fmt_horas(c['Horas']) if c else "—",
        'diaria': (nome_tipo_dia(c).replace(' (seg a sáb)', '') + (" (prop.)" if c.get('Proporcional') else "")) if c else "—",
        'valor_diaria': fmt_reais(c['ValorDiaria']) if c else "—",
        'extras': fmt_horas(c['HorasExtras']) if c and c['HorasExtras'] else "—",
        'valor_extras': fmt_reais(c['ValorExtras']) if c and c['ValorExtras'] else "—",
        'ajuste': fmt_reais(it['Ajuste']) if it['Ajuste'] else "—",
        'total': fmt_reais(it['Total']), 'situacao': sit, 'tag': tag}


def resumo_pagamentos(itens):
    """
    Por freelancer: [(FreelancerID, nome, turnos, pendente, pago)] em ordem de nome,
    e os totais da lista: {'pendente', 'pendente_qtd', 'pago', 'pago_qtd'}.
    """
    por = {}
    for it in itens:
        r = por.setdefault((it['FreelancerID'], it['Nome']), [0, Decimal('0'), Decimal('0')])
        r[0] += 1
        r[2 if it['Pago'] else 1] += it['Total']
    linhas = [(fid, nome, q, pe, pa) for (fid, nome), (q, pe, pa) in sorted(por.items(), key=lambda kv: str(kv[0][1]).lower())]
    pend = [i for i in itens if not i['Pago']]
    pagos = [i for i in itens if i['Pago']]
    return linhas, {'pendente': sum((i['Total'] for i in pend), Decimal('0')), 'pendente_qtd': len(pend),
                    'pago': sum((i['Total'] for i in pagos), Decimal('0')), 'pago_qtd': len(pagos)}


# [RECIBO COM PRESENTE] o ajuste que veio do valor combinado na 🙋 Vaga (confirmacoes.colocar_na_escala)
_OBS_VAGA = re.compile(r'^Vaga: valor combinado R\$\s*([\d.]+,\d{2})')


def _partes_ajuste(i):
    """
    Turno com ajuste POSITIVO: separa o que é 💬 valor combinado na vaga e o que é 🎁 presente (o ajuste dado na tela
    de Pagamentos ou ao pagar). (combinado, presente, motivo do presente, outras observações).
    """
    ajuste = Decimal(str(i['Ajuste'] or 0))
    partes = [p.strip() for p in str(i.get('Observacao') or '').split(' · ') if p.strip()]
    combinado = Decimal('0')
    vaga = next((p for p in partes if p.startswith('Vaga: valor combinado')), None)
    if vaga:
        m = _OBS_VAGA.match(vaga)
        base = Decimal(str(i['Total'] or 0)) - ajuste            # diária + extras, sem ajuste
        try:
            combinado = min(ajuste, max(Decimal('0'), para_decimal_br(m.group(1)) - base)) if m else ajuste
        except ValueError:
            combinado = ajuste
        partes = [p for p in partes if p is not vaga]
    presente = ajuste - combinado
    motivo = ' · '.join(partes)
    return combinado, presente, (motivo if presente > 0 else ''), ('' if presente > 0 else motivo)


def _bloco_turno_com_presente(i, varios):
    """[RECIBO COM PRESENTE] turno com ajuste positivo: diária, extras e presente separados (o freelancer entende a conta)."""
    c = i['Calculo']
    ent = i['EntradaReal'] or i['EntradaEscala'] or '?'
    sai = i['SaidaReal'] or i['SaidaEscala'] or '?'
    feriado = f" 🎉 {i['Feriado']}" if i.get('Feriado') else ""
    tipo = nome_tipo_dia(c).replace(' (seg a sáb)', '') if c.get('Tipo') else ''
    horas = fmt_horas(minutos=c['Minutos']) if c.get('Minutos') is not None else fmt_horas(c.get('Horas'))
    sobre = f"{horas}, proporcional" if c.get('Proporcional') else horas
    combinado, presente, motivo, outras = _partes_ajuste(i)
    tem_extra = bool(c.get('MinutosExtras') and c.get('ValorExtras'))     # com hora extra, as horas ficam na linha dela
    linhas = [f"📅 {fmt_data_br(i['Data'], True)}{feriado} · das {ent} às {sai}",
              f"• Diária{' ' + tipo if tipo else ''}{'' if tem_extra else f' ({sobre})'}: {fmt_reais(c['ValorDiaria'])}"]
    if tem_extra:
        linhas.append(f"• Hora extra ({fmt_horas(minutos=c['MinutosExtras'])}): + {fmt_reais(c['ValorExtras'])}")
    if combinado > 0:
        linhas.append(f"• 💬 Valor combinado: + {fmt_reais(combinado)}")
    if presente > 0:
        linhas.append(f"• 🎁 Presente: + {fmt_reais(presente)}" + (f" ({motivo})" if motivo else ""))
    if varios:
        linhas.append(f"  = {fmt_reais(i['Total'])}" + (" ✅ pago" if i['Pago'] else ""))
    if outras:
        linhas.append(f"   obs: {outras}")
    return linhas


def texto_recibo_freelancer(itens, empresa=''):
    """Texto para o WhatsApp com os turnos e o total de UM freelancer."""
    itens = sorted(itens, key=lambda i: (i['Data'] or date.min, i['EntradaEscala'] or ''))
    nome = itens[0]['Nome']
    varios = len(itens) > 1
    linhas = [f"Olá, {nome.split()[0] if nome else ''}! Segue o resumo {'dos seus turnos' if varios else 'do seu turno'}:", ""]
    for n, i in enumerate(itens):
        c = i['Calculo'] or {}
        if c and i['Ajuste'] and i['Ajuste'] > 0 and c.get('ValorDiaria') is not None:
            # [RECIBO COM PRESENTE] reajuste positivo: a conta separada (diária + extra + presente = total)
            if n and linhas[-1] != "":
                linhas.append("")
            linhas += _bloco_turno_com_presente(i, varios)
            if varios and n + 1 < len(itens):
                linhas.append("")
            continue
        ent = i['EntradaReal'] or i['EntradaEscala'] or '?'
        sai = i['SaidaReal'] or i['SaidaEscala'] or '?'
        extra = f" + {fmt_horas(c['HorasExtras'])} extra" if c and c.get('HorasExtras') else ""
        prop = " (proporcional)" if c and c.get('Proporcional') else ""
        ajuste = f" {'+' if i['Ajuste'] > 0 else ''}{fmt_reais(i['Ajuste'])} ajuste" if i['Ajuste'] else ""
        tipo = f" · diária {nome_tipo_dia(c).replace(' (seg a sáb)', '')}" if c and c.get('Tipo') else ""
        feriado = f" 🎉 {i['Feriado']}" if i.get('Feriado') else ""
        linhas.append(f"• {fmt_data_br(i['Data'], True)}{feriado} {ent}–{sai} · {fmt_horas(c['Horas']) if c else '?'}"
                      f"{tipo}{extra}{prop}{ajuste} → {fmt_reais(i['Total'])}" + (" ✅ pago" if i['Pago'] else ""))
        if i.get('Observacao'):
            linhas.append(f"   obs: {i['Observacao']}")
    total = sum((i['Total'] for i in itens), Decimal('0'))
    pendente = sum((i['Total'] for i in itens if not i['Pago']), Decimal('0'))
    if linhas[-1] != "":
        linhas.append("")
    linhas.append(f"*Total pago: {fmt_reais(total)}*" if all(i['Pago'] for i in itens) else f"*Total: {fmt_reais(total)}*")
    if pendente and pendente != total:
        linhas.append(f"A receber: {fmt_reais(pendente)}")
    linhas += ["", "Obrigado pelo trabalho! 🙌"] + ([empresa] if empresa else [])
    return "\n".join(linhas)


def numero_whatsapp(telefone):
    """Telefone como o WhatsApp entende (55 + DDD + número) ou None. Mesma regra do notificador_whatsapp."""
    numero = re.sub(r'\D', '', str(telefone or ''))
    if 10 <= len(numero) <= 11:
        numero = '55' + numero
    return numero if len(numero) in (12, 13) and numero.startswith('55') else None


def linhas_planilha_pagamentos(itens):
    """Linhas do Excel dos pagamentos (as mesmas colunas no PC e na Web)."""
    linhas = []
    for i in itens:
        c = i['Calculo'] or {}
        linhas.append({'Data': fmt_data_br(i['Data']), 'Dia': DIAS_CURTOS[i['Data'].weekday()] if i['Data'] else '',
                       'Freelancer': i['Nome'], 'Posição': i['Posicao'],
                       'Entrada': i['EntradaReal'] or i['EntradaEscala'], 'Saída': i['SaidaReal'] or i['SaidaEscala'],
                       'Horário corrigido': 'sim' if i['Corrigido'] else '',
                       'Diária': nome_tipo_dia(c).replace(' (seg a sáb)', '') if c else '',
                       'Feriado': i.get('Feriado') or '',
                       'Horas': float(c.get('Horas', 0) or 0), 'Horas extras': float(c.get('HorasExtras', 0) or 0),
                       'Valor diária (R$)': float(c.get('ValorDiaria', 0) or 0), 'Extras (R$)': float(c.get('ValorExtras', 0) or 0),
                       'Ajuste (R$)': float(i['Ajuste'] or 0), 'Total (R$)': float(i['Total'] or 0),
                       'Situação': 'Pago' if i['Pago'] else 'Pendente',
                       'Pago em': fmt_data_br(i['DataPagamento']) if i['Pago'] else '',
                       'Forma': i['FormaPagamento'] or '', 'Observação': i['Observacao'] or ''})
    return linhas


# ---- Valores das diárias (janela "⚙️ Valores") ----
CAMPOS_TEMPO_PAGAMENTO = ('MinutosLonga', 'MinutosCurta', 'LimiteCurtaMinutos')
NOMES_VALORES_PAGAMENTO = {
    'DiariaLongaSemana': "o campo diária longa (seg a sáb)", 'DiariaLongaDomingo': "o campo diária longa (dom/feriado)",
    'DiariaCurtaSemana': "o campo diária curta (seg a sáb)", 'DiariaCurtaDomingo': "o campo diária curta (dom/feriado)",
    'HoraExtraSemana': "o campo hora extra (seg a sáb)", 'HoraExtraDomingo': "o campo hora extra (dom/feriado)",
    'MinutosLonga': "o tempo da diária longa", 'MinutosCurta': "o tempo da diária curta",
    'LimiteCurtaMinutos': "o limite da diária curta"}


def campos_valores_pagamento(cfg):
    """Os valores como aparecem nos campos: tempos em H:MM e reais com vírgula."""
    def hm_(minutos):
        return f"{int(minutos) // 60}:{int(minutos) % 60:02d}"

    def br(v):
        return f"{Decimal(str(v)):.2f}".replace('.', ',')
    return {k: (hm_(v) if k in CAMPOS_TEMPO_PAGAMENTO else str(int(v)) if k == 'BlocoExtraMinutos' else br(v))
            for k, v in cfg.items()}


def minutos_de_texto(texto, nome="o tempo"):
    """'8:20' / '8h20' / '8' / '8,5' -> minutos. ValueError com mensagem clara."""
    t = str(texto).strip().lower().replace('h', ':')
    try:
        if ':' in t:
            h, m = (t.split(':') + ['0'])[:2]
            h, m = int(h or 0), int(m or 0)
            if h < 0 or not 0 <= m < 60:
                raise ValueError
            return h * 60 + m
        return int((para_decimal_br(t, nome) * 60).to_integral_value())
    except (ValueError, InvalidOperation):
        raise ValueError(f"'{texto}' não é um tempo válido para {nome} (ex: 8:20).")


def ler_valores_pagamento(campos):
    """{chave: texto do campo} -> valores prontos para salvar (ValueError se algum estiver errado)."""
    novo = {}
    for chave, texto in campos.items():
        nome = NOMES_VALORES_PAGAMENTO.get(chave, "o valor")
        if chave in CAMPOS_TEMPO_PAGAMENTO:
            novo[chave] = minutos_de_texto(texto, nome)
        elif chave == 'BlocoExtraMinutos':
            if not str(texto).strip().isdigit():
                raise ValueError("O bloco da hora extra deve ser um número inteiro de minutos (ex: 20).")
            novo[chave] = int(str(texto).strip())
        else:
            novo[chave] = para_decimal_br(texto, nome)
    return novo


def exemplos_valores_pagamento(novo, calcular):
    """Três exemplos com os valores digitados. calcular = database.calcular_pagamento_turno."""
    base = datetime(2000, 1, 1, 10, 0)
    linhas = []
    for rotulo, data_ex, minutos in (("Segunda", '2026-09-28', novo['MinutosLonga'] + 60),
                                     ("Domingo", '2026-09-27', novo['MinutosLonga'] + 60),
                                     ("Sábado", '2026-10-03', novo['MinutosLonga'] - 140)):
        fim_ex = base + timedelta(minutes=minutos)
        calc = calcular(base.strftime('%H:%M'), fim_ex.strftime('%H:%M'), novo, 0, data_ex)
        if calc:
            linhas.append(f"{rotulo} 10:00–{fim_ex.strftime('%H:%M')}: {texto_calculo(calc)}")
    return linhas


REGRAS_VALORES_PAGAMENTO = ("• Conta só ENTRADA → SAÍDA (o intervalo é remunerado).\n"
                            "• Saiu antes do tempo da diária: paga proporcional ao tempo trabalhado.\n"
                            "• Domingos e os feriados cadastrados em '📅 Feriados' usam a coluna 'Dom / feriado'.\n"
                            "• Mudar os valores vale para os turnos ainda NÃO pagos.")


# ------------------------------------------------------------------------------
# [ESPALHAR DESCANSOS] 🪄 distribui os descansos de um setor sem deixar o setor abaixo do mínimo
# Função "pura" (sem banco): recebe os turnos em minutos e devolve onde fica cada descanso.
#   - mantém QUANTOS descansos cada pessoa tem e a DURAÇÃO de cada um; quem trabalha mais de 6h sem nenhum ganha o 1º;
#   - o descanso não cai na 1ª nem na última hora do turno (30 min em turno curto) e começa em hora ou meia hora;
#   - entre o 1º e o 2º, pelo menos 1h de trabalho; de preferência ninguém trabalha mais de 6h seguidas;
#   - o que mais pesa: o setor abaixo do mínimo; depois: 2 ou mais descansando juntos; depois: ficar perto do meio
#     do turno (1º ~40%, 2º ~75%) e mudar o mínimo possível o que já estava marcado.
# ------------------------------------------------------------------------------
ESPALHAR_GRADE = 30            # o descanso começa em hora cheia ou meia hora
ESPALHAR_FOLGA_ENTRE = 60      # trabalho entre o 1º e o 2º descanso
ESPALHAR_SEGUIDO_MAX = 360     # mais que isso trabalhando direto (sem descanso) pesa contra
_PESO_FALTA, _PESO_JUNTOS, _PESO_SEGUIDO, _PESO_IDEAL, _PESO_MUDOU = 1000.0, 40.0, 3.0, 2.0, 1.0


def espalhar_pausas(pessoas, minimo=2, dur1=60, dur2=60, reinicios=20, semente=7):
    """
    pessoas: [{'id', 'ent', 'sai', 'pausas': [(ini, fim), ...]}] em minutos na régua do turno (saída depois da
    meia-noite = +1440; os descansos na mesma régua). Devolve
      {'pausas': {id: [(ini, fim), ...]}, 'antes': {...}, 'depois': {...}}
    onde antes/depois = {'falta_min': minutos com o setor abaixo do mínimo,
                         'juntos_min': minutos com 2 ou mais descansando juntos}.
    """
    import random
    B = 5
    pessoas = [p for p in pessoas if p['sai'] > p['ent']]
    if not pessoas:
        zero = {'falta_min': 0, 'falta_desc_min': 0, 'juntos_min': 0}
        return {'pausas': {}, 'antes': dict(zero), 'depois': dict(zero)}
    d0 = min(p['ent'] for p in pessoas) // B * B
    d1 = -(-max(p['sai'] for p in pessoas) // B) * B
    nb = (d1 - d0) // B
    bk = lambda m: (m - d0) // B                    # balde de 5 min em que o minuto cai
    trab = [0] * nb
    for p in pessoas:
        for b in range(bk(p['ent']), bk(p['sai'] - 1) + 1):
            trab[b] += 1

    # as variáveis: cada descanso de cada pessoa
    var = []                                        # {'p', 'dur', 'cands', 'atual', 'ideal'}
    por_pessoa = []
    for i, p in enumerate(pessoas):
        turno = p['sai'] - p['ent']
        atuais = sorted((a, b) for a, b in (p.get('pausas') or []) if b > a)
        durs = [b - a for a, b in atuais] or ([dur1] if turno > TURNO_EXIGE_INTERVALO_MIN else [])
        if len(durs) == 2 and sum(durs) + ESPALHAR_FOLGA_ENTRE + 60 > turno:
            durs = durs[:1]                         # não cabem 2 neste turno: fica 1
        margem = 60 if turno >= 300 else 30
        idx = []
        for k, dur in enumerate(durs):
            lo = p['ent'] + margem
            hi = p['sai'] - margem - dur
            if hi < lo:
                lo, hi = p['ent'], p['sai'] - dur
            cands = list(range(-(-lo // ESPALHAR_GRADE) * ESPALHAR_GRADE, hi + 1, ESPALHAR_GRADE)) or [max(lo, min(hi, lo))]
            frac = 0.5 if len(durs) == 1 else (0.4 if k == 0 else 0.75)
            ideal = p['ent'] + turno * frac - dur / 2
            atual = atuais[k][0] if k < len(atuais) else None
            var.append({'p': i, 'k': k, 'dur': dur, 'cands': cands, 'atual': atual, 'ideal': ideal})
            idx.append(len(var) - 1)
        por_pessoa.append(idx)

    def valido(v, s, inicio):
        x = var[v]
        irmaos = por_pessoa[x['p']]
        if len(irmaos) == 2:
            o = irmaos[1] if irmaos[0] == v else irmaos[0]
            so, do = inicio[o], var[o]['dur']
            if so is not None:
                if x['k'] == 0 and s + x['dur'] + ESPALHAR_FOLGA_ENTRE > so:
                    return False
                if x['k'] == 1 and so + do + ESPALHAR_FOLGA_ENTRE > s:
                    return False
        return True

    def termo_pessoa(i, inicio):
        p, t = pessoas[i], 0.0
        trechos, cur = [], p['ent']
        for v in sorted(por_pessoa[i], key=lambda v: inicio[v]):
            s = inicio[v]
            t += _PESO_IDEAL * abs(s - var[v]['ideal']) / 30
            if var[v]['atual'] is not None and s != var[v]['atual']:
                t += _PESO_MUDOU
            trechos.append(s - cur)
            cur = s + var[v]['dur']
        trechos.append(p['sai'] - cur)
        t += _PESO_SEGUIDO * sum(max(0, x - ESPALHAR_SEGUIDO_MAX) for x in trechos) / B
        return t

    def pen(b, fora):
        falta = minimo - (trab[b] - fora)
        return (_PESO_FALTA * falta * falta if falta > 0 else 0.0) + (_PESO_JUNTOS * (fora - 1) ** 2 if fora > 1 else 0.0)

    def baldes(s, dur):
        return range(bk(s), bk(s + dur - 1) + 1)

    def montar(inicio):
        fora = [0] * nb
        for v, s in enumerate(inicio):
            for b in baldes(s, var[v]['dur']):
                fora[b] += 1
        return fora

    def total(inicio, fora):
        return sum(pen(b, fora[b]) for b in range(nb)) + sum(termo_pessoa(i, inicio) for i in range(len(pessoas)))

    def descer(inicio):
        fora = montar(inicio)
        for _ in range(25):
            melhorou = False
            for v in ordem:
                s0 = inicio[v]
                velhos = set(baldes(s0, var[v]['dur']))
                base_p = termo_pessoa(var[v]['p'], inicio)
                melhor, melhor_d = s0, -1e-9
                for s in var[v]['cands']:
                    if s == s0 or not valido(v, s, inicio):
                        continue
                    novos = set(baldes(s, var[v]['dur']))
                    d = 0.0
                    for b in velhos | novos:
                        f2 = fora[b] - (b in velhos) + (b in novos)
                        d += pen(b, f2) - pen(b, fora[b])
                    inicio[v] = s
                    d += termo_pessoa(var[v]['p'], inicio) - base_p
                    inicio[v] = s0
                    if d < melhor_d:
                        melhor, melhor_d = s, d
                if melhor != s0:
                    for b in velhos:
                        fora[b] -= 1
                    for b in baldes(melhor, var[v]['dur']):
                        fora[b] += 1
                    inicio[v] = melhor
                    melhorou = True
            if not melhorou:
                break
        return inicio, fora

    def inicial(aleatorio):
        inicio = [None] * len(var)
        for idx in por_pessoa:
            for v in idx:                              # o 1º primeiro: o 2º confere a distância
                cs = [s for s in var[v]['cands'] if valido(v, s, inicio)]
                if not cs:
                    cs = var[v]['cands']
                if aleatorio:
                    s = rnd.choice(cs)
                elif var[v]['atual'] is not None and var[v]['atual'] in cs:
                    s = var[v]['atual']
                else:
                    s = min(cs, key=lambda c: abs(c - var[v]['ideal']))
                inicio[v] = s
            if len(idx) == 2 and not valido(idx[1], inicio[idx[1]], inicio):   # não deu: o 2º o mais longe possível
                inicio[idx[1]] = max(var[idx[1]]['cands'])
        return inicio

    def estatistica(fora):
        # falta_desc_min: abaixo do mínimo POR CAUSA dos descansos (sem eles, daria o mínimo)
        return {'falta_min': sum(B for b in range(nb) if trab[b] > 0 and trab[b] - fora[b] < minimo),
                'falta_desc_min': sum(B for b in range(nb) if trab[b] >= minimo and trab[b] - fora[b] < minimo),
                'juntos_min': sum(B for b in range(nb) if fora[b] > 1)}

    rnd = random.Random(semente)
    ordem = list(range(len(var)))
    # "antes": os descansos como estão (quem não tem, não descansa)
    fora_antes = [0] * nb
    for p in pessoas:
        for a, b2 in (p.get('pausas') or []):
            if b2 > a:
                for b in range(max(0, bk(a)), min(nb - 1, bk(b2 - 1)) + 1):
                    fora_antes[b] += 1
    melhor_ini, melhor_tot, melhor_fora = None, None, None
    for r in range(max(1, reinicios)):
        inicio = inicial(r > 0)
        rnd.shuffle(ordem)
        inicio, fora = descer(inicio)
        if all(valido(v, inicio[v], inicio) for v in range(len(var))):
            tot = total(inicio, fora)
            if melhor_tot is None or tot < melhor_tot - 1e-9:
                melhor_ini, melhor_tot, melhor_fora = list(inicio), tot, fora
    if melhor_ini is None:                          # nada válido (não deveria acontecer): fica como estava
        return {'pausas': {p['id']: sorted(p.get('pausas') or []) for p in pessoas},
                'antes': estatistica(fora_antes), 'depois': estatistica(fora_antes)}
    saida = {}
    for i, p in enumerate(pessoas):
        saida[p['id']] = sorted((melhor_ini[v], melhor_ini[v] + var[v]['dur']) for v in por_pessoa[i])
    return {'pausas': saida, 'antes': estatistica(fora_antes), 'depois': estatistica(melhor_fora)}
