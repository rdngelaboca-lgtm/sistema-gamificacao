# ==============================================================================
# api_server.py - Servidor Web/API (Painel da TV, celular e programas desktop)
# ------------------------------------------------------------------------------
# VERSÃO DEPURADA
# Procure por "[DEPURAÇÃO]" para ver cada ponto corrigido e o motivo.
# Todas as rotas (endereços) continuam com o mesmo nome e o mesmo formato de
# resposta, então o painel da TV, as páginas do celular, o agendamentos_main.py
# e o gestao_pessoas_main.py continuam funcionando.
# ==============================================================================

# ==============================================================================
# == INÍCIO BLOCO DE CONFIGURAÇÃO DE LOGGING ===================================
# ==============================================================================
import logging
import logging.handlers
import sys
import os # Necessário para criar a pasta de logs

# --- Configurações ---
LOG_FILENAME = 'gamificacao_sistema.log'
LOG_FOLDER = 'logs' # Nome da pasta onde os logs serão salvos
LOG_LEVEL = logging.INFO # Nível mínimo para registrar (DEBUG, INFO, WARNING, ERROR, CRITICAL)
LOG_FORMAT = '%(asctime)s - %(name)s - %(levelname)s - [%(filename)s:%(lineno)d] - %(message)s'
LOG_MAX_BYTES = 10 * 1024 * 1024 # Tamanho máximo de cada arquivo de log (10 MB)
LOG_BACKUP_COUNT = 5 # Quantos arquivos de log antigos manter

# --- Cria a pasta de logs se não existir ---
log_dir = os.path.join(os.path.dirname(__file__), LOG_FOLDER)
if not os.path.exists(log_dir):
    try:
        os.makedirs(log_dir)
        # [DEPURAÇÃO] Aqui era usado 'logger', que só é criado mais abaixo. Na PRIMEIRA vez
        # que o servidor rodava (pasta 'logs' ainda não existia) ele CAÍA com NameError.
        print(f"Pasta de logs criada em: {log_dir}")
    except OSError as e:
        print(f"Erro ao criar pasta de logs '{log_dir}': {e}", file=sys.stderr)
        # Se não conseguir criar a pasta, tenta logar no diretório atual
        log_dir = os.path.dirname(__file__)

log_filepath = os.path.join(log_dir, LOG_FILENAME)

# --- Configuração do Handler de Arquivo Rotativo ---
# Rotaciona o log quando atinge LOG_MAX_BYTES, mantendo LOG_BACKUP_COUNT arquivos antigos
file_handler = logging.handlers.RotatingFileHandler(
    log_filepath, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding='utf-8'
)
file_handler.setLevel(LOG_LEVEL)
file_formatter = logging.Formatter(LOG_FORMAT)
file_handler.setFormatter(file_formatter)

# --- Configuração do Handler do Console ---
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setLevel(LOG_LEVEL) # Pode ser diferente do arquivo se quiser (ex: logging.DEBUG)
console_formatter = logging.Formatter(LOG_FORMAT)
console_handler.setFormatter(console_formatter)

# --- Configuração do Logger Raiz ---
# Limpa handlers existentes para evitar duplicação em recargas
logging.getLogger('').handlers = []
# Adiciona os novos handlers
logging.basicConfig(level=LOG_LEVEL, format=LOG_FORMAT, handlers=[file_handler, console_handler])

# Obtém um logger específico para este módulo
logger = logging.getLogger(__name__)

logger.info(f"*** Logging configurado para o módulo: {__name__} ***")
# ==============================================================================
# == FIM BLOCO DE CONFIGURAÇÃO DE LOGGING ======================================
# ==============================================================================

from flask import Flask, jsonify, render_template, request, session, redirect, url_for
from flask_cors import CORS
from functools import wraps
import database
import os
from werkzeug.utils import secure_filename
from werkzeug.exceptions import HTTPException
from jinja2 import TemplateNotFound
# [DEPURAÇÃO] 'timedelta' era usado em 2 lugares mas nunca importado (NameError).
from datetime import datetime, timedelta
from flask import send_from_directory
import notificador_telegram
import config
import hashlib
import hmac
import html
import ipaddress
import re
import notificador_whatsapp

app = Flask(__name__)


def _chave_das_sessoes():
    """
    [SEGURANÇA] Chave que assina o login (cookie de sessão). Antes vinha do config.py, que está
    no GitHub PÚBLICO: com ela, qualquer pessoa conseguia fabricar um login de gestor no app
    pela internet sem saber o PIN. Agora a chave é sorteada no próprio servidor na primeira vez
    e fica no arquivo 'chave_sessoes.key' (fora do GitHub). Apagar o arquivo = todos entram de novo.
    """
    import secrets
    caminho = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'chave_sessoes.key')
    try:
        with open(caminho, encoding='utf-8') as f:
            chave = f.read().strip()
        if len(chave) >= 32:
            return chave
    except FileNotFoundError:
        pass
    except Exception as e:
        logger.error(f"Não consegui ler {caminho}: {e}")
    chave = secrets.token_hex(32)
    try:
        fd = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(chave)
        logger.info("Chave nova das sessões criada (chave_sessoes.key). Todos precisam entrar de novo uma vez.")
    except FileExistsError:            # outro processo criou ao mesmo tempo: usa a dele
        with open(caminho, encoding='utf-8') as f:
            chave = f.read().strip() or chave
    except Exception as e:             # sem permissão de gravar: usa uma chave só desta execução
        logger.error(f"Não consegui gravar {caminho} ({e}); a chave vale até o servidor reiniciar.")
    return chave


# Configuração de Segurança de Sessão
app.secret_key = _chave_das_sessoes()
# [DEPURAÇÃO] Limite de tamanho dos arquivos enviados (antes era ilimitado: um arquivo
# gigante podia encher o disco do servidor). Ajustável no config.py.
app.config['MAX_CONTENT_LENGTH'] = getattr(config, 'API_TAMANHO_MAX_UPLOAD_MB', 20) * 1024 * 1024
# [DEPURAÇÃO] O cookie de login não pode ser lido por JavaScript de outras páginas.
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
CORS(app)

ID_GESTOR = getattr(config, 'ID_GESTOR_PADRAO', 2)


# [GAMIFICAÇÃO DESLIGADA 01/2027] A loja usa outro programa para a gamificação: com GAMIFICACAO_ATIVA desligada
# (o padrão) as telas escondem tarefas, pontos e pódio ({% if gamificacao %} nos modelos), as rotas da TV respondem
# vazio e as dos 👔 Fixos respondem "desligada" (gestao_equipe). Para ligar de novo: GAMIFICACAO_ATIVA = True no
# config.py e reiniciar a API.
@app.context_processor
def _chave_gamificacao_nas_telas():
    gamificacao = database.gamificacao_ativa()
    return {'gamificacao': gamificacao, 'areas_gestao': _areas_gestao(gamificacao), 'avisos_gestao': AVISOS_GESTAO}


# [MENU POR ÁREAS 01/2027] As telas da Gestão Web em 3 áreas. O topo da Gestão mostra as áreas e, embaixo, só as
# telas da área aberta; a lateral e a tela Gestão do app de compras usam a mesma lista (uma lista só para os dois).
# Cada tela: (pagina, endereço, ícone, nome, para que serve). pagina = o nome que a rota passa em _pagina_gestao;
# '' = abre outro app (a central de atendimento). Os 📣 Avisos do robô valem para todas as áreas: ficam no canto.
AVISOS_GESTAO = ('avisos', '/gestao/avisos', '📣', 'Avisos', 'O que o robô manda no grupo da gestão e para onde')


def _areas_gestao(gamificacao):
    return [
        {'id': 'equipe', 'ic': '👥', 'nome': 'Equipe e escala', 'curto': 'Equipe', 'resumo': 'Escala, equipe, pagamentos e folha',
         'paginas': [
            ('escala', '/gestao/escala', '🗓️', 'Escala', 'Quem trabalha em cada dia e em qual posição'),
            ('freelancers', '/gestao/freelancers', '👥', 'Equipe',
             'Fixos e freelancers: cadastro' + (', tarefas' if gamificacao else '') + ' e WhatsApp'),
            ('pagamentos', '/gestao/pagamentos', '💰', 'Pagamentos', 'Diárias dos freelancers, Pix e recibos'),
            ('folha', '/gestao/folha', '📊', 'Folha × Faturamento', 'Dia a dia, gráfico do mês, clima e meta'),
            ('comunicados', '/gestao/comunicados', '📨', 'Comunicados', 'Recados para a equipe no WhatsApp e quem leu'),
            ('perfil', '/gestao/perfil', '🧭', 'Perfil da equipe', 'Avaliação DISC dos fixos e dos candidatos'),
            ('lideranca', '/gestao/lideranca', '👔', 'Liderança', 'Perfil de liderança dos sócios e líderes')]},
        {'id': 'estoque', 'ic': '📦', 'nome': 'Estoque', 'curto': 'Estoque', 'resumo': 'Catálogo, notas, contagens e frente',
         'paginas': [
            ('estoque', '/gestao/estoque', '📦', 'Estoque', 'Catálogo, fornecedores, notas, contagens e sugestão de compra'),
            ('frente', '/gestao/frente', '🧊', 'Frente', 'Freezers do atendimento e o checklist do repositor')]},
        {'id': 'clientes', 'ic': '💬', 'nome': 'Clientes', 'curto': 'Clientes', 'resumo': 'Atendimento, clientes e delivery',
         'paginas': [
            ('clientes', '/gestao/clientes', '📢', 'Clientes', 'Cadastro e mensagens com foto para os clientes no WhatsApp'),
            ('delivery', '/gestao/delivery', '🛵', 'Delivery', 'Página de pedidos: marcas, iFood, 99Food e WhatsApp'),
            ('', '/atendimento', '💬', 'Atendimento', 'Central do WhatsApp (abre a central)'),
            ('claude', '/gestao/claude', '🤖', 'Claude', 'Sugestões de resposta na Central: chave, gasto e lições')]},
    ]


# ==============================================================================
# == [DEPURAÇÃO] PROTEÇÃO DOS DOCUMENTOS PESSOAIS ==============================
# ==============================================================================
# O servidor roda em 0.0.0.0 (aberto para a rede inteira) e as rotas de documentos
# (holerites, cartão ponto...) NÃO tinham proteção nenhuma: qualquer celular no Wi-Fi
# da loja podia baixar o holerite de QUALQUER funcionário só trocando o número no
# endereço (/documentos/download/1, /2, /3...), além de enviar ou APAGAR documentos.
#
# Agora essas rotas só aceitam pedidos:
#   1) do próprio computador do servidor (é assim que o gestao_pessoas_main.py usa,
#      pelo endereço 127.0.0.1 do config.py) -> continua funcionando igual;
#   2) de quem fez login no painel web (/login); ou
#   3) com o cabeçalho X-API-Key igual ao config.API_KEY (se você criar essa chave).
# Para voltar ao comportamento antigo (NÃO recomendado), coloque no config.py:
#   API_LIBERAR_DOCUMENTOS_NA_REDE = True
# ==============================================================================

def _pedido_veio_da_internet():
    """
    [APP DE COMPRAS] True se o pedido chegou pelo túnel da internet (Cloudflare).
    O túnel roda NO PRÓPRIO computador da loja, então para o servidor o pedido parece
    vir de 127.0.0.1 (o próprio computador). Sem esta verificação, qualquer pessoa na
    internet passaria pela proteção dos documentos (holerites) como se fosse "local".
    O Cloudflare sempre acrescenta estes cabeçalhos aos pedidos que passam por ele.
    """
    return any(request.headers.get(h) for h in ('Cf-Connecting-Ip', 'Cf-Ray', 'X-Forwarded-For'))


def _pedido_do_proprio_computador():
    """True se o pedido veio do mesmo computador onde o servidor está rodando."""
    if _pedido_veio_da_internet():
        return False
    try:
        return ipaddress.ip_address(request.remote_addr or '').is_loopback
    except ValueError:
        return False


# [APP DE COMPRAS] Pela internet (túnel) só o app de compras fica disponível.
# O painel da TV, documentos, agendamentos etc. continuam só na rede da loja.
CAMINHOS_LIBERADOS_NA_INTERNET = tuple(getattr(config, 'TUNEL_CAMINHOS_LIBERADOS', ('/compras', '/api/compras')))
# [GESTÃO WEB] A área de Gestão (escala...) também abre pela internet, como pediu o Rodrigo:
# só gestor, com o mesmo login do app (PIN com bloqueio após erros). Para fechar de novo,
# coloque no config.py:  GESTAO_PELA_INTERNET = False
if getattr(config, 'GESTAO_PELA_INTERNET', True):
    CAMINHOS_LIBERADOS_NA_INTERNET += ('/gestao', '/api/gestao')
    # [ATENDIMENTO] a central também (atendente com o próprio PIN, com o mesmo bloqueio depois de erros)
    CAMINHOS_LIBERADOS_NA_INTERNET += ('/atendimento', '/api/atendimento')
# [CLIENTES] O cliente se cadastra pelo QR do balcão (página pública, só o formulário) e a Z-API avisa
# quem respondeu SAIR (com um segredo no endereço). Nada mais da área de clientes fica aberto.
CAMINHOS_LIBERADOS_NA_INTERNET += ('/clientes/cadastro', '/api/clientes/cadastro', '/webhook/zapi-clientes/')
# [PRESENÇA] O link da mensagem da escala e da vaga (✅ Confirmo / ❌ Não posso): só a página do link, que
# não abre sem o código secreto da mensagem. Nada mais da escala fica aberto.
CAMINHOS_LIBERADOS_NA_INTERNET += ('/confirmar/', '/vaga/', '/api/presenca/')
# [COMUNICADOS] O link do comunicado (✅ Li e estou ciente): só a página do link, que não abre sem o código secreto.
CAMINHOS_LIBERADOS_NA_INTERNET += ('/comunicado/', '/api/comunicado/')
# [PERFIL DISC] O link da avaliação de perfil: só a página do link, que não abre sem o código secreto.
CAMINHOS_LIBERADOS_NA_INTERNET += ('/perfil/', '/api/perfil/')
# [LIDERANÇA] O link da avaliação de liderança (sócios e líderes): só a página do link, que não abre sem o código secreto.
CAMINHOS_LIBERADOS_NA_INTERNET += ('/lideranca/', '/api/lideranca/')
# [TRABALHE CONOSCO] Página pública do link da bio do Instagram: cadastro do candidato (só cria, não mostra ninguém).
CAMINHOS_LIBERADOS_NA_INTERNET += ('/trabalhe-conosco', '/api/trabalhe-conosco')
# [DELIVERY] Página pública de pedidos (link da bio e dos posts): só mostra os links dos apps, as fotos dela e conta os
# cliques (sem guardar nada de quem clicou). Nada mais fica aberto.
CAMINHOS_LIBERADOS_NA_INTERNET += ('/pedir',)


@app.before_request
def bloquear_internet_fora_do_app():
    if _pedido_veio_da_internet() and not request.path.startswith(CAMINHOS_LIBERADOS_NA_INTERNET):
        if request.path == '/':
            # Quem digita só compras.kuantisflow.com.br cai direto no app de compras.
            return redirect('/compras', code=302)
        logger.warning(f"Pedido pela internet BLOQUEADO: {request.path}")
        return jsonify({"status": "erro", "mensagem": "Não encontrado."}), 404


def _chave_api_valida():
    chave_config = getattr(config, 'API_KEY', None)
    chave_recebida = request.headers.get('X-API-Key', '')
    return bool(chave_config) and hmac.compare_digest(str(chave_config), chave_recebida)


def acesso_protegido(f):
    """Decorador para rotas sensíveis (documentos pessoais)."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if (getattr(config, 'API_LIBERAR_DOCUMENTOS_NA_REDE', False)
                or _pedido_do_proprio_computador()
                or 'usuario_id' in session
                or _chave_api_valida()):
            return f(*args, **kwargs)
        logger.warning(f"Acesso NEGADO a {request.path} vindo de {request.remote_addr}")
        return jsonify({"status": "erro", "mensagem": "Acesso negado. Faça login no painel."}), 401
    return decorated_function


def ler_json():
    """
    [DEPURAÇÃO] Lê o corpo JSON do pedido com segurança.
    Antes, 'request.get_json()' devolvia None quando o corpo vinha vazio ou mal
    formatado, e a linha seguinte quebrava com erro 500 (página de erro em HTML,
    que o painel e os programas não conseguem ler).
    """
    dados = request.get_json(silent=True)
    return dados if isinstance(dados, dict) else None


def esc(valor):
    """Protege textos digitados pelo usuário em mensagens HTML do Telegram."""
    return html.escape(str(valor)) if valor is not None else ""


def enviar_telegram_em_partes(chat_id, texto, limite=3900):
    """
    [DEPURAÇÃO] O Telegram recusa mensagens com mais de 4096 caracteres. Com muitos
    agendamentos, o "lembrete geral" era recusado INTEIRO (e a rota dizia "sucesso").
    Esta função divide o texto em partes (sem cortar linhas no meio) e confere a
    resposta de cada envio. Devolve True só se TODAS as partes foram aceitas.
    """
    partes, atual = [], ""
    for linha in texto.split("\n"):
        if len(atual) + len(linha) + 1 > limite and atual:
            partes.append(atual)
            atual = ""
        atual += linha + "\n"
    if atual.strip():
        partes.append(atual)
    tudo_ok = True
    for parte in partes:
        resposta = notificador_telegram.enviar_mensagem(chat_id, parte)
        if not (resposta and resposta.get('ok')):
            logger.error(f"Telegram recusou uma parte da mensagem: {resposta}")
            tudo_ok = False
    return tudo_ok


# [DEPURAÇÃO] Erros inesperados agora respondem em JSON (o painel e os programas
# esperam JSON; antes recebiam uma página HTML de erro e mostravam "erro desconhecido").
@app.errorhandler(Exception)
def tratar_erro_inesperado(e):
    if isinstance(e, HTTPException):
        return jsonify({"status": "erro", "mensagem": e.description}), e.code
    logger.exception(f"Erro não tratado em {request.path}: {e}")
    return jsonify({"status": "erro", "mensagem": "Ocorreu um erro interno no servidor. Tente novamente mais tarde ou contate o suporte."}), 500

# --- LÓGICA DE CRIAÇÃO DA PASTA ---
# Pega o caminho do diretório onde o script está rodando
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
# Cria o caminho completo para a pasta de documentos
PASTA_DOCUMENTOS_SEGUROS = os.path.join(BASE_DIR, config.PASTA_DOCUMENTOS_RH)

# Cria a pasta se ela não existir
if not os.path.exists(PASTA_DOCUMENTOS_SEGUROS):
    os.makedirs(PASTA_DOCUMENTOS_SEGUROS)
    logger.info(f"--> PASTA CRIADA EM: {PASTA_DOCUMENTOS_SEGUROS}")

# --- FUNÇÕES AUXILIARES DE CORREÇÃO ---

def _executar_sql_auxiliar(sql, params):
    """Executa SQLs que faltam no database.py sem alterar o arquivo original."""
    conn = database.get_db_connection()
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute(sql, params)
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"Erro em SQL auxiliar: {e}")
            return False
        finally:
            conn.close()
    return False

def _parse_horario_seguro(valor):
    """Converte timedelta, datetime ou string para 'HH:MM'."""
    if valor is None: return None
    if isinstance(valor, timedelta):
        total_seconds = int(valor.total_seconds())
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        return f"{hours:02d}:{minutes:02d}"
    if hasattr(valor, 'strftime'): 
        return valor.strftime('%H:%M')
    return str(valor)[:5]

def formatar_data_pt_br(dt_obj, formato_str):
    """Uma função 'tradutora' para garantir que as datas saiam em português."""
    dias = ["Segunda-feira", "Terça-feira", "Quarta-feira", "Quinta-feira", "Sexta-feira", "Sábado", "Domingo"]
    meses = [
        "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
        "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"
    ]
    
    # Formata a data e depois substitui os nomes em inglês pelos em português
    data_formatada = dt_obj.strftime(formato_str)
    data_formatada = data_formatada.replace(dt_obj.strftime('%A'), dias[dt_obj.weekday()])
    data_formatada = data_formatada.replace(dt_obj.strftime('%B'), meses[dt_obj.month - 1])
    return data_formatada

def criar_link_whatsapp(telefone):
    """Limpa o número de telefone e cria um link 'wa.me'."""
    if not telefone or not str(telefone).strip():
        return None, None

    # Remove todos os caracteres que não são números
    numeros = re.sub(r'\D', '', str(telefone))
    if not numeros:  # [DEPURAÇÃO] telefone só com letras gerava o link "wa.me/55"
        return None, None
    
    # Se não tiver um código de país (assumimos Brasil '55')
    if len(numeros) <= 11:
        numeros = "55" + numeros
        
    link = f"https://wa.me/{numeros}"
    return telefone, link



@app.route('/teste', methods=['GET'])
def rota_de_teste():
    """
    Um endpoint simples para verificar se o servidor está no ar e respondendo.
    """
    logger.info("Rota /teste foi chamada.")
    return jsonify(
        {
            "status": "sucesso",
            "mensagem": "O servidor da API está funcionando corretamente!"
        }
    ), 200 # 200 é o código HTTP para "OK"

@app.route('/api/agendamentos', methods=['GET'])
def rota_listar_agendamentos():
    """Endpoint para listar todos os agendamentos."""
    try:
        agendamentos_db = database.listar_agendamentos()
        
        lista_de_agendamentos = []
        for ag in agendamentos_db:
            lista_de_agendamentos.append({
                "agendamento_id": ag.AgendamentoID,
                "nome_cliente": ag.NomeCliente,
                "cpf_cliente": ag.CPFCliente,
                "telefone_cliente": ag.TelefoneCliente,
                "tipo_evento": ag.TipoEvento,
                # [DEPURAÇÃO] Um agendamento sem data derrubava a lista INTEIRA
                "data_evento": ag.DataEvento.strftime('%d/%m/%Y %H:%M') if ag.DataEvento else "",
                "status_agendamento": ag.StatusAgendamento,
                "status_pagamento": ag.StatusPagamento,
                "nome_funcionario": ag.NomeFuncionario,
                "observacoes": ag.Observacoes
            })

        return jsonify(lista_de_agendamentos), 200
    except Exception as e:
        # [DEPURAÇÃO] O erro não era registrado em lugar nenhum (impossível descobrir a causa)
        logger.exception(f"!!! ERRO em /api/agendamentos: {e}")
        return jsonify({"status": "erro", "mensagem": "Ocorreu um erro interno no servidor. Tente novamente mais tarde ou contate o suporte."}), 500


def _validar_dados_agendamento(dados):
    """
    [DEPURAÇÃO] Confere os campos que o banco EXIGE (database.criar_agendamento e
    atualizar_agendamento usam dados['...'] e quebram se faltar algum).
    Converte data_evento para datetime. Devolve (dados, mensagem_de_erro).
    """
    if not dados:
        return None, "Dados não enviados (o corpo do pedido precisa ser JSON)."
    faltando = [c for c in ('nome_cliente', 'tipo_evento', 'data_evento', 'funcionario_id')
                if dados.get(c) in (None, "")]
    if faltando:
        return None, f"Campos obrigatórios ausentes: {', '.join(faltando)}"
    if not str(dados['nome_cliente']).strip():
        return None, "O nome do cliente não pode ficar vazio."
    try:
        dados['funcionario_id'] = int(dados['funcionario_id'])
    except (TypeError, ValueError):
        return None, "funcionario_id deve ser um número."
    if not isinstance(dados['data_evento'], datetime):
        try:
            dados['data_evento'] = datetime.strptime(str(dados['data_evento']).strip(), '%Y-%m-%d %H:%M')
        except ValueError:
            return None, "Formato de data_evento inválido. Use 'AAAA-MM-DD HH:MM'."
    return dados, None


class _SemGamificacao(Exception):
    """[GAMIFICAÇÃO DESLIGADA] pula a tarefa do agendamento (o resto do agendamento segue igual)."""


@app.route('/agendamentos/novo', methods=['POST'])
def rota_criar_agendamento():
    """Endpoint para criar um novo agendamento."""
    # [DEPURAÇÃO] Antes, um pedido sem JSON derrubava a rota ('in None') e campos
    # presentes mas VAZIOS eram aceitos.
    dados, erro = _validar_dados_agendamento(ler_json())
    if erro:
        return jsonify({"status": "erro", "mensagem": erro}), 400

    sucesso, resultado = database.criar_agendamento(dados)

    if sucesso:
        novo_agendamento_id = resultado 

        # --- 1. LÓGICA DE GAMIFICAÇÃO (só com ela ligada: o agendamento não precisa da tarefa) ---
        try:
            if not database.gamificacao_ativa():
                raise _SemGamificacao()
            descricao_tarefa = (
                f"Cliente: {dados['nome_cliente']}\n"
                f"Evento: {dados['tipo_evento']}\n"
                f"Data/Hora: {dados['data_evento'].strftime('%d/%m/%Y %H:%M')}\n"
                f"Telefone: {dados.get('telefone_cliente', 'N/A')}\n"
                f"Observações: {dados.get('observacoes', 'Nenhuma')}"
            )
            
            id_tarefa = database.atribuir_tarefa(
                tarefa_id=config.TAREFA_MODELO_AGENDAMENTO_ID,
                funcionario_id=config.RESPONSAVEL_AGENDAMENTOS_ID,
                tipo_frequencia='Unica', valor_frequencia=None,
                descricao_override=descricao_tarefa,
                data_agendamento=dados['data_evento'].date(),
                agendamento_id=novo_agendamento_id
            )
            # [DEPURAÇÃO] Antes registrava "criada" mesmo quando o banco falhava (retorno None)
            if id_tarefa:
                logger.info(f"Tarefa de gamificação criada para Agendamento ID {novo_agendamento_id}")
            else:
                logger.warning(f"!!! Tarefa de gamificação NÃO foi criada para o Agendamento ID {novo_agendamento_id}")
        except _SemGamificacao:
            pass                                          # [GAMIFICAÇÃO DESLIGADA] sem tarefa para o agendamento
        except Exception as e:
            logger.warning(f"!!! Falha na gamificação: {e}")
        
        # --- 2. NOTIFICAÇÃO TELEGRAM GRUPO (MANTIDA) ---
        try:
            data_formatada = dados['data_evento'].strftime('%d/%m/%Y às %H:%M')
            # [DEPURAÇÃO] O notificador envia em modo HTML: os **negritos** apareciam com
            # asteriscos no grupo. E um '<' ou '&' digitado no nome/observação fazia o
            # Telegram RECUSAR o aviso. Agora usa <b> e protege os textos com esc().
            mensagem_alerta = (
                f"✅ <b>Novo Agendamento Recebido!</b> ✅\n\n"
                f"<b>Cliente:</b> {esc(dados['nome_cliente'])}\n"
                f"<b>Evento:</b> {esc(dados['tipo_evento'])}\n"
                f"<b>Quando:</b> {data_formatada}\n"
            )
            if dados.get('observacoes'):
                mensagem_alerta += f"<b>Obs:</b> {esc(dados['observacoes'])}"

            resposta_tg = notificador_telegram.enviar_mensagem(config.AGENDAMENTOS_GROUP_CHAT_ID, mensagem_alerta)
            if not (resposta_tg and resposta_tg.get('ok')):
                logger.warning(f"!!! Telegram recusou o aviso do novo agendamento: {resposta_tg}")
        except Exception as e:
            logger.warning(f"!!! Falha no Telegram: {e}")

        # --- 3. NOVA AUTOMAÇÃO WHATSAPP (CLIENTE) ---
        telefone_cliente = dados.get('telefone_cliente')
        if telefone_cliente:
            try:
                # Prepara os dados
                nome_cliente = dados['nome_cliente'].split()[0]
                hora_evento = dados['data_evento'].strftime('%H:%M')
                data_evento = dados['data_evento'].strftime('%d/%m/%Y')
                tipo_evento = dados['tipo_evento']

                msg_zap = (
                    f"Olá, *{nome_cliente}*! Tudo bem? 👋\n\n"
                    f"Seu agendamento de *{tipo_evento}* foi confirmado com sucesso!\n"
                    f"🗓️ Data: *{data_evento}*\n"
                    f"⏰ Horário: *{hora_evento}*\n\n"
                    f"Agradecemos a preferência! 🍦"
                )

                # Envia imediatamente ([AGENDA] pelo número dos clientes: a resposta cai na 💬 Central)
                import agenda_whatsapp
                ok, resp = agenda_whatsapp.enviar(telefone_cliente, msg_zap, dados['nome_cliente'])
                
                if ok:
                    # Marca no banco que já enviou a mensagem de criação
                    database.marcar_flag_agendamento(novo_agendamento_id, 'criacao')
                    logger.info(f"--> WhatsApp de confirmação enviado para {nome_cliente}.")
                else:
                    logger.error(f"--> Falha ao enviar WhatsApp para {nome_cliente}: {resp}")

            except Exception as e:
                logger.error(f"--> Erro crítico na automação WhatsApp: {e}")
        # ---------------------------------------------

        return jsonify({"status": "sucesso", "mensagem": "Agendamento criado e notificações enviadas!"}), 201
    else:
        return jsonify({"status": "erro", "mensagem": "Ocorreu um erro interno no servidor."}), 500

@app.route('/documentos/upload', methods=['POST'])
@acesso_protegido  # [DEPURAÇÃO] antes qualquer aparelho da rede podia enviar documentos
def rota_upload_documento():
    """
    Endpoint para fazer o upload de um documento pessoal (holerite, etc.)
    e salvar o registro no banco de dados.
    (VERSÃO CORRIGIDA PARA ACEITAR PDF, JPG e PNG)
    """
    try:
        if 'file' not in request.files:
            return jsonify({"status": "erro", "mensagem": "Nenhum arquivo enviado."}), 400

        arquivo = request.files['file']
        dados_form = request.form

        if arquivo.filename == '':
            return jsonify({"status": "erro", "mensagem": "Nenhum arquivo selecionado."}), 400

        funcionario_id = dados_form.get('funcionario_id')
        tipo_documento = dados_form.get('tipo_documento')
        mes_ano_str = dados_form.get('mes_ano') # Formato 'YYYY-MM-DD'

        if not all([funcionario_id, tipo_documento, mes_ano_str]):
            return jsonify({"status": "erro", "mensagem": "Dados do formulário incompletos."}), 400

        # [DEPURAÇÃO] Validações que faltavam: ID numérico e data real (AAAA-MM-DD)
        try:
            funcionario_id = int(funcionario_id)
            datetime.strptime(mes_ano_str, '%Y-%m-%d')
        except ValueError:
            return jsonify({"status": "erro", "mensagem": "funcionario_id deve ser número e mes_ano deve estar no formato AAAA-MM-DD."}), 400

        # --- CORREÇÃO APLICADA AQUI ---
        # 1. Pegamos a extensão do arquivo original enviado
        nome_original = arquivo.filename
        extensao = os.path.splitext(nome_original)[1].lower() # ex: '.jpg', '.pdf', '.png'

        # 2. Validamos por segurança (adicionado .png)
        if extensao not in ['.pdf', '.jpg', '.jpeg', '.png']: # <-- ADICIONADO .png
            return jsonify({"status": "erro", "mensagem": "Tipo de arquivo não suportado pelo servidor."}), 400

        # 3. Usamos a extensão dinâmica no nome do arquivo
        # [DEPURAÇÃO] O nome antigo era só tipo+funcionário+mês. Reenviar o holerite do
        # mesmo mês SOBRESCREVIA o arquivo anterior, e os dois registros do banco passavam
        # a apontar para o mesmo arquivo (excluir um apagava o do outro). Agora o nome
        # leva também data/hora do envio, então cada envio tem seu próprio arquivo.
        carimbo = datetime.now().strftime('%Y%m%d%H%M%S%f')
        nome_arquivo_seguro = secure_filename(f"{tipo_documento.lower()}_{funcionario_id}_{mes_ano_str}_{carimbo}{extensao}")
        # --- FIM DA CORREÇÃO ---
        
        caminho_para_salvar = os.path.join(PASTA_DOCUMENTOS_SEGUROS, nome_arquivo_seguro)

        arquivo.save(caminho_para_salvar)
        logger.info(f">>> Arquivo '{nome_arquivo_seguro}' salvo com sucesso em '{PASTA_DOCUMENTOS_SEGUROS}'")

        documento_id = database.salvar_documento_pessoal(
            funcionario_id=funcionario_id,
            tipo_documento=tipo_documento,
            mes_ano=mes_ano_str,
            caminho_arquivo=caminho_para_salvar
        )

        if not documento_id:
            os.remove(caminho_para_salvar)
            return jsonify({"status": "erro", "mensagem": "Falha ao registrar o documento no banco de dados."}), 500

        # [DEPURAÇÃO] Se a pendência de ciência falhasse, o funcionário nunca veria o documento
        # no bot (a busca do bot depende dela) e a rota dizia "sucesso" mesmo assim.
        if not database.criar_pendencia_ciencia_documento_pessoal(documento_id, funcionario_id):
            logger.error(f"Documento {documento_id} salvo, mas a pendência de ciência NÃO foi criada.")
            return jsonify({"status": "alerta", "mensagem": "Documento salvo, mas não foi possível avisar o funcionário. Contate o suporte."}), 201

        return jsonify({"status": "sucesso", "mensagem": "Documento enviado e registrado com sucesso!"}), 201

    except Exception as e:
        logger.error(f"Erro crítico em /documentos/upload: {e}", exc_info=True)
        return jsonify({"status": "erro", "mensagem": "Ocorreu um erro interno no servidor. Tente novamente mais tarde ou contate o suporte."}), 500
            
@app.route('/documentos/download/<int:documento_id>', methods=['GET'])
@acesso_protegido  # [DEPURAÇÃO] antes QUALQUER aparelho da rede baixava holerites trocando o número
def rota_download_documento(documento_id):
    """
    Endpoint seguro para baixar um documento pessoal a partir do seu ID.
    """
    try:
        caminho_completo = database.buscar_caminho_documento(documento_id)

        if not caminho_completo or not os.path.exists(caminho_completo):
            return jsonify({"status": "erro", "mensagem": "Documento não encontrado."}), 404

        diretorio, nome_arquivo = os.path.split(caminho_completo)

        logger.info(f">>> Enviando o arquivo '{nome_arquivo}' do diretório '{diretorio}'")
        return send_from_directory(diretorio, nome_arquivo, as_attachment=True)

    except Exception as e:
        logger.exception(f"!!! ERRO CRÍTICO em /documentos/download: {e}")
        return jsonify({"status": "erro", "mensagem": "Ocorreu um erro interno no servidor. Tente novamente mais tarde ou contate o suporte."}), 500
    
@app.route('/documentos/excluir/<int:documento_id>', methods=['DELETE'])
@acesso_protegido  # [DEPURAÇÃO] antes qualquer aparelho da rede podia APAGAR documentos
def rota_excluir_documento_fisico(documento_id):
    """
    Endpoint para excluir o arquivo físico e o registro do banco.
    """
    try:
        # 1. Busca o caminho antes de excluir do banco
        caminho_completo = database.buscar_caminho_documento(documento_id)
        
        # 2. Exclui do banco (Cascata)
        sucesso_db, _ = database.excluir_documento_pessoal_completo(documento_id)
        
        if not sucesso_db:
            return jsonify({"status": "erro", "mensagem": "Falha ao excluir registro do banco."}), 500

        # 3. Exclui o arquivo físico
        if caminho_completo and os.path.exists(caminho_completo):
            try:
                os.remove(caminho_completo)
                logger.info(f"Arquivo físico excluído: {caminho_completo}")
            except OSError as e:
                logger.error(f"Erro ao excluir arquivo físico: {e}")
                # Não retorna erro 500 pois o registro já saiu do banco
                return jsonify({"status": "alerta", "mensagem": "Registro excluído, mas erro ao apagar arquivo físico."}), 200

        return jsonify({"status": "sucesso", "mensagem": "Documento excluído com sucesso."}), 200

    except Exception as e:
        logger.error(f"Erro crítico em /documentos/excluir: {e}", exc_info=True)
        return jsonify({"status": "erro", "mensagem": "Erro interno no servidor."}), 500

@app.route('/agendamentos/<int:agendamento_id>', methods=['PUT'])
def rota_atualizar_agendamento(agendamento_id):
    """Endpoint para atualizar um agendamento existente."""
    # [DEPURAÇÃO] A função do banco EXIGE nome, evento, data e funcionário. Se um deles
    # faltasse, a rota quebrava com erro 500 (e sem data, a sincronização da tarefa
    # também quebrava). Agora responde 400 com a lista do que falta.
    dados, erro = _validar_dados_agendamento(ler_json())
    if erro:
        return jsonify({"status": "erro", "mensagem": erro}), 400

    sucesso = database.atualizar_agendamento(agendamento_id, dados)
    if sucesso:
        # --- LÓGICA DE SINCRONIZAÇÃO NA ATUALIZAÇÃO (só com a gamificação ligada) ---
        try:
            if not database.gamificacao_ativa():
                raise _SemGamificacao()
            nova_descricao = (
                f"Cliente: {dados['nome_cliente']}\n"
                f"Evento: {dados['tipo_evento']}\n"
                f"Data/Hora: {dados['data_evento'].strftime('%d/%m/%Y %H:%M')}\n"
                f"Telefone: {dados.get('telefone_cliente', 'N/A')}\n"
                f"Observações: {dados.get('observacoes', 'Nenhuma')}"
            )
            dados_sync = {
                "data_agendamento": dados['data_evento'].date(),
                "descricao_override": nova_descricao
            }
            database.atualizar_tarefa_do_agendamento(agendamento_id, dados_sync)
            logger.info(f"Tarefa de gamificação do Agendamento ID {agendamento_id} foi sincronizada.")
        except _SemGamificacao:
            pass
        except Exception as e:
            logger.warning(f"!!! ATENÇÃO: Agendamento atualizado, mas falha ao sincronizar a tarefa: {e}")

        return jsonify({"status": "sucesso", "mensagem": "Agendamento atualizado com sucesso!"}), 200
    else:
        return jsonify({"status": "erro", "mensagem": "Ocorreu um erro interno no servidor. Tente novamente mais tarde ou contate o suporte."}), 500


@app.route('/agendamentos/<int:agendamento_id>', methods=['DELETE'])
def rota_excluir_agendamento(agendamento_id):
    try:
        # --- LÓGICA DE SINCRONIZAÇÃO NA EXCLUSÃO ---
        # [GAMIFICAÇÃO DESLIGADA] continua mesmo desligada: solta a tarefa dos agendamentos ANTIGOS (criados com a
        # gamificação ligada), senão o banco pode recusar a exclusão (chave estrangeira).
        database.excluir_tarefa_do_agendamento(agendamento_id)
        logger.info(f"Agendamento ID {agendamento_id}: tarefa da gamificação ligada a ele (se havia) foi encerrada.")
    except Exception as e:
        logger.warning(f"!!! ATENÇÃO: Falha ao excluir a tarefa de gamificação vinculada: {e}")
        
    sucesso = database.excluir_agendamento(agendamento_id)
    if sucesso:
        return '', 204
    else:
        return jsonify({"status": "erro", "mensagem": "Ocorreu um erro interno no servidor. Tente novamente mais tarde ou contate o suporte."}), 500
    
@app.route('/agendamentos/<int:agendamento_id>/pagamento', methods=['PATCH'])
def rota_patch_pagamento(agendamento_id):
    """Endpoint para atualizar SOMENTE o status do pagamento."""
    dados = ler_json() or {}  # [DEPURAÇÃO] pedido sem JSON quebrava com erro 500
    novo_status = dados.get('status')
    if not novo_status or novo_status not in ['Pago', 'Pendente']:
        return jsonify({"status": "erro", "mensagem": "Status de pagamento inválido."}), 400

    sucesso = database.atualizar_status_pagamento(agendamento_id, novo_status)
    if sucesso:
        return jsonify({"status": "sucesso", "mensagem": f"Status de pagamento atualizado para '{novo_status}'."}), 200
    else:
        return jsonify({"status": "erro", "mensagem": "Falha ao atualizar o status de pagamento."}), 500
    
@app.route('/agendamentos/<int:agendamento_id>', methods=['GET'])
def rota_buscar_agendamento(agendamento_id):
    """Endpoint para buscar os detalhes de um único agendamento."""
    agendamento = database.buscar_agendamento_por_id(agendamento_id)
    if agendamento:
        # Converte o objeto do banco em um dicionário JSON amigável
        ag_dict = {
            "agendamento_id": agendamento.AgendamentoID, "nome_cliente": agendamento.NomeCliente,
            "cpf_cliente": agendamento.CPFCliente, "telefone_cliente": agendamento.TelefoneCliente,
            "tipo_evento": agendamento.TipoEvento, "data_evento": agendamento.DataEvento.strftime('%d/%m/%Y %H:%M') if agendamento.DataEvento else "",
            "status_agendamento": agendamento.StatusAgendamento, "status_pagamento": agendamento.StatusPagamento,
            "observacoes": agendamento.Observacoes, "funcionario_id": agendamento.FuncionarioID
        }
        return jsonify(ag_dict), 200
    else:
        return jsonify({"status": "erro", "mensagem": "Agendamento não encontrado."}), 404
    
@app.route('/agendamentos/enviar-lembrete-geral', methods=['POST'])
def rota_enviar_lembrete_geral():
    """
    Busca todos os agendamentos futuros e envia um resumo completo para o Telegram.
    """
    try:
        agendamentos_db = database.listar_agendamentos()
        
        # [DEPURAÇÃO] Antes entravam também os agendamentos CANCELADOS e os sem data
        # (que derrubavam a rota ao comparar None com a data de hoje).
        agendamentos_futuros = sorted(
            [ag for ag in agendamentos_db
             if ag.DataEvento and ag.DataEvento > datetime.now()
             and (ag.StatusAgendamento or '') != 'Cancelado'],
            key=lambda ag: ag.DataEvento
        )

        # [DEPURAÇÃO] A mensagem era montada em Markdown (**negrito**, _itálico_, [link](url))
        # mas o notificador envia em modo HTML: tudo aparecia com asteriscos e o link do
        # WhatsApp não funcionava. Agora é HTML, com os textos protegidos por esc().
        if not agendamentos_futuros:
            mensagem = "✅ Nenhum agendamento futuro encontrado no sistema."
        else:
            mensagem = "🗓️ <b>Resumo de Todos os Agendamentos Futuros</b> 🗓️\n"
            data_atual = None
            for i, ag in enumerate(agendamentos_futuros):
                if ag.DataEvento.date() != data_atual:
                    data_atual = ag.DataEvento.date()
                    data_formatada = formatar_data_pt_br(data_atual, '%A, %d de %B de %Y')
                    mensagem += f"\n{'=' * 30}\n<b>{data_formatada}</b>\n{'=' * 30}\n"
                
                hora_formatada = ag.DataEvento.strftime('%H:%M')
                mensagem += f"\n🔹 <b>{esc(ag.TipoEvento)}</b>\n"
                mensagem += f"  - ⏰ <b>{hora_formatada}</b>\n"
                mensagem += f"  - 👤 <b>Cliente:</b> {esc(ag.NomeCliente)}\n"
                
                telefone_limpo, link_wpp = criar_link_whatsapp(ag.TelefoneCliente)
                if telefone_limpo:
                    mensagem += f'  - 📞 <b>Telefone:</b> <a href="{link_wpp}">{esc(telefone_limpo)}</a>\n'
                
                if ag.CPFCliente and ag.CPFCliente.strip():
                    mensagem += f"  - 📄 <b>CPF:</b> {esc(ag.CPFCliente.strip())}\n"

                status_pag = "PAGO" if ag.StatusPagamento == "Pago" else "RECEBER (Pendente)"
                mensagem += f"  - 💰 <b>Pagamento: {status_pag}</b>\n"

                if ag.Observacoes and ag.Observacoes.strip():
                    mensagem += "  - 📝 <b>Observações:</b>\n"
                    for linha in ag.Observacoes.strip().splitlines():
                        mensagem += f"    &gt; <i>{esc(linha.strip())}</i>\n"
                
                if (i + 1) < len(agendamentos_futuros) and agendamentos_futuros[i+1].DataEvento.date() == data_atual:
                    mensagem += "\n<code>- - - - - - - - - - - - - - - -</code>\n"

        # [DEPURAÇÃO] Envio em partes e conferência da resposta (antes dizia "sucesso"
        # mesmo quando o Telegram recusava a mensagem por ser grande demais).
        if not enviar_telegram_em_partes(config.AGENDAMENTOS_GROUP_CHAT_ID, mensagem):
            return jsonify({"status": "erro", "mensagem": "O Telegram recusou o envio do lembrete. Veja o log do servidor."}), 502
        return jsonify({"status": "sucesso", "mensagem": "Lembrete geral enviado com sucesso!"}), 200

    except Exception as e:
        logger.exception(f"!!! ERRO em /enviar-lembrete-geral: {e}")
        return jsonify({"status": "erro", "mensagem": "Ocorreu um erro interno no servidor. Tente novamente mais tarde ou contate o suporte."}), 500    

@app.route('/login', methods=['POST'])
def rota_login():
    """Endpoint para autenticar um funcionário."""
    dados = ler_json()
    if not dados or 'id' not in dados or 'senha' not in dados:
        return jsonify({"status": "erro", "mensagem": "ID e senha são obrigatórios."}), 400

    funcionario_id = dados['id']
    senha_digitada = str(dados['senha'])

    # [DEPURAÇÃO] Um ID com letras virava erro 500; agora é 400 com mensagem clara.
    try:
        funcionario_id = int(funcionario_id)
    except (TypeError, ValueError):
        return jsonify({"status": "erro", "mensagem": "O ID do funcionário deve ser um número."}), 400

    try:
        dados_funcionario_db = database.autenticar_funcionario(funcionario_id)

        # [DEPURAÇÃO] getattr: se a coluna SenhaHash não existir, antes dava erro 500
        senha_hash_banco = getattr(dados_funcionario_db, 'SenhaHash', None) if dados_funcionario_db else None
        if dados_funcionario_db and senha_hash_banco:
            senha_hash_digitada = hashlib.sha256(senha_digitada.encode('utf-8')).hexdigest()

            # [DEPURAÇÃO] compare_digest: comparação que não "vaza" informação pelo tempo de resposta
            if hmac.compare_digest(senha_hash_digitada, str(senha_hash_banco)):
                # Login bem-sucedido! Retorna os dados do funcionário.
                return jsonify({
                    "status": "sucesso",
                    "mensagem": f"Acesso liberado para {dados_funcionario_db.NomeCompleto}!",
                    "funcionario": {
                        "id": dados_funcionario_db.FuncionarioID,
                        "nome": dados_funcionario_db.NomeCompleto
                    }
                }), 200
            else:
                return jsonify({"status": "erro", "mensagem": "Senha incorreta."}), 401 # 401 Unauthorized
        elif dados_funcionario_db:
            return jsonify({"status": "erro", "mensagem": "Usuário sem senha cadastrada."}), 401
        else:
            return jsonify({"status": "erro", "mensagem": "ID de funcionário não encontrado."}), 404 # 404 Not Found

    except Exception as e:
        logger.exception(f"!!! ERRO em /login: {e}")
        return jsonify({"status": "erro", "mensagem": "Ocorreu um erro interno no servidor. Tente novamente mais tarde ou contate o suporte."}), 500
    
# Em api_server.py, adicione esta nova rota

@app.route('/api/painel/tarefas', methods=['GET'])
def rota_painel_tarefas():
    if not database.gamificacao_ativa():               # [GAMIFICAÇÃO DESLIGADA] a TV não mostra o kanban
        return jsonify({"para_fazer": [], "validacao": [], "progresso": {}, "gamificacao": False}), 200
    try:
        dados_painel = database.buscar_dados_para_painel_kanban()
        return jsonify(dados_painel), 200
    except Exception as e:
        logger.exception(f"!!! ERRO no endpoint /api/painel/tarefas: {e}")
        return jsonify({"status": "erro", "mensagem": "Ocorreu um erro interno no servidor. Tente novamente mais tarde ou contate o suporte."}), 500

    

# Em api_server.py, substitua a função inteira pela versão corrigida e simplificada

@app.route('/api/ranking/diario', methods=['GET'])
def rota_ranking_diario():
    if not database.gamificacao_ativa():               # [GAMIFICAÇÃO DESLIGADA] sem pódio
        return jsonify([]), 200
    try:
        ranking_do_dia = database.buscar_ranking_do_dia()
        return jsonify(ranking_do_dia), 200
    except Exception as e:
        logger.exception(f"!!! ERRO no endpoint /api/ranking/diario: {e}")
        return jsonify({"status": "erro", "mensagem": "Ocorreu um erro interno no servidor. Tente novamente mais tarde ou contate o suporte."}), 500
    
# Em api_server.py, adicione esta nova rota

@app.route('/api/feed', methods=['GET'])
def rota_feed():
    """
    Endpoint que fornece os últimos eventos para o feed de atividades.
    """
    if not database.gamificacao_ativa():               # [GAMIFICAÇÃO DESLIGADA] sem atividade das tarefas
        return jsonify([]), 200
    try:
        feed_data = database.buscar_feed_de_atividades(limite=15) # Podemos pegar 7, por exemplo
        return jsonify(feed_data), 200
    except Exception as e:
        logger.exception(f"!!! ERRO no endpoint /api/feed: {e}")
        return jsonify({"status": "erro", "mensagem": "Ocorreu um erro interno no servidor. Tente novamente mais tarde ou contate o suporte."}), 500
    
@app.route('/imagens/entregas/<path:filename>')
def servir_imagem_entrega(filename):
    """
    Rota para servir as imagens de evidência salvas na pasta 'entregas'.
    """
    pasta_entregas = os.path.join(BASE_DIR, 'entregas') # Assume que a pasta 'entregas' está na raiz do projeto
    return send_from_directory(pasta_entregas, filename)

    
# Adicione esta nova rota ao final de api_server.py
@app.route('/api/meta_principal_do_dia', methods=['GET'])
def rota_meta_principal_do_dia():
    """Endpoint para o painel web buscar a meta principal ativa e seu progresso."""
    try:
        dados_meta = database.buscar_meta_principal_do_dia()
        if dados_meta:
            return jsonify(dados_meta), 200
        else:
            # [CORREÇÃO] Retorna estrutura zerada para evitar erro de "undefined" no JS do painel
            return jsonify({
            "nome_meta": "Sem Meta Ativa",
            "valor_meta": 0.0,
            "valor_atingido": 0.0
        }), 200 
    except Exception as e:
        logger.exception(f"!!! ERRO no endpoint /api/meta_principal_do_dia: {e}")
        return jsonify({"status": "erro", "mensagem": "Ocorreu um erro interno no servidor. Tente novamente mais tarde ou contate o suporte."}), 500
    
# Em api_server.py, adicione esta nova rota ao final

@app.route('/api/meta_diaria_do_dia', methods=['GET'])
def rota_meta_diaria_do_dia():
    """Endpoint para o painel web buscar a meta diária e seu progresso."""
    try:
        dados_meta_diaria = database.buscar_dados_meta_diaria_hoje()
        if dados_meta_diaria:
            return jsonify(dados_meta_diaria), 200
        else:
            return jsonify({}), 200 # Retorna objeto vazio se não houver meta para o dia
    except Exception as e:
        logger.exception(f"!!! ERRO no endpoint /api/meta_diaria_do_dia: {e}")
        return jsonify({"status": "erro", "mensagem": "Ocorreu um erro interno no servidor. Tente novamente mais tarde ou contate o suporte."}), 500
    
@app.route('/api/agendamentos/proximos', methods=['GET'])
def rota_proximos_agendamentos():
    """Endpoint para buscar apenas os próximos agendamentos para o painel."""
    try:
        # Chama a nova função do banco
        proximos = database.buscar_proximos_agendamentos(limite=5)
        # A função do banco já retorna a lista de dicionários formatada
        return jsonify(proximos), 200
    except Exception as e:
        logger.exception(f"!!! ERRO no endpoint /api/agendamentos/proximos: {e}")
        return jsonify({"status": "erro", "mensagem": "Erro ao buscar próximos agendamentos."}), 500
    
# Em api_server.py, adicione esta nova rota
@app.route('/api/historico_lucro', methods=['GET'])
def rota_historico_lucro():
    """Endpoint para fornecer o histórico de lucro dos últimos 3 meses."""
    try:
        historico = database.buscar_historico_lucro_ultimos_meses(num_meses=3)
        return jsonify(historico), 200
    except Exception as e:
        logger.exception(f"!!! ERRO no endpoint /api/historico_lucro: {e}")
        return jsonify({"status": "erro", "mensagem": "Erro ao buscar histórico de lucro."}), 500 
    
@app.route('/api/resgates/recentes', methods=['GET'])
def rota_resgates_recentes():
    if not database.gamificacao_ativa():               # [GAMIFICAÇÃO DESLIGADA] sem resgates da lojinha
        return jsonify([]), 200
    """Endpoint para fornecer os últimos resgates aprovados para o painel."""
    try:
        resgates = database.buscar_resgates_recentes(limite=15) # Busca os últimos 5
        return jsonify(resgates), 200
    except Exception as e:
        logger.exception(f"!!! ERRO no endpoint /api/resgates/recentes: {e}")
        return jsonify({"status": "erro", "mensagem": "Erro ao buscar resgates recentes."}), 500   

@app.route('/api/escala/hoje', methods=['GET'])
def rota_escala_hoje():
    """
    (VERSÃO SIMPLIFICADA) Retorna APENAS as posições que têm alguém trabalhando AGORA.
    Usa o horário local do servidor, sem conversão de fuso forçada.
    """
    try:
        # Pega data e hora do sistema operacional (Lubuntu)
        agora_dt = datetime.now()
        hoje_str = agora_dt.strftime('%Y-%m-%d')
        agora_str = agora_dt.strftime('%H:%M:%S')
        
        # Log para debug (verifique no terminal se a hora bate com a real)
        # logger.info(f"API Escala Tempo Real -> Data: {hoje_str} | Hora: {agora_str}")

        # Busca quem está escalado EXATAMENTE neste minuto
        escala_do_momento = database.buscar_escala_tempo_real(hoje_str, agora_str)
        posicoes = database.listar_posicoes_loja()

        dados_mapa = []
        for pos in posicoes:
            pos_id, nome, x, y, ativo, setor = pos

            # Só processamos se houver alguém na escala DO MOMENTO
            if pos_id in escala_do_momento:
                dados = escala_do_momento[pos_id]
                
                if not dados.NomePessoa: continue

                nome_pessoa = dados.NomePessoa
                cor = "#00C851" # Verde (Padrão: Trabalhando)
                
                # Formatação segura de hora
                fmt = lambda v: v.strftime('%H:%M') if hasattr(v, 'strftime') else str(v)[:5]
                
                entrada = fmt(dados.HorarioEntrada) if dados.HorarioEntrada else "--"
                saida = fmt(dados.HorarioSaida) if dados.HorarioSaida else "--"
                detalhes = f"Até {saida}" 

                # Checagem visual de intervalo ([2ª PAUSA] o 1º e o 2º)
                pausas_turno = [(a, b) for a, b in ((dados.InicioIntervalo, dados.FimIntervalo),
                                                    (getattr(dados, 'InicioIntervalo2', None), getattr(dados, 'FimIntervalo2', None))) if a and b]
                if pausas_turno:
                    try:
                        # Converte para objeto time para comparar
                        # Truque: converte a string HH:MM:SS para time
                        agora_time = agora_dt.time()
                        
                        def to_time(val):
                            if isinstance(val, timedelta): return (datetime.min + val).time()
                            if hasattr(val, 'time'): return val.time()
                            # [DEPURAÇÃO] Um objeto 'time' puro tem strftime mas NÃO tem .time():
                            # a linha antiga chamava val.time() e dava erro. Ele já é o que queremos.
                            if hasattr(val, 'strftime'): return val
                            # Se for string, tenta parsear
                            if isinstance(val, str):
                                try: return datetime.strptime(val[:5], '%H:%M').time()
                                except: return None
                            return None

                        em_intervalo = False
                        for p_ini, p_fim in pausas_turno:
                            ini_t, fim_t = to_time(p_ini), to_time(p_fim)
                            if not (ini_t and fim_t):
                                continue
                            # Se agora estiver dentro do intervalo
                            # [DEPURAÇÃO] Intervalo que vira a meia-noite (ex.: 23:30 às 00:30)
                            # nunca era reconhecido. E o 'timedelta' usado em to_time() não
                            # estava importado: esse caso sempre caía no "(Intervalo)".
                            if ini_t <= fim_t:
                                em_intervalo = em_intervalo or ini_t <= agora_time <= fim_t
                            else:
                                em_intervalo = em_intervalo or agora_time >= ini_t or agora_time <= fim_t
                        if em_intervalo:
                            detalhes = "EM INTERVALO ☕"
                            cor = "#FFBB33" # Amarelo
                        else:
                            detalhes += f" (☕ {' e '.join(fmt(a) for a, _ in pausas_turno)})"
                    except Exception as e_int:
                        # Em caso de erro no cálculo de hora, segue normal
                        detalhes += " (Intervalo)"

                # Adiciona à lista final
                dados_mapa.append({
                    "id": pos_id,
                    "nome_posicao": nome,
                    "x": x,
                    "y": y,
                    "ocupante": nome_pessoa,
                    "cor": cor,
                    "detalhes": detalhes,
                    "setor": setor
                })

        return jsonify(dados_mapa), 200
    except Exception as e:
        logger.error(f"Erro na rota /api/escala/hoje: {e}", exc_info=True)
        return jsonify([]), 500
        
@app.route('/api/escala/ocupacao', methods=['GET'])
def rota_escala_ocupacao():
    """
    Retorna os DADOS BRUTOS de horários para o frontend calcular o gráfico.
    Isso permite filtrar por setor dinamicamente no Javascript.
    """
    try:
        hoje_str = datetime.now().strftime('%Y-%m-%d')
        # Reutiliza a função do banco que já traz (Entrada, Saida, IntIni, IntFim, Setor)
        horarios = database.buscar_horarios_ocupacao_hoje(hoje_str, 0)

        dados_formatados = []

        def formatar_hora(val):
            if val is None: return None
            # Se for datetime/time, converte para string "HH:MM"
            if hasattr(val, 'strftime'): return val.strftime('%H:%M')
            return str(val)

        for row in horarios:
            # row = (Entrada, Saida, InicioIntervalo, FimIntervalo, Setor)
            dados_formatados.append({
                "entrada": formatar_hora(row[0]),
                "saida": formatar_hora(row[1]),
                "int_ini": formatar_hora(row[2]),
                "int_fim": formatar_hora(row[3]),
                "setor": row[4],
                # [2ª PAUSA]
                "int2_ini": formatar_hora(row[5]) if len(row) > 6 else None,
                "int2_fim": formatar_hora(row[6]) if len(row) > 6 else None,
            })

        return jsonify(dados_formatados), 200

    except Exception as e:
        logger.error(f"Erro na rota ocupacao: {e}", exc_info=True)
        return jsonify([]), 500
    
@app.route('/webhook/whatsapp', methods=['POST'])
def webhook_whatsapp():
    """
    Recebe notificações de mensagens recebidas via API do WhatsApp.
    Aqui você implementará a lógica para processar o 'Confirmado' do freelancer.
    """
    try:
        dados = request.get_json()

        # Log genérico para depuração (ver o que a API manda)
        # logger.info(f"Webhook WPP Recebido: {dados}")

        # Exemplo de lógica futura (Depende do formato da sua API):
        # 1. Extrair telefone do remetente
        # 2. Extrair texto da mensagem
        # 3. Se texto == "CONFIRMO":
        #    Buscar na tabela EscalaDiaria quem tem esse telefone na data de hoje/amanhã
        #    e atualizar status visual (cor verde, etc).

        return jsonify({"status": "recebido"}), 200
    except Exception as e:
        logger.error(f"Erro no Webhook WPP: {e}")
        return jsonify({"status": "erro"}), 500
    
@app.route('/api/escala/tabela', methods=['GET'])
def rota_escala_tabela():
    """
    Retorna a escala agrupada por SETORES.
    Versão ultra-defensiva para não derrubar o servidor.
    """
    try:
        data_url = request.args.get('data')
        
        # Fallback seguro de data
        if data_url:
            hoje_str = data_url
        else:
            hoje_str = datetime.now().strftime('%Y-%m-%d')

        # Busca dados (agora sabemos que database.py trata exceções)
        dados_brutos = database.listar_escala_detalhada_ordenada(hoje_str)
        
        # Se vier vazio ou None, retorna JSON vazio válido
        if not dados_brutos:
            return jsonify({}), 200
        
        # Processamento
        escala_agrupada = {}
        
        # Helpers internos seguros
        def safe_fmt(val): return str(val)[:5] if val else "--:--"

        for row in dados_brutos:
            try:
                # Acesso posicional seguro (0 a 11)
                if len(row) < 9: continue # Pula linhas malformadas
                
                setor = row[2] if row[2] else "Geral"
                
                func_obj = {
                    "nome": row[4] or "Sem Nome",
                    "posicao": row[3] or "Posição",
                    "entrada": safe_fmt(row[5]),
                    "saida": safe_fmt(row[6]),
                    "int_ini": safe_fmt(row[7]),
                    "int_fim": safe_fmt(row[8]),
                    "int2_ini": safe_fmt(row[12]) if len(row) > 13 else "--:--",      # [2ª PAUSA]
                    "int2_fim": safe_fmt(row[13]) if len(row) > 13 else "--:--",
                    "status": "normal" # Simplificado para evitar erro de lógica de tempo
                }

                if setor not in escala_agrupada:
                    escala_agrupada[setor] = []
                escala_agrupada[setor].append(func_obj)
            except Exception as e_row:
                logger.error(f"Erro processando linha escala: {e_row}")
                continue

        return jsonify(escala_agrupada), 200

    except Exception as e:
        logger.error(f"Erro Rota Tabela: {e}")
        # Retorna JSON vazio em vez de erro 500 para o front não travar
        return jsonify({}), 200


# --- SISTEMA DE AUTENTICAÇÃO ---

def login_required(f):
    """Protege rotas que exigem login."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'usuario_id' not in session:
            return redirect(url_for('page_login'))
        return f(*args, **kwargs)
    return decorated_function

# [DEPURAÇÃO] A pasta 'templates' não tem o arquivo login.html: abrir /login dava erro 500.
# Esta página simples é usada quando o login.html não existir (se um dia você criar o
# seu login.html, ele passa a ser usado automaticamente).
PAGINA_LOGIN_PADRAO = """<!doctype html>
<html lang="pt-br"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Login - Painel</title>
<style>
 body{font-family:Arial,sans-serif;background:#f2f2f2;display:flex;align-items:center;justify-content:center;height:100vh;margin:0}
 form{background:#fff;padding:24px;border-radius:8px;box-shadow:0 2px 8px #0002;width:280px}
 input,button{width:100%;padding:10px;margin-top:10px;box-sizing:border-box;font-size:15px}
 button{background:#0056b3;color:#fff;border:0;border-radius:4px;cursor:pointer}
 #erro{color:#c00;margin-top:10px;min-height:1em}
</style></head><body>
<form id="f"><h3>Acesso do Gestor</h3>
<input id="u" placeholder="Usuário" autocomplete="username" required>
<input id="s" type="password" placeholder="Senha" autocomplete="current-password" required>
<button>Entrar</button><div id="erro"></div></form>
<script>
document.getElementById('f').onsubmit = async (e) => {
  e.preventDefault();
  const r = await fetch('/api/auth/login', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({usuario: document.getElementById('u').value, senha: document.getElementById('s').value})});
  const d = await r.json();
  if (d.sucesso) { location.href = '/'; } else { document.getElementById('erro').textContent = d.erro || 'Falha no login.'; }
};
</script></body></html>"""


@app.route('/login')
def page_login():
    """Renderiza a página de login."""
    # Se já estiver logado, manda pro painel (ou futura home admin)
    if 'usuario_id' in session:
        return redirect(url_for('index'))
    try:
        return render_template('login.html')
    except TemplateNotFound:
        return PAGINA_LOGIN_PADRAO

@app.route('/api/auth/login', methods=['POST'])
def api_login():
    """Recebe dados do formulário e valida no banco."""
    dados = ler_json() or {}  # [DEPURAÇÃO] pedido sem JSON quebrava com erro 500
    usuario = (dados.get('usuario') or '').strip()
    senha = dados.get('senha') or ''
    if not usuario or not senha:
        return jsonify({"sucesso": False, "erro": "Informe usuário e senha."}), 400

    user_data = database.verificar_credenciais(usuario, senha)

    if user_data:
        session.clear()  # [DEPURAÇÃO] começa uma sessão nova a cada login
        session['usuario_id'] = user_data['id']
        session['usuario_nome'] = user_data['nome']
        session['nivel'] = user_data['nivel']
        logger.info(f"Login web de '{usuario}' a partir de {request.remote_addr}")
        return jsonify({"sucesso": True, "nome": user_data['nome']})
    else:
        logger.warning(f"Tentativa de login web FALHOU para '{usuario}' a partir de {request.remote_addr}")
        return jsonify({"sucesso": False, "erro": "Usuário ou senha incorretos."}), 401

@app.route('/api/auth/logout', methods=['POST'])
def api_logout():
    session.clear()
    return jsonify({"sucesso": True})

@app.route('/api/auth/check')
def api_check_auth():
    """Verifica se o usuário está logado (para o frontend saber)."""
    if 'usuario_id' in session:
        return jsonify({"logado": True, "nome": session.get('usuario_nome', '')})
    return jsonify({"logado": False})

# --- ADICIONE ESTE BLOCO QUE ESTÁ FALTANDO ---

@app.route('/')
def index():
    """Rota da Página Principal (Painel da TV)."""
    return render_template('painel.html')

# ---------------------------------------------

# --- ROTAS PARA CONTAGEM MOBILE ---

@app.route('/mobile/contagem')
def page_contagem_mobile():
    """Renderiza a página HTML de contagem."""
    return render_template('mobile_contagem.html')

@app.route('/api/produto/ean/<codigo>', methods=['GET'])
def rota_buscar_ean(codigo):
    """Busca dados do produto ao bipar (Agora envia o custo)."""
    res = database.buscar_produto_por_ean(codigo)
    if res:
        return jsonify({
            "encontrado": True,
            "id": res[0],
            "nome": res[1],
            "unidade": res[2],
            "fator": float(res[3] if res[3] is not None else 1.0),
            "custo": float(res[4] if len(res) > 4 and res[4] is not None else 0.0)
        })
    else:
        return jsonify({"encontrado": False}), 404
    
@app.route('/api/produto/buscar/<termo>', methods=['GET'])
def rota_buscar_por_nome(termo):
    """Busca produtos por nome para o mobile (Agora inclui o custo)."""
    resultados = database.buscar_produtos_mobile_por_nome(termo)
    lista = []
    for row in resultados:
        lista.append({
            "id_vinculo": row[0],
            "nome_mestre": row[1],
            "desc_xml": row[2],
            "fornecedor": row[3],
            "fator": float(row[4]) if row[4] else 1.0,
            "ean_existente": row[5],
            "custo": float(row[6]) if len(row) > 6 and row[6] else 0.0,
            "produto_id": row[7] if len(row) > 7 else None,
            "unidade": row[8] if len(row) > 8 else 'UN'
        })
    return jsonify(lista)

@app.route('/api/produto/criar-unidade', methods=['POST'])
def rota_criar_unidade():
    """Cria cadastro de unidade a partir de uma caixa."""
    dados = ler_json() or {}  # [DEPURAÇÃO] pedido sem JSON quebrava com erro 500
    id_origem = dados.get('id_origem') # ID da Caixa
    novo_ean = (str(dados.get('novo_ean') or '')).strip()   # EAN da Unidade (que falhou ao bipar)
    qtd_caixa = dados.get('qtd_caixa') # Quantas unidades vem na caixa

    # Permite que o EAN seja vazio (quando o usuário busca por nome e desmembra a caixa)
    # Mas exige obrigatoriamente a origem e a quantidade
    if not id_origem or not qtd_caixa:
        return jsonify({"sucesso": False, "erro": "ID da caixa e quantidade são obrigatórios."}), 400

    # [DEPURAÇÃO] Quantidade com letras (ex.: "12un") dava erro 500
    try:
        qtd_caixa = float(str(qtd_caixa).replace(',', '.'))
        if qtd_caixa <= 0:
            raise ValueError
    except ValueError:
        return jsonify({"sucesso": False, "erro": "A quantidade na caixa deve ser um número maior que zero."}), 400

    # Se o EAN vier vazio, definimos um texto padrão para o Banco de Dados aceitar
    ean_final = novo_ean if novo_ean else "Sem EAN"

    sucesso, msg = database.criar_unidade_a_partir_de_caixa(id_origem, ean_final, qtd_caixa)

    if sucesso:
        # Já retorna os dados do novo produto para adicionar na contagem imediatamente
        # [DEPURAÇÃO] Com EAN vazio, a busca abaixo não achava nada e a rota respondia
        # ERRO 500 — mesmo com a unidade JÁ CRIADA no banco. O celular mostrava falha e o
        # usuário tentava de novo, criando cadastros duplicados. Agora responde sucesso.
        res = database.buscar_produto_por_ean(novo_ean) if novo_ean else None
        if res:
            return jsonify({
                "sucesso": True,
                "msg": msg,
                "produto": {
                    "id": res[0], "nome": res[1], "unidade": res[2], "fator": 1.0,
                    # CORREÇÃO: Enviando o custo unitário que o banco acabou de calcular
                    "custo": float(res[4] if len(res) > 4 and res[4] is not None else 0.0)
                }
            })
        return jsonify({"sucesso": True, "msg": msg, "produto": None})

    return jsonify({"sucesso": False, "erro": msg}), 500

@app.route('/api/contagem/salvar-mobile', methods=['POST'])
def rota_salvar_contagem_mobile():
    """Recebe o JSON do celular e salva no banco."""
    dados = ler_json() or {}  # [DEPURAÇÃO] pedido sem JSON quebrava com erro 500

    data_hoje = datetime.now().strftime('%Y-%m-%d')
    funcionario_id = dados.get('funcionario_id') or ID_GESTOR  # [DEPURAÇÃO] gestor padrão vem do config.py (antes: 2 fixo)
    itens = dados.get('itens', [])
    nome_contagem = dados.get('nome_contagem') or 'Mobile (Sem Nome)'

    # [DEPURAÇÃO] 'itens' precisa ser uma LISTA de itens (antes um texto quebrava o banco)
    if not itens or not isinstance(itens, list) or not all(isinstance(i, dict) for i in itens):
        return jsonify({"sucesso": False, "erro": "Lista vazia"}), 400

    sucesso, msg = database.salvar_contagem_estoque(data_hoje, funcionario_id, itens, nome_contagem)

    if sucesso:
        return jsonify({"sucesso": True, "msg": msg})
    else:
        return jsonify({"sucesso": False, "erro": msg}), 500
    
# ===================================================================
# == ROTAS DO MÓDULO DE AUDITORIA DE CÓDIGOS DE BARRAS (MOBILE) =====
# ===================================================================

@app.route('/mobile/auditoria')
def page_auditoria_mobile():
    """Renderiza a página HTML de auditoria de EAN."""
    return render_template('mobile_auditoria_ean.html')

@app.route('/api/auditoria/sem-ean', methods=['GET'])
def rota_buscar_sem_ean():
    """Retorna a lista de itens que precisam de EAN."""
    try:
        itens = database.buscar_itens_sem_ean()
        lista = []
        for row in itens:
            lista.append({
                "vinculo_id": row.ProdutoFornecedorID,
                "descricao": row.DescricaoXML,
                "fornecedor": row.NomeFantasia,
                "ultima_qtd": float(row.UltimaQtd) if row.UltimaQtd else 0.0,
                "ultimo_custo": float(row.UltimoCusto) if row.UltimoCusto else 0.0
            })
        return jsonify(lista), 200
    except Exception as e:
        logger.error(f"Erro na rota buscar_sem_ean: {e}")
        return jsonify({"sucesso": False, "erro": "Erro interno no servidor"}), 500

@app.route('/api/auditoria/salvar-ean', methods=['POST'])
def rota_salvar_ean():
    """Recebe o EAN bipado ou a flag 'IGNORADO' e salva no banco."""
    dados = ler_json() or {}  # [DEPURAÇÃO] pedido sem JSON quebrava com erro 500
    vinculo_id = dados.get('vinculo_id')
    ean = dados.get('ean')

    if not vinculo_id or not ean:
        return jsonify({"sucesso": False, "erro": "ID do vínculo ou EAN ausentes."}), 400

    try:
        sucesso = database.atualizar_ean_vinculo(vinculo_id, str(ean).strip())
        if sucesso:
            acao = "ignorado" if ean == "IGNORADO" else "atualizado"
            return jsonify({"sucesso": True, "msg": f"Item {acao} com sucesso!"}), 200
        else:
            return jsonify({"sucesso": False, "erro": "Falha ao atualizar no banco de dados."}), 500
    except Exception as e:
        logger.error(f"Erro na rota salvar_ean: {e}")
        return jsonify({"sucesso": False, "erro": "Erro interno no servidor"}), 500

def verificar_senha_padrao_admin():
    """
    [DEPURAÇÃO] O banco cria o usuário 'admin' com a senha 'admin123' na primeira vez.
    Se ela nunca foi trocada, qualquer pessoa na rede entra no painel. Este aviso
    aparece no terminal/log ao iniciar o servidor até a senha ser trocada.
    """
    try:
        if database.verificar_credenciais('admin', 'admin123'):
            logger.warning("!!! SEGURANÇA: o usuário 'admin' do painel web ainda usa a senha padrão 'admin123'. "
                           "Troque-a na tabela UsuariosAdmin (atenção: o reset_admin.py VOLTA a senha para admin123).")
    except Exception as e:
        logger.debug(f"Não foi possível verificar a senha padrão do admin: {e}")


# ==============================================================================
# == [APP DE COMPRAS] APP DO CELULAR PARA A LISTA DE COMPRAS =====================
# ==============================================================================
# Endereço no celular: http://IP-DO-COMPUTADOR:5000/compras  (rede da loja)
#                  ou: https://SEU-ENDERECO-DO-TUNEL/compras  (internet)
# Login: cada pessoa escolhe o nome e digita o PIN (cadastre com cadastrar_pin_compras.py).
# Toda a lógica fica no arquivo compras_database.py.
# ==============================================================================
import threading
import time as _time
try:
    import compras_database
except Exception as _erro_import_compras:          # o resto da API continua funcionando
    compras_database = None
    logger.error(f"App de compras DESLIGADO: não consegui carregar compras_database.py ({_erro_import_compras})")

PASTA_APP_COMPRAS = os.path.join(BASE_DIR, 'static', 'compras')
app.permanent_session_lifetime = timedelta(days=getattr(config, 'COMPRAS_DIAS_LOGADO', 30))

# Freio contra quem tenta adivinhar PIN pela internet: no máximo 20 erros por IP a cada 15 min
_erros_login_por_ip = {}
LIMITE_ERROS_POR_IP = 20
JANELA_ERROS_SEGUNDOS = 15 * 60


def _ip_do_cliente():
    return (request.headers.get('Cf-Connecting-Ip') or request.remote_addr or '?').strip()


def _ip_bloqueado(ip):
    agora = _time.time()
    tentativas = [t for t in _erros_login_por_ip.get(ip, []) if agora - t < JANELA_ERROS_SEGUNDOS]
    _erros_login_por_ip[ip] = tentativas
    return len(tentativas) >= LIMITE_ERROS_POR_IP


def _resposta_compras(funcao, *args, status_ok=200, **kwargs):
    """Executa uma função do compras_database e devolve JSON (erro amigável se falhar)."""
    if compras_database is None:
        return jsonify({"erro": "O app de compras não está instalado no servidor (falta compras_database.py)."}), 503
    try:
        return jsonify(funcao(*args, **kwargs)), status_ok
    except compras_database.ErroCompras as e:
        return jsonify({"erro": str(e)}), 400
    except Exception as e:
        logger.exception(f"Erro no app de compras ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, avise o gestor."}), 500


def compras_login(somente_gestor=False):
    """Protege as rotas do app: precisa ter entrado com o PIN (e ser gestor, se pedido)."""
    def decorador(f):
        @wraps(f)
        def interno(*args, **kwargs):
            if compras_database is None:
                return jsonify({"erro": "App de compras indisponível no servidor."}), 503
            usuario = session.get('compras_usuario')
            if not usuario:
                return jsonify({"erro": "Entre com seu PIN.", "login": True}), 401
            try:
                atual = compras_database.usuario_ainda_ativo(usuario['id'])
            except Exception as e:
                logger.error(f"App de compras: falha ao conferir usuário: {e}")
                return jsonify({"erro": "Sem conexão com o banco de dados."}), 503
            if not atual:
                session.pop('compras_usuario', None)
                return jsonify({"erro": "Seu acesso ao app foi desativado.", "login": True}), 401
            usuario['gestor'] = atual['gestor']          # se o gestor mudou o nível, vale na hora
            if somente_gestor and not usuario['gestor']:
                return jsonify({"erro": "Só o gestor pode fazer isso."}), 403
            return f(usuario, *args, **kwargs)
        return interno
    return decorador


def _avisar_gestor_telegram(texto):
    """Manda aviso ao grupo do gestor sem travar o celular esperando o Telegram."""
    chat = getattr(config, 'COMPRAS_CHAT_ID_AVISOS', None) or getattr(config, 'GESTOR_GROUP_CHAT_ID', None)
    if not chat:
        return
    def enviar():
        try:
            enviar_telegram_em_partes(chat, texto)
        except Exception as e:
            logger.error(f"App de compras: aviso no Telegram falhou: {e}")
    threading.Thread(target=enviar, daemon=True).start()


def _reais(valor):
    return f"R$ {float(valor or 0):,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')


# ---------------------------- páginas e arquivos do app ----------------------------

@app.route('/compras')
@app.route('/compras/')
def page_app_compras():
    resposta = app.make_response(render_template('compras_app.html'))
    resposta.headers['Cache-Control'] = 'no-cache'
    return resposta


@app.route('/compras/sw.js')
def app_compras_service_worker():
    """O 'service worker' é o que deixa o app abrir SEM internet."""
    resposta = send_from_directory(PASTA_APP_COMPRAS, 'sw.js', mimetype='application/javascript')
    resposta.headers['Cache-Control'] = 'no-cache'
    resposta.headers['Service-Worker-Allowed'] = '/compras/'
    return resposta


@app.route('/compras/manifest.webmanifest')
def app_compras_manifest():
    return send_from_directory(PASTA_APP_COMPRAS, 'manifest.webmanifest', mimetype='application/manifest+json')


@app.route('/compras/arquivos/<path:nome>')
def app_compras_arquivos(nome):
    return send_from_directory(PASTA_APP_COMPRAS, nome)


# ---------------------------- login com PIN ----------------------------

@app.route('/api/compras/usuarios', methods=['GET'])
def api_compras_usuarios():
    return _resposta_compras(compras_database.listar_usuarios_app if compras_database else None)


@app.route('/api/compras/login', methods=['POST'])
def api_compras_login():
    ip = _ip_do_cliente()
    if _ip_bloqueado(ip):
        return jsonify({"erro": "Muitas tentativas erradas deste aparelho. Espere 15 minutos."}), 429
    dados = ler_json() or {}
    if compras_database is None:
        return jsonify({"erro": "App de compras indisponível no servidor."}), 503
    try:
        usuario = compras_database.verificar_pin(dados.get('funcionario_id'), dados.get('pin'))
    except compras_database.ErroCompras as e:
        _erros_login_por_ip.setdefault(ip, []).append(_time.time())
        logger.warning(f"App de compras: login recusado (funcionário {dados.get('funcionario_id')}, IP {ip}): {e}")
        return jsonify({"erro": str(e)}), 401
    except Exception as e:
        logger.exception(f"App de compras: erro no login: {e}")
        return jsonify({"erro": "Sem conexão com o banco de dados."}), 503
    session.pop('compras_usuario', None)
    session['compras_usuario'] = {'id': usuario['id'], 'nome': usuario['nome'], 'gestor': usuario['gestor']}
    session.permanent = True
    logger.info(f"App de compras: login de {usuario['nome']} (IP {ip})")
    return jsonify({"usuario": session['compras_usuario']})


@app.route('/api/compras/logout', methods=['POST'])
def api_compras_logout():
    session.pop('compras_usuario', None)
    return jsonify({"ok": True})


@app.route('/api/compras/eu', methods=['GET'])
@compras_login()
def api_compras_eu(usuario):
    return jsonify({"usuario": usuario})


# ---------------------------- rotinas ----------------------------

@app.route('/api/compras/rotinas', methods=['GET'])
@compras_login()
def api_compras_rotinas(usuario):
    return _resposta_compras(compras_database.listar_rotinas, incluir_inativas=False)


@app.route('/api/compras/rotinas/<int:rotina_id>', methods=['GET'])
@compras_login()
def api_compras_rotina(usuario, rotina_id):
    return _resposta_compras(compras_database.obter_rotina, rotina_id)


@app.route('/api/compras/rotinas', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_salvar_rotina(usuario):
    dados = ler_json()
    if not dados:
        return jsonify({"erro": "Dados da rotina não recebidos."}), 400
    def salvar():
        rotina_id = compras_database.salvar_rotina(dados)
        logger.info(f"App de compras: rotina {rotina_id} salva por {usuario['nome']}")
        return compras_database.obter_rotina(rotina_id)
    return _resposta_compras(salvar)


@app.route('/api/compras/rotinas/<int:rotina_id>/pular', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_rotina_pular(usuario, rotina_id):
    """[PULAR HOJE] tira a rotina do destaque de hoje (ou desfaz)."""
    dados = ler_json() or {}
    return _resposta_compras(compras_database.pular_rotina_hoje, rotina_id, desfazer=bool(dados.get('desfazer')))


@app.route('/api/compras/rotinas/<int:rotina_id>', methods=['DELETE'])
@compras_login(somente_gestor=True)
def api_compras_apagar_rotina(usuario, rotina_id):
    return _resposta_compras(lambda: {"ok": compras_database.desativar_rotina(rotina_id)})


@app.route('/api/compras/rotinas/<int:rotina_id>/preparar', methods=['GET'])
@compras_login()
def api_compras_preparar(usuario, rotina_id):
    return _resposta_compras(compras_database.preparar_contagem, rotina_id)


@app.route('/api/compras/estoque', methods=['GET'])
@compras_login()
def api_compras_estoque_completo(usuario):
    """[ABA ESTOQUE] rotina automática com todos os produtos e as categorias (para contar só uma)."""
    return _resposta_compras(compras_database.estoque_completo)


# [PAINEL DO BALANÇO] o celular avisa o que já contou; o gestor acompanha e vê as diferenças em R$
@app.route('/api/compras/contagem/andamento', methods=['POST'])
@compras_login()
def api_compras_contagem_andamento(usuario):
    dados = ler_json() or {}
    if dados.get('encerrar'):
        return _resposta_compras(compras_database.encerrar_andamento, dados.get('codigo'))
    return _resposta_compras(compras_database.registrar_andamento, dados.get('codigo'), dados.get('rotina_id'), usuario, dados)


@app.route('/api/compras/rotinas/<int:rotina_id>/painel', methods=['GET'])
@compras_login(somente_gestor=True)
def api_compras_painel_balanco(usuario, rotina_id):
    return _resposta_compras(compras_database.painel_balanco, rotina_id)


@app.route('/api/compras/rotinas/<int:rotina_id>/diferencas', methods=['GET'])
@compras_login(somente_gestor=True)
def api_compras_diferencas(usuario, rotina_id):
    return _resposta_compras(compras_database.diferencas_balanco, rotina_id, request.args.get('dia'))


@app.route('/api/compras/produtos', methods=['GET'])
@compras_login()   # [MELHORIA] o funcionário também busca produtos (para incluir na lista)
def api_compras_produtos(usuario):
    # [CONTAGEM GERAL] todos=1: o catálogo inteiro (botão "incluir todos os produtos" da rotina)
    return _resposta_compras(compras_database.buscar_produtos, request.args.get('q', ''),
                             limite=10000 if request.args.get('todos') else 40)


@app.route('/api/compras/produtos/<int:produto_id>/historico', methods=['GET'])
@compras_login()
def api_compras_historico_produto(usuario, produto_id):
    """Vínculos, compras dos últimos 12 meses (todos os fornecedores) e contagens de um produto."""
    return _resposta_compras(compras_database.historico_produto, produto_id)


@app.route('/api/compras/produtos/<int:produto_id>/precos', methods=['GET'])
@compras_login(somente_gestor=True)
def api_compras_precos_produto(usuario, produto_id):
    """[PREÇOS] histórico de preço de um produto (aba Gestão)."""
    try:
        meses = int(request.args.get('meses', 12))
    except ValueError:
        meses = 12
    return _resposta_compras(compras_database.historico_precos, produto_id, meses)


@app.route('/api/compras/fornecedores', methods=['GET'])
@compras_login(somente_gestor=True)
def api_compras_fornecedores(usuario):
    return _resposta_compras(compras_database.listar_fornecedores_com_compras)


@app.route('/api/compras/fornecedores/<int:fornecedor_id>/produtos', methods=['GET'])
@compras_login(somente_gestor=True)
def api_compras_produtos_fornecedor(usuario, fornecedor_id):
    """[POR FORNECEDOR] produtos do estoque ligados ao fornecedor (janela "Adicionar produtos" da rotina). Só lê."""
    return _resposta_compras(compras_database.produtos_do_fornecedor, fornecedor_id)


# ---------------------------- listas de compra ----------------------------

@app.route('/api/compras/listas', methods=['GET'])
@compras_login()
def api_compras_listas(usuario):
    return _resposta_compras(compras_database.listar_listas)


@app.route('/api/compras/listas', methods=['POST'])
@compras_login()
def api_compras_criar_lista(usuario):
    dados = ler_json()
    if not dados:
        return jsonify({"erro": "Contagem não recebida."}), 400
    def criar():
        lista = compras_database.registrar_lista(dados.get('codigo'), dados.get('rotina_id'), usuario,
                                                 dados.get('dias'), dados.get('itens'), categorias=dados.get('categorias'))
        if lista['status'] == compras_database.ST_AGUARDANDO and not lista.get('ja_existia'):
            _avisar_gestor_telegram(
                f"🛒 <b>Lista de compras para aprovar</b>\n"
                f"{esc(usuario['nome'])} contou <b>{esc(lista['rotina'])}</b> ({lista['qtd_contados']} itens).\n"
                f"Para comprar: {lista['qtd_comprar']} itens · ≈ {_reais(lista['valor_estimado'])}\n"
                f"Abra o app de compras para conferir e aprovar.")
        return lista
    return _resposta_compras(criar, status_ok=201)


@app.route('/api/compras/listas/<codigo>', methods=['GET'])
@compras_login()
def api_compras_lista(usuario, codigo):
    return _resposta_compras(compras_database.obter_lista, codigo)


@app.route('/api/compras/listas/<codigo>/itens', methods=['PATCH'])
@compras_login()
def api_compras_itens(usuario, codigo):
    dados = ler_json() or {}
    return _resposta_compras(compras_database.atualizar_itens, codigo, dados.get('itens') or [], usuario)


@app.route('/api/compras/listas/<codigo>/adicionar', methods=['POST'])
@compras_login()
def api_compras_adicionar_item(usuario, codigo):
    """Inclui na lista um produto que o sistema não sugeriu (ou muda a quantidade dele)."""
    dados = ler_json() or {}
    return _resposta_compras(compras_database.adicionar_item, codigo, dados.get('produto_id'), dados.get('qtd'), usuario)


@app.route('/api/compras/listas/<codigo>/dias', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_dias_lista(usuario, codigo):
    """[DIAS DA LISTA] troca os dias a cobrir de uma lista já contada e refaz as quantidades (sem contar de novo)."""
    dados = ler_json() or {}
    return _resposta_compras(compras_database.mudar_dias_lista, codigo, dados.get('dias'), usuario,
                             dados.get('manter') is not False)


@app.route('/api/compras/listas/<codigo>/aprovar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_aprovar(usuario, codigo):
    return _resposta_compras(compras_database.aprovar_lista, codigo, usuario)


@app.route('/api/compras/listas/<codigo>/cancelar', methods=['POST'])
@compras_login()
def api_compras_cancelar(usuario, codigo):
    return _resposta_compras(compras_database.cancelar_lista, codigo, usuario)


@app.route('/api/compras/listas/<codigo>/finalizar', methods=['POST'])
@compras_login()
def api_compras_finalizar(usuario, codigo):
    def finalizar():
        lista = compras_database.finalizar_lista(codigo, usuario)
        r = lista['resumo']
        linhas = [f"✅ <b>Compra finalizada</b> · {esc(lista['rotina'])}",
                  f"Por {esc(usuario['nome'])}: {r['comprados']} item(ns) comprado(s)."]
        if r['faltaram']:
            linhas.append("❌ Não tinha: " + esc(', '.join(r['faltaram'])))
        if r['sem_marcar']:
            linhas.append("❔ Sem marcar: " + esc(', '.join(r['sem_marcar'])))
        linhas.append("📥 Lembrete: importe o XML da nota no Gestão de Estoque para lançar preços e estoque.")
        _avisar_gestor_telegram("\n".join(linhas))
        return lista
    return _resposta_compras(finalizar)


# ---------------------------- códigos de barras (bipar no Android) ----------------------------

@app.route('/api/compras/codigos', methods=['GET'])
@compras_login()
def api_compras_codigos(usuario):
    """Todos os códigos de barras conhecidos (o celular guarda para bipar sem internet)."""
    return _resposta_compras(compras_database.listar_codigos)


@app.route('/api/compras/codigo-foto', methods=['POST'])
@compras_login()
def api_compras_codigo_foto(usuario):
    """Lê o código de barras de uma foto (celular sem leitura ao vivo: Wi-Fi http ou iPhone)."""
    bloqueio = _cupom_disponivel()
    if bloqueio:
        return bloqueio
    dados = ler_json() or {}
    return _resposta_compras(lambda: {"codigo": compras_cupom.ler_codigo_barras_da_foto(dados.get('foto') or '')})


@app.route('/api/compras/codigos', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_vincular_codigo(usuario):
    dados = ler_json() or {}
    return _resposta_compras(compras_database.vincular_codigo, dados.get('codigo'), dados.get('produto_id'),
                             dados.get('fator'), usuario)


# ---------------------------- cupom fiscal (QR Code da NFC-e) ----------------------------
try:
    import compras_cupom
except Exception as _erro_import_cupom:
    compras_cupom = None
    logger.error(f"Leitura de cupom DESLIGADA: não consegui carregar compras_cupom.py ({_erro_import_cupom})")


def _cupom_disponivel():
    if compras_cupom is None:
        return jsonify({"erro": "Leitura de cupom não instalada no servidor (falta compras_cupom.py)."}), 503
    return None


def _avisar_cupom_pendente(usuario, cupom):
    if cupom.get('ja_existia') or usuario.get('gestor') or cupom['status'] != compras_cupom.ST_PENDENTE:
        return
    _avisar_gestor_telegram(
        f"🧾 <b>Cupom lido no app</b> por {esc(usuario['nome'])}\n"
        f"{esc(cupom['emitente'] or 'Mercado')} · {len(cupom['itens'])} itens · {_reais(cupom['valor_pagar'])}\n"
        + (f"{cupom['pendentes']} item(ns) para vincular. " if cupom['pendentes'] else "")
        + "Abra o app de compras para conferir e lançar no estoque.")


@app.route('/api/compras/cupons', methods=['GET'])
@compras_login(somente_gestor=True)     # [PAINEL DO GESTOR] o histórico de cupons é só do gestor
def api_compras_cupons(usuario):
    return _cupom_disponivel() or _resposta_compras(compras_cupom.listar_cupons)


@app.route('/api/compras/painel', methods=['GET'])
@compras_login(somente_gestor=True)
def api_compras_painel(usuario):
    """[PAINEL DO GESTOR] resumo da aba 'Gestão' do app (listas, compras do mês, estoque, preços, cupons)."""
    def montar():
        painel = compras_database.painel_gestor()
        if compras_cupom is not None:
            try:
                cupons = compras_cupom.listar_cupons()
                painel['cupons'] = {'pendentes': sum(1 for c in cupons if c['status'] == compras_cupom.ST_PENDENTE),
                                    'erro': sum(1 for c in cupons if c['status'] == compras_cupom.ST_ERRO)}
            except Exception as e:
                logger.error(f"Painel: cupons: {e}", exc_info=True)
        return painel
    return _resposta_compras(montar)


@app.route('/api/compras/cupons', methods=['POST'])
@compras_login()
def api_compras_ler_cupom(usuario):
    """Recebe o texto do QR Code (lido no celular) OU a foto do QR Code."""
    bloqueio = _cupom_disponivel()
    if bloqueio:
        return bloqueio
    dados = ler_json() or {}
    def ler():
        if dados.get('pagina'):      # [CUPOM NO COMPUTADOR] página da SEFAZ salva no navegador (Ctrl+S)
            cupom = compras_cupom.registrar_cupom_da_pagina(dados['pagina'], usuario, lista_codigo=dados.get('lista_codigo'))
            _avisar_cupom_pendente(usuario, cupom)
            return cupom
        texto = (dados.get('qr') or '').strip()
        if not texto and dados.get('foto'):
            texto = compras_cupom.ler_qr_da_foto(dados['foto'])
        if not texto:
            raise compras_database.ErroCompras("Envie a foto ou o link do QR Code.")
        cupom = compras_cupom.registrar_cupom(texto, usuario, lista_codigo=dados.get('lista_codigo'))
        _avisar_cupom_pendente(usuario, cupom)
        return cupom
    return _resposta_compras(ler, status_ok=201)


@app.route('/api/compras/cupons/<int:cupom_id>', methods=['GET'])
@compras_login()
def api_compras_cupom(usuario, cupom_id):
    return _cupom_disponivel() or _resposta_compras(compras_cupom.obter_cupom, cupom_id)


@app.route('/api/compras/cupons/<int:cupom_id>', methods=['DELETE'])
@compras_login()
def api_compras_apagar_cupom(usuario, cupom_id):
    return _cupom_disponivel() or _resposta_compras(compras_cupom.apagar_cupom, cupom_id, usuario)


@app.route('/api/compras/cupons/<int:cupom_id>/tentar-de-novo', methods=['POST'])
@compras_login()
def api_compras_cupom_de_novo(usuario, cupom_id):
    return _cupom_disponivel() or _resposta_compras(compras_cupom.tentar_de_novo, cupom_id)


@app.route('/api/compras/cupons/<int:cupom_id>/itens', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_cupom_item(usuario, cupom_id):
    dados = ler_json() or {}
    return _cupom_disponivel() or _resposta_compras(compras_cupom.resolver_item, cupom_id, dados.get('seq'), dados.get('acao'),
                                                    usuario, produto_id=dados.get('produto_id'), fator=dados.get('fator'))


@app.route('/api/compras/cupons/<int:cupom_id>/itens/novo-produto', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_cupom_novo_produto(usuario, cupom_id):
    """Cadastra no estoque um produto que veio no cupom e ainda não existia, já vinculado."""
    dados = ler_json() or {}
    return _cupom_disponivel() or _resposta_compras(
        compras_cupom.criar_produto_do_cupom, cupom_id, dados.get('seq'), usuario, dados.get('nome'),
        dados.get('unidade'), categoria=dados.get('categoria'), estoque_minimo=dados.get('estoque_minimo'),
        fator=dados.get('fator'))


@app.route('/api/compras/categorias', methods=['GET'])
@compras_login(somente_gestor=True)
def api_compras_categorias(usuario):
    return _cupom_disponivel() or _resposta_compras(compras_cupom.listar_categorias)


@app.route('/api/compras/cupons/<int:cupom_id>/lancar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_lancar_cupom(usuario, cupom_id):
    return _cupom_disponivel() or _resposta_compras(compras_cupom.lancar_cupom, cupom_id, usuario)


# ---------------------------- recebimento: conferência da mercadoria (XML da SEFAZ) ----------------------------
try:
    import recebimento
except Exception as _erro_import_receb:
    recebimento = None
    logger.error(f"Conferência de recebimento DESLIGADA: não consegui carregar recebimento.py ({_erro_import_receb})")


def _recebimento_disponivel():
    if recebimento is None:
        return jsonify({"erro": "Conferência de recebimento não instalada no servidor (falta recebimento.py)."}), 503
    return None


@app.route('/api/compras/recebimentos', methods=['GET'])
@compras_login()
def api_compras_recebimentos(usuario):
    return _recebimento_disponivel() or _resposta_compras(recebimento.listar_recebimentos)


@app.route('/api/compras/recebimentos/<chave>', methods=['GET'])
@compras_login()
def api_compras_recebimento(usuario, chave):
    return _recebimento_disponivel() or _resposta_compras(recebimento.obter_recebimento, chave)


@app.route('/api/compras/recebimentos/<chave>/danfe', methods=['GET'])
@compras_login()
def api_compras_recebimento_danfe(usuario, chave):
    """[DANFE] O PDF da nota, montado do XML que o robô baixou da SEFAZ (abre no celular ou compartilha)."""
    from urllib.parse import quote
    from flask import send_file
    try:
        import danfe
        caminho, dados = danfe.gerar(chave=chave)
    except ImportError:
        return jsonify({"erro": "O gerador de DANFE não está instalado no servidor."}), 503
    except Exception as e:
        if e.__class__.__name__ != 'ErroDanfe':
            logger.error(f"DANFE da nota {chave}: {e}", exc_info=True)
            return jsonify({"erro": "Não consegui montar o DANFE (veja o log do servidor)."}), 500
        return jsonify({"erro": str(e)}), 404
    resp = send_file(caminho, mimetype='application/pdf')
    resp.headers['Content-Disposition'] = f"inline; filename*=UTF-8''{quote(danfe.nome_arquivo(dados))}"
    resp.headers['Cache-Control'] = 'no-store'
    return resp


@app.route('/api/compras/recebimentos/<chave>/codigo', methods=['POST'])
@compras_login()
def api_compras_recebimento_codigo(usuario, chave):
    dados = ler_json() or {}
    return _recebimento_disponivel() or _resposta_compras(recebimento.cadastrar_codigo, chave, dados.get('n'),
                                                          dados.get('codigo'), dados.get('por_bip'), usuario)


@app.route('/api/compras/recebimentos/<chave>/finalizar', methods=['POST'])
@compras_login()
def api_compras_recebimento_finalizar(usuario, chave):
    bloqueio = _recebimento_disponivel()
    if bloqueio:
        return bloqueio
    dados = ler_json() or {}

    def finalizar():
        ja_estava = bool(recebimento.obter_recebimento(chave).get('lancada'))
        r = recebimento.finalizar(chave, dados.get('itens'), dados.get('observacao'), usuario)
        if r.get('repetida'):
            # [DEPURAÇÃO] a mesma conferência reenviada pela fila do celular: sem Telegram repetido
            r['lancamento'] = {'ok': True, 'ja_estava': True} if r.get('lancada') else \
                {'ok': False, 'motivo': 'esta conferência já tinha sido recebida; falta lançar no estoque.'}
            return r
        linhas = [f"📦 <b>Mercadoria recebida</b> · {esc(r['fornecedor'])} · NF {esc(r['numero'])}",
                  f"Conferida por {esc(usuario['nome'])}: " + ("tudo certo ✅" if not r['divergencias']
                                                              else f"<b>{len(r['divergencias'])} divergência(s)</b> ⚠️")]
        for d in r['divergencias'][:20]:
            linhas.append(f"• {esc(d['descricao'])}: nota {recebimento.qtd_br(d['nota'])} {esc(d['unidade'])}, "
                          f"chegou {recebimento.qtd_br(d['conferido'])} ({d['tipo']})")
        if r.get('observacao'):
            linhas.append(f"Obs.: {esc(r['observacao'])}")
        # [LANÇAMENTO] tudo vinculado: já entra no estoque com a quantidade que chegou
        divergencias = r['divergencias']
        if ja_estava:
            r['lancamento'] = {'ok': True, 'ja_estava': True}
            linhas.append("ℹ️ Esta nota já estava no estoque (não foi lançada de novo)."
                          + (" Se ela entrou pelo computador antes da conferência, entrou com a quantidade da nota: "
                             "acerte a diferença na próxima contagem." if divergencias else ""))
        else:
            try:
                lancada = recebimento.lancar_no_estoque(chave, usuario)
                r = dict(lancada, divergencias=divergencias)
                r['lancamento'] = {'ok': True}
                linhas.append("✅ Lançada no estoque com a quantidade que chegou.")
                if lancada.get('aumentos'):
                    linhas.append("📈 Preços que subiram:")
                    linhas += [f"• {esc(t)}" for t in lancada['aumentos'][:10]]
            except compras_database.ErroCompras as e:
                r['lancamento'] = {'ok': False, 'motivo': str(e)}
                linhas.append(f"⏳ Ainda NÃO entrou no estoque: {esc(str(e))}\n"
                              "Vincule no app (aba Receber) e toque em <b>Lançar no estoque</b>, ou lance pelo Gestão de Estoque.")
            except Exception as e:
                logger.exception(f"Recebimento: erro ao lançar a NF {r.get('numero')} no estoque: {e}")
                r['lancamento'] = {'ok': False, 'motivo': 'Erro no servidor ao lançar no estoque (veja o log).'}
                linhas.append("⚠️ Erro ao lançar no estoque (veja o log do servidor). Lance pelo app ou pelo Gestão de Estoque.")
        _avisar_gestor_telegram("\n".join(linhas))
        return r
    return _resposta_compras(finalizar)


@app.route('/api/compras/recebimentos/<chave>/reabrir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_recebimento_reabrir(usuario, chave):
    return _recebimento_disponivel() or _resposta_compras(recebimento.reabrir, chave, usuario)


@app.route('/api/compras/recebimentos/<chave>/buscar-sefaz', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_recebimento_buscar_sefaz(usuario, chave):
    return _recebimento_disponivel() or _resposta_compras(recebimento.buscar_xml_na_sefaz, chave, usuario)


@app.route('/api/compras/recebimentos/<chave>/vincular', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_recebimento_vincular(usuario, chave):
    dados = ler_json() or {}
    return _recebimento_disponivel() or _resposta_compras(recebimento.vincular_item, chave, dados.get('n'), dados.get('produto_id'),
                                                          dados.get('fator'), usuario, confirmado=bool(dados.get('confirmado')))


@app.route('/api/compras/recebimentos/<chave>/novo-produto', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_recebimento_novo_produto(usuario, chave):
    dados = ler_json() or {}
    return _recebimento_disponivel() or _resposta_compras(
        recebimento.criar_produto_do_item, chave, dados.get('n'), usuario, dados.get('nome'), dados.get('unidade'),
        categoria=dados.get('categoria'), estoque_minimo=dados.get('estoque_minimo'), fator=dados.get('fator'))


@app.route('/api/compras/recebimentos/<chave>/lancar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_recebimento_lancar(usuario, chave):
    bloqueio = _recebimento_disponivel()
    if bloqueio:
        return bloqueio

    def lancar():
        r = recebimento.lancar_no_estoque(chave, usuario)
        if not r.get('ja_estava'):
            linhas = [f"✅ <b>Lançada no estoque</b> · {esc(r['fornecedor'])} · NF {esc(r['numero'])} (por {esc(usuario['nome'])}, "
                      "com a quantidade conferida)"]
            if r.get('aumentos'):
                linhas.append("📈 Preços que subiram:")
                linhas += [f"• {esc(t)}" for t in r['aumentos'][:10]]
            _avisar_gestor_telegram("\n".join(linhas))
        return r
    return _resposta_compras(lancar)


@app.route('/api/compras/recebimentos/<chave>/dispensar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_recebimento_dispensar(usuario, chave):
    sempre = bool((ler_json() or {}).get('sempre'))
    return _recebimento_disponivel() or _resposta_compras(recebimento.dispensar, chave, usuario, sempre=sempre)


@app.route('/api/compras/recebimentos/ignorados/<cnpj>/mostrar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_recebimento_mostrar_fornecedor(usuario, cnpj):
    return _recebimento_disponivel() or _resposta_compras(recebimento.voltar_a_mostrar, cnpj, usuario)


# ---------------------------- orçamentos / pedidos aos fornecedores (gestor) ----------------------------
try:
    import orcamentos
except Exception as _erro_import_orc:
    orcamentos = None
    logger.error(f"Orçamentos DESLIGADOS: não consegui carregar orcamentos.py ({_erro_import_orc})")


def _orcamentos_disponivel():
    if orcamentos is None:
        return jsonify({"erro": "Orçamentos não instalados no servidor (falta orcamentos.py)."}), 503
    return None


@app.route('/api/compras/orcamentos/fornecedores', methods=['GET'])
@compras_login(somente_gestor=True)
def api_compras_orcamento_fornecedores(usuario):
    return _orcamentos_disponivel() or _resposta_compras(orcamentos.listar_fornecedores)


@app.route('/api/compras/orcamentos', methods=['GET'])
@compras_login(somente_gestor=True)
def api_compras_orcamentos(usuario):
    return _orcamentos_disponivel() or _resposta_compras(orcamentos.listar_orcamentos)


@app.route('/api/compras/orcamentos', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_orcamento_criar(usuario):
    dados = ler_json() or {}
    return _orcamentos_disponivel() or _resposta_compras(orcamentos.criar_orcamento, dados.get('fornecedor_id'), usuario)


@app.route('/api/compras/orcamentos/<int:orcamento_id>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_compras_orcamento(usuario, orcamento_id):
    return _orcamentos_disponivel() or _resposta_compras(orcamentos.obter_orcamento, orcamento_id)


@app.route('/api/compras/orcamentos/<int:orcamento_id>', methods=['PUT'])
@compras_login(somente_gestor=True)
def api_compras_orcamento_salvar(usuario, orcamento_id):
    dados = ler_json() or {}
    return _orcamentos_disponivel() or _resposta_compras(orcamentos.salvar_orcamento, orcamento_id, dados.get('itens'),
                                                         dados.get('observacao'), usuario)


@app.route('/api/compras/orcamentos/<int:orcamento_id>/itens', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_orcamento_item(usuario, orcamento_id):
    dados = ler_json() or {}
    return _orcamentos_disponivel() or _resposta_compras(orcamentos.adicionar_produto, orcamento_id, dados.get('produto_id'), usuario)


@app.route('/api/compras/orcamentos/<int:orcamento_id>/texto', methods=['GET'])
@compras_login(somente_gestor=True)
def api_compras_orcamento_texto(usuario, orcamento_id):
    return _orcamentos_disponivel() or _resposta_compras(orcamentos.texto_orcamento, orcamento_id,
                                                         com_precos=request.args.get('precos') == '1')


@app.route('/api/compras/orcamentos/<int:orcamento_id>/<acao>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_orcamento_acao(usuario, orcamento_id, acao):
    funcoes = {'enviado': orcamentos.marcar_enviado, 'cancelar': orcamentos.cancelar, 'reabrir': orcamentos.reabrir} if orcamentos else {}
    if acao in ('fornecedor', 'copiar'):         # trocar o fornecedor / mandar o mesmo pedido a outro fornecedor
        if _orcamentos_disponivel():
            return _orcamentos_disponivel()
        dados = ler_json() or {}
        funcao = orcamentos.trocar_fornecedor if acao == 'fornecedor' else orcamentos.copiar_para
        return _resposta_compras(funcao, orcamento_id, dados.get('fornecedor_id'), usuario)
    if acao == 'nota':
        dados = ler_json() or {}
        return _orcamentos_disponivel() or _resposta_compras(orcamentos.ligar_nota, orcamento_id, dados.get('chave'), usuario)
    if acao == 'concluir':                       # [CONCLUIR] aceitou a nota como veio (+ pedir o que faltou)
        dados = ler_json() or {}
        return _orcamentos_disponivel() or _resposta_compras(orcamentos.concluir, orcamento_id, usuario, dados.get('observacao'),
                                                             bool(dados.get('pedir_faltou')))
    if acao not in funcoes:
        return _orcamentos_disponivel() or (jsonify({"erro": "Ação inválida."}), 404)
    return _resposta_compras(funcoes[acao], orcamento_id, usuario)


@app.route('/api/compras/orcamentos/<int:orcamento_id>/notas', methods=['GET'])
@compras_login(somente_gestor=True)
def api_compras_orcamento_notas(usuario, orcamento_id):
    return _orcamentos_disponivel() or _resposta_compras(orcamentos.notas_candidatas, orcamento_id,
                                                         todos=request.args.get('todos') == '1')


@app.route('/api/compras/listas/<codigo>/orcamentos', methods=['POST'])
@compras_login(somente_gestor=True)
def api_compras_lista_orcamentos(usuario, codigo):
    return _orcamentos_disponivel() or _resposta_compras(orcamentos.gerar_da_lista, codigo, usuario)


# ---------------------------- [RELATÓRIOS] aba Gestão (gestor) ----------------------------
try:
    import relatorios
except Exception as _erro_import_rel:
    relatorios = None
    logger.error(f"Relatórios DESLIGADOS: não consegui carregar relatorios.py ({_erro_import_rel})")


@app.route('/api/compras/relatorios/<nome>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_compras_relatorio(usuario, nome):
    if relatorios is None:
        return jsonify({"erro": "Relatórios não instalados no servidor (falta relatorios.py)."}), 503
    if nome == 'categorias':
        return _resposta_compras(relatorios.gasto_por_categoria, request.args.get('mes'))
    if nome == 'inflacao':
        return _resposta_compras(relatorios.inflacao)
    if nome == 'mais-barato':
        return _resposta_compras(relatorios.onde_mais_barato, request.args.get('mes'))
    return jsonify({"erro": "Relatório desconhecido."}), 404



# ==============================================================================
# == [GESTÃO WEB] Gestão › Escala (o programa escala_loja_main.py no navegador) ==
# ==============================================================================
# Só GESTOR, com o mesmo login do app de compras (nome + PIN). Abre na rede da loja
# e pela internet (ver GESTAO_PELA_INTERNET). Tudo o que muda fica no log com o nome.
try:
    import gestao_escala
except Exception as _erro_import_gestao:
    gestao_escala = None
    logger.error(f"Gestão › Escala DESLIGADA: não consegui carregar gestao_escala.py ({_erro_import_gestao})")


def _resposta_gestao(funcao, *args, **kwargs):
    if gestao_escala is None:
        return jsonify({"erro": "A Escala na Web não está instalada no servidor (falta gestao_escala.py)."}), 503
    try:
        return jsonify(funcao(*args, **kwargs)), 200
    except gestao_escala.ErroEscala as e:
        return jsonify({"erro": str(e)}), e.status
    except Exception as e:
        logger.exception(f"Erro na Gestão ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, veja o log."}), 500


@app.route('/gestao')
@app.route('/gestao/')
def pagina_gestao():
    return redirect('/gestao/escala')


def _pagina_gestao(template, pagina):
    """As páginas cuidam do login (mesmo nome + PIN do app; só gestor)."""
    resposta = app.make_response(render_template(template, pagina=pagina))
    resposta.headers['Cache-Control'] = 'no-store'
    return resposta


@app.route('/gestao/escala')
def pagina_gestao_escala():
    return _pagina_gestao('gestao.html', 'escala')


@app.route('/gestao/freelancers')
@app.route('/gestao/equipe')
def pagina_gestao_freelancers():
    # [GESTÃO WEB] 👥 Equipe: abas 👔 Fixos e 👤 Freelancers (o endereço antigo continua valendo)
    return _pagina_gestao('gestao_freelancers.html', 'freelancers')


@app.route('/gestao/pagamentos')
def pagina_gestao_pagamentos():
    return _pagina_gestao('gestao_pagamentos.html', 'pagamentos')


@app.route('/gestao/mapa.png')
def gestao_mapa_imagem():
    usuario = session.get('compras_usuario')
    if not usuario or not usuario.get('gestor'):
        return jsonify({"erro": "Entre com seu PIN."}), 401
    pasta = os.path.dirname(os.path.abspath(__file__))
    for caminho in (os.path.join(pasta, 'layout_loja.png'), os.path.join(pasta, 'static', 'img', 'layout_loja.png')):
        if os.path.isfile(caminho):
            return send_from_directory(os.path.dirname(caminho), os.path.basename(caminho), mimetype='image/png')
    return jsonify({"erro": "Imagem do mapa (layout_loja.png) não encontrada."}), 404


@app.route('/api/gestao/escala/dia', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_escala_dia(usuario):
    return _resposta_gestao(gestao_escala.dia, request.args.get('data'))


@app.route('/api/gestao/escala/previa-freelancer', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_previa_free(usuario):
    return _resposta_gestao(gestao_escala.previa_freelancer, ler_json() or {})


@app.route('/api/gestao/escala/turno', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_turno(usuario):
    return _resposta_gestao(gestao_escala.salvar_turno, ler_json() or {}, usuario)


@app.route('/api/gestao/escala/turno/<int:escala_id>/mover', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_mover(usuario, escala_id):
    """[LINHA DO TEMPO] troca a posição do turno (mesmo horário)."""
    return _resposta_gestao(gestao_escala.mover_turno, escala_id, ler_json() or {}, usuario)


@app.route('/api/gestao/escala/descansos/espalhar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_espalhar(usuario):
    """[ESPALHAR DESCANSOS] prévia (não grava)."""
    return _resposta_gestao(gestao_escala.espalhar_descansos, ler_json() or {}, usuario)


@app.route('/api/gestao/escala/descansos/aplicar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_aplicar_descansos(usuario):
    """[ESPALHAR DESCANSOS] grava a prévia (ou desfaz)."""
    return _resposta_gestao(gestao_escala.aplicar_descansos, ler_json() or {}, usuario)


@app.route('/api/gestao/escala/turno/<int:escala_id>/excluir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_excluir(usuario, escala_id):
    return _resposta_gestao(gestao_escala.excluir_turno, escala_id, ler_json() or {}, usuario)


@app.route('/api/gestao/escala/copiar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_copiar(usuario):
    return _resposta_gestao(gestao_escala.copiar, ler_json() or {}, usuario)


@app.route('/api/gestao/escala/resumo-freelas', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_escala_resumo_freelas(usuario):
    return _resposta_gestao(gestao_escala.resumo_freelas, request.args.get('data'))


@app.route('/api/gestao/escala/resumo-freelas', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_resumo_freelas_salvar(usuario):
    return _resposta_gestao(gestao_escala.salvar_resumo_freelas, ler_json() or {}, usuario)


@app.route('/api/gestao/escala/fixos', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_escala_fixos(usuario):
    return _resposta_gestao(gestao_escala.fixos_listar)


@app.route('/api/gestao/escala/fixos', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_fixo_salvar(usuario):
    return _resposta_gestao(gestao_escala.fixo_salvar, ler_json() or {}, usuario)


@app.route('/api/gestao/escala/fixos/<int:funcionario_id>/remover', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_fixo_remover(usuario, funcionario_id):
    return _resposta_gestao(gestao_escala.fixo_remover, funcionario_id, usuario)


@app.route('/api/gestao/escala/fixos/<int:funcionario_id>/folga', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_fixo_folga(usuario, funcionario_id):
    return _resposta_gestao(gestao_escala.fixo_folga, funcionario_id, ler_json() or {}, usuario)


@app.route('/api/gestao/escala/intervalos', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_escala_intervalos(usuario):
    return _resposta_gestao(gestao_escala.listar_intervalos, request.args.get('data'))


@app.route('/api/gestao/escala/intervalos/gerar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_intervalos_gerar(usuario):
    return _resposta_gestao(gestao_escala.gerar_intervalos, ler_json() or {}, usuario)


@app.route('/api/gestao/escala/intervalos/salvar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_intervalos_salvar(usuario):
    return _resposta_gestao(gestao_escala.salvar_intervalo, ler_json() or {}, usuario)


@app.route('/api/gestao/escala/telegram', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_telegram(usuario):
    return _resposta_gestao(gestao_escala.enviar_telegram, ler_json() or {}, usuario)


@app.route('/api/gestao/escala/mapa', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_mapa(usuario):
    """[DEPURAÇÃO MAPA] 📐 Arrumar mapa: grava onde fica cada posição (em proporção da planta)."""
    return _resposta_gestao(gestao_escala.salvar_mapa, ler_json() or {}, usuario)


@app.route('/api/gestao/escala/whatsapp/previa', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_escala_whatsapp_previa(usuario):
    return _resposta_gestao(gestao_escala.previa_whatsapp, request.args.get('data'), request.host_url)


@app.route('/api/gestao/escala/whatsapp', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_whatsapp(usuario):
    return _resposta_gestao(gestao_escala.iniciar_whatsapp, ler_json() or {}, usuario, request.host_url)


@app.route('/api/gestao/escala/intervalos/whatsapp/previa', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_escala_intervalos_whatsapp_previa(usuario):
    """[INTERVALOS NO WHATSAPP] quem recebe o horário do intervalo (e quem fica de fora)."""
    return _resposta_gestao(gestao_escala.previa_intervalos, request.args.get('data'))


@app.route('/api/gestao/escala/intervalos/whatsapp', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_escala_intervalos_whatsapp(usuario):
    """[INTERVALOS NO WHATSAPP] manda o horário do intervalo de cada um (andamento: /api/gestao/escala/whatsapp/<id>)."""
    return _resposta_gestao(gestao_escala.iniciar_intervalos, ler_json() or {}, usuario)


@app.route('/api/gestao/escala/whatsapp/<job_id>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_escala_whatsapp_andamento(usuario, job_id):
    return _resposta_gestao(gestao_escala.andamento_whatsapp, job_id)


# ==============================================================================
# == [GESTÃO WEB] Gestão › Freelancers e Pagamentos =============================
# ==============================================================================
try:
    import gestao_pagamentos
except Exception as _erro_import_pag:
    gestao_pagamentos = None
    logger.error(f"Gestão › Pagamentos DESLIGADA: não consegui carregar gestao_pagamentos.py ({_erro_import_pag})")


def _resposta_pagamentos(nome_funcao, *args):
    if gestao_pagamentos is None:
        return jsonify({"erro": "Freelancers/Pagamentos na Web não estão instalados no servidor "
                                "(falta gestao_pagamentos.py)."}), 503
    return _resposta_gestao(getattr(gestao_pagamentos, nome_funcao), *args)


@app.route('/api/gestao/freelancers', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_freelancers(usuario):
    return _resposta_pagamentos('listar_freelancers')


@app.route('/api/gestao/freelancers', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_freelancer_novo(usuario):
    return _resposta_pagamentos('salvar_freelancer', None, ler_json() or {}, usuario)


@app.route('/api/gestao/freelancers/<int:freelancer_id>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_freelancer_editar(usuario, freelancer_id):
    return _resposta_pagamentos('salvar_freelancer', freelancer_id, ler_json() or {}, usuario)


@app.route('/api/gestao/freelancers/<int:freelancer_id>/excluir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_freelancer_excluir(usuario, freelancer_id):
    return _resposta_pagamentos('excluir_freelancer', freelancer_id, ler_json() or {}, usuario)


# [GESTÃO WEB] 👥 Equipe › 👔 Fixos: o "Funcionários Cadastrados" do main.py pelo navegador (gestao_equipe.py).
try:
    import gestao_equipe
except Exception as _erro_import_equipe:
    gestao_equipe = None
    logger.error(f"Gestão › Equipe (fixos) DESLIGADA: não consegui carregar gestao_equipe.py ({_erro_import_equipe})")


def _resposta_equipe(nome_funcao, *args):
    if gestao_equipe is None:
        return jsonify({"erro": "Os funcionários fixos na Web não estão instalados no servidor (falta gestao_equipe.py)."}), 503
    return _resposta_gestao(getattr(gestao_equipe, nome_funcao), *args)


@app.route('/api/gestao/fixos', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_fixos(usuario):
    return _resposta_equipe('listar_fixos')


@app.route('/api/gestao/fixos', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_fixo_novo(usuario):
    return _resposta_equipe('salvar_fixo', None, ler_json() or {}, usuario)


@app.route('/api/gestao/fixos/<int:funcionario_id>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_fixo_detalhe(usuario, funcionario_id):
    return _resposta_equipe('detalhe', funcionario_id)


@app.route('/api/gestao/fixos/<int:funcionario_id>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_fixo_editar(usuario, funcionario_id):
    return _resposta_equipe('salvar_fixo', funcionario_id, ler_json() or {}, usuario)


@app.route('/api/gestao/fixos/<int:funcionario_id>/historico', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_fixo_historico(usuario, funcionario_id):
    return _resposta_equipe('historico', funcionario_id)


@app.route('/api/gestao/fixos/<int:funcionario_id>/tarefas-fixas', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_fixo_tarefas_fixas(usuario, funcionario_id):
    return _resposta_equipe('tarefas_fixas', funcionario_id)


@app.route('/api/gestao/fixos/<int:funcionario_id>/transferir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_fixo_transferir(usuario, funcionario_id):
    return _resposta_equipe('transferir', funcionario_id, ler_json() or {}, usuario)


@app.route('/api/gestao/fixos/<int:funcionario_id>/lancar-grupo', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_fixo_lancar_grupo(usuario, funcionario_id):
    return _resposta_equipe('lancar_no_grupo', funcionario_id, ler_json() or {}, usuario)


@app.route('/api/gestao/fixos/<int:funcionario_id>/zerar-pontos', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_fixo_zerar_pontos(usuario, funcionario_id):
    return _resposta_equipe('zerar_pontos', funcionario_id, ler_json() or {}, usuario)


@app.route('/api/gestao/fixos/<int:funcionario_id>/excluir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_fixo_excluir(usuario, funcionario_id):
    return _resposta_equipe('excluir_fixo', funcionario_id, ler_json() or {}, usuario)


# [FRENTE] 🧊 Checklist da frente: o repositor marca no app (PIN) o que está nos freezers; o gestor cadastra os
# freezers na Gestão Web. Regras e textos no exposicao.py.
try:
    import exposicao
except Exception as _erro_import_frente:
    exposicao = None
    logger.error(f"Checklist da frente DESLIGADO: não consegui carregar exposicao.py ({_erro_import_frente})")


def _resposta_frente(nome_funcao, *args):
    if exposicao is None:
        return jsonify({"erro": "O checklist da frente não está instalado no servidor (falta exposicao.py)."}), 503
    try:
        return jsonify(getattr(exposicao, nome_funcao)(*args)), 200
    except exposicao.ErroFrente as e:
        return jsonify({"erro": str(e)}), e.status
    except Exception as e:
        logger.exception(f"Erro no checklist da frente ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, avise o gestor."}), 500


@app.route('/api/compras/frente/situacao', methods=['GET'])
@compras_login()
def api_frente_situacao(usuario):
    return _resposta_frente('situacao')


@app.route('/api/compras/frente', methods=['GET'])
@compras_login()
def api_frente_checklist(usuario):
    return _resposta_frente('para_checklist')


@app.route('/api/compras/frente/concluir', methods=['POST'])
@compras_login()
def api_frente_concluir(usuario):
    return _resposta_frente('concluir', ler_json() or {}, usuario)


@app.route('/api/compras/frente/checklist/<int:checklist_id>', methods=['GET'])
@compras_login()
def api_frente_resultado(usuario, checklist_id):
    return _resposta_frente('resultado', checklist_id)


@app.route('/api/compras/frente/acao/<int:acao_id>', methods=['POST'])
@compras_login()
def api_frente_acao(usuario, acao_id):
    return _resposta_frente('marcar_acao', acao_id, ler_json() or {}, usuario)


@app.route('/gestao/frente')
def pagina_gestao_frente():
    return _pagina_gestao('gestao_frente.html', 'frente')


@app.route('/api/gestao/frente', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_frente(usuario):
    return _resposta_frente('painel')


@app.route('/api/gestao/frente/expositores', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_frente_expositor_novo(usuario):
    return _resposta_frente('salvar_expositor', None, ler_json() or {}, usuario)


@app.route('/api/gestao/frente/expositores/ordem', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_frente_ordem(usuario):
    return _resposta_frente('ordenar_expositores', ler_json() or {}, usuario)


@app.route('/api/gestao/frente/expositores/<int:expositor_id>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_frente_expositor(usuario, expositor_id):
    return _resposta_frente('salvar_expositor', expositor_id, ler_json() or {}, usuario)


@app.route('/api/gestao/frente/expositores/<int:expositor_id>/excluir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_frente_expositor_excluir(usuario, expositor_id):
    return _resposta_frente('excluir_expositor', expositor_id, usuario)


@app.route('/api/gestao/frente/expositores/<int:expositor_id>/produtos', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_frente_produtos(usuario, expositor_id):
    return _resposta_frente('salvar_produtos', expositor_id, ler_json() or {}, usuario)


@app.route('/api/gestao/frente/config', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_frente_config(usuario):
    return _resposta_frente('salvar_config', ler_json() or {}, usuario)


# [ESTOQUE WEB] 📦 Gestão › Estoque: as abas Catálogo e Fornecedores e a janela de Vínculos do programa do PC (gestao_estoque_main.py).
# Só gestor. As regras e as gravações são as do database.py (as mesmas do programa); a leitura da página está no gestao_estoque.py.
try:
    import gestao_estoque
except Exception as _erro_import_estoque:
    gestao_estoque = None
    logger.error(f"Gestão › Estoque DESLIGADA: não consegui carregar gestao_estoque.py ({_erro_import_estoque})")


def _resposta_estoque(nome_funcao, *args):
    if gestao_estoque is None:
        return jsonify({"erro": "O Estoque na Web não está instalado no servidor (falta gestao_estoque.py)."}), 503
    try:
        return jsonify(getattr(gestao_estoque, nome_funcao)(*args)), 200
    except gestao_estoque.ErroEstoque as e:
        return jsonify({"erro": str(e)}), e.status
    except Exception as e:
        logger.exception(f"Erro no Estoque da Gestão ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, veja o log."}), 500


@app.route('/gestao/estoque')
def pagina_gestao_estoque():
    return _pagina_gestao('gestao_estoque.html', 'estoque')


@app.route('/api/gestao/estoque/catalogo', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_catalogo(usuario):
    return _resposta_estoque('catalogo')


@app.route('/api/gestao/estoque/produtos', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_produto_novo(usuario):
    return _resposta_estoque('salvar_produto', None, ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/produtos/<int:produto_id>', methods=['GET', 'POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_produto(usuario, produto_id):
    if request.method == 'GET':
        return _resposta_estoque('produto', produto_id)
    return _resposta_estoque('salvar_produto', produto_id, ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/produtos/<int:produto_id>/excluir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_produto_excluir(usuario, produto_id):
    return _resposta_estoque('excluir_produto', produto_id, usuario)


@app.route('/api/gestao/estoque/produtos/<int:produto_id>/grafico', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_produto_grafico(usuario, produto_id):
    return _resposta_estoque('grafico', produto_id, request.args.get('meses', 12))


@app.route('/api/gestao/estoque/produtos/<acao>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_produtos_acao(usuario, acao):
    funcoes = {'ativos': 'definir_ativos', 'massa': 'editar_em_massa', 'renomear': 'renomear', 'juntar': 'juntar'}
    if acao in ('nomes', 'duplicados'):              # só leitura (POST por causa da lista de produtos)
        return _resposta_estoque('sugerir_nomes' if acao == 'nomes' else 'duplicados', ler_json() or {})
    if acao not in funcoes:
        return jsonify({"erro": "Ação inválida."}), 404
    return _resposta_estoque(funcoes[acao], ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/categorias', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_categorias(usuario):
    return _resposta_estoque('categorias')


@app.route('/api/gestao/estoque/categorias/<acao>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_categorias_acao(usuario, acao):
    funcoes = {'nova': 'criar_categoria', 'renomear': 'renomear_categoria', 'excluir': 'excluir_categoria', 'custo': 'custo_categoria'}
    if acao not in funcoes:
        return jsonify({"erro": "Ação inválida."}), 404
    return _resposta_estoque(funcoes[acao], ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/fornecedores', methods=['GET', 'POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_fornecedores(usuario):
    if request.method == 'GET':
        return _resposta_estoque('fornecedores')
    return _resposta_estoque('salvar_fornecedor', None, ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/fornecedores/<int:fornecedor_id>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_fornecedor(usuario, fornecedor_id):
    return _resposta_estoque('salvar_fornecedor', fornecedor_id, ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/fornecedores/<int:fornecedor_id>/excluir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_fornecedor_excluir(usuario, fornecedor_id):
    return _resposta_estoque('excluir_fornecedor', fornecedor_id, usuario)


# [ESTOQUE WEB] 🔗 Vínculos (etapa 3): a janela "Vínculos e Auditoria de Cadastros" do programa do PC
@app.route('/api/gestao/estoque/vinculos', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_vinculos(usuario):
    return _resposta_estoque('vinculos')


@app.route('/api/gestao/estoque/vinculos/juntar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_vinculos_juntar(usuario):
    return _resposta_estoque('juntar_vinculos', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/vinculos/<int:vinculo_id>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_vinculo(usuario, vinculo_id):
    return _resposta_estoque('salvar_vinculo', vinculo_id, ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/vinculos/<int:vinculo_id>/<acao>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_vinculo_acao(usuario, vinculo_id, acao):
    funcoes = {'produto-novo': 'criar_produto_do_vinculo', 'excluir': 'excluir_vinculo', 'fator-em-todas': 'fator_em_todas'}
    if acao not in funcoes:
        return jsonify({"erro": "Ação inválida."}), 404
    return _resposta_estoque(funcoes[acao], vinculo_id, ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/vinculos/<int:vinculo_id>/compras', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_vinculo_compras(usuario, vinculo_id):
    return _resposta_estoque('compras_do_vinculo', vinculo_id)


@app.route('/api/gestao/estoque/vinculos/<int:vinculo_id>/compras/<int:item_id>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_vinculo_compra(usuario, vinculo_id, item_id):
    return _resposta_estoque('corrigir_compra', vinculo_id, item_id, ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/vinculos/<int:vinculo_id>/compras/<int:item_id>/xml', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_vinculo_compra_xml(usuario, vinculo_id, item_id):
    return _resposta_estoque('xml_da_compra', vinculo_id, item_id)


# [ESTOQUE WEB] 🧾 Gestão › Estoque › Notas: a aba "Importação XML" do programa do PC (as notas da pasta da SEFAZ, os
# vínculos DE/PARA, salvar no estoque, recalcular custos e ajustar notas antigas). Só gestor. Regras no gestao_notas.py.
try:
    import gestao_notas
except Exception as _erro_import_notas:
    gestao_notas = None
    logger.error(f"Gestão › Estoque › Notas DESLIGADA: não consegui carregar gestao_notas.py ({_erro_import_notas})")


def _resposta_notas(nome_funcao, *args):
    if gestao_notas is None:
        return jsonify({"erro": "As Notas do Estoque na Web não estão instaladas no servidor (falta gestao_notas.py)."}), 503
    try:
        return jsonify(getattr(gestao_notas, nome_funcao)(*args)), 200
    except gestao_notas.ErroEstoque as e:
        return jsonify({"erro": str(e)}), e.status
    except Exception as e:
        logger.exception(f"Erro nas Notas do Estoque da Gestão ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, veja o log."}), 500


@app.route('/api/gestao/estoque/notas', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_notas(usuario):
    return _resposta_notas('listar_notas')


@app.route('/api/gestao/estoque/notas/nota/<chave>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_nota(usuario, chave):
    return _resposta_notas('nota', chave)


@app.route('/api/gestao/estoque/notas/nota/<chave>/itens/<int:n_item>/<acao>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_nota_item(usuario, chave, n_item, acao):
    funcoes = {'vincular': 'vincular_item', 'produto-novo': 'criar_produto_e_vincular'}
    if acao not in funcoes:
        return jsonify({"erro": "Ação inválida."}), 404
    return _resposta_notas(funcoes[acao], chave, n_item, ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/notas/<acao>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_notas_acao(usuario, acao):
    funcoes = {'salvar': 'salvar_notas', 'tirar': 'tirar_da_lista', 'enviar': 'enviar_xml',
               'recalcular-aplicar': 'aplicar_recalculo', 'diferencas-aplicar': 'aplicar_diferenca'}
    if acao == 'recalcular':
        return _resposta_notas('recalcular', ler_json() or {})
    if acao == 'buscar-sefaz':
        return _resposta_notas('buscar_sefaz', usuario)
    if acao not in funcoes:
        return jsonify({"erro": "Ação inválida."}), 404
    return _resposta_notas(funcoes[acao], ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/notas/buscar-sefaz', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_notas_busca(usuario):
    return _resposta_notas('estado_busca', request.args.get('id'))


@app.route('/api/gestao/estoque/notas/diferencas', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_notas_diferencas(usuario):
    return _resposta_notas('diferencas')


@app.route('/api/gestao/estoque/notas/diferencas/<int:nota_id>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_notas_diferenca(usuario, nota_id):
    return _resposta_notas('previa_diferenca', nota_id)


# [ESTOQUE WEB] 📝 Gestão › Estoque › Contagens: o "Histórico de Contagens" da aba 4 do programa do PC (ver, editar,
# juntar, itens avulsos, folha de contagem) e o 💰 Valor do Estoque. Só gestor. Regras no gestao_contagens.py.
try:
    import gestao_contagens
except Exception as _erro_import_contagens:
    gestao_contagens = None
    logger.error(f"Gestão › Estoque › Contagens DESLIGADA: não consegui carregar gestao_contagens.py ({_erro_import_contagens})")

_MSG_SEM_CONTAGENS = "As Contagens do Estoque na Web não estão instaladas no servidor (falta gestao_contagens.py ou planilha_xlsx.py)."


def _resposta_contagens(nome_funcao, *args):
    if gestao_contagens is None:
        return jsonify({"erro": _MSG_SEM_CONTAGENS}), 503
    try:
        return jsonify(getattr(gestao_contagens, nome_funcao)(*args)), 200
    except gestao_contagens.ErroEstoque as e:
        corpo = dict(getattr(e, 'dados', None) or {})   # (lançar contagem: quais produtos sumiram do catálogo etc.)
        corpo["erro"] = str(e)
        return jsonify(corpo), e.status
    except Exception as e:
        logger.exception(f"Erro nas Contagens do Estoque da Gestão ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, veja o log."}), 500


def _planilha_contagens(nome_funcao, *args):
    """Baixar a planilha (.xlsx) feita pelo gestao_contagens (folha de contagem, valor do estoque)."""
    if gestao_contagens is None:
        return jsonify({"erro": _MSG_SEM_CONTAGENS}), 503
    try:
        conteudo, nome = getattr(gestao_contagens, nome_funcao)(*args)
    except gestao_contagens.ErroEstoque as e:
        return jsonify({"erro": str(e)}), e.status
    except Exception as e:
        logger.exception(f"Erro ao gerar a planilha das Contagens ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor ao gerar a planilha. Tente de novo; se continuar, veja o log."}), 500
    from urllib.parse import quote
    resposta = app.make_response(conteudo)
    resposta.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resposta.headers['Content-Disposition'] = (f'attachment; filename="{gestao_contagens.planilha_xlsx.nome_ascii(nome)}"; '
                                               f"filename*=UTF-8''{quote(nome)}")
    resposta.headers['Cache-Control'] = 'no-store'
    return resposta


@app.route('/api/gestao/estoque/contagens', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagens(usuario):
    return _resposta_contagens('listar')


@app.route('/api/gestao/estoque/contagens/<int:contagem_id>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagem(usuario, contagem_id):
    return _resposta_contagens('contagem', contagem_id)


@app.route('/api/gestao/estoque/contagens/<int:contagem_id>/itens', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagem_itens(usuario, contagem_id):
    return _resposta_contagens('editar_item', contagem_id, ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/contagens/juntar/previa', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagens_juntar_previa(usuario):
    return _resposta_contagens('previa_juntar', ler_json() or {})


@app.route('/api/gestao/estoque/contagens/juntar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagens_juntar(usuario):
    return _resposta_contagens('juntar', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/contagens/avulsos', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagens_avulsos(usuario):
    return _resposta_contagens('avulsos')


@app.route('/api/gestao/estoque/contagens/avulsos/resolver', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagens_avulso_resolver(usuario):
    return _resposta_contagens('resolver_avulso', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/contagens/folha.xlsx', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagens_folha(usuario):
    return _planilha_contagens('folha_contagem')


@app.route('/api/gestao/estoque/contagens/custo-manual', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagens_custo(usuario):
    return _resposta_contagens('custo_manual', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/contagens/<int:contagem_id>/valor', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagem_valor(usuario, contagem_id):
    return _resposta_contagens('valor', contagem_id)


@app.route('/api/gestao/estoque/contagens/<int:contagem_id>/valor.xlsx', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagem_valor_excel(usuario, contagem_id):
    return _planilha_contagens('valor_excel', contagem_id)


@app.route('/api/gestao/estoque/contagens/<int:contagem_id>/valor/<acao>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagem_valor_acao(usuario, contagem_id, acao):
    funcoes = {'fechar': 'fechar_valor', 'reabrir': 'reabrir_valor', 'quantidade': 'informar_quantidade'}
    if acao not in funcoes:
        return jsonify({"erro": "Ação inválida."}), 404
    return _resposta_contagens(funcoes[acao], contagem_id, ler_json() or {}, usuario)


# ✍️ Lançar contagem pelo computador (teclado e leitor de código de barras): a tela "4. Lançar Contagem Física" do programa
@app.route('/api/gestao/estoque/contagens/nova/dados', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagem_nova_dados(usuario):
    return _resposta_contagens('dados_lancar', request.args.get('data'))


@app.route('/api/gestao/estoque/contagens/nova/codigos', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagem_nova_codigos(usuario):
    return _resposta_contagens('codigos_lancar')


@app.route('/api/gestao/estoque/contagens/nova/lista', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagem_nova_lista(usuario):
    return _resposta_contagens('lista_lancar', ler_json() or {})


@app.route('/api/gestao/estoque/contagens/nova/conferir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagem_nova_conferir(usuario):
    return _resposta_contagens('conferir_lancar', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/contagens/nova/salvar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_contagem_nova_salvar(usuario):
    return _resposta_contagens('salvar_lancar', ler_json() or {}, usuario)


# [ESTOQUE WEB] 🛒 Gestão › Estoque › Sugestão: a aba "5. Sugestão de Compra" do programa do PC (a mesma conta), o 📤 pedido
# por fornecedor, 📊 Excel, 🖨️ PDF, o 📜 histórico de compras do produto e o 🍦 Buffet. Só gestor. Regras no gestao_sugestao.py.
try:
    import gestao_sugestao
except Exception as _erro_import_sugestao:
    gestao_sugestao = None
    logger.error(f"Gestão › Estoque › Sugestão DESLIGADA: não consegui carregar gestao_sugestao.py ({_erro_import_sugestao})")

_MSG_SEM_SUGESTAO = "A Sugestão de compra na Web não está instalada no servidor (falta gestao_sugestao.py ou planilha_xlsx.py)."


def _resposta_sugestao(nome_funcao, *args):
    if gestao_sugestao is None:
        return jsonify({"erro": _MSG_SEM_SUGESTAO}), 503
    try:
        return jsonify(getattr(gestao_sugestao, nome_funcao)(*args)), 200
    except gestao_sugestao.ErroEstoque as e:
        corpo = dict(getattr(e, 'dados', None) or {})
        corpo["erro"] = str(e)
        return jsonify(corpo), e.status
    except Exception as e:
        logger.exception(f"Erro na Sugestão de compra da Gestão ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, veja o log."}), 500


def _arquivo_sugestao(nome_funcao, tipo, *args):
    """Baixar o Excel (.xlsx) ou o PDF feito pelo gestao_sugestao."""
    if gestao_sugestao is None:
        return jsonify({"erro": _MSG_SEM_SUGESTAO}), 503
    try:
        conteudo, nome = getattr(gestao_sugestao, nome_funcao)(*args)
    except gestao_sugestao.ErroEstoque as e:
        return jsonify({"erro": str(e)}), e.status
    except Exception as e:
        logger.exception(f"Erro ao gerar o arquivo da Sugestão de compra ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor ao gerar o arquivo. Tente de novo; se continuar, veja o log."}), 500
    from urllib.parse import quote
    resposta = app.make_response(conteudo)
    resposta.headers['Content-Type'] = ('application/pdf' if tipo == 'pdf' else
                                        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resposta.headers['Content-Disposition'] = (f'attachment; filename="{gestao_sugestao.planilha_xlsx.nome_ascii(nome)}"; '
                                               f"filename*=UTF-8''{quote(nome)}")
    resposta.headers['Cache-Control'] = 'no-store'
    return resposta


@app.route('/api/gestao/estoque/sugestao/dados', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_sugestao_dados(usuario):
    return _resposta_sugestao('dados')


@app.route('/api/gestao/estoque/sugestao/gerar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_sugestao_gerar(usuario):
    return _resposta_sugestao('gerar', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/sugestao/linhas', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_sugestao_linhas(usuario):
    return _resposta_sugestao('linhas', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/sugestao/pedido', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_sugestao_pedido(usuario):
    return _resposta_sugestao('pedido', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/sugestao/pedido.xlsx', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_sugestao_pedido_excel(usuario):
    return _arquivo_sugestao('pedido_excel', 'xlsx', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/sugestao/tabela.xlsx', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_sugestao_excel(usuario):
    return _arquivo_sugestao('excel', 'xlsx', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/sugestao/imprimir.pdf', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_sugestao_pdf(usuario):
    return _arquivo_sugestao('pdf', 'pdf', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/sugestao/historico/<int:produto_id>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_sugestao_historico(usuario, produto_id):
    return _resposta_sugestao('historico', produto_id)


@app.route('/api/gestao/estoque/buffet', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_buffet(usuario):
    return _resposta_sugestao('buffet', request.args.get('dias'), request.args.get('vagas'))


@app.route('/api/gestao/estoque/buffet/sabores', methods=['GET', 'POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_buffet_sabores(usuario):
    if request.method == 'POST':
        return _resposta_sugestao('salvar_buffet_sabores', ler_json() or {}, usuario)
    return _resposta_sugestao('buffet_sabores')


# [ESTOQUE WEB] 🔎 Gestão › Estoque › Consultas (produto: histórico de preços; nota fiscal: itens da nota) e
# 🏷️ Cadastro Franquia: as abas do programa do PC com o mesmo nome. Só gestor. Regras no gestao_consultas.py e no
# gestao_franquia.py (que usa o cadastro_franquia.py do programa).
try:
    import gestao_consultas
except Exception as _erro_import_consultas:
    gestao_consultas = None
    logger.error(f"Gestão › Estoque › Consultas DESLIGADA: não consegui carregar gestao_consultas.py ({_erro_import_consultas})")
try:
    import gestao_franquia
except Exception as _erro_import_franquia:
    gestao_franquia = None
    logger.error(f"Gestão › Estoque › Cadastro Franquia DESLIGADO: não consegui carregar gestao_franquia.py "
                 f"({_erro_import_franquia})")

_MSG_SEM_CONSULTAS = "As Consultas na Web não estão instaladas no servidor (falta gestao_consultas.py ou planilha_xlsx.py)."
_MSG_SEM_FRANQUIA = ("O Cadastro Franquia na Web não está instalado no servidor (falta gestao_franquia.py, "
                     "cadastro_franquia.py ou planilha_xlsx.py).")


def _resposta_modulo(modulo, msg_sem, nome_funcao, *args):
    if modulo is None:
        return jsonify({"erro": msg_sem}), 503
    try:
        return jsonify(getattr(modulo, nome_funcao)(*args)), 200
    except modulo.ErroEstoque as e:
        corpo = dict(getattr(e, 'dados', None) or {})
        corpo["erro"] = str(e)
        return jsonify(corpo), e.status
    except Exception as e:
        logger.exception(f"Erro na Gestão › Estoque ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, veja o log."}), 500


def _arquivo_modulo(modulo, msg_sem, nome_funcao, *args):
    """Baixar o Excel (.xlsx) feito pelo módulo (o mesmo jeito da Sugestão de compra)."""
    if modulo is None:
        return jsonify({"erro": msg_sem}), 503
    try:
        conteudo, nome = getattr(modulo, nome_funcao)(*args)
    except modulo.ErroEstoque as e:
        corpo = dict(getattr(e, 'dados', None) or {})
        corpo["erro"] = str(e)
        return jsonify(corpo), e.status
    except Exception as e:
        logger.exception(f"Erro ao gerar o arquivo da Gestão › Estoque ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor ao gerar o arquivo. Tente de novo; se continuar, veja o log."}), 500
    from urllib.parse import quote
    resposta = app.make_response(conteudo)
    resposta.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resposta.headers['Content-Disposition'] = (f'attachment; filename="{modulo.planilha_xlsx.nome_ascii(nome)}"; '
                                               f"filename*=UTF-8''{quote(nome)}")
    resposta.headers['Cache-Control'] = 'no-store'
    return resposta


def _consultas(nome_funcao, *args):
    return _resposta_modulo(gestao_consultas, _MSG_SEM_CONSULTAS, nome_funcao, *args)


def _franquia(nome_funcao, *args):
    return _resposta_modulo(gestao_franquia, _MSG_SEM_FRANQUIA, nome_funcao, *args)


@app.route('/api/gestao/estoque/consultas/produtos', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_consultas_produtos(usuario):
    return _consultas('produtos')


@app.route('/api/gestao/estoque/consultas/produto/<int:produto_id>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_consultas_produto(usuario, produto_id):
    return _consultas('produto', produto_id, request.args.get('periodo'))


@app.route('/api/gestao/estoque/consultas/produto/<int:produto_id>/historico.xlsx', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_consultas_produto_excel(usuario, produto_id):
    return _arquivo_modulo(gestao_consultas, _MSG_SEM_CONSULTAS, 'produto_excel', produto_id, request.args.get('periodo'))


@app.route('/api/gestao/estoque/consultas/notas', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_consultas_notas(usuario):
    return _consultas('notas')


@app.route('/api/gestao/estoque/consultas/nota/<int:nota_id>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_consultas_nota(usuario, nota_id):
    return _consultas('nota', nota_id)


@app.route('/api/gestao/estoque/franquia', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_franquia(usuario):
    return _franquia('lista')


@app.route('/api/gestao/estoque/franquia/salvar/<int:produto_id>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_franquia_salvar(usuario, produto_id):
    return _franquia('salvar', produto_id, ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/franquia/voltar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_franquia_voltar(usuario):
    return _franquia('voltar_sugestao', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/franquia/markup', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_franquia_markup(usuario):
    return _franquia('aplicar_markup', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/franquia/marcar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_franquia_marcar(usuario):
    return _franquia('marcar', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/franquia/planilha.xlsx', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_franquia_planilha(usuario):
    return _arquivo_modulo(gestao_franquia, _MSG_SEM_FRANQUIA, 'planilha', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/franquia/markups', methods=['GET', 'POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_franquia_markups(usuario):
    if request.method == 'POST':
        return _franquia('salvar_markups', ler_json() or {}, usuario)
    return _franquia('markups')


@app.route('/api/gestao/estoque/franquia/codigos', methods=['GET', 'POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_franquia_codigos(usuario):
    if request.method == 'POST':
        return _franquia('codigos_iniciar', usuario)
    return _franquia('codigos_estado', request.args.get('id'))


# [ESTOQUE WEB] ⚙️ Gestão › Estoque › Administração (a aba "6. Administração / Reset" do programa do PC): excluir notas
# e contagens (com confirmação dupla) e o 💾 backup do estoque em Excel. Só gestor. Regras no gestao_administracao.py.
# O ☢️ Apagar tudo e recomeçar o estoque NÃO tem rota: continua só no programa do PC.
try:
    import gestao_administracao
except Exception as _erro_import_admin:
    gestao_administracao = None
    logger.error(f"Gestão › Estoque › Administração DESLIGADA: não consegui carregar gestao_administracao.py "
                 f"({_erro_import_admin})")

_MSG_SEM_ADMIN = ("A Administração do estoque na Web não está instalada no servidor (falta gestao_administracao.py, "
                  "gestao_contagens.py ou planilha_xlsx.py).")


def _admin(nome_funcao, *args):
    return _resposta_modulo(gestao_administracao, _MSG_SEM_ADMIN, nome_funcao, *args)


@app.route('/api/gestao/estoque/admin/notas', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_admin_notas(usuario):
    return _admin('notas')


@app.route('/api/gestao/estoque/admin/notas/conferir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_admin_notas_conferir(usuario):
    return _admin('conferir_notas', ler_json() or {})


@app.route('/api/gestao/estoque/admin/notas/excluir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_admin_notas_excluir(usuario):
    return _admin('excluir_notas', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/admin/contagens', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_admin_contagens(usuario):
    return _admin('contagens')


@app.route('/api/gestao/estoque/admin/contagens/conferir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_admin_contagens_conferir(usuario):
    return _admin('conferir_contagens', ler_json() or {})


@app.route('/api/gestao/estoque/admin/contagens/excluir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_admin_contagens_excluir(usuario):
    return _admin('excluir_contagens', ler_json() or {}, usuario)


@app.route('/api/gestao/estoque/admin/backup.xlsx', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_estoque_admin_backup(usuario):
    return _arquivo_modulo(gestao_administracao, _MSG_SEM_ADMIN, 'backup', usuario)


# [DELIVERY] 🛵 Página de pedidos (/pedir, pública: link da bio e dos posts) e Gestão › 🛵 Delivery. Regras no delivery.py.
try:
    import delivery
except Exception as _erro_import_delivery:
    delivery = None
    logger.error(f"Página de pedidos DESLIGADA: não consegui carregar delivery.py ({_erro_import_delivery})")


def _resposta_delivery(nome_funcao, *args):
    if delivery is None:
        return jsonify({"erro": "A página de pedidos não está instalada no servidor (falta delivery.py)."}), 503
    try:
        return jsonify(getattr(delivery, nome_funcao)(*args)), 200
    except delivery.ErroDelivery as e:
        return jsonify({"erro": str(e)}), e.status
    except Exception as e:
        logger.exception(f"Erro na página de pedidos ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, avise o gestor."}), 500


@app.route('/pedir')
@app.route('/pedir/')
def pagina_pedir():
    aviso = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
             '<title>Gela Boca</title><p style="font:18px system-ui;text-align:center;margin-top:30vh">'
             'Estamos ajustando a página de pedidos. Tente de novo em alguns minutos. 🍦</p>')
    if delivery is None:
        return aviso, 503
    try:
        p = delivery.pagina()
        base = delivery.endereco(request.host_url)[0]
    except Exception as e:
        logger.exception(f"Página de pedidos fora do ar: {e}")
        return aviso, 503
    img = p['capa'] or p['logo']
    resposta = app.make_response(render_template('pedir.html', p=p, previa=request.args.get('previa') == '1', url=base + '/pedir',
                                                 og_imagem=f"{base}/pedir/arquivos/{img}" if img else ''))
    resposta.headers['Cache-Control'] = 'no-cache'
    return resposta


@app.route('/pedir/arquivos/<nome>')
def pedir_arquivo(nome):
    if delivery is None:
        return jsonify({"erro": "Não encontrado."}), 404
    try:
        caminho = delivery.caminho_foto(nome)
    except delivery.ErroDelivery:
        return jsonify({"erro": "Não encontrado."}), 404
    return send_from_directory(os.path.dirname(caminho), os.path.basename(caminho), max_age=30 * 24 * 3600)


@app.route('/pedir/clique', methods=['POST'])
def pedir_clique():
    """O celular de quem abriu a página avisa a visita/o clique (navigator.sendBeacon: texto com JSON)."""
    if delivery is None or (request.content_length or 0) > 2048:
        return '', 204
    try:
        import json as _json
        bruto = request.get_data(cache=False, as_text=True)[:2048]
        dados = _json.loads(bruto) if bruto else {}
        delivery.registrar_clique(dados if isinstance(dados, dict) else {}, _ip_do_cliente())
    except Exception as e:
        logger.warning(f"[DELIVERY] clique não contado: {e}")
    return '', 204


@app.route('/gestao/delivery')
def pagina_gestao_delivery():
    return _pagina_gestao('gestao_delivery.html', 'delivery')


@app.route('/api/gestao/delivery', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_delivery(usuario):
    return _resposta_delivery('painel', request.host_url, request.args.get('dias', 30))


@app.route('/api/gestao/delivery/config', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_delivery_config(usuario):
    return _resposta_delivery('salvar_config', ler_json() or {}, usuario)


@app.route('/api/gestao/delivery/foto', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_delivery_foto(usuario):
    return _resposta_delivery('salvar_foto', ler_json() or {}, usuario)


@app.route('/api/gestao/delivery/qr', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_delivery_qr(usuario):
    if delivery is None:
        return jsonify({"erro": "A página de pedidos não está instalada no servidor (falta delivery.py)."}), 503
    base, local = delivery.endereco(request.host_url)
    url = base + '/pedir'
    return jsonify({'url': url, 'local': local, 'svg': delivery.qr_svg(url)}), 200


@app.route('/api/gestao/delivery/marcas', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_delivery_marca_nova(usuario):
    return _resposta_delivery('salvar_marca', None, ler_json() or {}, usuario)


@app.route('/api/gestao/delivery/marcas/ordem', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_delivery_marcas_ordem(usuario):
    return _resposta_delivery('ordenar_marcas', ler_json() or {}, usuario)


@app.route('/api/gestao/delivery/marcas/<int:marca_id>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_delivery_marca(usuario, marca_id):
    return _resposta_delivery('salvar_marca', marca_id, ler_json() or {}, usuario)


@app.route('/api/gestao/delivery/marcas/<int:marca_id>/excluir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_delivery_marca_excluir(usuario, marca_id):
    return _resposta_delivery('excluir_marca', marca_id, usuario)


@app.route('/api/gestao/delivery/origens', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_delivery_origem(usuario):
    return _resposta_delivery('salvar_origem', ler_json() or {}, usuario)


@app.route('/api/gestao/delivery/origens/<slug>/excluir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_delivery_origem_excluir(usuario, slug):
    return _resposta_delivery('excluir_origem', slug, usuario)


# [5x2] 👥 Equipe › 📅 Folgas: padrão de folgas (5x2 fixo / rodízio / 6x1 do cadastro), trocas e regras.
try:
    import gestao_folgas
except Exception as _erro_import_folgas:
    gestao_folgas = None
    logger.error(f"Gestão › Folgas DESLIGADA: não consegui carregar gestao_folgas.py ({_erro_import_folgas})")


def _resposta_folgas(nome_funcao, *args):
    if gestao_folgas is None:
        return jsonify({"erro": "As folgas na Web não estão instaladas no servidor (falta gestao_folgas.py / folgas.py)."}), 503
    return _resposta_gestao(getattr(gestao_folgas, nome_funcao), *args)


@app.route('/api/gestao/folgas', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_folgas(usuario):
    return _resposta_folgas('grade', request.args.to_dict())


@app.route('/api/gestao/folgas/regras', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_folgas_regras(usuario):
    return _resposta_folgas('ver_regras')


@app.route('/api/gestao/folgas/regras', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_folgas_regras_salvar(usuario):
    return _resposta_folgas('salvar_regras', ler_json() or {}, usuario)


@app.route('/api/gestao/folgas/rodizio', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_folgas_rodizio_candidatos(usuario):
    """[5x2 ETAPA 3] ✨ quem pode entrar no rodízio e o movimento de cada dia."""
    return _resposta_folgas('candidatos_rodizio')


@app.route('/api/gestao/folgas/rodizio/sugerir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_folgas_rodizio_sugerir(usuario):
    return _resposta_folgas('sugerir', ler_json() or {})


@app.route('/api/gestao/folgas/rodizio/aplicar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_folgas_rodizio_aplicar(usuario):
    return _resposta_folgas('aplicar_rodizio', ler_json() or {}, usuario)


@app.route('/api/gestao/folgas/envio/previa', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_folgas_envio_previa(usuario):
    """[5x2 ETAPA 3] 📲 a mensagem das folgas do mês de cada pessoa (não manda nada)."""
    return _resposta_folgas('previa_envio', request.args.to_dict())


@app.route('/api/gestao/folgas/envio', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_folgas_envio(usuario):
    return _resposta_folgas('enviar_folgas', ler_json() or {}, usuario)


@app.route('/api/gestao/folgas/envio/<job_id>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_folgas_envio_andamento(usuario, job_id):
    return _resposta_folgas('andamento_envio', job_id)


@app.route('/api/gestao/folgas/<int:funcionario_id>/padrao', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_folgas_padrao(usuario, funcionario_id):
    return _resposta_folgas('padrao', funcionario_id)


@app.route('/api/gestao/folgas/<int:funcionario_id>/padrao', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_folgas_padrao_salvar(usuario, funcionario_id):
    return _resposta_folgas('salvar_padrao', funcionario_id, ler_json() or {}, usuario)


@app.route('/api/gestao/folgas/<int:funcionario_id>/padrao/apagar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_folgas_padrao_apagar(usuario, funcionario_id):
    return _resposta_folgas('apagar_padrao', funcionario_id, ler_json() or {}, usuario)


@app.route('/api/gestao/folgas/<int:funcionario_id>/dia', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_folgas_dia(usuario, funcionario_id):
    return _resposta_folgas('trocar_dia', funcionario_id, ler_json() or {}, usuario)


@app.route('/api/gestao/pagamentos', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos(usuario):
    return _resposta_pagamentos('listar', request.args.to_dict())


@app.route('/api/gestao/pagamentos/previa-correcao', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos_previa(usuario):
    return _resposta_pagamentos('previa_correcao', ler_json() or {})


@app.route('/api/gestao/pagamentos/corrigir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos_corrigir(usuario):
    return _resposta_pagamentos('corrigir', ler_json() or {}, usuario)


@app.route('/api/gestao/pagamentos/pagar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos_pagar(usuario):
    return _resposta_pagamentos('pagar', ler_json() or {}, usuario)


@app.route('/api/gestao/pagamentos/desfazer', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos_desfazer(usuario):
    return _resposta_pagamentos('desfazer', ler_json() or {}, usuario)


@app.route('/api/gestao/pagamentos/excluir', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos_excluir(usuario):
    """[EXCLUIR PAGAMENTO] tira turnos pendentes da lista de pagamentos (continuam na escala)."""
    return _resposta_pagamentos('excluir', ler_json() or {}, usuario)


@app.route('/api/gestao/pagamentos/restaurar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos_restaurar(usuario):
    return _resposta_pagamentos('restaurar', ler_json() or {}, usuario)


@app.route('/api/gestao/pagamentos/recibo', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos_recibo(usuario):
    return _resposta_pagamentos('recibo', ler_json() or {})


@app.route('/api/gestao/pagamentos/recibo-enviar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos_recibo_enviar(usuario):
    return _resposta_pagamentos('enviar_recibo_agora', ler_json() or {}, usuario)


@app.route('/api/gestao/pagamentos/recibos-previa', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos_recibos_previa(usuario):
    return _resposta_pagamentos('recibos_previa', ler_json() or {})


@app.route('/api/gestao/pagamentos/recibos-enviar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos_recibos_enviar(usuario):
    return _resposta_pagamentos('enviar_recibos_lote', ler_json() or {}, usuario)


@app.route('/api/gestao/pagamentos/excel', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos_excel(usuario):
    if gestao_pagamentos is None:
        return _resposta_pagamentos('planilha')
    try:
        conteudo, nome = gestao_pagamentos.planilha(request.args.to_dict())
    except gestao_escala.ErroEscala as e:
        return jsonify({"erro": str(e)}), e.status
    except Exception as e:
        logger.exception(f"Erro ao gerar a planilha de pagamentos: {e}")
        return jsonify({"erro": "Erro no servidor ao gerar a planilha. Veja o log."}), 500
    resposta = app.make_response(conteudo)
    resposta.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resposta.headers['Content-Disposition'] = f'attachment; filename="{nome}"'
    resposta.headers['Cache-Control'] = 'no-store'
    return resposta


@app.route('/api/gestao/pagamentos/valores', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos_valores(usuario):
    return _resposta_pagamentos('valores')


@app.route('/api/gestao/pagamentos/valores/exemplos', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos_valores_exemplos(usuario):
    return _resposta_pagamentos('exemplos_valores', ler_json() or {})


@app.route('/api/gestao/pagamentos/valores', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_pagamentos_valores_salvar(usuario):
    return _resposta_pagamentos('salvar_valores', ler_json() or {}, usuario)


@app.route('/api/gestao/feriados', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_feriados(usuario):
    return _resposta_pagamentos('feriados', request.args.get('ano'))


@app.route('/api/gestao/feriados', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_feriados_adicionar(usuario):
    return _resposta_pagamentos('adicionar_feriado', ler_json() or {}, usuario)


@app.route('/api/gestao/feriados/nacionais', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_feriados_nacionais(usuario):
    return _resposta_pagamentos('feriados_nacionais', ler_json() or {}, usuario)


@app.route('/api/gestao/feriados/remover', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_feriados_remover(usuario):
    return _resposta_pagamentos('remover_feriados', ler_json() or {}, usuario)


# ---------------- [FOLHA × FATURAMENTO] folha (fixos + freelancers) x faturamento x clima ----------------
try:
    import folha_faturamento
    import clima
except Exception as _erro_import_folha:
    folha_faturamento = clima = None
    logger.error(f"Folha × Faturamento DESLIGADO: não consegui carregar folha_faturamento.py/clima.py ({_erro_import_folha})")


def _resposta_folha(funcao, *args):
    if folha_faturamento is None:
        return jsonify({"erro": "Folha × Faturamento não está instalado no servidor (falta folha_faturamento.py ou clima.py)."}), 503
    try:
        return jsonify(funcao(*args)), 200
    except (folha_faturamento.ErroFolha, clima.ErroClima) as e:
        return jsonify({"erro": str(e)}), 400
    except Exception as e:
        logger.exception(f"Erro na Folha × Faturamento ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, veja o log."}), 500


@app.route('/gestao/folha')
def pagina_gestao_folha():
    return _pagina_gestao('gestao_folha.html', 'folha')


@app.route('/api/gestao/folha', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_folha(usuario):
    return _resposta_folha(lambda: folha_faturamento.painel(request.args.get('mes') or None, request.args.get('periodo') or '90'))


@app.route('/api/gestao/folha/resumo', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_folha_resumo(usuario):
    return _resposta_folha(lambda: folha_faturamento.resumo())


@app.route('/api/gestao/folha/fixa', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_folha_fixa(usuario):
    dados = ler_json() or {}
    return _resposta_folha(lambda: folha_faturamento.definir_folha_fixa(dados.get('mes'), dados.get('valor'), usuario))


@app.route('/api/gestao/folha/meta', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_folha_meta(usuario):
    dados = ler_json() or {}
    return _resposta_folha(lambda: folha_faturamento.definir_meta(dados.get('meta'), usuario))


@app.route('/api/gestao/folha/meta-faturamento', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_folha_meta_faturamento(usuario):
    """[META DO MÊS] 🎯 valor da meta de faturamento do mês (a da TV); os próximos meses nascem com ele."""
    dados = ler_json() or {}
    return _resposta_folha(lambda: folha_faturamento.definir_meta_faturamento(dados.get('valor'), usuario))


@app.route('/api/gestao/folha/super-meta', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_folha_super_meta(usuario):
    dados = ler_json() or {}
    return _resposta_folha(lambda: folha_faturamento.definir_super_meta(dados.get('super_meta'), usuario))


@app.route('/api/gestao/folha/sugestao', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_folha_sugestao(usuario):
    """[SUGESTÃO AMANHÃ] Prévia da mensagem das 14h (no sábado, mostra a de domingo)."""
    def previa():
        try:                                 # [AUDITORIA] clima velho: busca de novo, como nos 👀 Avisos de agora
            import avisos_agora
            avisos_agora.clima_fresco()
        except Exception as e:
            logger.warning(f"Prévia da sugestão: clima não atualizado ({e})")
        hoje = datetime.now().date()
        datas = folha_faturamento.dias_da_sugestao(hoje) or [hoje + timedelta(days=1)]
        return {'texto': folha_faturamento.texto_sugestao(datas, hoje), 'dias': [d.isoformat() for d in datas]}
    return _resposta_folha(previa)


@app.route('/api/gestao/folha/atipico', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_folha_atipico(usuario):
    dados = ler_json() or {}
    return _resposta_folha(lambda: folha_faturamento.marcar_atipico(dados.get('data'), dados.get('motivo'), usuario))


@app.route('/api/gestao/folha/faturamento', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_folha_faturamento_ver(usuario):
    return _resposta_folha(lambda: folha_faturamento.consultar_faturamento(request.args.get('data')))


# ---------------- [WHATSAPP GRUPO] para onde vão os avisos da gestão (Telegram / WhatsApp / os dois) ----------------
@app.route('/gestao/avisos')
def pagina_gestao_avisos():
    return _pagina_gestao('gestao_avisos.html', 'avisos')


def _resposta_avisos(funcao):
    try:
        return jsonify(funcao()), 200
    except ValueError as e:
        return jsonify({"erro": str(e)}), 400
    except Exception as e:
        import notificador_whatsapp
        if isinstance(e, notificador_whatsapp.ErroWhatsApp):
            return jsonify({"erro": str(e)}), 400
        logger.exception(f"Erro nos avisos da gestão ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, veja o log."}), 500


@app.route('/api/gestao/avisos', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_avisos(usuario):
    import alertas_estoque
    import notificador_whatsapp
    tipos = [{'chave': c, 'nome': n, 'quando': q, 'descricao': d} for c, n, q, d in alertas_estoque.TIPOS_AVISO]   # [AVISOS LIMPOS]
    return _resposta_avisos(lambda: {'config': alertas_estoque.config_avisos(), 'zapi': bool(notificador_whatsapp._base_url()),
                                     'tipos': tipos})


@app.route('/api/gestao/avisos/grupos', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_avisos_grupos(usuario):
    import notificador_whatsapp
    return _resposta_avisos(notificador_whatsapp.listar_grupos)


@app.route('/api/gestao/avisos', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_avisos_salvar(usuario):
    import alertas_estoque
    dados = ler_json() or {}
    return _resposta_avisos(lambda: alertas_estoque.salvar_config_avisos(dados.get('canal'), dados.get('grupo_id'),
                                                                         dados.get('grupo_nome'), usuario,
                                                                         dados.get('desligados')))


@app.route('/api/gestao/avisos/agora', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_avisos_agora(usuario):
    """[AVISOS DE AGORA] Sem ?tipo: a lista. Com ?tipo=previsao (etc.): o aviso montado agora, sem enviar."""
    import avisos_agora
    tipo = request.args.get('tipo')
    return _resposta_avisos(lambda: avisos_agora.ver(tipo) if tipo else {'avisos': avisos_agora.lista()})


@app.route('/api/gestao/avisos/teste', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_avisos_teste(usuario):
    import alertas_estoque
    texto = (f"✅ <b>Teste dos avisos da gestão</b> · Gela Boca\nEnviado por {alertas_estoque.esc(usuario.get('nome', '?'))} "
             f"em {datetime.now():%d/%m às %H:%M}.\nDaqui para frente chegam aqui: <b>clima e previsão</b>, "
             "<b>notas da SEFAZ e orçamentos</b>, <b>faturamento e folha</b> e <b>estoque</b>.")
    return _resposta_avisos(lambda: alertas_estoque.enviar_detalhado(texto))


# ---------------- [CLAUDE] Gestão › 🤖 Claude: ligar, chave (fica só no banco), gasto, o que ele sabe, lições e placar ----------------
@app.route('/gestao/claude')
def pagina_gestao_claude():
    return _pagina_gestao('gestao_claude.html', 'claude')


@app.route('/api/gestao/claude', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_claude(usuario):
    import atendimento_ia
    return _resposta_atendimento(lambda: atendimento_ia.painel_gestao(usuario))


@app.route('/api/gestao/claude/texto', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_claude_texto(usuario):
    import atendimento_ia
    return _resposta_atendimento(lambda: atendimento_ia.texto_do_claude(usuario))


@app.route('/api/gestao/claude/ajustes', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_claude_ajustes(usuario):
    import atendimento_ia
    return _resposta_atendimento(lambda: atendimento_ia.salvar_ajustes(ler_json() or {}, usuario))


@app.route('/api/gestao/claude/chave', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_claude_chave(usuario):
    import atendimento_ia
    return _resposta_atendimento(lambda: atendimento_ia.salvar_chave(ler_json() or {}, usuario))


@app.route('/api/gestao/claude/testar', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_claude_testar(usuario):
    import atendimento_ia
    return _resposta_atendimento(lambda: atendimento_ia.testar_chave(usuario))


@app.route('/api/gestao/claude/licoes/<int:licao_id>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_claude_licao(usuario, licao_id):
    import atendimento_ia
    return _resposta_atendimento(lambda: atendimento_ia.decidir_licao(licao_id, ler_json() or {}, usuario))


@app.route('/api/gestao/folha/faturamento', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_folha_faturamento_lancar(usuario):
    dados = ler_json() or {}
    return _resposta_folha(lambda: folha_faturamento.lancar_faturamento(dados.get('data'), dados.get('valor'), usuario))


# ---------------- [CLIENTES] cadastro e mensagens para clientes (lista de transmissão) ----------------
@app.route('/gestao/clientes')
def pagina_gestao_clientes():
    return _pagina_gestao('gestao_clientes.html', 'clientes')


def _resposta_clientes(funcao):
    import clientes
    try:
        return jsonify(funcao()), 200
    except clientes.ErroClientes as e:
        return jsonify({"erro": str(e)}), e.status
    except Exception as e:
        logger.exception(f"Erro em clientes ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, veja o log."}), 500


@app.route('/api/gestao/clientes', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_clientes(usuario):
    import clientes
    return _resposta_clientes(lambda: clientes.listar(request.args))


@app.route('/api/gestao/clientes', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_clientes_salvar(usuario):
    import clientes
    dados = ler_json() or {}
    return _resposta_clientes(lambda: clientes.salvar(dados.get('id'), dados, usuario))


@app.route('/api/gestao/clientes/<acao>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_clientes_acao(usuario, acao):
    import clientes
    dados = ler_json() or {}
    acoes = {
        'excluir': lambda: clientes.excluir(dados.get('id'), usuario),
        'saida': lambda: clientes.definir_saida(dados.get('id'), bool(dados.get('saiu')), usuario),
        'foto': lambda: clientes.salvar_foto(dados.get('foto')),
        'previa': lambda: clientes.previa(dados),
        'teste': lambda: clientes.enviar_teste(dados),
        'importar-previa': lambda: clientes.previa_importacao(dados),
        'importar': lambda: clientes.importar(dados, usuario),
        'numero': lambda: clientes.salvar_numero(dados, usuario),
        'aniversario': lambda: clientes.salvar_config_aniversario(dados, usuario),
        'endereco': lambda: clientes.salvar_endereco(dados, usuario),
        'lote': lambda: clientes.lote(dados, usuario),                         # [CLIENTES+] vários de uma vez
        'etiqueta': lambda: clientes.acao_etiqueta(dados, usuario),            # renomear / apagar etiqueta
        'conferir-whatsapp': lambda: clientes.conferir_whatsapp(usuario),      # 📵 quem não tem WhatsApp
        'respostas-vistas': lambda: clientes.marcar_respostas_vistas(dados),
    }
    if acao not in acoes:
        return jsonify({"erro": "Não encontrado."}), 404
    return _resposta_clientes(acoes[acao])


@app.route('/api/gestao/clientes/foto/<nome>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_clientes_ver_foto(usuario, nome):
    import clientes
    from flask import send_file
    try:
        return send_file(clientes.caminho_foto(nome), max_age=3600)
    except clientes.ErroClientes as e:
        return jsonify({"erro": str(e)}), e.status


@app.route('/api/gestao/clientes/<int:cliente_id>/ficha', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_clientes_ficha(usuario, cliente_id):
    import clientes
    return _resposta_clientes(lambda: clientes.ficha(cliente_id))


@app.route('/api/gestao/clientes/respostas', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_clientes_respostas(usuario):
    import clientes
    return _resposta_clientes(lambda: clientes.respostas(request.args))


@app.route('/api/gestao/clientes/ajustes', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_clientes_ajustes(usuario):
    import clientes
    return _resposta_clientes(lambda: clientes.ajustes(request.host_url))


@app.route('/api/gestao/clientes/agenda', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_clientes_agenda(usuario):
    """[AGENDA] Por qual número saem a confirmação, o lembrete e o pós-venda da agenda."""
    import agenda_whatsapp
    return _resposta_clientes(lambda: agenda_whatsapp.salvar(ler_json() or {}, usuario))


@app.route('/api/gestao/clientes/conexao', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_clientes_conexao(usuario):
    import clientes
    return _resposta_clientes(clientes.testar_conexao)


@app.route('/api/gestao/clientes/campanhas', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_clientes_campanhas(usuario):
    import clientes
    return _resposta_clientes(clientes.campanhas)


@app.route('/api/gestao/clientes/campanhas', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_clientes_campanha_criar(usuario):
    import clientes
    dados = ler_json() or {}
    return _resposta_clientes(lambda: clientes.criar_campanha(dados, usuario))


@app.route('/api/gestao/clientes/campanhas/<int:camp_id>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_clientes_campanha(usuario, camp_id):
    import clientes
    return _resposta_clientes(lambda: clientes.campanha(camp_id))


@app.route('/api/gestao/clientes/campanhas/<int:camp_id>/<acao>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_clientes_campanha_acao(usuario, camp_id, acao):
    import clientes
    if acao == 'reservas':                       # [CLIENTES+] fila do "responda QUERO"
        dados = ler_json() or {}
        dados.pop('_segundo_plano', None)
        return _resposta_clientes(lambda: clientes.acao_reservas(camp_id, dados, usuario))
    return _resposta_clientes(lambda: clientes.acao_campanha(camp_id, acao, usuario))


# Página PÚBLICA do QR do balcão (sem login): o cliente se cadastra e já autoriza receber as mensagens.
@app.route('/clientes/cadastro')
def pagina_clientes_cadastro():
    resposta = app.make_response(render_template('clientes_cadastro.html'))
    resposta.headers['Cache-Control'] = 'no-store'
    return resposta


@app.route('/api/clientes/cadastro', methods=['POST'])
def api_clientes_cadastro():
    import clientes
    return _resposta_clientes(lambda: clientes.cadastro_publico(ler_json() or {}, _ip_do_cliente()))


# A Z-API avisa as mensagens recebidas no número dos clientes ("Ao receber"): SAIR / VOLTAR.
@app.route('/webhook/zapi-clientes/<segredo>', methods=['POST'])
def webhook_zapi_clientes(segredo):
    import clientes
    # [DEPURAÇÃO CENTRAL] force: lê o JSON mesmo se a Z-API não mandar 'Content-Type: application/json' (antes: corpo vazio, ignorado)
    return _resposta_clientes(lambda: clientes.processar_webhook(segredo, request.get_json(silent=True, force=True)))


# ---------------- [PRESENÇA] ✅ confirmar presença (escala) e 📢 vagas para freelancers ----------------
def _resposta_presenca(funcao):
    import confirmacoes
    try:
        return jsonify(funcao()), 200
    except confirmacoes.ErroPresenca as e:
        return jsonify({"erro": str(e)}), e.status
    except Exception as e:
        logger.exception(f"Erro na presença/vagas ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, veja o log."}), 500


@app.route('/api/gestao/escala/vagas', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_vagas(usuario):
    import confirmacoes
    return _resposta_presenca(lambda: confirmacoes.listar_vagas(host_url=request.host_url))


@app.route('/api/gestao/escala/vagas', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_vagas_criar(usuario):
    import confirmacoes
    dados = ler_json() or {}
    return _resposta_presenca(lambda: confirmacoes.criar_vaga(dados, usuario))


@app.route('/api/gestao/escala/vagas/previa', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_vagas_previa(usuario):
    import confirmacoes
    return _resposta_presenca(lambda: confirmacoes.previa_vaga(request.args))


@app.route('/api/gestao/escala/vagas/freelancers', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_vagas_freelancers(usuario):
    import confirmacoes
    return _resposta_presenca(lambda: confirmacoes.freelancers_para_vaga(request.args.get('data')))


@app.route('/api/gestao/escala/vagas/grupo', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_vagas_grupo(usuario):
    import confirmacoes
    dados = ler_json() or {}
    return _resposta_presenca(lambda: confirmacoes.salvar_grupo(dados, usuario))


@app.route('/api/gestao/escala/vagas/<int:vaga_id>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_vaga(usuario, vaga_id):
    import confirmacoes
    return _resposta_presenca(lambda: confirmacoes.vaga(vaga_id))


@app.route('/api/gestao/escala/vagas/<int:vaga_id>/<acao>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_vaga_acao(usuario, vaga_id, acao):
    import confirmacoes
    dados = ler_json() or {}
    host = request.host_url
    acoes = {
        'enviar': lambda: confirmacoes.enviar_vaga(vaga_id, dados, usuario, host),
        'escalar': lambda: confirmacoes.colocar_na_escala(vaga_id, dados.get('freelancer_id'), dados, usuario),
        'encerrar': lambda: confirmacoes.encerrar_vaga(vaga_id, dados, usuario),
    }
    if acao not in acoes:
        return jsonify({"erro": "Não encontrado."}), 404
    return _resposta_presenca(acoes[acao])


# Páginas PÚBLICAS dos links do WhatsApp (sem login: o código secreto do link é a chave).
@app.route('/confirmar/<token>')
@app.route('/vaga/<token>')
def pagina_presenca(token):
    resposta = app.make_response(render_template('presenca.html'))
    resposta.headers['Cache-Control'] = 'no-store'
    resposta.headers['Referrer-Policy'] = 'no-referrer'
    return resposta


@app.route('/api/presenca/confirmar/<token>', methods=['GET', 'POST'])
def api_presenca_confirmar(token):
    import confirmacoes
    if request.method == 'GET':
        return _resposta_presenca(lambda: confirmacoes.ver_confirmacao(token))
    dados = ler_json() or {}
    return _resposta_presenca(lambda: confirmacoes.responder_confirmacao(token, dados.get('resposta'), dados.get('motivo')))


@app.route('/api/presenca/vaga/<token>', methods=['GET', 'POST'])
def api_presenca_vaga(token):
    import confirmacoes
    if request.method == 'GET':
        return _resposta_presenca(lambda: confirmacoes.ver_vaga(token))
    dados = ler_json() or {}
    return _resposta_presenca(lambda: confirmacoes.responder_vaga(token, dados.get('resposta'), dados.get('telefone'),
                                                                  _ip_do_cliente()))


# ---------------- [COMUNICADOS] 📨 comunicados para a equipe (WhatsApp no turno de cada um) ----------------
def _resposta_comunicados(funcao):
    import comunicados_equipe
    try:
        return jsonify(funcao()), 200
    except comunicados_equipe.ErroComunicado as e:
        return jsonify({"erro": str(e)}), e.status
    except Exception as e:
        logger.exception(f"Erro em comunicados ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, veja o log."}), 500


@app.route('/gestao/comunicados')
def pagina_gestao_comunicados():
    return _pagina_gestao('gestao_comunicados.html', 'comunicados')


@app.route('/api/gestao/comunicados', methods=['GET', 'POST'])
@compras_login(somente_gestor=True)
def api_gestao_comunicados(usuario):
    import comunicados_equipe
    if request.method == 'GET':
        return _resposta_comunicados(comunicados_equipe.listar)
    dados = ler_json() or {}
    return _resposta_comunicados(lambda: comunicados_equipe.criar(dados, usuario))


@app.route('/api/gestao/comunicados/pessoas', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_comunicados_pessoas(usuario):
    import comunicados_equipe
    return _resposta_comunicados(comunicados_equipe.pessoas)


@app.route('/api/gestao/comunicados/<int:comunicado_id>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_comunicado(usuario, comunicado_id):
    import comunicados_equipe
    return _resposta_comunicados(lambda: comunicados_equipe.detalhe(comunicado_id))


@app.route('/api/gestao/comunicados/<int:comunicado_id>/<acao>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_comunicado_acao(usuario, comunicado_id, acao):
    import comunicados_equipe
    if acao not in ('lembrar', 'agora', 'encerrar'):
        return jsonify({"erro": "Não encontrado."}), 404
    dados = ler_json() or {}
    return _resposta_comunicados(lambda: comunicados_equipe.acao(comunicado_id, acao, dados, usuario))


# Página PÚBLICA do link do comunicado (sem login: o código secreto do link é a chave).
@app.route('/comunicado/<token>')
def pagina_comunicado(token):
    resposta = app.make_response(render_template('comunicado.html'))
    resposta.headers['Cache-Control'] = 'no-store'
    resposta.headers['Referrer-Policy'] = 'no-referrer'
    return resposta


@app.route('/api/comunicado/<token>', methods=['GET', 'POST'])
def api_comunicado(token):
    import comunicados_equipe
    if request.method == 'GET':
        return _resposta_comunicados(lambda: comunicados_equipe.ver(token))
    return _resposta_comunicados(lambda: comunicados_equipe.confirmar_leitura(token))


# ---------------- [PERFIL DISC] 🧭 avaliação de perfil comportamental dos fixos ----------------
def _resposta_perfil(funcao):
    import perfil_disc
    try:
        return jsonify(funcao()), 200
    except perfil_disc.ErroPerfil as e:
        return jsonify({"erro": str(e)}), e.status
    except Exception as e:
        logger.exception(f"Erro no perfil DISC ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, veja o log."}), 500


@app.route('/gestao/perfil')
def pagina_gestao_perfil():
    return _pagina_gestao('gestao_perfil.html', 'perfil')


@app.route('/api/gestao/perfil', methods=['GET', 'POST'])
@compras_login(somente_gestor=True)
def api_gestao_perfil(usuario):
    import perfil_disc
    if request.method == 'GET':
        return _resposta_perfil(perfil_disc.painel)
    dados = ler_json() or {}
    return _resposta_perfil(lambda: perfil_disc.enviar(dados, usuario))


@app.route('/api/gestao/perfil/pessoas', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_perfil_pessoas(usuario):
    import perfil_disc
    return _resposta_perfil(perfil_disc.pessoas)


@app.route('/api/gestao/perfil/candidatos', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_perfil_candidato(usuario):
    import perfil_disc
    dados = ler_json() or {}
    return _resposta_perfil(lambda: perfil_disc.candidato_criar(dados, usuario))


@app.route('/api/gestao/perfil/<int:avaliacao_id>/etapa', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_perfil_etapa(usuario, avaliacao_id):
    import perfil_disc
    dados = ler_json() or {}
    return _resposta_perfil(lambda: perfil_disc.definir_etapa(avaliacao_id, str(dados.get('etapa') or ''), usuario))


@app.route('/api/gestao/perfil/<int:avaliacao_id>/vincular', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_perfil_vincular(usuario, avaliacao_id):
    # 🔗 candidato contratado: a avaliação vale como o perfil do fixo (vazio desfaz)
    import perfil_disc
    dados = ler_json() or {}
    return _resposta_perfil(lambda: perfil_disc.vincular(avaliacao_id, dados.get('funcionario_id'), usuario))


@app.route('/api/gestao/perfil/<int:avaliacao_id>/tipo-vaga', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_perfil_tipo_vaga(usuario, avaliacao_id):
    import perfil_disc
    dados = ler_json() or {}
    return _resposta_perfil(lambda: perfil_disc.definir_tipo_vaga(avaliacao_id, str(dados.get('tipo_vaga') or ''), usuario))


@app.route('/api/gestao/perfil/<int:avaliacao_id>/relatorio-pessoa', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_perfil_relatorio_pessoa(usuario, avaliacao_id):
    # 📘 [RELATÓRIOS] libera o relatório de autoconhecimento no link da pessoa e manda no WhatsApp dela
    import perfil_disc
    return _resposta_perfil(lambda: perfil_disc.enviar_relatorio_pessoa(avaliacao_id, usuario))


@app.route('/api/gestao/perfil/<int:avaliacao_id>/documentos', methods=['GET', 'POST'])
@compras_login(somente_gestor=True)
def api_gestao_perfil_documentos(usuario, avaliacao_id):
    # 🪪 CPF e data de nascimento do candidato: só abrem quando a gestão clica (fora do painel e dos avisos)
    import perfil_disc
    if request.method == 'GET':
        resposta, codigo = _resposta_perfil(lambda: perfil_disc.documentos(avaliacao_id, usuario))
        resposta.headers['Cache-Control'] = 'no-store'
        return resposta, codigo
    dados = ler_json() or {}
    return _resposta_perfil(lambda: perfil_disc.definir_documentos(avaliacao_id, dados, usuario))


@app.route('/api/gestao/perfil/trabalhe-qr', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_perfil_trabalhe_qr(usuario):
    import clientes, comunicados_equipe
    base, local = comunicados_equipe._endereco()
    url = f"{base}/trabalhe-conosco" if base else ''
    return jsonify({'url': url, 'local': local, 'svg': clientes.qr_svg(url) if url else None}), 200


@app.route('/api/gestao/perfil/<int:avaliacao_id>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_perfil_detalhe(usuario, avaliacao_id):
    import perfil_disc
    return _resposta_perfil(lambda: perfil_disc.detalhe(avaliacao_id))


@app.route('/api/gestao/perfil/<int:avaliacao_id>/<acao>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_perfil_acao(usuario, avaliacao_id, acao):
    import perfil_disc
    if acao not in ('lembrar', 'agora', 'cancelar', 'apagar'):
        return jsonify({"erro": "Não encontrado."}), 404
    return _resposta_perfil(lambda: perfil_disc.acao(avaliacao_id, acao, usuario))


# Página PÚBLICA do link da avaliação (sem login: o código secreto do link é a chave).
@app.route('/perfil/<token>')
def pagina_perfil_disc(token):
    resposta = app.make_response(render_template('perfil_disc.html'))
    resposta.headers['Cache-Control'] = 'no-store'
    resposta.headers['Referrer-Policy'] = 'no-referrer'
    return resposta


# Página PÚBLICA do Trabalhe conosco (link da bio do Instagram)
@app.route('/trabalhe-conosco')
def pagina_trabalhe_conosco():
    resposta = app.make_response(render_template('trabalhe_conosco.html'))
    resposta.headers['Cache-Control'] = 'no-store'
    return resposta


@app.route('/api/trabalhe-conosco', methods=['GET', 'POST'])
def api_trabalhe_conosco():
    import perfil_disc
    if request.method == 'GET':
        return _resposta_perfil(perfil_disc.trabalhe_dados)
    dados = ler_json() or {}
    return _resposta_perfil(lambda: perfil_disc.trabalhe_cadastrar(dados, _ip_do_cliente()))


@app.route('/api/perfil/<token>', methods=['GET', 'POST'])
def api_perfil_disc(token):
    import perfil_disc
    if request.method == 'GET':
        return _resposta_perfil(lambda: perfil_disc.ver(token))
    dados = ler_json() or {}
    return _resposta_perfil(lambda: perfil_disc.responder(token, dados))


# ---------------- [LIDERANÇA] 👔 avaliação de liderança (sócios e líderes) — à parte do 🧭 Perfil da equipe ----------------
@app.route('/gestao/lideranca')
def pagina_gestao_lideranca():
    return _pagina_gestao('gestao_lideranca.html', 'lideranca')


@app.route('/api/gestao/lideranca', methods=['GET', 'POST'])
@compras_login(somente_gestor=True)
def api_gestao_lideranca(usuario):
    import perfil_lideranca
    if request.method == 'GET':
        return _resposta_perfil(lambda: perfil_lideranca.painel(usuario))
    dados = ler_json() or {}
    return _resposta_perfil(lambda: perfil_lideranca.criar(dados, usuario))


@app.route('/api/gestao/lideranca/acesso', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_lideranca_acesso(usuario):
    import perfil_lideranca
    dados = ler_json() or {}
    return _resposta_perfil(lambda: perfil_lideranca.salvar_acesso(dados.get('ids'), usuario))


@app.route('/api/gestao/lideranca/<int:avaliacao_id>', methods=['GET'])
@compras_login(somente_gestor=True)
def api_gestao_lideranca_detalhe(usuario, avaliacao_id):
    import perfil_lideranca
    return _resposta_perfil(lambda: perfil_lideranca.detalhe(avaliacao_id, usuario))


@app.route('/api/gestao/lideranca/<int:avaliacao_id>/<acao>', methods=['POST'])
@compras_login(somente_gestor=True)
def api_gestao_lideranca_acao(usuario, avaliacao_id, acao):
    import perfil_lideranca
    if acao not in ('lembrar', 'agora', 'cancelar', 'apagar', 'falta'):      # [LIDERANÇA+] falta = mandar só o que falta
        return jsonify({"erro": "Não encontrado."}), 404
    return _resposta_perfil(lambda: perfil_lideranca.acao(avaliacao_id, acao, usuario))


# Página PÚBLICA do link da avaliação de liderança (sem login: o código secreto do link é a chave).
@app.route('/lideranca/<token>')
def pagina_lideranca(token):
    resposta = app.make_response(render_template('perfil_lideranca.html'))
    resposta.headers['Cache-Control'] = 'no-store'
    resposta.headers['Referrer-Policy'] = 'no-referrer'
    return resposta


@app.route('/api/lideranca/<token>', methods=['GET', 'POST'])
def api_lideranca(token):
    import perfil_lideranca
    if request.method == 'GET':
        return _resposta_perfil(lambda: perfil_lideranca.ver(token))
    dados = ler_json() or {}
    return _resposta_perfil(lambda: perfil_lideranca.responder(token, dados))


# ---------------- [ATENDIMENTO] 💬 Central de Atendimento do WhatsApp (número dos clientes) ----------------
# O atendente entra com o PRÓPRIO nome e PIN (session['atendente']) e só vê a central; o gestor entra com o
# login da Gestão (session['compras_usuario']). Nada disto deixa o atendente entrar no resto da Gestão.
def _resposta_atendimento(funcao):
    import atendimento
    import clientes
    try:
        return jsonify(funcao()), 200
    except atendimento.ErroAtendimento as e:
        return jsonify({"erro": str(e)}), e.status
    except clientes.ErroClientes as e:
        return jsonify({"erro": str(e)}), e.status
    except Exception as e:
        logger.exception(f"Erro na central de atendimento ({request.path}): {e}")
        return jsonify({"erro": "Erro no servidor. Tente de novo; se continuar, veja o log."}), 500


def atendimento_login(f):
    """Protege as rotas da central: atendente ativo (PIN da central) ou gestor (login da Gestão)."""
    @wraps(f)
    def interno(*args, **kwargs):
        import atendimento
        try:
            usuario = atendimento.usuario_da_sessao(session.get('atendente'), session.get('compras_usuario'))
        except Exception as e:
            logger.error(f"Central de atendimento: falha ao conferir o usuário: {e}")
            return jsonify({"erro": "Sem conexão com o banco de dados."}), 503
        if not usuario:
            session.pop('atendente', None)
            return jsonify({"erro": "Entre com o seu nome e PIN.", "login": True}), 401
        return f(usuario, *args, **kwargs)
    return interno


@app.route('/atendimento')
@app.route('/atendimento/')
def pagina_atendimento():
    resposta = app.make_response(render_template('atendimento.html'))
    resposta.headers['Cache-Control'] = 'no-store'
    return resposta


# [TELA] A central como app próprio no computador (janela sem a faixa do endereço, com o próprio ícone).
PASTA_ATENDIMENTO = os.path.join(BASE_DIR, 'static', 'atendimento')


@app.route('/atendimento/manifest.webmanifest')
def atendimento_manifest():
    resposta = send_from_directory(PASTA_ATENDIMENTO, 'manifest.webmanifest', mimetype='application/manifest+json')
    resposta.headers['Cache-Control'] = 'no-cache'
    return resposta


@app.route('/atendimento/arquivos/<path:nome>')
def atendimento_arquivos(nome):
    return send_from_directory(PASTA_ATENDIMENTO, nome)


@app.route('/api/atendimento/usuarios', methods=['GET'])
def api_atendimento_usuarios():
    import atendimento
    return _resposta_atendimento(atendimento.usuarios_login)


@app.route('/api/atendimento/login', methods=['POST'])
def api_atendimento_login():
    import atendimento
    ip = _ip_do_cliente()
    if _ip_bloqueado(ip):
        return jsonify({"erro": "Muitas tentativas erradas deste aparelho. Espere 15 minutos."}), 429
    dados = ler_json() or {}
    try:
        usuario = atendimento.login(dados.get('chave'), dados.get('pin'))
    except atendimento.ErroAtendimento as e:
        if e.status in (401, 403):
            _erros_login_por_ip.setdefault(ip, []).append(_time.time())
        logger.warning(f"Central de atendimento: login recusado ({dados.get('chave')}, IP {ip}): {e}")
        return jsonify({"erro": str(e)}), e.status
    except Exception as e:
        logger.exception(f"Central de atendimento: erro no login: {e}")
        return jsonify({"erro": "Sem conexão com o banco de dados."}), 503
    # Um login por vez neste navegador: o atendente não herda o login de gestor de quem usou o computador antes
    session.pop('atendente', None)
    session.pop('compras_usuario', None)
    if usuario['tipo'] == 'atendente':
        session['atendente'] = {'id': usuario['id'], 'nome': usuario['nome']}
    else:
        session['compras_usuario'] = {'id': usuario['id'], 'nome': usuario['nome'], 'gestor': True}
    session.permanent = True
    logger.info(f"Central de atendimento: login de {usuario['nome']} ({usuario['tipo']}, IP {ip})")
    return jsonify({"usuario": usuario})


@app.route('/api/atendimento/sair', methods=['POST'])
def api_atendimento_sair():
    session.pop('atendente', None)
    session.pop('compras_usuario', None)
    return jsonify({"ok": True})


@app.route('/api/atendimento/eu', methods=['GET'])
@atendimento_login
def api_atendimento_eu(usuario):
    return jsonify({"usuario": usuario})


@app.route('/api/atendimento/painel', methods=['GET'])
@atendimento_login
def api_atendimento_painel(usuario):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.painel(usuario, request.args.get('busca', '')))


@app.route('/api/atendimento/conversas/<int:conversa_id>', methods=['GET'])
@atendimento_login
def api_atendimento_conversa(usuario, conversa_id):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.conversa(conversa_id, usuario, abrir=request.args.get('abrir') == '1'))


@app.route('/api/atendimento/conversas/<int:conversa_id>/enviar', methods=['POST'])
@atendimento_login
def api_atendimento_enviar(usuario, conversa_id):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.enviar(conversa_id, ler_json() or {}, usuario))


@app.route('/api/atendimento/conversas/<int:conversa_id>/reenviar/<int:mensagem_id>', methods=['POST'])
@atendimento_login
def api_atendimento_reenviar(usuario, conversa_id, mensagem_id):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.reenviar(conversa_id, mensagem_id, usuario))


@app.route('/api/atendimento/conversas/<int:conversa_id>/contato', methods=['POST'])
@atendimento_login
def api_atendimento_contato(usuario, conversa_id):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.salvar_contato(conversa_id, ler_json() or {}, usuario))


# [CLAUDE] o cartão "🤖 Sugestão do Claude": nada vai para o cliente sem o clique de uma pessoa
@app.route('/api/atendimento/conversas/<int:conversa_id>/claude/<int:sugestao_id>/enviar', methods=['POST'])
@atendimento_login
def api_atendimento_claude_enviar(usuario, conversa_id, sugestao_id):
    import atendimento_ia
    return _resposta_atendimento(lambda: atendimento_ia.enviar_sugestao(conversa_id, sugestao_id, ler_json() or {}, usuario))


@app.route('/api/atendimento/conversas/<int:conversa_id>/claude/<int:sugestao_id>/descartar', methods=['POST'])
@atendimento_login
def api_atendimento_claude_descartar(usuario, conversa_id, sugestao_id):
    import atendimento_ia
    return _resposta_atendimento(lambda: atendimento_ia.descartar(conversa_id, sugestao_id, usuario))


@app.route('/api/atendimento/conversas/<int:conversa_id>/claude/pedir', methods=['POST'])
@atendimento_login
def api_atendimento_claude_pedir(usuario, conversa_id):
    import atendimento_ia
    return _resposta_atendimento(lambda: atendimento_ia.pedir(conversa_id, ler_json() or {}, usuario))


@app.route('/api/atendimento/conversas/<int:conversa_id>/<acao>', methods=['POST'])
@atendimento_login
def api_atendimento_acao(usuario, conversa_id, acao):
    import atendimento
    if acao not in ('assumir', 'encerrar', 'transferir'):
        return jsonify({"erro": "Não encontrado."}), 404
    return _resposta_atendimento(lambda: atendimento.acao(conversa_id, acao, ler_json() or {}, usuario))


@app.route('/api/atendimento/cardapio', methods=['GET'])
@atendimento_login
def api_atendimento_cardapio(usuario):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.cardapio(usuario))


@app.route('/api/atendimento/produtos', methods=['POST'])
@atendimento_login
def api_atendimento_produtos(usuario):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.salvar_produtos(ler_json() or {}, usuario))


@app.route('/api/atendimento/botoes', methods=['POST'])
@app.route('/api/atendimento/botoes/<int:botao_id>', methods=['POST'])
@atendimento_login
def api_atendimento_botao(usuario, botao_id=None):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.salvar_botao(botao_id, ler_json() or {}, usuario))


@app.route('/api/atendimento/botoes/<int:botao_id>/excluir', methods=['POST'])
@atendimento_login
def api_atendimento_botao_excluir(usuario, botao_id):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.excluir_botao(botao_id, usuario))


@app.route('/api/atendimento/botoes/<int:botao_id>/mover', methods=['POST'])
@atendimento_login
def api_atendimento_botao_mover(usuario, botao_id):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.mover_botao(botao_id, ler_json() or {}, usuario))


@app.route('/api/atendimento/previa', methods=['POST'])
@atendimento_login
def api_atendimento_previa(usuario):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.previa(ler_json() or {}))


@app.route('/api/atendimento/foto', methods=['POST'])
@atendimento_login
def api_atendimento_foto(usuario):
    import clientes
    return _resposta_atendimento(lambda: clientes.salvar_foto((ler_json() or {}).get('foto')))


@app.route('/api/atendimento/foto/<nome>', methods=['GET'])
@atendimento_login
def api_atendimento_ver_foto(usuario, nome):
    import clientes
    from flask import send_file
    try:
        return send_file(clientes.caminho_foto(nome), max_age=3600)
    except clientes.ErroClientes as e:
        return jsonify({"erro": str(e)}), e.status


@app.route('/api/atendimento/visao', methods=['GET'])
@atendimento_login
def api_atendimento_visao(usuario):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.visao(usuario, request.args.get('periodo', 'hoje')))


@app.route('/api/atendimento/aviso', methods=['POST'])
@atendimento_login
def api_atendimento_aviso(usuario):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.salvar_aviso(ler_json() or {}, usuario))


@app.route('/api/atendimento/horario', methods=['GET', 'POST'])
@atendimento_login
def api_atendimento_horario(usuario):
    """[HORÁRIO] Horário de atendimento no WhatsApp e a resposta automática (com o link do delivery)."""
    import atendimento
    if request.method == 'POST':
        return _resposta_atendimento(lambda: atendimento.salvar_horario(ler_json() or {}, usuario))
    return _resposta_atendimento(atendimento.horario_tela)


@app.route('/api/atendimento/atendentes', methods=['GET', 'POST'])
@atendimento_login
def api_atendimento_atendentes(usuario):
    import atendimento
    if request.method == 'GET':
        return _resposta_atendimento(lambda: atendimento.atendentes(usuario))
    dados = ler_json() or {}

    def novo():
        try:
            fid = int(dados.get('funcionario_id'))
        except (TypeError, ValueError):
            raise atendimento.ErroAtendimento("Escolha o funcionário.")
        return atendimento.salvar_atendente(fid, dados, usuario, novo=True)
    return _resposta_atendimento(novo)


@app.route('/api/atendimento/atendentes/<int:funcionario_id>', methods=['POST'])
@atendimento_login
def api_atendimento_atendente(usuario, funcionario_id):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.salvar_atendente(funcionario_id, ler_json() or {}, usuario))


@app.route('/api/atendimento/atendentes/<int:funcionario_id>/excluir', methods=['POST'])
@atendimento_login
def api_atendimento_atendente_excluir(usuario, funcionario_id):
    import atendimento
    return _resposta_atendimento(lambda: atendimento.excluir_atendente(funcionario_id, usuario))


if __name__ == "__main__":
    # O '0.0.0.0' é o segredo. Ele libera o acesso para a rede inteira.
    logger.info("Iniciando servidor API acessível na rede em modo Produção...")
    verificar_senha_padrao_admin()
    app.run(host='0.0.0.0', port=5000, debug=False)
