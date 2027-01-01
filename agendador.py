# ==============================================================================
# == agendador.py  -  Robô Agendador (roda o dia todo em segundo plano) ========
# ==============================================================================
# O que ele faz sozinho:
#   • a cada minuto: missões de grupo, aviso de início de jornada, lembretes e
#     resumo de fim de jornada (com convite para avaliar o dia);
#   • a cada minuto (em paralelo): baixa as fotos de entregas e notas fiscais;
#   • 08:00: fechamento mensal (pódio) nos primeiros dias do mês;
#   • 09:00: lembrete de comunicados sem "ciente";
#   • 09:05: "Drop" das tarefas de quem está de folga/férias.
#   • 08:30: avisos do estoque no Telegram (abaixo do mínimo, acabando, listas esquecidas);
#   • 08:35 de segunda: resumo dos preços que subiram na semana.
#   • de hora em hora: baixa os XMLs das notas de compra da SEFAZ (nfe_distribuicao.py).
#
# [GAMIFICAÇÃO DESLIGADA 01/2027] A loja usa outro programa para a gamificação: com
# GAMIFICACAO_ATIVA desligada (o padrão; não precisa estar no config.py) o robô NÃO faz
# as tarefas da gamificação (missões, jornada, fechamento do mês, drop, fotos de entrega,
# lembrete dos comunicados do Telegram e fotos de NF do bot). Todo o resto continua.
# Para ligar de novo: GAMIFICACAO_ATIVA = True no config.py e reiniciar o agendador.
#
# Como rodar:  python agendador.py        (para parar: Ctrl+C)
#
# Versão DEPURADA: procure por [DEPURAÇÃO] para ver cada correção.
# O main.py usa a função forcar_drop_funcionario_especifico() daqui: ela continua
# com o mesmo nome e devolve (sucesso, mensagem) como antes.
# ==============================================================================

# ==============================================================================
# == INÍCIO BLOCO DE CONFIGURAÇÃO DE LOGGING ===================================
# ==============================================================================
import logging
import logging.handlers
import sys
import os

LOG_FILENAME = 'gamificacao_sistema.log'
LOG_FOLDER = 'logs'
LOG_LEVEL = logging.INFO
LOG_FORMAT = '%(asctime)s - %(name)s - %(levelname)s - [%(filename)s:%(lineno)d] - %(message)s'
LOG_MAX_BYTES = 10 * 1024 * 1024
LOG_BACKUP_COUNT = 5

PASTA_DO_PROGRAMA = os.path.dirname(os.path.abspath(__file__))

# [DEPURAÇÃO] O main.py importa este arquivo. Antes, ao importar, o agendador APAGAVA
# a configuração de log do main.py. Agora só configura se ninguém configurou antes.
if not logging.getLogger().handlers:
    log_dir = os.path.join(PASTA_DO_PROGRAMA, LOG_FOLDER)
    try:
        os.makedirs(log_dir, exist_ok=True)
    except OSError as e:
        print(f"Erro ao criar pasta de logs '{log_dir}': {e}", file=sys.stderr)
        log_dir = PASTA_DO_PROGRAMA
    _file_handler = logging.handlers.RotatingFileHandler(
        os.path.join(log_dir, LOG_FILENAME), maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT, encoding='utf-8')
    _console_handler = logging.StreamHandler(sys.stdout)
    logging.basicConfig(level=LOG_LEVEL, format=LOG_FORMAT, handlers=[_file_handler, _console_handler])

logger = logging.getLogger(__name__)
# ==============================================================================
# == FIM BLOCO DE CONFIGURAÇÃO DE LOGGING ======================================
# ==============================================================================

import html
import json
import threading
import time
import unicodedata
from collections import deque
from datetime import datetime, date, timedelta

import requests
import schedule
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

import config
import database
import notificador_telegram

# ------------------------------------------------------------------------------
# Configurações
# ------------------------------------------------------------------------------
# [DEPURAÇÃO] Pastas agora ficam SEMPRE ao lado do programa. Antes eram relativas à
# "pasta atual": iniciado por atalho ou pelo Agendador de Tarefas do Windows, as fotos
# iam parar em outra pasta (ex: C:\Windows\System32\entregas) e o painel não as achava.
PASTA_ENTREGAS = os.path.join(PASTA_DO_PROGRAMA, 'entregas')
PASTA_NOTAS = os.path.join(PASTA_DO_PROGRAMA, 'notas_fiscais')
ARQUIVO_ESTADO = os.path.join(PASTA_DO_PROGRAMA, 'agendador_estado.json')

MAX_MINUTOS_RECUPERAR = 10      # se o robô "travar" alguns minutos, recupera até 10 minutos perdidos
HORARIO_FECHAMENTO = "08:00"
HORARIO_LEMBRETE_COMUNICADOS = "09:00"
HORARIO_DROP = "09:05"
HORARIO_AVISOS_ESTOQUE = "08:30"     # [ALERTAS ESTOQUE] abaixo do mínimo / acabando / listas esquecidas
HORARIO_RESUMO_PRECOS = "08:35"      # [ALERTAS ESTOQUE] segunda-feira: preços que subiram na semana
HORARIO_LEMBRETE_FATURAMENTO = "09:15"   # [FOLHA × FATURAMENTO] faltou lançar o faturamento de ontem?
HORARIO_FECHAMENTO_FOLHA = "09:20"       # [FOLHA × FATURAMENTO] dia 1 (até o 5): fechamento do mês anterior
HORARIO_META_DO_MES = "00:05"            # [GAMIFICAÇÃO DESLIGADA] sem meta cobrindo hoje: cria a do mês (a TV mostra)
HORARIO_AVISO_CLIMA = "10:00"            # [FOLHA × FATURAMENTO] boletim: previsão de hoje + 3 dias × escala
HORARIO_SUGESTAO_AMANHA = "14:00"        # [SUGESTÃO AMANHÃ] quantos freelancers chamar amanhã (sexta: sáb + dom)
HORARIO_ANIVERSARIOS_CLIENTES = "10:00"  # [CLIENTES] 🎂 os aniversariantes do dia entram na fila do número dos clientes
HORARIOS_RESUMO_NOTAS = ("12:00", "18:00")
HORARIO_ESCALA_FIXA = "05:00"            # [ESCALA FIXA] escala os fixos de hoje e dos próximos 14 dias (e de hora em hora)   # [AVISOS LIMPOS] notas novas da SEFAZ: 2 resumos por dia (não 1 aviso por hora)
DIAS_PARA_FECHAMENTO = 5        # o fechamento do mês anterior pode rodar do dia 1 ao dia 5

# --- CONTROLE DE CONCORRÊNCIA ---
# Semáforo: no máximo 3 downloads ao mesmo tempo
download_semaphore = threading.BoundedSemaphore(value=3)
_travas_de_tarefa = {}          # [DEPURAÇÃO] impede a MESMA tarefa rodar 2x ao mesmo tempo
_trava_estado = threading.Lock()

# --- [GAMIFICAÇÃO DESLIGADA 01/2027] a chave (lida na hora: o padrão é DESLIGADA) ---
def gamificacao_ativa():
    """True só com GAMIFICACAO_ATIVA = True no config.py (a loja usa outro programa para a gamificação)."""
    return bool(getattr(config, 'GAMIFICACAO_ATIVA', False))


MSG_GAMIFICACAO_DESLIGADA = ("A gamificação está desligada (a loja usa outro programa). "
                             "Para ligar de novo: GAMIFICACAO_ATIVA = True no config.py.")


# --- MAPA DE ROTEAMENTO DOS DROPS ---
# [DEPURAÇÃO] getattr: se faltar um grupo no config.py, o main.py (que importa este
# arquivo) não quebra mais ao abrir.
_GRUPO_COZINHA = getattr(config, 'COZINHA_GROUP_CHAT_ID', None)
_GRUPO_ATENDIMENTO = getattr(config, 'ATENDIMENTO_GROUP_CHAT_ID', None)
MAPA_SETOR_GRUPO = {
    'cozinha': _GRUPO_COZINHA,
    'producao': _GRUPO_COZINHA,
    'estoque': _GRUPO_COZINHA,
    'atendimento': _GRUPO_ATENDIMENTO,
    'loja': _GRUPO_ATENDIMENTO,
    'caixa': _GRUPO_ATENDIMENTO,
    'salao': _GRUPO_ATENDIMENTO,
}
# (as versões com acento, 'produção' e 'salão', eram desnecessárias: o texto é
#  comparado SEM acento pela função normalizar_texto)


# ==============================================================================
# == FUNÇÕES AUXILIARES ========================================================
# ==============================================================================
def esc(valor):
    """[DEPURAÇÃO] Protege nomes/títulos com < > & (senão o Telegram recusava a mensagem)."""
    return html.escape('' if valor is None else str(valor), quote=False)


def normalizar_texto(texto):
    """Remove acentos e coloca em minúsculas para comparação segura."""
    if not texto:
        return ""
    return unicodedata.normalize('NFKD', str(texto)).encode('ASCII', 'ignore').decode('ASCII').lower()


def dia_semana_sql(dt):
    """Dia da semana no padrão do projeto: 1=Domingo, 2=Segunda ... 7=Sábado."""
    return (dt.weekday() + 1) % 7 + 1


def _para_int(valor, padrao=0):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return padrao


def _para_data(valor):
    """Converte date/datetime/texto 'AAAA-MM-DD' em date (ou None)."""
    if valor is None or valor == '':
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    try:
        return datetime.strptime(str(valor)[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


def _sem_token(texto):
    """[DEPURAÇÃO] Erros de download mostravam a URL com o TOKEN do bot, que ia para o log."""
    token = str(getattr(config, 'TELEGRAM_TOKEN', '') or '')
    texto = str(texto)
    return texto.replace(token, '***TOKEN***') if token else texto


def enviado(resposta):
    """True se o Telegram confirmou o envio."""
    return bool(resposta) and bool(resposta.get('ok'))


def motivo_ausencia_hoje(funcionario, hoje=None):
    """
    Diz se o funcionário está AUSENTE hoje e por quê (ou None se está trabalhando):
    férias/atestado (período de afastamento), folga semanal ou domingo de folga do mês.
    [5x2] Quem responde é o folgas.py (5x2, rodízio, troca do dia, 6x1 do cadastro); se ele falhar, a regra antiga.
    """
    hoje = hoje or date.today()
    try:
        import folgas
        s = folgas.situacao(funcionario, hoje)
        if not s:
            return None
        if s['tipo'] == 'afastamento':
            return "Férias/Atestado"
        if s['tipo'] == 'domingo':
            return f"Folga de Domingo ({(hoje.day - 1) // 7 + 1}º)"
        if s['tipo'] == 'troca':
            return "Folga trocada"
        return "Folga Semanal" if s.get('origem') == '6x1' else f"Folga ({'rodízio' if s.get('origem') == 'rodizio' else '5x2'})"
    except Exception as e:
        logger.error(f"Folgas: erro ao conferir {getattr(funcionario, 'NomeCompleto', '?')} ({_sem_token(e)}); usando o cadastro.")
    dia_sql = dia_semana_sql(hoje)

    ini = _para_data(getattr(funcionario, 'DataInicioAfastamento', None))
    fim = _para_data(getattr(funcionario, 'DataFimAfastamento', None))
    if ini and fim and ini <= hoje <= fim:
        return "Férias/Atestado"

    if _para_int(getattr(funcionario, 'DiaDeFolga', 0)) == dia_sql:
        return "Folga Semanal"

    if dia_sql == 1:  # domingo
        ocorrencia_domingo = (hoje.day - 1) // 7 + 1
        dom_folga = _para_int(getattr(funcionario, 'DomingoFolgaMensal', 0))
        if dom_folga and dom_folga == ocorrencia_domingo:
            return f"Folga de Domingo ({ocorrencia_domingo}º)"
    return None


def executar_com_seguranca(funcao, *args):
    """
    [DEPURAÇÃO] BUG GRAVE: a biblioteca "schedule" NÃO trata erros. Qualquer erro em
    qualquer tarefa (ex: banco fora do ar por 1 minuto, um funcionário excluído no
    meio do fechamento) DERRUBAVA O ROBÔ INTEIRO, e ele ficava parado até alguém
    perceber e abrir de novo. Agora o erro vai para o log e o robô continua.
    """
    try:
        return funcao(*args)
    except Exception as e:
        logger.error(f"Erro na tarefa '{funcao.__name__}': {_sem_token(e)}", exc_info=True)
        return None


def run_threaded(job_func):
    """
    Executa uma tarefa em outra thread (para downloads não travarem o robô).
    [DEPURAÇÃO] Antes, se um download demorasse mais de 1 minuto, a próxima rodada
    começava JUNTO com a anterior e as duas baixavam as mesmas fotos (e avisavam o
    gestor 2 vezes). Agora a mesma tarefa nunca roda duas vezes ao mesmo tempo.
    """
    with _trava_estado:
        trava = _travas_de_tarefa.setdefault(job_func.__name__, threading.Lock())
    if not trava.acquire(blocking=False):
        logger.info(f"'{job_func.__name__}' ainda está rodando; pulando esta rodada.")
        return

    def alvo():
        try:
            executar_com_seguranca(job_func)
        finally:
            trava.release()

    threading.Thread(target=alvo, name=job_func.__name__, daemon=True).start()


# ------------------------------------------------------------------------------
# [DEPURAÇÃO] "Memória" das tarefas diárias (arquivo agendador_estado.json).
# Antes, se o robô fosse aberto depois das 09:05, o Drop do dia NÃO acontecia; e se
# fosse reiniciado às 09:05, o Drop era enviado DUAS vezes.
# ------------------------------------------------------------------------------
def _ler_estado():
    try:
        with open(ARQUIVO_ESTADO, 'r', encoding='utf-8') as f:
            dados = json.load(f)
            return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


def ja_rodou_hoje(nome):
    return _ler_estado().get(nome) == date.today().isoformat()


def marcar_rodou_hoje(nome):
    salvar_no_estado(nome, date.today().isoformat())


def salvar_no_estado(nome, valor):
    with _trava_estado:
        estado = _ler_estado()
        estado[nome] = valor
        try:
            with open(ARQUIVO_ESTADO, 'w', encoding='utf-8') as f:
                json.dump(estado, f, ensure_ascii=False, indent=2)
        except OSError as e:
            logger.warning(f"Não foi possível salvar {ARQUIVO_ESTADO}: {e}")


# ==============================================================================
# == MÓDULO 1: MISSÕES DE GRUPO ================================================
# ==============================================================================
cache_tarefas_enviadas = deque(maxlen=500)


def verificar_e_enviar_tarefas_de_grupo(momento=None):
    """Envia as missões de grupo agendadas para este minuto (com proteção anti-duplicação)."""
    momento = momento or datetime.now()
    agora_hm = momento.strftime('%H:%M')
    chave_dia = momento.strftime('%Y-%m-%d')

    tarefas_para_disparar = database.buscar_tarefas_de_grupo_para_disparar(
        agora_hm, str(dia_semana_sql(momento)), str(momento.day))
    if not tarefas_para_disparar:
        return

    logger.info(f"[{agora_hm}] Encontradas {len(tarefas_para_disparar)} potenciais tarefas de grupo.")

    for tarefa in tarefas_para_disparar:
        atribuicao_id, titulo, pontos, nome_grupo, chat_id, *_ = tarefa

        # Mesma tarefa (título) para o mesmo grupo, no mesmo horário/dia: envia uma vez só
        assinatura_envio = (chat_id, titulo, agora_hm, chave_dia)
        if assinatura_envio in cache_tarefas_enviadas:
            continue

        if not chat_id:
            logger.error(f"ERRO: O grupo '{nome_grupo}' não tem Chat ID cadastrado!")
            continue

        # [DEPURAÇÃO] Mensagem em HTML com o título protegido. No formato antigo (Markdown),
        # um "_" no título (ex: "Limpar_freezer") fazia o Telegram recusar a missão.
        mensagem = (
            "🚨 <b>Nova Missão para a Equipe!</b> 🚨\n\n"
            f"<b>Tarefa:</b> {esc(titulo)}\n"
            f"<b>Recompensa:</b> {esc(pontos)} pontos\n\n"
            "O primeiro a aceitar fica responsável pela entrega <b>de hoje</b>. Quem vai encarar?"
        )
        reply_markup = InlineKeyboardMarkup(
            [[InlineKeyboardButton("✅ Eu aceito o desafio!", callback_data=f"aceitar_tarefa_{atribuicao_id}")]])

        resposta = notificador_telegram.enviar_mensagem_com_botao(chat_id, mensagem, reply_markup, 'HTML')
        # [DEPURAÇÃO] Antes escrevia "SUCESSO" mesmo quando o Telegram recusava.
        if enviado(resposta):
            cache_tarefas_enviadas.append(assinatura_envio)
            logger.info(f"Missão '{titulo}' enviada para '{nome_grupo}' às {agora_hm}.")
        else:
            logger.error(f"Missão '{titulo}' NÃO foi entregue ao grupo '{nome_grupo}': "
                         f"{(resposta or {}).get('description')}")


# ==============================================================================
# == MÓDULO 2: INÍCIO DA JORNADA ===============================================
# ==============================================================================
_inicio_jornada_enviado = set()   # (FuncionarioID, data) - evita aviso repetido no mesmo dia


def _lista_tarefas_html(tarefas, com_tipo=False, com_pontos=True):
    linhas = []
    for tarefa in tarefas:
        tipo = ""
        if com_tipo:
            tipo = " (Especial)" if getattr(tarefa, 'Tipo', '') == 'Unica' else f" ({esc(getattr(tarefa, 'Tipo', ''))})"
        pontos = f" - <i>{esc(tarefa.Pontos)} pts</i>" if com_pontos else ""
        linhas.append(f"  - {esc(tarefa.Titulo)}{tipo}{pontos}")
    return "\n".join(linhas) + "\n"


def verificar_inicio_jornada(momento=None):
    """Avisa os funcionários que estão começando a jornada neste minuto."""
    momento = momento or datetime.now()
    agora = momento.strftime('%H:%M')

    funcionarios_para_notificar = database.buscar_funcionarios_por_horario(agora)
    if not funcionarios_para_notificar:
        return

    logger.info(f"[{agora}] {len(funcionarios_para_notificar)} funcionário(s) iniciando a jornada!")
    for funcionario in funcionarios_para_notificar:
        chave = (funcionario.FuncionarioID, momento.date())
        if chave in _inicio_jornada_enviado:
            continue
        # [DEPURAÇÃO] Quem está de FÉRIAS/ATESTADO ou no domingo de folga recebia
        # "bom dia, estes são seus desafios" todos os dias. (O banco só olhava a folga semanal.)
        ausencia = motivo_ausencia_hoje(funcionario, momento.date())
        if ausencia:
            logger.info(f"--> {funcionario.NomeCompleto} está ausente hoje ({ausencia}); sem aviso de jornada.")
            continue

        tarefas_do_dia = database.listar_tarefas_do_dia_por_funcionario(funcionario.FuncionarioID)
        mensagem = f"Olá, <b>{esc(funcionario.NomeCompleto)}</b>! 🌤️\n\n"
        if not tarefas_do_dia:
            mensagem += "Você não tem nenhuma tarefa recorrente para hoje. Tenha um excelente dia de trabalho! ✨"
        else:
            mensagem += "Estes são os seus desafios de hoje:\n\n"
            mensagem += _lista_tarefas_html(tarefas_do_dia, com_tipo=True)
            mensagem += "\nUse o comando /tarefas para começar. Bom trabalho! 💪"

        if enviado(notificador_telegram.enviar_mensagem(funcionario.ChatIDTelegram, mensagem)):
            _inicio_jornada_enviado.add(chave)
            logger.info(f"--> Início de jornada enviado para {funcionario.NomeCompleto}.")
        else:
            logger.warning(f"--> Início de jornada NÃO entregue para {funcionario.NomeCompleto}.")


# ==============================================================================
# == MÓDULO 3: LEMBRETES INTERMEDIÁRIOS ========================================
# ==============================================================================
def verificar_lembretes_intermediarios():
    """Lembrete no meio do expediente (3h e 6h depois do início)."""
    agora = datetime.now().strftime('%H:%M')
    funcionarios_para_lembrar = database.buscar_funcionarios_para_lembrete(agora)
    if not funcionarios_para_lembrar:
        return

    logger.info(f"[{agora}] {len(funcionarios_para_lembrar)} funcionário(s) para enviar LEMBRETE!")
    for funcionario in funcionarios_para_lembrar:
        if motivo_ausencia_hoje(funcionario):
            continue
        tarefas_pendentes = database.listar_tarefas_do_dia_por_funcionario(funcionario.FuncionarioID)
        if not tarefas_pendentes:
            logger.info(f"--> {funcionario.NomeCompleto} está com tudo em dia! Nenhum lembrete necessário.")
            continue

        mensagem = (f"Olá, <b>{esc(funcionario.NomeCompleto)}</b>! 👋 Só um lembrete amigável sobre "
                    "seus desafios de hoje que ainda estão em aberto:\n\n")
        mensagem += _lista_tarefas_html(tarefas_pendentes)
        mensagem += "\nUse o comando /tarefas para iniciar uma delas."
        mensagem += "\n\nContinue com o ótimo trabalho! Você consegue! 🚀"
        if not enviado(notificador_telegram.enviar_mensagem(funcionario.ChatIDTelegram, mensagem)):
            logger.warning(f"--> Lembrete NÃO entregue para {funcionario.NomeCompleto}.")


# ==============================================================================
# == MÓDULO 4: FIM DA JORNADA ==================================================
# ==============================================================================
def verificar_fim_jornada():
    """Resumo de fim de expediente com o convite para avaliar o dia."""
    agora = datetime.now().strftime('%H:%M')
    funcionarios_para_resumo = database.buscar_funcionarios_para_resumo_final(agora)
    if not funcionarios_para_resumo:
        return

    logger.info(f"[{agora}] {len(funcionarios_para_resumo)} funcionário(s) finalizando a jornada!")
    for funcionario in funcionarios_para_resumo:
        if motivo_ausencia_hoje(funcionario):
            continue
        tarefas_pendentes = database.listar_tarefas_do_dia_por_funcionario(funcionario.FuncionarioID)

        mensagem = f"<b>{esc(funcionario.NomeCompleto)}</b>, fim de expediente! 🌆\n\n"
        if not tarefas_pendentes:
            mensagem += "Você concluiu todos os seus desafios de hoje. Trabalho incrível! 🏆\n\n"
        else:
            mensagem += "Obrigado pelo seu esforço hoje! 🙌\n\nAs seguintes tarefas ficaram pendentes:\n"
            mensagem += _lista_tarefas_html(tarefas_pendentes, com_pontos=False) + "\n"
        mensagem += "Sua opinião é muito importante para nós! Como você avalia seu dia de trabalho hoje?"

        reply_markup = InlineKeyboardMarkup([[InlineKeyboardButton("⭐ Avaliar meu dia", callback_data="avaliar_dia")]])
        # [DEPURAÇÃO] 'HTML': antes esta mensagem (escrita em HTML) era enviada em modo
        # Markdown e o funcionário via "<b>Ana</b>" na tela.
        resposta = notificador_telegram.enviar_mensagem_com_botao(funcionario.ChatIDTelegram, mensagem, reply_markup, 'HTML')
        if enviado(resposta):
            logger.info(f"--> Resumo de fim de jornada enviado para {funcionario.NomeCompleto}.")
        else:
            logger.warning(f"--> Resumo de fim de jornada NÃO entregue para {funcionario.NomeCompleto}.")


# ==============================================================================
# == MÓDULO 5: DROP DE TAREFAS (FOLGAS / FÉRIAS) ===============================
# ==============================================================================
def _grupo_destino(setor_tarefa, cargo_funcionario):
    """Escolhe o grupo do Telegram: primeiro pelo setor da tarefa, depois pelo cargo."""
    for texto in (normalizar_texto(setor_tarefa), normalizar_texto(cargo_funcionario)):
        for chave, chat_id in MAPA_SETOR_GRUPO.items():
            if chave in texto and chat_id:
                return chat_id
    return getattr(config, 'FOLGA_GROUP_CHAT_ID', None)


def _mensagem_drop(titulo_html, subtitulo_html, itens, texto_botao, rodape_html):
    """Monta a mensagem do Drop e os botões. itens = [(tarefa, linha_extra_html)]."""
    mensagem = f"{titulo_html}\n\n{subtitulo_html}\n━━━━━━━━━━━━━━━━━━\n"
    teclado = []
    for i, (tarefa, extra) in enumerate(itens, 1):
        mensagem += f"{i}️⃣ <b>{esc(tarefa.Titulo)}</b>\n     └ {extra}💰 <b>{esc(tarefa.Pontos)} pts</b>\n\n"
        teclado.append([InlineKeyboardButton(f"🚀 {texto_botao} {i}", callback_data=f"aceitar_folga_{tarefa.TarefaID}")])
    mensagem += rodape_html
    return mensagem, InlineKeyboardMarkup(teclado)


def verificar_e_delegar_tarefas_de_folga(forcar=False):
    """
    Verifica folgas fixas, domingos de folga e afastamentos (férias/atestado),
    junta as tarefas dessas pessoas e envia o 'Drop' para os grupos.
    """
    if not forcar and ja_rodou_hoje('drop'):
        logger.info("Drop de hoje já foi enviado. Nada a fazer.")
        return

    logger.info("🎲 Verificando Ausências (Folgas/Férias) para Drop...")
    hoje = date.today()
    dia_sql = dia_semana_sql(hoje)

    todos_funcionarios = database.listar_funcionarios() or []
    ausentes = []
    for f in todos_funcionarios:
        motivo = motivo_ausencia_hoje(f, hoje)
        if motivo:
            ausentes.append((f, motivo))
            logger.info(f"--> Ausência detectada: {f.NomeCompleto} ({motivo})")

    marcar_rodou_hoje('drop')
    if not ausentes:
        logger.info("--> Ninguém de folga ou afastado hoje. Drop cancelado.")
        return

    drop_por_grupo = {}
    for funcionario, motivo in ausentes:
        tarefas_do_dia = database.buscar_tarefas_recorrentes_agendadas_para_hoje(funcionario.FuncionarioID, str(dia_sql))
        if not tarefas_do_dia:
            logger.info(f"--> {funcionario.NomeCompleto} está ausente, mas não tinha tarefas agendadas para hoje.")
            continue
        for tarefa in tarefas_do_dia:
            chat_destino = _grupo_destino(getattr(tarefa, 'Setor', ''), getattr(funcionario, 'Cargo', ''))
            drop_por_grupo.setdefault(chat_destino, []).append((tarefa, funcionario, motivo))

    for chat_id, itens in drop_por_grupo.items():
        if not chat_id:
            logger.error(f"Drop com {len(itens)} tarefa(s) sem grupo de destino (confira FOLGA_GROUP_CHAT_ID no config.py).")
            continue
        linhas = []
        for tarefa, funcionario, motivo in itens:
            primeiro_nome = (funcionario.NomeCompleto or '?').split()[0]
            tag = "🌴" if ("Férias" in motivo or "Atestado" in motivo) else "🏠"
            linhas.append((tarefa, f"{tag} <b>{esc(primeiro_nome)}</b> |  "))

        mensagem, teclado = _mensagem_drop(
            "⚡ <b>DROP DE TAREFAS LIBERADO!</b> ⚡",
            f"Equipe reduzida hoje (Folgas/Férias). Temos <b>{len(itens)} missões extras</b> disponíveis!",
            linhas, "Pegar Missão", "👇 <b>Ajude a equipe e ganhe pontos extras:</b>")

        resposta = notificador_telegram.enviar_mensagem_com_botao(chat_id, mensagem, teclado, 'HTML')
        if enviado(resposta):
            logger.info(f"--> Drop enviado com sucesso para grupo {chat_id} ({len(itens)} tarefas).")
        else:
            logger.error(f"--> Drop NÃO entregue ao grupo {chat_id}: {(resposta or {}).get('description')}")


def forcar_drop_funcionario_especifico(funcionario_id):
    """
    Usado pelo main.py (botão do gestor) quando alguém falta de última hora.
    Devolve (sucesso, mensagem_para_a_tela).
    """
    if not gamificacao_ativa():                      # [GAMIFICAÇÃO DESLIGADA] não manda nada ao grupo
        return False, MSG_GAMIFICACAO_DESLIGADA
    logger.info(f"--> Iniciando Drop Manual para FuncionarioID: {funcionario_id}...")
    try:
        funcionario = database.buscar_funcionario_por_id(funcionario_id)
        if not funcionario:
            return False, "Funcionário não encontrado."

        hoje_dt = datetime.now()
        tarefas_do_dia = database.buscar_tarefas_recorrentes_agendadas_para_hoje(funcionario_id, str(dia_semana_sql(hoje_dt)))
        if not tarefas_do_dia:
            return False, (f"O funcionário {funcionario.NomeCompleto} não tem tarefas agendadas "
                           f"para hoje ({hoje_dt.strftime('%d/%m')}).")

        # Grupo: primeiro pelo cargo, depois pelo setor da primeira tarefa
        chat_destino = None
        for texto in (normalizar_texto(getattr(funcionario, 'Cargo', '')),
                      normalizar_texto(getattr(tarefas_do_dia[0], 'Setor', ''))):
            for chave, chat_id in MAPA_SETOR_GRUPO.items():
                if chave in texto and chat_id:
                    chat_destino = chat_id
                    break
            if chat_destino:
                break
        chat_destino = chat_destino or getattr(config, 'FOLGA_GROUP_CHAT_ID', None)
        if not chat_destino:
            return False, "Nenhum grupo de destino configurado (confira FOLGA_GROUP_CHAT_ID no config.py)."

        mensagem, teclado = _mensagem_drop(
            "🚨 <b>DROP DE TAREFAS (AUSÊNCIA IMPREVISTA)</b> 🚨",
            f"O colaborador <b>{esc(funcionario.NomeCompleto)}</b> não poderá comparecer/continuar hoje.\n"
            f"Temos <b>{len(tarefas_do_dia)} missões</b> que precisam ser cobertas!",
            [(t, "") for t in tarefas_do_dia], "Assumir Missão",
            "👇 <b>Quem pode cobrir e ganhar esses pontos?</b>")

        resposta = notificador_telegram.enviar_mensagem_com_botao(chat_destino, mensagem, teclado, 'HTML')
        # [DEPURAÇÃO] Antes a tela do gestor dizia "sucesso" mesmo quando o Telegram recusava.
        if enviado(resposta):
            logger.info(f"--> Drop manual enviado para grupo {chat_destino}.")
            return True, f"Drop enviado com sucesso para o grupo (ChatID: {chat_destino})!"
        motivo = (resposta or {}).get('description', 'sem resposta')
        return False, f"O Telegram não aceitou o envio: {motivo}"
    except Exception as e:
        logger.error(f"Erro no Drop Manual: {_sem_token(e)}", exc_info=True)
        return False, f"Erro ao enviar o Drop: {_sem_token(e)}"


# ==============================================================================
# == MÓDULO 6: FECHAMENTO MENSAL ===============================================
# ==============================================================================
PREMIOS_COZINHA = [
    "🏆 1 Pote 2L + Cobertura + Casquinhas (Kit Família)",
    "🥈 1 Taça Especial do Cardápio (Para comer na loja)",
    "🥉 1 Milkshake Grande ou Açaí 500ml",
]
PREMIOS_LOJA = [
    "🏆 1 Torta de Sorvete inteira (ou Pote Especial)",
    "🥈 1 Fondue ou Taça Especial",
    "🥉 1 Pote Pop para levar para casa",
]


def _processar_setor_fechamento(nome_setor, filtro_db, lista_premios, fim_mes_passado):
    logger.info(f"--> Processando ranking: {nome_setor}...")
    ranking = database.calcular_ranking_desempenho(data_final_calculo=fim_mes_passado, setor_filtro=filtro_db)
    if not ranking:
        logger.info(f"   -> Sem dados para {nome_setor}.")
        return

    database.salvar_historico_ranking(ranking)

    # [DEPURAÇÃO] Mensagens em HTML (antes com ** que apareciam como asteriscos)
    texto_gestores = f"🎉 <b>Fechamento {esc(nome_setor)}: Pódio Final!</b> 🎉\n\n"
    vencedores = []
    for i, vencedor in enumerate(ranking[:len(lista_premios)]):
        premio = lista_premios[i]
        texto_gestores += (f"{i + 1}º: {esc(vencedor['NomeCompleto'])} ({esc(vencedor['Desempenho'])}%)\n"
                           f"   - Prêmio: {esc(premio)}\n")
        vencedores.append({'dados': vencedor, 'premio': premio, 'posicao': i + 1})

    if not enviado(notificador_telegram.enviar_mensagem(getattr(config, 'GESTOR_GROUP_CHAT_ID', None), texto_gestores)):
        logger.error(f"Pódio de {nome_setor} NÃO foi entregue ao grupo de gestores.")

    for vencedor in vencedores:
        dados = vencedor['dados']
        # [DEPURAÇÃO] Funcionário excluído depois do mês -> antes dava erro e INTERROMPIA
        # o fechamento (os outros vencedores e o setor seguinte ficavam sem aviso).
        funcionario = database.buscar_funcionario_por_id(dados['FuncionarioID'])
        chat_id = getattr(funcionario, 'ChatIDTelegram', None) if funcionario else None
        if not chat_id:
            logger.warning(f"Vencedor {dados['NomeCompleto']} sem Telegram cadastrado; aviso não enviado.")
            continue
        texto_vencedor = (f"🎉🎊 <b>PARABÉNS, {esc(dados['NomeCompleto'])}!</b> 🎊🎉\n\n"
                          f"Você foi destaque no ranking de <b>{esc(nome_setor)}</b>!\n\n"
                          f"Sua Posição: <b>{vencedor['posicao']}º Lugar</b>\n"
                          f"Sua Recompensa: <b>{esc(vencedor['premio'])}</b>\n\n"
                          "Procure a gestão para retirar seu prêmio!")
        notificador_telegram.enviar_mensagem(chat_id, texto_vencedor)


def executar_fechamento_mensal():
    """Executa o fechamento do mês anterior, separado por setores (Cozinha e Loja)."""
    logger.info("🏆 INICIANDO ROTINA DE FECHAMENTO MENSAL! 🏆")
    hoje = date.today()
    fim_mes_passado = hoje.replace(day=1) - timedelta(days=1)

    if database.verificar_se_fechamento_ja_rodou(fim_mes_passado.year, fim_mes_passado.month):
        logger.info(f"--> O fechamento de {fim_mes_passado.month}/{fim_mes_passado.year} já foi executado.")
        return

    # [DEPURAÇÃO] Cada setor protegido: um erro na Cozinha não impede mais o da Loja
    executar_com_seguranca(_processar_setor_fechamento, "Cozinha", "Cozinha", PREMIOS_COZINHA, fim_mes_passado)
    executar_com_seguranca(_processar_setor_fechamento, "Atendimento/Loja", "Loja", PREMIOS_LOJA, fim_mes_passado)
    logger.info("✅ FECHAMENTO MENSAL CONCLUÍDO! ✅")


def verificar_e_executar_fechamento():
    """
    Roda todo dia às 08:00 (e quando o robô é aberto).
    [DEPURAÇÃO] Antes só rodava se o robô estivesse ligado exatamente no DIA 1 às 08:00.
    Se o computador estivesse desligado nessa hora, o mês ficava SEM fechamento.
    Agora tenta do dia 1 ao dia 5 (o banco impede fazer duas vezes o mesmo mês).
    """
    if date.today().day <= DIAS_PARA_FECHAMENTO:
        executar_fechamento_mensal()
    else:
        logger.info("Verificação de fechamento: fora dos primeiros dias do mês. Nenhuma ação necessária.")


# ==============================================================================
# == MÓDULO 7: LEMBRETE DE COMUNICADOS =========================================
# ==============================================================================
def verificar_e_enviar_lembretes_comunicados(forcar=False):
    """Lembra quem está há mais de 24h sem dar 'ciente' num comunicado."""
    if not forcar and ja_rodou_hoje('lembretes_comunicados'):
        return
    logger.info("Verificando lembretes de comunicados...")
    pendencias = database.buscar_assinaturas_pendentes_antigas(horas_atras=24)
    marcar_rodou_hoje('lembretes_comunicados')
    if not pendencias:
        logger.info("--> Nenhum lembrete de comunicado a ser enviado.")
        return

    logger.info(f"--> Encontradas {len(pendencias)} pendências de comunicados para lembrar!")
    for pendencia in pendencias:
        data_envio = pendencia.DataEnvio.strftime('%d/%m/%Y') if hasattr(pendencia.DataEnvio, 'strftime') else str(pendencia.DataEnvio or '')[:10]
        mensagem = (
            f"Olá, <b>{esc(pendencia.NomeCompleto)}</b>! 👋\n\n"
            "Só um lembrete amigável de que o seguinte comunicado ainda aguarda sua confirmação de ciência:\n\n"
            f"📄 <b>Título:</b> {esc(pendencia.Titulo)}\n"
            f"🗓️ <b>Enviado em:</b> {esc(data_envio)}\n\n"
            "Envie /tarefas (ou qualquer comando) ao bot para aparecer o botão de ciência. Obrigado!"
        )
        if enviado(notificador_telegram.enviar_mensagem(pendencia.ChatIDTelegram, mensagem)):
            logger.info(f"--> Lembrete sobre '{pendencia.Titulo}' enviado para {pendencia.NomeCompleto}.")


# ==============================================================================
# == MÓDULO 9: AVISOS DO ESTOQUE (Telegram) ====================================
# ==============================================================================
def verificar_avisos_estoque(forcar=False):
    """
    Todo dia: abaixo do mínimo, acabando em 2 dias e listas do app esquecidas (alertas_estoque.py).
    [AVISOS LIMPOS] Só o que ENTROU na lista desde o último aviso (antes repetia tudo, todo dia);
    o que continua vira uma linha. Nada novo: nenhuma mensagem (na segunda, um lembrete curto).
    """
    if not forcar and ja_rodou_hoje('avisos_estoque'):
        return
    import alertas_estoque
    if not alertas_estoque.aviso_ligado('estoque'):
        marcar_rodou_hoje('avisos_estoque')
        logger.info("Avisos do estoque: desligado na página 📣 Avisos.")
        return
    texto, avisados = alertas_estoque.montar_avisos_do_dia(_ler_estado().get('avisos_estoque_avisados'))
    if texto and not alertas_estoque.enviar(texto):
        logger.error("Avisos do estoque: o envio falhou (tenta de novo quando o robô for reiniciado).")
        return
    salvar_no_estado('avisos_estoque_avisados', avisados)
    marcar_rodou_hoje('avisos_estoque')
    logger.info("Avisos do estoque: " + ("enviados." if texto else "nada para avisar hoje."))


def verificar_resumo_precos(forcar=False):
    """Segunda-feira: maiores aumentos de preço das notas importadas desde o último resumo."""
    if not forcar and (date.today().weekday() != 0 or ja_rodou_hoje('resumo_precos')):
        return
    import alertas_estoque
    if not alertas_estoque.aviso_ligado('precos'):           # [AVISOS LIMPOS]
        marcar_rodou_hoje('resumo_precos')
        return
    desde = _ler_estado().get('resumo_precos_ultima_nota')
    if desde is None:      # primeira vez: notas emitidas nos últimos 7 dias
        texto, maior = alertas_estoque.montar_resumo_precos(desde_data=date.today() - timedelta(days=7))
    else:
        texto, maior = alertas_estoque.montar_resumo_precos(desde_nota_id=int(desde))
    if texto and not alertas_estoque.enviar(texto):
        logger.error("Resumo de preços: o envio falhou (tenta de novo quando o robô for reiniciado).")
        return
    salvar_no_estado('resumo_precos_ultima_nota', maior)
    marcar_rodou_hoje('resumo_precos')
    logger.info("Resumo de preços: " + ("enviado." if texto else "nenhum aumento na semana."))


# ==============================================================================
# == MÓDULO 10: XML DAS NOTAS DE COMPRA (SEFAZ, certificado A1) =================
# ==============================================================================
def buscar_xml_sefaz():
    """
    De hora em hora: baixa os XMLs novos (nfe_distribuicao.py). [AVISOS LIMPOS] As notas novas entram numa
    fila e vão no resumo das 12h e das 18h (verificar_resumo_notas); erros e certificado continuam na hora.
    """
    import nfe_distribuicao as nd
    if not nd.configurado():
        return
    import alertas_estoque
    try:
        r = nd.buscar_notas()
    except nd.ErroNFe as e:
        logger.error(f"XML da SEFAZ: {e}")
        if not ja_rodou_hoje('aviso_erro_sefaz'):          # avisa no máximo 1 vez por dia
            marcar_rodou_hoje('aviso_erro_sefaz')
            alertas_estoque.enviar(f"⚠️ <b>Busca automática de XML da SEFAZ</b>\n{esc(e)}")
        return
    logger.info("XML da SEFAZ: " + nd.texto_resumo(r).replace("\n", " | "))
    if r.get('sem_ciencia') and not ja_rodou_hoje('aviso_ciencia_sefaz'):
        marcar_rodou_hoje('aviso_ciencia_sefaz')
        alertas_estoque.enviar(f"⚠️ <b>XML da SEFAZ</b>: {r['sem_ciencia']} nota(s) sem a Ciência da Operação registrada. "
                               "O robô tenta de novo de hora em hora; se continuar amanhã, avise o Claude (detalhe no log).")
    if r['novas']:
        guardar_notas_para_o_resumo(r['novas'])
    verificar_resumo_notas()                   # se o robô passou do horário (12h/18h) sem mandar, manda agora
    if not ja_rodou_hoje('aviso_certificado'):
        marcar_rodou_hoje('aviso_certificado')
        try:
            dias = nd.dias_para_vencer_certificado()
            if dias <= 30:
                alertas_estoque.enviar(f"⚠️ O certificado digital A1 vence em <b>{dias} dia(s)</b>. "
                                       "Renove para a busca de XML continuar funcionando.")
        except nd.ErroNFe:
            pass


MAX_DANFES_POR_AVISO = 5     # [DANFE] mais que isso numa rodada: o resto fica no app / no PC
MAX_NOTAS_NA_FILA = 200      # [AVISOS LIMPOS] proteção: a fila do resumo nunca cresce sem limite
_trava_resumo_notas = threading.Lock()     # o resumo roda pelo relógio (12h/18h) e pela busca de hora em hora


def guardar_notas_para_o_resumo(novas):
    """[AVISOS LIMPOS] Notas novas da SEFAZ esperam o próximo resumo (12h ou 18h). Sem repetir a mesma chave."""
    with _trava_resumo_notas:
        fila = _ler_estado().get('notas_novas_fila') or []
        chaves = {n.get('chave') for n in fila}
        for n in novas:
            if n.get('chave') not in chaves:
                fila.append({'chave': n.get('chave'), 'emitente': n.get('emitente') or '', 'valor': n.get('valor')})
                chaves.add(n.get('chave'))
        salvar_no_estado('notas_novas_fila', fila[-MAX_NOTAS_NA_FILA:])


def _turno_do_resumo_notas(agora):
    """'2026-10-10 18:00': o último horário de resumo que já passou hoje (None antes do primeiro)."""
    passados = [h for h in HORARIOS_RESUMO_NOTAS if f"{agora:%H:%M}" >= h]
    return f"{agora.date().isoformat()} {passados[-1]}" if passados else None


def montar_resumo_notas(fila, textos_orcamentos, com_danfe):
    """[AVISOS LIMPOS] Uma mensagem: notas novas + produtos novos para a franquia + orçamentos que chegaram."""
    linhas = []
    if fila:
        linhas.append(f"📥 <b>{len(fila)} nota(s) nova(s) da SEFAZ</b>")
        linhas += [f"• {esc(n['emitente'] or 'Fornecedor')} · {nd_reais(n['valor'])}" for n in fila[:25]]
        if len(fila) > 25:
            linhas.append(f"<i>… e mais {len(fila) - 25}</i>")
        try:                                   # [CADASTRO FRANQUIA] produto novo precisa ser cadastrado antes de chegar
            import cadastro_franquia
            novos = cadastro_franquia.produtos_novos_nas_notas([n['chave'] for n in fila])
            if novos:
                linhas.append(f"🏷️ <b>{novos} produto(s) novo(s)</b> nestas notas: cadastre na aba <b>🏷️ Cadastro Franquia</b>.")
        except Exception as e:
            logger.error(f"Cadastro na franquia: contar produtos novos das notas falhou: {e}", exc_info=True)
    if textos_orcamentos:
        linhas += ([''] if linhas else []) + list(textos_orcamentos)
    if not linhas:
        return None
    if fila:
        dica = "Dar entrada: Gestão de Estoque › aba 3 › Notas baixadas da SEFAZ"
        if com_danfe:
            dica += (" · DANFE em anexo" if len(fila) <= MAX_DANFES_POR_AVISO else
                     f" · DANFE das {MAX_DANFES_POR_AVISO} primeiras em anexo (as outras no app › Receber)")
        linhas += ['', f"<i>{dica}.</i>"]
    return "\n".join(linhas)


def verificar_resumo_notas(agora=None):
    """
    [AVISOS LIMPOS] 12h e 18h: um resumo com as notas novas desde o último (fila do buscar_xml_sefaz), os
    orçamentos cuja nota chegou e, logo depois, o DANFE de cada nota (até 5). Cada parte pode ser desligada
    na página 📣 Avisos (desligada: o que estava esperando é descartado, não acumula).
    """
    agora = agora or datetime.now()
    turno = _turno_do_resumo_notas(agora)
    if not turno:
        return
    import alertas_estoque
    with _trava_resumo_notas:
        estado = _ler_estado()
        if (estado.get('resumo_notas_turno') or '') >= turno:     # já mandou este horário (ou um mais novo)
            return
        fila = (estado.get('notas_novas_fila') or []) if alertas_estoque.aviso_ligado('notas') else []
        orc_ligado = alertas_estoque.aviso_ligado('orcamentos')
        textos_orc = list(estado.get('orcamentos_textos_pendentes') or []) if orc_ligado else []   # do envio que falhou
        try:                                   # [ORÇAMENTOS] nota chegou para um orçamento enviado: o que veio diferente
            import orcamentos
            pendentes = orcamentos.avisos_pendentes()          # marca como avisados (desligado: não manda)
            if orc_ligado:
                textos_orc += [t for _, t in pendentes]
        except ImportError:
            pass
        except Exception as e:
            logger.error(f"Orçamentos: aviso das notas que chegaram falhou: {e}", exc_info=True)
        com_danfe = bool(fila) and alertas_estoque.aviso_ligado('danfe')
        texto = montar_resumo_notas(fila, textos_orc, com_danfe)
        if texto and not alertas_estoque.enviar(texto):
            logger.error("Resumo das notas: o envio falhou (tenta de novo na próxima busca da SEFAZ).")
            if textos_orc:                     # os orçamentos já ficaram marcados: não se perdem no próximo
                salvar_no_estado('orcamentos_textos_pendentes', textos_orc)
            return
        salvar_no_estado('notas_novas_fila', [])
        salvar_no_estado('orcamentos_textos_pendentes', [])
        salvar_no_estado('resumo_notas_turno', turno)
    if com_danfe:
        enviar_danfes(fila[:MAX_DANFES_POR_AVISO])
    if texto:
        logger.info(f"Resumo das notas ({turno[-5:]}): {len(fila)} nota(s), {len(textos_orc)} orçamento(s).")


def enviar_danfes(novas):
    """[DANFE] O PDF de cada nota nova vai junto com o aviso (pelo mesmo canal: WhatsApp e/ou Telegram)."""
    import alertas_estoque
    try:
        import danfe
    except ImportError:
        return
    for n in novas:
        try:
            caminho, dados = danfe.gerar(chave=n.get('chave'))
        except Exception as e:                  # sem a biblioteca, XML só com o resumo...: o aviso em texto já foi
            logger.warning(f"DANFE da nota {n.get('chave')}: {e}")
            continue
        legenda = (f"📄 DANFE · NF {esc(dados.get('numero') or '')} · {esc(dados.get('emitente') or n.get('emitente') or '')}"
                   + (f" · {nd_reais(dados.get('valor'))}" if dados.get('valor') else ""))
        if not alertas_estoque.enviar_arquivo(caminho, danfe.nome_arquivo(dados), legenda):
            logger.error(f"DANFE da nota {n.get('chave')}: não foi aceito em nenhum canal.")


def nd_reais(valor):
    try:
        import nfe_distribuicao as nd
        return nd._reais(valor)
    except Exception:
        return f"R$ {valor}"


# ==============================================================================
# == MÓDULO 11: FOLHA × FATURAMENTO × CLIMA =====================================
# ==============================================================================
CLIMA_A_CADA_HORAS = 3


def verificar_folha_faturamento(agora=None):
    """
    De hora em hora: (1) a cada 3 horas, busca o clima (previsão + dias que faltam no histórico);
    (2) quando o faturamento de um dia é lançado na Gamificação, manda o resumo no Telegram
    (folha do dia, mês até ali, clima e a previsão). Dias lançados atrasados vão juntos numa
    mensagem só. O de HOJE só depois das 21h (o dia já fechou).
    """
    try:
        import clima
        import folha_faturamento as ff
    except ImportError:
        return
    import alertas_estoque
    agora = agora or datetime.now()
    estado = _ler_estado()
    try:
        ultimo = datetime.fromisoformat(estado['clima_atualizado_em']) if estado.get('clima_atualizado_em') else None
    except ValueError:
        ultimo = None
    if not ultimo or agora - ultimo >= timedelta(hours=CLIMA_A_CADA_HORAS):
        try:
            clima.atualizar(hoje=agora.date())
            primeiro = ff.primeiro_faturamento()
            if primeiro:
                clima.completar_historico(primeiro, hoje=agora.date())
            salvar_no_estado('clima_atualizado_em', agora.isoformat(timespec='seconds'))
        except Exception as e:
            logger.warning(f"Clima: {e}")
    enviados = estado.get('folha_resumo_enviados')
    pendentes = ff.dias_para_avisar(enviados or [], agora)
    if enviados is None:
        # primeira vez: não manda a semana inteira; só o dia mais recente (se for de ontem ou hoje)
        recentes = [d for d in pendentes if d >= agora.date() - timedelta(days=1)][-1:]
        enviados = [d.isoformat() for d in pendentes if d not in recentes]
        salvar_no_estado('folha_resumo_enviados', enviados)
        pendentes = recentes
    if not pendentes:
        return
    if not alertas_estoque.aviso_ligado('faturamento'):     # [AVISOS LIMPOS] desligado: conta como avisado
        salvar_no_estado('folha_resumo_enviados', sorted(set(enviados) | {d.isoformat() for d in pendentes})[-60:])
        return
    if alertas_estoque.enviar(ff.texto_telegram(pendentes, agora)):
        salvar_no_estado('folha_resumo_enviados', sorted(set(enviados) | {d.isoformat() for d in pendentes})[-60:])
        logger.info(f"Folha × Faturamento: resumo enviado ({', '.join(f'{d:%d/%m}' for d in pendentes)}).")


def verificar_lembrete_faturamento():
    """09:15: se faltou lançar o faturamento de algum dos últimos 7 dias (sem contar os atípicos), avisa."""
    if ja_rodou_hoje('lembrete_faturamento'):
        return
    try:
        import folha_faturamento as ff
    except ImportError:
        return
    import alertas_estoque
    if not alertas_estoque.aviso_ligado('lembrete'):         # [AVISOS LIMPOS]
        marcar_rodou_hoje('lembrete_faturamento')
        return
    faltam = ff.dias_sem_faturamento()
    if faltam and not alertas_estoque.enviar(ff.texto_lembrete(faltam)):
        return                                   # Telegram falhou: tenta de novo na recuperação/amanhã
    marcar_rodou_hoje('lembrete_faturamento')


def verificar_meta_do_mes():
    """[GAMIFICAÇÃO DESLIGADA] 00:05 (e ao ligar o robô): a meta do mês nasce sozinha no dia 1º, com o valor da última
    meta; a TV mostra a meta desde o começo do mês (folha_faturamento.garantir_meta_do_mes)."""
    try:
        import folha_faturamento as ff
    except ImportError:
        return
    ff.garantir_meta_do_mes()


def verificar_fechamento_folha():
    """Dia 1 (esperando até o dia 5 pelos faturamentos atrasados): fechamento do mês anterior no Telegram."""
    if ja_rodou_hoje('fechamento_folha_verificado'):
        return
    try:
        import folha_faturamento as ff
    except ImportError:
        return
    import alertas_estoque
    estado = _ler_estado()
    mes = ff.fechamento_pendente(ultimo_enviado=estado.get('fechamento_folha'))
    if mes:
        texto = ff.texto_fechamento(ff.fechamento(*mes)) if alertas_estoque.aviso_ligado('faturamento') else None
        if texto and not alertas_estoque.enviar(texto):
            return
        salvar_no_estado('fechamento_folha', f"{mes[0]}-{mes[1]:02d}")
        logger.info(f"Folha × Faturamento: fechamento de {mes[1]:02d}/{mes[0]} enviado.")
    marcar_rodou_hoje('fechamento_folha_verificado')


def verificar_aviso_clima(agora=None):
    """10:00: boletim do dia — previsão de hoje e dos próximos 3 dias × escala (calor, chuva, freelancers)."""
    if ja_rodou_hoje('aviso_clima'):
        return
    try:
        import folha_faturamento as ff
    except ImportError:
        return
    import alertas_estoque
    if not alertas_estoque.aviso_ligado('previsao'):         # [AVISOS LIMPOS]
        marcar_rodou_hoje('aviso_clima')
        return
    texto = ff.boletim_previsao(agora)
    if texto and not alertas_estoque.enviar(texto):
        return                                   # não chegou em nenhum canal: tenta de novo na recuperação
    marcar_rodou_hoje('aviso_clima')
    if texto:
        logger.info("Folha × Faturamento: boletim de previsão enviado.")


def aplicar_escala_fixa():
    """[ESCALA FIXA] Funcionário fixo entra sozinho na escala (hoje e os próximos 14 dias), menos na folga."""
    try:
        import escala_fixa
    except ImportError:
        return
    n = escala_fixa.aplicar_proximos()
    if n:
        logger.info(f"Escala fixa: {n} turno(s) de fixo(s) gravado(s) nos próximos dias.")


def verificar_sugestao_amanha(agora=None):
    """
    [SUGESTÃO AMANHÃ] 14:00 da véspera: clima de amanhã, o faturamento em dias parecidos e quantos freelancers
    cabem na super meta da folha (média × 15% − fixos do dia ÷ diária longa, para baixo). Sexta: sábado e domingo
    juntos; sábado: nada (o domingo foi na sexta).
    """
    if ja_rodou_hoje('sugestao_amanha'):
        return
    try:
        import folha_faturamento as ff
    except ImportError:
        return
    import alertas_estoque
    if not alertas_estoque.aviso_ligado('sugestao'):
        marcar_rodou_hoje('sugestao_amanha')
        return
    agora = agora or datetime.now()
    datas = ff.dias_da_sugestao(agora.date())
    lista = ff.sugestoes(datas, agora.date()) if datas else []
    if datas and not lista:                  # [AUDITORIA] sem a previsão: busca o clima agora antes de desistir
        try:
            import clima
            clima.atualizar(hoje=agora.date())
            lista = ff.sugestoes(datas, agora.date())
        except Exception as e:
            logger.warning(f"Sugestão para amanhã: clima indisponível ({e}).")
    texto = ff.texto_sugestao(datas, agora.date(), lista) if lista else ''
    if datas and not lista:                  # [AUDITORIA] antes desistia calado (e sem sugestão não tem resultado depois)
        texto = ("🔮 <b>Sugestão para amanhã</b>: não consegui a previsão do clima (internet?), então não deu para calcular. "
                 "Veja mais tarde em Gestão › 📣 Avisos › 👀 Avisos de agora.")
    if texto and not alertas_estoque.enviar(texto):
        return                                   # não chegou em nenhum canal: tenta de novo na recuperação
    marcar_rodou_hoje('sugestao_amanha')
    if texto:
        logger.info(f"Sugestão para amanhã enviada ({', '.join(f'{d:%d/%m}' for d in datas)}).")
        try:
            ff.guardar_sugestoes(lista, agora)   # [RESULTADO DA SUGESTÃO] para comparar quando o faturamento for lançado
        except Exception as e:
            logger.error(f"Sugestão para amanhã: não consegui guardar para o resultado: {e}", exc_info=True)


def verificar_resultado_sugestao(agora=None):
    """
    [RESULTADO DA SUGESTÃO] De 10 em 10 minutos: o faturamento de um dia que teve sugestão foi lançado (Gestão,
    Gamificação ou /lancar)? Compara com a média prevista: ✅ superou a média / ⚠️ atenção, abaixo da média, os
    freelancers e a folha × super meta. Cada dia é avisado uma vez só. O de hoje só depois das 21h.
    """
    try:
        import folha_faturamento as ff
    except ImportError:
        return
    import alertas_estoque
    agora = agora or datetime.now()
    datas = ff.resultados_pendentes(agora)
    if not datas:
        return
    if not alertas_estoque.aviso_ligado('resultado'):
        ff.marcar_resultado(datas, agora)       # desligado: conta como avisado (não chega tudo junto ao religar)
        return
    texto = ff.texto_resultado(datas, agora.date())
    if texto and not alertas_estoque.enviar(texto):
        return                                   # não chegou em nenhum canal: tenta de novo em 10 minutos
    ff.marcar_resultado(datas, agora)
    if texto:
        logger.info(f"Resultado da sugestão enviado ({', '.join(f'{d:%d/%m}' for d in datas)}).")


# ==============================================================================
# == MÓDULO 12: CLIENTES (mensagens pelo número SÓ dos clientes) ================
# ==============================================================================
def _avisar_gestao_clientes(texto):
    """Resumo no grupo da gestão quando um envio termina (ou pausa); desliga em 📣 Avisos."""
    import alertas_estoque
    if alertas_estoque.aviso_ligado('clientes'):
        alertas_estoque.enviar(texto)


def processar_campanhas_clientes():
    """
    [CLIENTES] De minuto em minuto: manda a fila das mensagens para clientes (uma a cada 6–15 s, das 8h às 21h,
    no máximo 300 por dia). Uma rodada pode levar vários minutos: o run_threaded não deixa rodar duas juntas.
    """
    try:
        import clientes
    except ImportError:
        return
    n = clientes.processar_fila(avisar=_avisar_gestao_clientes)
    if n:
        logger.info(f"Clientes: {n} mensagem(ns) enviada(s) nesta rodada.")


def processar_comunicados_equipe():
    """
    [COMUNICADOS] A cada 2 minutos: quem está NO TURNO agora (pela escala) recebe os comunicados que esperam por
    ele (folga ou fora do horário: fica guardado para o próximo turno). Expira o que passou da validade.
    """
    try:
        import comunicados_equipe
    except ImportError:
        return
    comunicados_equipe.processar()


def avisar_atendimento_esperando():
    """[ATENDIMENTO] De minuto em minuto: cliente esperando resposta na central há mais de X minutos avisa a gestão."""
    try:
        import atendimento
    except ImportError:
        return
    atendimento.avisar_esperando()


def processar_perfil_disc():
    """[PERFIL DISC] A cada 2 minutos: o link da avaliação de perfil vai para quem está no horário (igual aos comunicados)."""
    try:
        import perfil_disc
    except ImportError:
        return
    perfil_disc.processar()


def verificar_aniversarios_clientes():
    """[CLIENTES] 10h: os aniversariantes do dia (que autorizaram) recebem o parabéns pela fila."""
    if ja_rodou_hoje('aniversarios_clientes'):
        return
    try:
        import clientes
    except ImportError:
        return
    n = clientes.criar_campanha_aniversario()
    marcar_rodou_hoje('aniversarios_clientes')
    if n:
        logger.info(f"Clientes: {n} aniversariante(s) na fila.")


# ==============================================================================
# == MÓDULO 8: DOWNLOADS (fotos de entregas e notas fiscais) ===================
# ==============================================================================
def _baixar_arquivo_telegram(file_id, pasta, prefixo):
    """
    Baixa um arquivo do Telegram para a pasta. Devolve o caminho salvo ou None.
    [DEPURAÇÃO] Antes: sempre salvava como .jpg (um PDF virava ".jpg" e não abria);
    arquivo baixado pela metade ficava no disco; o TOKEN aparecia no log em erros.
    """
    token = getattr(config, 'TELEGRAM_TOKEN', '')
    try:
        r_info = requests.get(f"https://api.telegram.org/bot{token}/getFile",
                              params={'file_id': file_id}, timeout=15)
        info = r_info.json()
    except (requests.exceptions.RequestException, ValueError) as e:
        logger.warning(f"Falha ao consultar arquivo no Telegram: {_sem_token(e)}")
        return None
    if not info.get('ok'):
        # Arquivos acima de 20 MB ou file_id inválido caem aqui
        logger.warning(f"Telegram não liberou o arquivo ({prefixo}): {info.get('description')}")
        return None

    remoto = info['result']['file_path']
    extensao = os.path.splitext(remoto)[1].lower() or '.jpg'
    os.makedirs(pasta, exist_ok=True)
    local_path = os.path.join(pasta, f"{prefixo}_{datetime.now().strftime('%Y%m%d_%H%M%S')}{extensao}")
    temporario = local_path + '.parcial'
    try:
        with requests.get(f"https://api.telegram.org/file/bot{token}/{remoto}", stream=True, timeout=60) as r_file:
            if r_file.status_code != 200:
                logger.warning(f"Download recusado ({prefixo}): HTTP {r_file.status_code}")
                return None
            with open(temporario, 'wb') as f:
                for chunk in r_file.iter_content(8192):
                    if chunk:
                        f.write(chunk)
        os.replace(temporario, local_path)   # só vira arquivo "de verdade" quando terminou
        return local_path
    except (requests.exceptions.RequestException, OSError) as e:
        logger.warning(f"Falha no download ({prefixo}): {_sem_token(e)}")
        return None
    finally:
        if os.path.exists(temporario):
            try:
                os.remove(temporario)
            except OSError:
                pass


def _notificar_gestor_entrega(entrega_id, foto):
    """Envia a foto da entrega ao grupo de gestores (com Aprovar/Reprovar) e marca a flag."""
    grupo = getattr(config, 'GESTOR_GROUP_CHAT_ID', None)
    detalhes = database.buscar_detalhes_da_entrega(entrega_id)
    if not detalhes or not grupo:
        return False
    caption = (f"<b>Nova Entrega</b>\n👤 {esc(detalhes.NomeCompleto)}\n"
               f"📝 {esc(detalhes.Titulo)}\n📦 ID: {entrega_id}")
    kb = [[InlineKeyboardButton("✅ Aprovar", callback_data=f"aprovar_gestor_{entrega_id}"),
           InlineKeyboardButton("❌ Reprovar", callback_data=f"reprovar_gestor_{entrega_id}")]]
    resposta = notificador_telegram.enviar_foto_com_botoes(grupo, foto, caption, InlineKeyboardMarkup(kb), 'HTML')
    if enviado(resposta):
        database.marcar_notificacao_gestor_enviada(entrega_id)
        return True
    logger.warning(f"Aviso ao gestor da entrega {entrega_id} não foi entregue: {(resposta or {}).get('description')}")
    return False


def processar_downloads_pendentes_sync():
    """Baixa as fotos de evidência das entregas e avisa o gestor (se ainda não foi avisado)."""
    if not download_semaphore.acquire(blocking=False):
        logger.warning("--> Limite de downloads simultâneos atingido. Tentando na próxima rodada.")
        return
    try:
        entregas = database.buscar_entregas_para_download()
        if not entregas:
            return
        logger.info(f"--> Baixando {len(entregas)} evidências pendentes...")

        for entrega in entregas:
            if not entrega.FileIDTelegram:
                continue
            local_path = _baixar_arquivo_telegram(entrega.FileIDTelegram, PASTA_ENTREGAS, str(entrega.EntregaID))
            if not local_path:
                continue
            try:
                database.finalizar_registro_entrega(entrega.EntregaID, local_path)
                logger.info(f"--> Sucesso: Entrega {entrega.EntregaID} salva em {local_path}")
            except Exception as e_db:
                # Falha no banco: apaga o arquivo para não ficar "órfão" no disco
                logger.error(f"Erro no banco ao salvar entrega {entrega.EntregaID}: {e_db}. Removendo arquivo.")
                if os.path.exists(local_path):
                    os.remove(local_path)
                continue
            # [DEPURAÇÃO] Antes, um erro aqui caía numa "limpeza" que usava um campo que a
            # consulta não traz (PathFotoEvidencia) -> novo erro, e as entregas seguintes
            # da lista ficavam sem download naquela rodada.
            try:
                if not database.verificar_status_notificacao_gestor(entrega.EntregaID):
                    _notificar_gestor_entrega(entrega.EntregaID, local_path)
            except Exception as e:
                logger.error(f"Erro ao avisar o gestor da entrega {entrega.EntregaID}: {_sem_token(e)}")
    finally:
        download_semaphore.release()


def reenviar_avisos_de_entregas_pendentes():
    """
    [DEPURAÇÃO] NOVO. Se o aviso de uma entrega ao grupo de gestores falhasse (sem
    internet naquele momento), ele NUNCA mais era reenviado e a entrega ficava
    esquecida. Agora, a cada 10 minutos, reenvia os avisos das últimas 48h que não
    foram confirmados (no máximo 10 por vez).
    """
    conn = database.get_db_connection()
    if not conn:
        return
    try:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT TOP 10 EntregaID, PathFotoEvidencia
            FROM Entregas
            WHERE StatusValidacao = 'Pendente'
              AND PathFotoEvidencia IS NOT NULL
              AND ISNULL(NotificacaoGestorEnviada, 0) = 0
              AND DataEnvio >= DATEADD(hour, -48, GETDATE())
            ORDER BY DataEnvio
        """)
        pendentes = cursor.fetchall()
    finally:
        conn.close()
    for entrega_id, caminho in pendentes:
        if caminho and os.path.isfile(caminho):
            if _notificar_gestor_entrega(entrega_id, caminho):
                logger.info(f"Aviso da entrega {entrega_id} reenviado aos gestores.")


def processar_downloads_notas_fiscais():
    """Baixa as fotos das notas fiscais enviadas pelo bot."""
    if not download_semaphore.acquire(blocking=False):
        return
    try:
        nfs = database.buscar_notas_para_download()
        for nf in nfs or []:
            # [DEPURAÇÃO] NF sem file_id era consultada no Telegram A CADA MINUTO, para sempre
            if not nf.FileIDTelegram:
                continue
            local_path = _baixar_arquivo_telegram(nf.FileIDTelegram, PASTA_NOTAS, f"NF_{nf.NotaFiscalID}")
            if not local_path:
                continue
            try:
                database.finalizar_download_nota_fiscal(nf.NotaFiscalID, local_path)
            except Exception as e:
                logger.error(f"Erro no banco ao salvar NF {nf.NotaFiscalID}: {e}. Removendo arquivo.")
                if os.path.exists(local_path):
                    os.remove(local_path)
    finally:
        download_semaphore.release()


# ==============================================================================
# == RELÓGIO DO ROBÔ ===========================================================
# ==============================================================================
def processar_minuto(momento):
    """Tarefas que dependem do MINUTO exato (podem ser recuperadas se o robô atrasar)."""
    if not gamificacao_ativa():                      # [GAMIFICAÇÃO DESLIGADA] missões e início de jornada
        return
    executar_com_seguranca(verificar_e_enviar_tarefas_de_grupo, momento)
    executar_com_seguranca(verificar_inicio_jornada, momento)


def processar_minuto_atual():
    """Tarefas cujo horário é calculado pelo próprio banco (só valem no minuto atual)."""
    if not gamificacao_ativa():                      # [GAMIFICAÇÃO DESLIGADA] lembretes e fim de jornada
        return
    executar_com_seguranca(verificar_lembretes_intermediarios)
    executar_com_seguranca(verificar_fim_jornada)


class RelogioDeMinutos:
    """
    [DEPURAÇÃO] BUG GRAVE: antes era usado schedule.every(1).minutes. Essa forma conta
    60 segundos a partir do FIM da última execução, então o horário vai "escorregando"
    (o tempo da consulta ao banco + até 1 s de espera, a cada minuto). De tempos em
    tempos um minuto inteiro era PULADO - e quem tinha o horário de início naquele
    minuto ficava sem o aviso de jornada (e o grupo, sem a missão).
    Agora o robô confere o relógio a cada segundo e processa CADA minuto uma vez só;
    se atrasar (computador lento), recupera os minutos perdidos (até 10).
    """
    def __init__(self):
        self.ultimo = None

    def verificar(self, agora=None):
        agora = (agora or datetime.now()).replace(second=0, microsecond=0)
        if self.ultimo is None:
            self.ultimo = agora - timedelta(minutes=1)
        if agora <= self.ultimo:
            return 0      # mesmo minuto (ou relógio voltou): nada a fazer
        perdidos = int((agora - self.ultimo).total_seconds() // 60)
        if perdidos > 1:
            logger.warning(f"O robô ficou {perdidos - 1} minuto(s) sem verificar; recuperando...")
        inicio = max(self.ultimo + timedelta(minutes=1), agora - timedelta(minutes=MAX_MINUTOS_RECUPERAR - 1))
        momento = inicio
        processados = 0
        while momento <= agora:
            processar_minuto(momento)
            processados += 1
            momento += timedelta(minutes=1)
        processar_minuto_atual()
        self.ultimo = agora
        return processados


def _passou_do_horario(hhmm, limite_horas=5):
    """True se agora está entre o horário hhmm e algumas horas depois (para recuperar tarefas perdidas)."""
    h, m = map(int, hhmm.split(':'))
    inicio = datetime.now().replace(hour=h, minute=m, second=0, microsecond=0)
    return inicio <= datetime.now() <= inicio + timedelta(hours=limite_horas)


def configurar_agendamentos():
    """Registra as tarefas no 'schedule' (todas protegidas contra erros)."""
    gamificacao = gamificacao_ativa()
    if gamificacao:
        schedule.every().day.at(HORARIO_FECHAMENTO).do(executar_com_seguranca, verificar_e_executar_fechamento)
        schedule.every().day.at(HORARIO_LEMBRETE_COMUNICADOS).do(executar_com_seguranca, verificar_e_enviar_lembretes_comunicados)
        schedule.every().day.at(HORARIO_DROP).do(executar_com_seguranca, verificar_e_delegar_tarefas_de_folga)
    else:
        # [GAMIFICAÇÃO DESLIGADA] sem fechamento do mês (pódio), drop e lembrete dos comunicados do Telegram
        # (a ciência era pelo bot, que também foi desligado); nem as fotos de entrega / NF do bot, abaixo.
        logger.info("Agendador: gamificação DESLIGADA (GAMIFICACAO_ATIVA) - sem missões, jornada, fechamento do mês, "
                    "drop, fotos de entrega e lembrete dos comunicados do Telegram. O resto continua.")
        # a meta do mês (Folha e TV) nasce sozinha no dia 1º: ninguém mais cria a meta no programa do PC
        schedule.every().day.at(HORARIO_META_DO_MES).do(run_threaded, verificar_meta_do_mes)
    schedule.every().day.at(HORARIO_AVISOS_ESTOQUE).do(executar_com_seguranca, verificar_avisos_estoque)
    schedule.every().day.at(HORARIO_RESUMO_PRECOS).do(executar_com_seguranca, verificar_resumo_precos)

    # Downloads em threads separadas (não travam o relógio do robô)
    if gamificacao:
        schedule.every(1).minutes.do(run_threaded, processar_downloads_pendentes_sync)
        schedule.every(1).minutes.do(run_threaded, processar_downloads_notas_fiscais)
        schedule.every(10).minutes.do(run_threaded, reenviar_avisos_de_entregas_pendentes)
    # [XML SEFAZ] a SEFAZ pede no mínimo 1 hora entre consultas sem novidade
    schedule.every(1).hours.do(run_threaded, buscar_xml_sefaz)
    # [FOLHA × FATURAMENTO] clima + resumo do dia quando o faturamento é lançado
    schedule.every(1).hours.do(run_threaded, verificar_folha_faturamento)
    schedule.every().day.at(HORARIO_LEMBRETE_FATURAMENTO).do(run_threaded, verificar_lembrete_faturamento)
    schedule.every().day.at(HORARIO_FECHAMENTO_FOLHA).do(run_threaded, verificar_fechamento_folha)
    schedule.every().day.at(HORARIO_AVISO_CLIMA).do(run_threaded, verificar_aviso_clima)
    schedule.every().day.at(HORARIO_SUGESTAO_AMANHA).do(run_threaded, verificar_sugestao_amanha)
    schedule.every(10).minutes.do(run_threaded, verificar_resultado_sugestao)
    schedule.every(1).minutes.do(run_threaded, processar_campanhas_clientes)          # [CLIENTES] a fila
    schedule.every(2).minutes.do(run_threaded, processar_comunicados_equipe)          # [COMUNICADOS] no turno de cada um
    schedule.every(2).minutes.do(run_threaded, processar_perfil_disc)                 # [PERFIL DISC] no turno de cada um
    schedule.every(1).minutes.do(run_threaded, avisar_atendimento_esperando)          # [ATENDIMENTO] cliente esperando
    schedule.every().day.at(HORARIO_ANIVERSARIOS_CLIENTES).do(run_threaded, verificar_aniversarios_clientes)
    for horario in HORARIOS_RESUMO_NOTAS:                   # [AVISOS LIMPOS] resumo das notas novas
        schedule.every().day.at(horario).do(run_threaded, verificar_resumo_notas)
    schedule.every().day.at(HORARIO_ESCALA_FIXA).do(run_threaded, aplicar_escala_fixa)
    # [DEPURAÇÃO ESCALA 2] de hora em hora também: folga/férias mudadas no programa do PC ou escala copiada
    # pelo PC se acertam no mesmo dia (antes só no dia seguinte, ou quando alguém abria o dia na Web)
    schedule.every(1).hours.do(run_threaded, aplicar_escala_fixa)


def recuperar_tarefas_do_dia():
    """[DEPURAÇÃO] Se o robô foi aberto DEPOIS do horário, roda hoje o que ficou para trás."""
    if gamificacao_ativa():                          # [GAMIFICAÇÃO DESLIGADA] nada disso ao ligar o robô
        executar_com_seguranca(verificar_e_executar_fechamento)
        if _passou_do_horario(HORARIO_LEMBRETE_COMUNICADOS):
            executar_com_seguranca(verificar_e_enviar_lembretes_comunicados)
        if _passou_do_horario(HORARIO_DROP):
            executar_com_seguranca(verificar_e_delegar_tarefas_de_folga)
    else:
        run_threaded(verificar_meta_do_mes)          # a meta do mês já ao ligar (ex.: instalado no meio do mês)
    if _passou_do_horario(HORARIO_AVISOS_ESTOQUE, limite_horas=12):
        executar_com_seguranca(verificar_avisos_estoque)
    if _passou_do_horario(HORARIO_RESUMO_PRECOS, limite_horas=12):
        executar_com_seguranca(verificar_resumo_precos)
    run_threaded(verificar_folha_faturamento)       # [FOLHA × FATURAMENTO] não espera 1 hora depois de ligar
    if _passou_do_horario(HORARIO_LEMBRETE_FATURAMENTO, limite_horas=10):
        run_threaded(verificar_lembrete_faturamento)
    if _passou_do_horario(HORARIO_FECHAMENTO_FOLHA, limite_horas=12):
        run_threaded(verificar_fechamento_folha)
    if _passou_do_horario(HORARIO_AVISO_CLIMA, limite_horas=10):
        run_threaded(verificar_aviso_clima)
    if _passou_do_horario(HORARIO_SUGESTAO_AMANHA, limite_horas=6):
        run_threaded(verificar_sugestao_amanha)
    run_threaded(verificar_resultado_sugestao)      # [RESULTADO DA SUGESTÃO] não espera 10 minutos depois de ligar
    if _passou_do_horario(HORARIO_ANIVERSARIOS_CLIENTES, limite_horas=8):
        run_threaded(verificar_aniversarios_clientes)
    run_threaded(verificar_resumo_notas)            # [AVISOS LIMPOS] só manda se passou das 12h/18h sem mandar
    run_threaded(aplicar_escala_fixa)               # [ESCALA FIXA] não espera as 05:00 depois de ligar


def main():
    print("--- 🤖 Robô Agendador 2.0 Iniciado 🤖 ---")
    if gamificacao_ativa():
        print(f"Verifica a cada minuto. Fechamento às {HORARIO_FECHAMENTO}, lembretes às "
              f"{HORARIO_LEMBRETE_COMUNICADOS} e Drop às {HORARIO_DROP}. Para parar: Ctrl+C")
    else:
        print("Gamificação desligada (GAMIFICACAO_ATIVA): sem missões, jornada, fechamento e drop. Para parar: Ctrl+C")
    configurar_agendamentos()
    recuperar_tarefas_do_dia()
    relogio = RelogioDeMinutos()

    while True:
        try:
            relogio.verificar()
            schedule.run_pending()
            print(f"[{datetime.now().strftime('%H:%M:%S')}] Robô Ativo. Verificando agendamentos...", end='\r')
        except KeyboardInterrupt:
            raise
        except Exception as e:  # última proteção: o robô NUNCA para sozinho
            logger.error(f"Erro no ciclo principal do robô: {_sem_token(e)}", exc_info=True)
        time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nRobô Agendador encerrado pelo usuário (Ctrl+C).")
