# ==============================================================================
# == atendimento_ia.py - 🤖 Claude na Central de Atendimento (etapa 1: só sugere) =
# ==============================================================================
# Quando um cliente escreve na Central, o sistema espera uns 20 segundos (o cliente costuma mandar várias mensagens
# seguidas), e o Claude lê a conversa + o que a loja sabe (tabela de preços e sabores, botões prontos, horário, link
# do delivery, o texto que a gestão escreveu e as lições aprovadas) e prepara uma SUGESTÃO de resposta. Ela aparece
# num cartão em cima da caixa de mensagem: a atendente manda, edita antes, pede outra ou descarta. NADA vai para o
# cliente sem o clique de uma pessoa (o envio é o mesmo da Central, com o nome de quem clicou).
#   - pedido, encomenda, reclamação, pagamento ou desconto: o cartão avisa que é melhor uma pessoa resolver e por quê;
#   - a atendente mudou o texto antes de mandar: o "antes e depois" vira uma lição pendente; a gestão aprova em
#     Gestão › 🤖 Claude e as aprovadas entram como exemplos nas próximas sugestões;
#   - gasto de hoje e do mês (estimativa pelo uso de cada resposta) com limite por mês: chegou no limite, o Claude
#     pausa até o mês virar;
#   - Claude ou internet com problema: nada muda para o cliente (a conversa espera uma pessoa, como sempre) e a
#     tela mostra um motivo simples;
#   - privacidade: vai só o texto da conversa e o PRIMEIRO nome do cliente. Nunca o telefone; números compridos
#     (telefone, CPF, cartão) e e-mails viram [número] / [e-mail] antes de sair. As lições vão junto em todas as
#     sugestões: nelas o nome do cliente daquela conversa também vira [nome].
# A chave da API fica só no banco (AtendimentoIAConfig): nunca volta para a tela, nunca vai para o log.
# ==============================================================================
import json
import logging
import os
import re
import threading
import time
import traceback
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

import atendimento as A

logger = logging.getLogger(__name__)

# (id, nome na tela, US$ por 1 milhão de tokens: entrada, saída, leitura do cache, gravação do cache de 1 h)
MODELOS = [
    ('claude-opus-5-6', 'Claude Opus 5.6 (o mais caprichado)', '4.00', '20.00', '0.20', '8.00'),
    ('claude-sonnet-5-6', 'Claude Sonnet 5.6 (equilibrado)', '2.00', '10.00', '0.10', '4.00'),
    ('claude-haiku-5-5', 'Claude Haiku 5.5 (o mais barato)', '0.10', '0.50', '0.01', '0.20'),
]
MODELO_PADRAO = 'claude-opus-5-6'
PRECO_DESCONHECIDO = ('5.00', '25.00', '0.50', '10.00')     # respondeu por outro modelo (reserva): conta pelo mais caro
COM_RESERVA = ('claude-opus-5-6', 'claude-sonnet-5-6')      # se o modelo recusar, o próprio Claude passa para outro
BETA_RESERVA = 'server-side-fallback-2026-07-01'
LIMITE_PADRAO = Decimal('30')          # US$ por mês
LIMITE_MAXIMO = Decimal('2000')
ESPERA_SEG = 20                        # o cliente termina de escrever: várias mensagens seguidas, uma sugestão só
TEMPO_LIMITE = 60                      # segundos esperando o Claude
MAX_TOKENS = 4096
MAX_CONHECIMENTO = 4000                # o texto que a gestão escreve
MAX_MSGS_CONVERSA = 30                 # as últimas mensagens que o Claude lê
MAX_CHARS_CONVERSA = 9000
MAX_CHARS_MSG = 700
MAX_LICOES = 40                        # lições aprovadas que entram como exemplo (as mais novas)
MAX_POR_MINUTO = 30                    # freio: nunca mais que isso de pedidos ao Claude por minuto
MAX_JUNTAS = 4                         # sugestões sendo feitas ao mesmo tempo (as outras esperam a vez na fila)
ORFA_SEG = 300                         # "escrevendo" há mais que isso e ninguém fazendo: o servidor reiniciou no meio
ORFA_TXT = "o Claude não terminou esta sugestão (o sistema reiniciou?); peça outra ou responda normalmente"
ENDERECO_API = None                    # só os testes mudam (um servidor falso no 127.0.0.1)
# Tamanho das colunas de texto. O SQL Server conta cada emoji como 2 letras: por isso o dobro do que a tela deixa
# escrever (e o _cabe() corta o que ainda passar, em vez de o banco recusar a linha inteira).
N_TEXTO, N_PERGUNTA, N_MOTIVO, N_ERRO, N_NOME = 3000, 2000, 400, 400, 120

S_GERANDO, S_PRONTA, S_ENVIANDO, S_ENVIADA, S_EDITADA = 'gerando', 'pronta', 'enviando', 'enviada', 'editada'
S_DESCARTADA, S_VELHA, S_ERRO = 'descartada', 'velha', 'erro'
L_PENDENTE, L_APROVADA, L_DESCARTADA = 'pendente', 'aprovada', 'descartada'
PESSOAS_AUTOMATICAS = tuple(A.AUTOMATICAS_LOJA) + ('Automática',)
DIAS = ['segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira', 'sexta-feira', 'sábado', 'domingo']
MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro', 'novembro',
         'dezembro']

ESQUEMA = {
    'type': 'object',
    'properties': {
        'resposta': {'type': 'string', 'description': 'A próxima mensagem da loja para o cliente, pronta para mandar.'},
        'botao': {'type': 'string', 'description': 'Nome exato de um botão pronto da loja para mandar junto, ou vazio.'},
        'precisa_pessoa': {'type': 'boolean', 'description': 'true quando uma pessoa da loja precisa resolver.'},
        'motivo': {'type': 'string', 'description': 'Para a atendente: o que ela precisa resolver, ou vazio.'},
    },
    'required': ['resposta', 'botao', 'precisa_pessoa', 'motivo'],
    'additionalProperties': False,
}

_tabelas_ok = False
_fila = {}                  # {conversa_id: {'quando': monotonic, 'por': nome ou None, 'evitar': texto}}
_gerando = set()            # conversas com sugestão sendo feita agora
_fila_trava = threading.Lock()
_relogio = None             # a linha de execução que roda a fila (para sozinha quando a fila esvazia)
_pedidos = []               # monotonic de cada pedido ao Claude (o freio por minuto)
_clientes = {}              # {chave: cliente da biblioteca anthropic}
_cli_trava = threading.Lock()


class _Falha(Exception):
    """O Claude não deu uma sugestão: motivo simples para a tela (custo, se já gastou)."""
    def __init__(self, motivo, custo=None):
        super().__init__(motivo)
        self.custo = custo or {}


# ------------------------------------------------------------------------------
# Banco
# ------------------------------------------------------------------------------
def garantir_tabelas():
    global _tabelas_ok
    if _tabelas_ok:
        return
    A.garantir_tabelas()
    conn = A._conexao()
    try:
        cur = conn.cursor()
        cur.execute("""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'AtendimentoIAConfig')
            CREATE TABLE AtendimentoIAConfig (
                Chave VARCHAR(40) NOT NULL PRIMARY KEY,
                Valor NVARCHAR(MAX) NULL
            )
        """)
        cur.execute(f"""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'AtendimentoIASugestoes')
            CREATE TABLE AtendimentoIASugestoes (
                SugestaoID INT IDENTITY(1,1) PRIMARY KEY,
                ConversaID INT NOT NULL,
                UltimaMsgID INT NULL,
                Status VARCHAR(12) NOT NULL,
                Texto NVARCHAR({N_TEXTO}) NULL,
                BotaoID INT NULL,
                PrecisaPessoa BIT NOT NULL DEFAULT 0,
                Motivo NVARCHAR({N_MOTIVO}) NULL,
                Pergunta NVARCHAR({N_PERGUNTA}) NULL,
                TextoFinal NVARCHAR({N_TEXTO}) NULL,
                Erro NVARCHAR({N_ERRO}) NULL,
                Modelo VARCHAR(40) NULL,
                Entrada INT NULL,
                Saida INT NULL,
                CacheLida INT NULL,
                CacheGravada INT NULL,
                CustoUSD DECIMAL(12, 6) NULL,
                PedidaPor NVARCHAR({N_NOME}) NULL,
                PorID INT NULL,
                PorNome NVARCHAR({N_NOME}) NULL,
                CriadaEm DATETIME NOT NULL,
                ProntaEm DATETIME NULL,
                ResolvidaEm DATETIME NULL
            )
        """)
        cur.execute(f"""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'AtendimentoIALicoes')
            CREATE TABLE AtendimentoIALicoes (
                LicaoID INT IDENTITY(1,1) PRIMARY KEY,
                SugestaoID INT NULL,
                Pergunta NVARCHAR({N_PERGUNTA}) NOT NULL,
                Sugerida NVARCHAR({N_TEXTO}) NULL,
                Certa NVARCHAR({N_TEXTO}) NOT NULL,
                Status VARCHAR(12) NOT NULL,
                PorNome NVARCHAR({N_NOME}) NULL,
                CriadaEm DATETIME NOT NULL,
                DecididaEm DATETIME NULL,
                DecididaPor NVARCHAR({N_NOME}) NULL
            )
        """)
        # a Central pergunta a cada 3 s (cartão, selo, gasto): com os índices o banco não lê a tabela inteira
        for nome, onde in (('IX_AtendimentoIASugestoes_Conversa', 'AtendimentoIASugestoes (ConversaID, SugestaoID)'),
                           ('IX_AtendimentoIASugestoes_Status', 'AtendimentoIASugestoes (Status, ConversaID)'),
                           ('IX_AtendimentoIASugestoes_Criada', 'AtendimentoIASugestoes (CriadaEm)')):
            cur.execute(f"IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = '{nome}') CREATE INDEX {nome} ON {onde}")
        conn.commit()
        _tabelas_ok = True
    finally:
        conn.close()


def _config():
    garantir_tabelas()
    conn = A._conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT Chave, Valor FROM AtendimentoIAConfig")
        p = {c: v for c, v in cur.fetchall()}
    finally:
        conn.close()
    modelo = p.get('modelo') if p.get('modelo') in dict((m[0], m) for m in MODELOS) else MODELO_PADRAO
    try:
        limite = Decimal(str(p.get('limite_mes') or LIMITE_PADRAO))
    except Exception:
        limite = LIMITE_PADRAO
    return {'ligado': p.get('ligado') == '1', 'modo': 'sugerir', 'modelo': modelo, 'limite': limite,
            'conhecimento': p.get('conhecimento') or '', 'chave': (p.get('chave') or '').strip(),
            'chave_em': A._dt(p.get('chave_em')), 'testada_em': A._dt(p.get('testada_em')),
            'testada_ok': p.get('testada_ok') == '1', 'testada_txt': p.get('testada_txt') or ''}


def _salvar_config(valores):
    garantir_tabelas()
    conn = A._conexao()
    try:
        cur = conn.cursor()
        for chave, valor in valores.items():
            cur.execute("DELETE FROM AtendimentoIAConfig WHERE Chave = ?", chave)
            if valor is not None:
                cur.execute("INSERT INTO AtendimentoIAConfig (Chave, Valor) VALUES (?, ?)", chave, str(valor))
        conn.commit()
    finally:
        conn.close()


def _dinheiro(v):
    try:
        return Decimal(str(v if v is not None else 0))
    except Exception:
        return Decimal('0')


def _inicio_mes(agora):
    return agora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _gastos(cur, agora):
    """(hoje, mês, quantos pedidos no mês) em US$: a soma do que cada pedido ao Claude custou (estimativa)."""
    hoje = agora.replace(hour=0, minute=0, second=0, microsecond=0)
    cur.execute("SELECT COALESCE(SUM(CASE WHEN CriadaEm >= ? THEN CustoUSD ELSE 0 END), 0), COALESCE(SUM(CustoUSD), 0), "
                "COUNT(*) FROM AtendimentoIASugestoes WHERE CriadaEm >= ? AND CustoUSD IS NOT NULL", hoje, _inicio_mes(agora))
    r = cur.fetchone()
    return _dinheiro(r[0]), _dinheiro(r[1]), int(r[2] or 0)


def _no_limite(cfg, agora=None):
    agora = agora or A._agora()
    conn = A._conexao()
    try:
        return _gastos(conn.cursor(), agora)[1] >= cfg['limite']
    finally:
        conn.close()


# ------------------------------------------------------------------------------
# Privacidade: o que sai para o Claude
# ------------------------------------------------------------------------------
_RE_NUMERO = re.compile(r'(?<!\d)\+?\(?\d(?:[\d\s().\-/]{6,}\d)(?!\d)')      # grudado em letra também (cpf123...)
_RE_DATA = re.compile(r'(?<![\d/])(?:0?[1-9]|[12]\d|3[01])/(?:0?[1-9]|1[0-2])(?:/(?:\d{4}|\d{2}))?(?![\d/])')
_RE_EMAIL = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')
_RE_CHAVE = re.compile(r'sk-ant-[A-Za-z0-9_\-]+')
_GUARDA = '\ue000'                      # marca onde estava uma data enquanto os números são escondidos
_PARTICULAS = {'da', 'de', 'do', 'das', 'dos', 'di', 'du', 'e', 'y', 'del', 'la', 'le', 'van', 'von'}
_VARIANTES = {'a': 'aáàâãä', 'e': 'eéèêë', 'i': 'iíìîï', 'o': 'oóòôõö', 'u': 'uúùûü', 'c': 'cç', 'n': 'nñ'}


def mascarar(texto):
    """Telefone, CPF, cartão, CEP (8 números ou mais, mesmo grudados numa palavra) viram [número]; e-mail vira
    [e-mail]. Datas (25/12 ou 25/12/2026) ficam como estão: o dia da encomenda importa para a sugestão."""
    t = _RE_EMAIL.sub('[e-mail]', str(texto or '').replace(_GUARDA, ''))
    datas = []

    def guardar(m):
        datas.append(m.group(0))
        return _GUARDA
    t = _RE_NUMERO.sub(lambda m: '[número]' if len(re.sub(r'\D', '', m.group(0))) >= 8 else m.group(0),
                       _RE_DATA.sub(guardar, t))
    partes = t.split(_GUARDA)                           # uma marca para cada data, na mesma ordem
    return ''.join(p + (datas[i] if i < len(datas) else '') for i, p in enumerate(partes))


def _sem_nome(texto, nome):
    """Para as lições, que vão junto em TODAS as próximas sugestões: números e e-mails escondidos e o nome do cliente
    daquela conversa vira [nome] (com ou sem acento, maiúscula ou minúscula)."""
    t = mascarar(texto)
    palavras = {p for p in re.findall(r'[^\W\d_]{2,}', str(nome or '')) if p.lower() not in _PARTICULAS}
    for p in sorted(palavras, key=len, reverse=True):
        padrao = ''.join(f"[{_VARIANTES[ch]}]" if ch in _VARIANTES else re.escape(ch) for ch in A._sem_acento(p).lower())
        t = re.sub(rf'(?<![^\W\d_]){padrao}(?![^\W\d_])', '[nome]', t, flags=re.I)
    return t


def _cabe(texto, n):
    """Corta o texto para caber numa coluna NVARCHAR(n) do SQL Server (lá cada emoji conta como 2 letras)."""
    if texto is None:
        return None
    t = str(texto)
    if len(t) * 2 <= n or len(t.encode('utf-16-le')) <= 2 * n:
        return t
    total = fim = 0
    for i, ch in enumerate(t):
        total += 2 if ord(ch) > 0xFFFF else 1
        if total > n:
            break
        fim = i + 1
    return t[:fim]


def _sem_chave(texto):
    return _RE_CHAVE.sub('sk-ant-***', str(texto or ''))


def _primeiro_nome(nome):
    p = A._primeiro(nome)
    return p if re.search(r'[A-Za-zÀ-ÿ]', p or '') else ''


# ------------------------------------------------------------------------------
# O que o Claude sabe (a parte fixa: fica no cache do Claude enquanto nada muda)
# ------------------------------------------------------------------------------
def _licoes_aprovadas(cur):
    cur.execute(f"SELECT TOP {MAX_LICOES} Pergunta, Certa FROM AtendimentoIALicoes WHERE Status = ? "
                "ORDER BY DecididaEm DESC, LicaoID DESC", L_APROVADA)
    return list(reversed(cur.fetchall()))


def _saber(cur, cfg):
    """{'texto': o que o Claude lê, 'resumo': contagens para a tela, 'botoes': {nome normalizado: botão}}."""
    produtos = A._produtos(cur)
    botoes = A._botoes(cur, so_ativos=True)
    h = A.horario()
    partes = [f"[Horário de atendimento no WhatsApp]\nDas {A._hora_txt(h['inicio'])} às {A._hora_txt(h['fim'])}."]
    if h['link']:
        partes.append(f"[Link do delivery (pedido pelo site)]\n{h['link']}")
    linhas, cat_atual = [], None
    for p in produtos:
        if p['categoria'] != cat_atual:
            cat_atual = p['categoria']
            linhas.append(f"\n{cat_atual}:")
        linhas.append(A._linha_item(p) + ('' if p['tem_hoje'] else ' (não tem hoje)'))
    if linhas:
        partes.append("[Tabela de preços e sabores]" + '\n'.join(linhas))
    nomes = {b['id']: b['nome'] for b in botoes}
    grupos = dict(A.GRUPOS)
    blocos = []
    for b in botoes:
        envios = A._envios_botao(b, '', produtos)
        texto = '\n'.join(t for t, _ in envios if t).strip()
        fotos = sum(1 for _, f in envios if f)
        cab = f"• Botão \"{b['nome']}\" ({grupos.get(b['grupo'], b['grupo'])}"
        cab += f"; fica dentro do botão \"{nomes[b['pai_id']]}\"" if b.get('pai_id') in nomes else ''
        cab += f"; manda {fotos} foto{'s' if fotos != 1 else ''}" if fotos else ''
        blocos.append(cab + "):\n" + (texto[:1200] or '(só a foto)'))
    if blocos:
        partes.append("[Botões prontos da loja e o que cada um manda]\n" + '\n\n'.join(blocos))
    if cfg['conhecimento'].strip():
        partes.append("[O que a gestão da loja escreveu para você]\n" + cfg['conhecimento'].strip())
    licoes = _licoes_aprovadas(cur)
    if licoes:
        partes.append("EXEMPLOS APROVADOS PELA LOJA (respostas que a gestão corrigiu: siga este jeito de responder; "
                      "são de outras conversas)\n"
                      + '\n\n'.join(f"Cliente: {mascarar(p)}\nResposta certa da loja: {mascarar(c)}" for p, c in licoes))
    servicos = sum(1 for b in botoes if b['grupo'] == 'servicos')
    return {'texto': INSTRUCOES + '\n\nINFORMAÇÕES DA LOJA\n\n' + '\n\n'.join(partes),
            'botoes': {_chave_nome(b['nome']): b for b in botoes},
            'resumo': {'produtos': sum(1 for p in produtos if not p['adicional'] or p['preco'] > 0),
                       'itens': len(produtos), 'categorias': len({p['categoria'] for p in produtos}),
                       'botoes': len(botoes), 'servicos': servicos, 'licoes': len(licoes), 'link': bool(h['link']),
                       'horario': f"{A._hora_txt(h['inicio'])} às {A._hora_txt(h['fim'])}",
                       'conhecimento': bool(cfg['conhecimento'].strip())}}


def _chave_nome(nome):
    return ' '.join(re.sub(r'[^\w ]', ' ', A._sem_acento(nome).lower()).split())


INSTRUCOES = """Você é o assistente de atendimento da Gela Boca, uma sorveteria e açaiteria de Rondonópolis (MT), no WhatsApp da loja.
Você não fala direto com o cliente: você escreve uma SUGESTÃO da próxima mensagem da loja. Uma atendente lê, pode mudar e só então manda.

COMO ESCREVER A RESPOSTA
- Português do Brasil, no jeito de WhatsApp: curta (de 1 a 4 frases), simpática, clara e sem enrolação. No máximo 1 ou 2 emojis.
- Chame o cliente pelo primeiro nome quando ficar natural. Cumprimente ("bom dia", "boa tarde" ou "boa noite", de acordo com a hora) só no começo da conversa.
- Use SOMENTE as informações da loja que estão abaixo e o que já foi dito na conversa. Nunca invente preço, sabor, tamanho, taxa de entrega, prazo, promoção ou horário. Escreva preço sempre assim: R$ 4,00.
- Se um botão pronto da loja responde melhor (por exemplo, as fotos com os sabores e os preços), coloque o nome exato dele em "botao" e avise na resposta que ele vai junto (ex.: "Vou te mandar as fotos com os sabores 👇"). Quando o botão já responde tudo, a resposta pode ser só uma frase curta antes dele. Se nenhum botão servir, deixe "botao" vazio.
- Não repita o que a loja acabou de mandar na conversa.
- Não peça CPF nem documentos. Não prometa nada que dependa de a loja confirmar.
- [nome], [número] e [e-mail] marcam dados que o sistema escondeu (de outro cliente, nos exemplos, ou digitados na conversa). Nunca escreva esses marcadores na resposta.

QUANDO PASSAR PARA UMA PESSOA (precisa_pessoa = true)
- Pedido ou encomenda sendo fechado (quantidades, data, endereço, valor final), reserva de carrinho ou de festa, ou mudança em um pedido.
- Reclamação, problema com um pedido, atraso ou troca.
- Pagamento, comprovante, Pix, troco ou nota fiscal.
- Pedido de desconto, negociação de preço ou brinde.
- O cliente mandou áudio, foto, vídeo ou arquivo que você não consegue ver ou ouvir.
- A resposta não está nas informações da loja, ou você não tem certeza.
Nesses casos escreva em "motivo", em poucas palavras para a atendente, o que ela precisa resolver (ex.: "encomenda de 50 picolés para sexta"). Em "resposta", escreva mesmo assim uma mensagem curta e educada que a atendente possa mandar enquanto resolve (ex.: "Claro! Já vou verificar e te respondo 😊"). Quando não precisar de uma pessoa, deixe "motivo" vazio."""


# ------------------------------------------------------------------------------
# A conversa (a parte que muda a cada pedido)
# ------------------------------------------------------------------------------
_TIPOS = {'foto': 'mandou uma foto', 'figurinha': 'mandou uma figurinha', 'audio': 'mandou um áudio (você não consegue ouvir)',
          'video': 'mandou um vídeo (você não consegue ver)', 'documento': 'mandou um arquivo', 'local': 'mandou uma localização',
          'contato': 'mandou um contato'}


def _texto_msg(m):
    """A mensagem do jeito que o Claude lê: números e e-mails escondidos; anexo e reação descritos."""
    texto = mascarar(m['texto']).strip()
    if m['tipo'] == 'reacao':                           # "reagiu ❤️" ("reagiu" sozinho: tirou a reação)
        emoji = texto[len('reagiu'):].strip() if texto.startswith('reagiu') else texto
        return f"[reagiu a uma mensagem com {emoji}]" if emoji else "[tirou a reação de uma mensagem]"
    if m['tipo'] != 'texto':
        return f"[{_TIPOS.get(m['tipo'], 'mandou um anexo')}]" + (f" {texto}" if texto else '')
    return texto


def _ler_conversa(cur, cid):
    """(conversa, [mensagens das mais antigas para as mais novas], id da última mensagem que o Claude leu)."""
    c = A._conversa(cur, cid)
    cur.execute(f"SELECT TOP {MAX_MSGS_CONVERSA} MensagemID, De, Tipo, Texto, PorNome, Status, CriadaEm "
                "FROM AtendimentoMensagens WHERE ConversaID = ? ORDER BY MensagemID DESC", cid)
    msgs = [{'id': r[0], 'de': r[1], 'tipo': r[2] or 'texto', 'texto': r[3] or '', 'por': r[4] or '', 'status': r[5] or '',
             'criada': A._dt(r[6])} for r in reversed(cur.fetchall())]
    return c, msgs, max((m['id'] for m in msgs), default=None)


def _de_pessoa(m):
    """Mensagem da loja mandada por uma pessoa (central ou celular), que chegou a sair."""
    return m['de'] == A.DE_LOJA and m['por'] not in PESSOAS_AUTOMATICAS and m['status'] != A.M_FALHOU


def _linha(m, agora):
    hora = f"{m['criada']:%H:%M}" if m['criada'] and m['criada'].date() == agora.date() else (
        f"{m['criada']:%d/%m %H:%M}" if m['criada'] else '')
    quem = 'Cliente' if m['de'] == A.DE_CLIENTE else ('Loja (mensagem automática)' if m['por'] in PESSOAS_AUTOMATICAS
                                                     else 'Loja')
    texto = _texto_msg(m)
    if len(texto) > MAX_CHARS_MSG:
        texto = texto[:MAX_CHARS_MSG].rstrip() + '…'
    return f"[{hora}] {quem}: {texto or '(vazia)'}"


def _pergunta(msgs):
    """O que o cliente escreveu desde a última resposta de uma pessoa da loja (para a lição)."""
    trecho = []
    for m in reversed(msgs):
        if _de_pessoa(m):
            break
        if m['de'] == A.DE_CLIENTE:
            trecho.append(_texto_msg(m))
    return ' / '.join(reversed([t for t in trecho if t]))[:1000]


def _mensagem_do_pedido(c, msgs, agora, evitar=''):
    h = A.horario()
    aberta = A._no_horario(h, agora)
    linhas = [_linha(m, agora) for m in msgs if m['de'] != A.DE_SISTEMA and not (m['de'] == A.DE_LOJA and m['status'] == A.M_FALHOU)]
    while len('\n'.join(linhas)) > MAX_CHARS_CONVERSA and len(linhas) > 1:
        linhas.pop(0)                                   # as mais antigas saem primeiro
    nome = _primeiro_nome(c['nome'])
    partes = [f"Agora: {DIAS[agora.weekday()]}, {agora:%d/%m/%Y}, {agora:%H:%M}. "
              + (f"A loja está aberta (atendimento no WhatsApp das {A._hora_txt(h['inicio'])} às {A._hora_txt(h['fim'])})."
                 if aberta else f"A loja está FECHADA agora (o atendimento no WhatsApp é das {A._hora_txt(h['inicio'])} "
                                f"às {A._hora_txt(h['fim'])})."),
              f"Primeiro nome do cliente: {nome}" if nome else "O nome do cliente não é conhecido.",
              "", "Conversa (das mais antigas para as mais novas):", *linhas, ""]
    if evitar:
        partes.append(f"A atendente pediu OUTRA sugestão, diferente desta que ela não quis usar: «{evitar}»")
    partes.append("Escreva a sugestão da próxima mensagem da loja.")
    return '\n'.join(partes)


# ------------------------------------------------------------------------------
# Pedido ao Claude
# ------------------------------------------------------------------------------
def _cliente(chave):
    with _cli_trava:
        c = _clientes.get(chave)
        if c is None:
            import anthropic
            kw = {'api_key': chave, 'timeout': TEMPO_LIMITE, 'max_retries': 1}
            if ENDERECO_API:
                kw['base_url'] = ENDERECO_API
            for velho in list(_clientes):               # trocou a chave: a de antes sai
                try:
                    _clientes.pop(velho).close()
                except Exception:
                    pass
            c = _clientes[chave] = anthropic.Anthropic(**kw)
        return c


def _preco(modelo):
    m = next((x for x in MODELOS if x[0] == modelo), None)
    return tuple(Decimal(v) for v in (m[2:] if m else PRECO_DESCONHECIDO))


def _custo(resposta, modelo):
    u = getattr(resposta, 'usage', None)
    if u is None:
        return {}
    ent, sai = int(getattr(u, 'input_tokens', 0) or 0), int(getattr(u, 'output_tokens', 0) or 0)
    lida, grav = int(getattr(u, 'cache_read_input_tokens', 0) or 0), int(getattr(u, 'cache_creation_input_tokens', 0) or 0)
    p_ent, p_sai, p_lida, p_grav = _preco(getattr(resposta, 'model', None) or modelo)
    usd = (ent * p_ent + sai * p_sai + lida * p_lida + grav * p_grav) / Decimal(1000000)
    return {'entrada': ent, 'saida': sai, 'lida': lida, 'gravada': grav,
            'usd': usd.quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP), 'modelo': getattr(resposta, 'model', None) or modelo}


def _somar(a, b):
    if not a:
        return b
    if not b:
        return a
    return {k: (a[k] + b[k] if k != 'modelo' else b[k]) for k in a}


def _freio():
    agora = time.monotonic()
    with _fila_trava:
        _pedidos[:] = [t for t in _pedidos if agora - t < 60]
        if len(_pedidos) >= MAX_POR_MINUTO:
            return False
        _pedidos.append(agora)
        return True


def _motivo_erro(e):
    """Erro da biblioteca -> motivo simples para a tela. O log leva só o tipo e o código (nunca a chave)."""
    try:
        import anthropic
    except ImportError:
        return "a biblioteca do Claude não está instalada no servidor (veja as instruções de instalação)"
    if isinstance(e, anthropic.AuthenticationError):
        return "a chave do Claude não foi aceita (confira em Gestão › 🤖 Claude)"
    if isinstance(e, anthropic.PermissionDeniedError):
        return "a chave do Claude não tem permissão para esse modelo (Gestão › 🤖 Claude)"
    if isinstance(e, anthropic.NotFoundError):
        return "esse modelo não foi encontrado (escolha outro em Gestão › 🤖 Claude)"
    if isinstance(e, anthropic.RateLimitError):
        return "muitos pedidos ao Claude agora; tente de novo em instantes"
    if isinstance(e, anthropic.BadRequestError):
        if 'credit' in str(getattr(e, 'message', '') or e).lower():
            return "acabou o crédito da conta do Claude (Claude Console › Billing)"
        return "o Claude recusou o pedido"
    if isinstance(e, anthropic.APIStatusError):
        return "o Claude está sobrecarregado agora; tente de novo em instantes"
    if isinstance(e, anthropic.APIConnectionError):            # inclui o tempo esgotado
        return "sem conexão com o Claude agora (internet?)"
    return "erro inesperado ao falar com o Claude"


def _pedir_ao_claude(cfg, sistema, mensagem):
    """{'resposta', 'botao', 'precisa_pessoa', 'motivo', 'custo'} ou _Falha. Tenta 2 vezes se o formato vier errado."""
    if not _freio():
        raise _Falha("muitos pedidos ao Claude neste minuto; tente de novo daqui a pouco")
    try:
        cliente = _cliente(cfg['chave'])
    except ImportError:
        raise _Falha("a biblioteca do Claude não está instalada no servidor (veja as instruções de instalação)")
    modelo, custo = cfg['modelo'], {}
    kw = {'model': modelo, 'max_tokens': MAX_TOKENS,
          'system': [{'type': 'text', 'text': sistema, 'cache_control': {'type': 'ephemeral', 'ttl': '1h'}}],
          'messages': [{'role': 'user', 'content': mensagem}],
          'output_config': {'effort': 'low', 'format': {'type': 'json_schema', 'schema': ESQUEMA}}}
    for tentativa in range(2):
        try:
            if modelo in COM_RESERVA:
                r = cliente.beta.messages.create(betas=[BETA_RESERVA], fallbacks='default', **kw)
            else:
                r = cliente.messages.create(**kw)
        except Exception as e:
            motivo = _motivo_erro(e)
            logger.warning(f"[CLAUDE] Pedido não foi: {type(e).__name__} {getattr(e, 'status_code', '')}".rstrip()
                           + f" ({_sem_chave(motivo)})")
            raise _Falha(motivo, custo)
        custo = _somar(custo, _custo(r, modelo))
        parada = getattr(r, 'stop_reason', None)
        if parada == 'refusal':
            raise _Falha("o Claude não quis sugerir nesta conversa; responda normalmente", custo)
        if parada == 'end_turn':
            texto = next((getattr(b, 'text', '') for b in reversed(getattr(r, 'content', None) or [])
                          if getattr(b, 'type', '') == 'text'), '')
            try:
                dados = json.loads(texto)
                if isinstance(dados, dict):
                    return {'resposta': A._texto_limpo(dados.get('resposta'), A.MAX_TEXTO),
                            'botao': str(dados.get('botao') or '').strip()[:80],
                            'precisa_pessoa': dados.get('precisa_pessoa') is True,
                            'motivo': A._texto_limpo(dados.get('motivo'), 200).replace('\n', ' '),
                            'custo': custo}
            except ValueError:
                pass
        logger.warning(f"[CLAUDE] Resposta fora do formato ({parada}), tentativa {tentativa + 1}.")
        kw['max_tokens'] = MAX_TOKENS * 2
    raise _Falha("o Claude não conseguiu montar a sugestão; responda normalmente", custo)


# ------------------------------------------------------------------------------
# A fila: o cliente escreveu -> espera uns segundos -> sugestão
# ------------------------------------------------------------------------------
def cliente_escreveu(cid):
    """Chamado pelo webhook (a mensagem do cliente já está gravada). Nunca manda nada para o cliente."""
    cfg = _config()
    if not cfg['ligado'] or not cfg['chave']:
        return
    _envelhecer(cid)             # a que estava na tela (ou ainda sendo escrita) não leu esta mensagem: fica para trás
    _agendar(cid, ESPERA_SEG)


def _agendar(cid, segundos, por=None, evitar=''):
    global _relogio
    with _fila_trava:
        _fila[cid] = {'quando': time.monotonic() + segundos, 'por': por, 'evitar': evitar}
        if A.SEGUNDO_PLANO and _relogio is None:
            _relogio = threading.Thread(target=_rodar_relogio, daemon=True, name='claude-fila')
            _relogio.start()


def _tirar_da_fila(tudo=False, limite=None):
    """Tira da fila as conversas que já esperaram o bastante e, na mesma trava, já as marca como "o Claude está
    pensando" (_gerando): o cartão e o 🔄 nunca as veem fora das duas listas, e a mesma conversa nunca é feita duas
    vezes ao mesmo tempo. limite: quantas podem estar sendo feitas ao mesmo tempo (as outras esperam a vez)."""
    agora = time.monotonic()
    with _fila_trava:
        prontas = sorted((it['quando'], cid) for cid, it in _fila.items()
                         if (tudo or it['quando'] <= agora) and cid not in _gerando)
        if limite is not None:
            prontas = prontas[:max(0, limite - len(_gerando))]
        itens = [(cid, _fila.pop(cid)) for _, cid in prontas]
        _gerando.update(cid for cid, _ in itens)
    return itens


def _onde(e):
    """Arquivo e linha do erro, para o log (sem o texto das variáveis)."""
    tb = traceback.extract_tb(e.__traceback__)
    return f" (em {os.path.basename(tb[-1].filename)}:{tb[-1].lineno})" if tb else ''


def _fazer(cid, it):
    try:
        gerar(cid, por=it['por'], evitar=it['evitar'], reservada=True)
    except Exception as e:
        logger.error(f"[CLAUDE] Sugestão da conversa {cid}: {type(e).__name__}: {_sem_chave(e)}{_onde(e)}")
    finally:
        with _fila_trava:
            _gerando.discard(cid)


def _rodar_relogio():
    """Em segundo plano: a cada segundo, as que já esperaram vão para o Claude, até MAX_JUNTAS ao mesmo tempo, cada
    uma na sua linha de execução (uma resposta demorada não segura as outras conversas)."""
    global _relogio
    while True:
        time.sleep(1)
        try:
            itens = _tirar_da_fila(limite=MAX_JUNTAS)
            for i, (cid, it) in enumerate(itens):
                try:
                    threading.Thread(target=_fazer, args=(cid, it), daemon=True, name='claude-sugestao').start()
                except Exception:
                    with _fila_trava:                    # nenhuma fica presa em "pensando" (a atendente pode pedir)
                        _gerando.difference_update(c for c, _ in itens[i:])
                    raise
        except Exception as e:
            logger.error(f"[CLAUDE] Fila das sugestões: {type(e).__name__}: {_sem_chave(e)}")
        with _fila_trava:
            if not _fila:
                _relogio = None
                return


def rodar_fila(tudo=False):
    """Faz agora, uma depois da outra, as sugestões da fila que já esperaram o bastante (tudo=True: todas, para os
    testes). Devolve quantas."""
    itens = _tirar_da_fila(tudo)
    for cid, it in itens:
        _fazer(cid, it)
    return len(itens)


def _envelhecer(cid, cur=None):
    """A sugestão que estava na tela ficou para trás (o cliente escreveu de novo / pediram outra). A que ainda estava
    sendo escrita também: quando ficar pronta, só o gasto é anotado (ela não aparece)."""
    def fazer(c):
        c.execute("UPDATE AtendimentoIASugestoes SET Status = ?, ResolvidaEm = ? WHERE ConversaID = ? AND Status IN (?, ?, ?)",
                  S_VELHA, A._agora(), cid, S_PRONTA, S_ERRO, S_GERANDO)
    if cur is not None:
        return fazer(cur)
    garantir_tabelas()
    conn = A._conexao()
    try:
        fazer(conn.cursor())
        conn.commit()
    finally:
        conn.close()


def gerar(cid, por=None, evitar='', agora=None, reservada=False):
    """Faz uma sugestão para a conversa. por = quem pediu (None: automática, depois da mensagem do cliente).
    reservada=True: a fila já marcou a conversa como "pensando" (_gerando)."""
    if not reservada:
        with _fila_trava:
            if cid in _gerando:
                return None
            _gerando.add(cid)
    sid = r = None
    try:
        cfg = _config()
        if not cfg['ligado'] or not cfg['chave']:
            return None
        agora = agora or A._agora()
        conn = A._conexao()
        try:
            cur = conn.cursor()
            if _gastos(cur, agora)[1] >= cfg['limite']:
                return None                              # pausado até o mês virar (a tela mostra)
            c, msgs, ult_id = _ler_conversa(cur, cid)
            ultima = next((m for m in reversed(msgs) if m['de'] != A.DE_SISTEMA and m['por'] not in PESSOAS_AUTOMATICAS), None)
            if not por and (c['status'] == A.ST_ENCERRADA or not ultima or ultima['de'] != A.DE_CLIENTE
                            or ultima['status'] == A.M_AGRADECEU):
                return None                              # já responderam, encerraram ou o cliente só agradeceu
            saber = _saber(cur, cfg)
            _envelhecer(cid, cur)                        # a de antes (e uma "escrevendo" que o servidor largou ao reiniciar)
            cur.execute("INSERT INTO AtendimentoIASugestoes (ConversaID, UltimaMsgID, Status, Pergunta, Modelo, PedidaPor, CriadaEm) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?); SELECT SCOPE_IDENTITY();",
                        cid, ult_id, S_GERANDO, _cabe(_pergunta(msgs), N_PERGUNTA) or None, cfg['modelo'],
                        _cabe(por, N_NOME), agora)
            cur.nextset()
            sid = int(cur.fetchone()[0])
            conn.commit()
        finally:
            conn.close()
        try:
            mensagem = _mensagem_do_pedido(c, msgs, agora, evitar)
            r = _pedir_ao_claude(cfg, saber['texto'], mensagem)
            _guardar(sid, cid, r, saber['botoes'])
        except _Falha as f:
            _guardar_falha(sid, str(f), f.custo)
        except Exception as e:                           # banco, horário...: nunca fica "escrevendo" para sempre
            logger.error(f"[CLAUDE] Sugestão {sid}: {type(e).__name__}: {_sem_chave(e)}{_onde(e)}")
            _guardar_falha(sid, "erro inesperado ao preparar a sugestão; responda normalmente", r['custo'] if r else None)
        return sid
    finally:
        with _fila_trava:
            _gerando.discard(cid)


def _anotar_custo(cur, sid, cu):
    """O gasto fica anotado sempre (o pedido ao Claude foi pago), mesmo se a sugestão já ficou para trás."""
    if cu:
        cur.execute("UPDATE AtendimentoIASugestoes SET Modelo = COALESCE(?, Modelo), Entrada = ?, Saida = ?, CacheLida = ?, "
                    "CacheGravada = ?, CustoUSD = ? WHERE SugestaoID = ?",
                    str(cu['modelo'])[:40] if cu.get('modelo') else None, cu.get('entrada'), cu.get('saida'), cu.get('lida'),
                    cu.get('gravada'), cu.get('usd'), sid)


def _guardar(sid, cid, r, botoes):
    b = botoes.get(_chave_nome(r['botao'])) if r['botao'] else None
    if not r['resposta'] and not b:
        return _guardar_falha(sid, "o Claude devolveu a sugestão vazia; responda normalmente", r['custo'])
    cu = r['custo'] or {}
    conn = A._conexao()
    try:
        cur = conn.cursor()
        _anotar_custo(cur, sid, cu)
        conn.commit()                                    # o gasto primeiro: se o resto falhar, ele já está anotado
        cur.execute("UPDATE AtendimentoIASugestoes SET Status = ?, Texto = ?, BotaoID = ?, PrecisaPessoa = ?, Motivo = ?, "
                    "ProntaEm = ? WHERE SugestaoID = ? AND Status = ?",
                    S_PRONTA, _cabe(r['resposta'], N_TEXTO) or None, b['id'] if b else None, 1 if r['precisa_pessoa'] else 0,
                    (_cabe(r['motivo'], N_MOTIVO) or None) if r['precisa_pessoa'] else None, A._agora(), sid, S_GERANDO)
        valeu = cur.rowcount == 1
        conn.commit()
    finally:
        conn.close()
    gasto = f" (custou ~US$ {cu['usd']:.4f})" if cu.get('usd') is not None else ''
    if valeu:
        logger.info(f"[CLAUDE] Sugestão {sid} pronta para a conversa {cid}{gasto}.")
    else:
        logger.info(f"[CLAUDE] Sugestão {sid} ficou para trás antes de ficar pronta (o cliente escreveu de novo ou "
                    f"descartaram){gasto}.")


def _guardar_falha(sid, motivo, custo=None):
    try:
        conn = A._conexao()
        try:
            cur = conn.cursor()
            _anotar_custo(cur, sid, custo or {})
            cur.execute("UPDATE AtendimentoIASugestoes SET Status = ?, Erro = ?, ProntaEm = ? WHERE SugestaoID = ? AND Status = ?",
                        S_ERRO, _cabe(motivo, N_ERRO), A._agora(), sid, S_GERANDO)
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        logger.error(f"[CLAUDE] Sugestão {sid}: o erro não foi anotado ({type(e).__name__}); o cartão a larga sozinho "
                     f"em {ORFA_SEG // 60} minutos.")
    logger.warning(f"[CLAUDE] Sugestão {sid} sem resposta: {_sem_chave(motivo)}")


# ------------------------------------------------------------------------------
# Na Central: o chip do topo, o selo da lista e o cartão da conversa aberta
# ------------------------------------------------------------------------------
def resumo_painel(usuario):
    """{'chip': texto ou '', 'alerta': bool, 'prontas': [ids das conversas com sugestão pronta]} (None: desligado)."""
    cfg = _config()
    if not cfg['ligado']:
        return None
    if not cfg['chave']:
        return {'chip': '🤖 Claude: falta a chave (Gestão › 🤖 Claude)' if usuario.get('gestor') else '', 'alerta': True,
                'prontas': []}
    conn = A._conexao()
    try:
        cur = conn.cursor()
        pausado = _gastos(cur, A._agora())[1] >= cfg['limite']
        # pronta, conversa aberta e ninguém da loja respondeu depois do que o Claude leu
        automaticas = ', '.join('?' * len(PESSOAS_AUTOMATICAS))
        cur.execute("SELECT DISTINCT S.ConversaID FROM AtendimentoIASugestoes S JOIN AtendimentoConversas C "
                    "ON C.ConversaID = S.ConversaID WHERE S.Status = ? AND C.Status <> ? AND NOT EXISTS ("
                    "SELECT 1 FROM AtendimentoMensagens M WHERE M.ConversaID = S.ConversaID AND M.MensagemID > COALESCE(S.UltimaMsgID, 0) "
                    f"AND M.De = ? AND (M.PorNome IS NULL OR M.PorNome NOT IN ({automaticas})) AND (M.Status IS NULL OR M.Status <> ?))",
                    S_PRONTA, A.ST_ENCERRADA, A.DE_LOJA, *PESSOAS_AUTOMATICAS, A.M_FALHOU)
        prontas = [int(r[0]) for r in cur.fetchall()]
    finally:
        conn.close()
    return {'chip': '🤖 Claude: pausado (limite do mês)' if pausado else '🤖 Claude: sugerindo', 'alerta': pausado,
            'prontas': prontas}


def cartao(c, mensagens, usuario, de_outro):
    """O cartão em cima da caixa de mensagem (None: nada para mostrar)."""
    cfg = _config()
    if not cfg['ligado'] or de_outro or c['status'] == A.ST_ENCERRADA:
        return None
    cid = c['id']
    with _fila_trava:
        pendente = cid in _fila or cid in _gerando
        fazendo = cid in _gerando
    conn = A._conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT TOP 1 SugestaoID, UltimaMsgID, Status, Texto, BotaoID, PrecisaPessoa, Motivo, Erro, PedidaPor, "
                    "CriadaEm, ProntaEm FROM AtendimentoIASugestoes WHERE ConversaID = ? ORDER BY SugestaoID DESC", cid)
        r = cur.fetchone()
        r = list(r) if r else None
        if r and r[2] == S_GERANDO and not fazendo and A._dt(r[9]) and (A._agora() - A._dt(r[9])).total_seconds() > ORFA_SEG:
            # "escrevendo" e ninguém fazendo (o servidor reiniciou no meio): vira erro, para poder pedir de novo
            cur.execute("UPDATE AtendimentoIASugestoes SET Status = ?, Erro = ?, ProntaEm = ? WHERE SugestaoID = ? AND Status = ?",
                        S_ERRO, ORFA_TXT, A._agora(), r[0], S_GERANDO)
            conn.commit()
            r[2], r[7] = S_ERRO, ORFA_TXT
        botoes = {b['id']: b for b in A._botoes(cur, so_ativos=True)} if r and r[4] else {}
        pausado = _gastos(cur, A._agora())[1] >= cfg['limite']
    finally:
        conn.close()
    ultima = next((m for m in reversed(mensagens) if m['de'] != A.DE_SISTEMA and m['por'] not in PESSOAS_AUTOMATICAS), None)
    espera = bool(ultima and ultima['de'] == A.DE_CLIENTE)
    base = {'pode_pedir': bool(cfg['chave']) and not pausado and c['status'] != A.ST_ENCERRADA,
            'pausado': pausado, 'sem_chave': not cfg['chave'], 'espera': espera}
    if r and r[2] in (S_GERANDO, S_PRONTA, S_ERRO):
        # uma pessoa da loja respondeu depois do que o Claude leu: a sugestão ficou para trás
        respondeu = any(m['id'] > (r[1] or 0) and m['de'] == A.DE_LOJA and m['por'] not in PESSOAS_AUTOMATICAS
                        and m['status'] != A.M_FALHOU for m in mensagens)
        if not respondeu:
            b = botoes.get(r[4])
            lidas = 0                                   # quantas do cliente o Claude leu desde a última resposta de alguém
            for m in reversed(mensagens):
                if m['id'] > (r[1] or 0):
                    continue
                if m['de'] == A.DE_LOJA and m['por'] not in PESSOAS_AUTOMATICAS and m['status'] != A.M_FALHOU:
                    break
                lidas += m['de'] == A.DE_CLIENTE
            criada, pronta = A._dt(r[9]), A._dt(r[10])
            return dict(base, id=r[0], status=r[2], texto=r[3] or '', precisa_pessoa=bool(r[5]), motivo=r[6] or '',
                        erro=r[7] or '', pendente=pendente, lidas=lidas,
                        segundos=max(0, round((pronta - criada).total_seconds())) if criada and pronta else None,
                        botao={'id': b['id'], 'nome': b['nome'], 'fotos': len(b['fotos'])} if b else None)
    if pendente:
        return dict(base, id=None, status='esperando', pendente=True)
    return dict(base, id=None, status='', pendente=False) if base['pode_pedir'] and espera else None


def _sugestao_da(cur, cid, sid):
    cur.execute("SELECT SugestaoID, Status, Texto, BotaoID, Pergunta, UltimaMsgID FROM AtendimentoIASugestoes "
                "WHERE SugestaoID = ? AND ConversaID = ?", sid, cid)
    r = cur.fetchone()
    if not r:
        raise A.ErroAtendimento("Essa sugestão não existe mais. Atualize a página.", 404)
    return {'id': r[0], 'status': r[1], 'texto': r[2] or '', 'botao_id': r[3], 'pergunta': r[4] or '', 'ultima': r[5] or 0}


def _quem_andou(cur, cid, ultima):
    """Depois do que o Claude leu: o cliente escreveu de novo (A.DE_CLIENTE) ou alguém da loja já respondeu
    (A.DE_LOJA)? None: a conversa está como o Claude viu. (O agradecimento e as automáticas não contam.)"""
    automaticas = ', '.join('?' * len(PESSOAS_AUTOMATICAS))
    cur.execute("SELECT TOP 1 De FROM AtendimentoMensagens WHERE ConversaID = ? AND MensagemID > ? AND ("
                "(De = ? AND (Status IS NULL OR Status <> ?)) OR (De = ? AND (Status IS NULL OR Status <> ?) "
                f"AND (PorNome IS NULL OR PorNome NOT IN ({automaticas})))) ORDER BY MensagemID DESC",
                cid, ultima or 0, A.DE_CLIENTE, A.M_AGRADECEU, A.DE_LOJA, A.M_FALHOU, *PESSOAS_AUTOMATICAS)
    r = cur.fetchone()
    return r[0] if r else None


def _igual(a, b):
    return ' '.join(str(a or '').split()) == ' '.join(str(b or '').split())


def enviar_sugestao(cid, sid, dados, usuario, agora=None):
    """✅ Enviar (texto igual) ou ✏️ enviar editada: manda pela Central (com o nome de quem clicou) e anota o placar."""
    agora = agora or A._agora()
    dados = dados if isinstance(dados, dict) else {}
    cid, sid = A._id(cid), A._id(sid, "a sugestão")
    texto = A._texto_limpo(dados.get('texto'), A.MAX_TEXTO + 1)
    if len(texto) > A.MAX_TEXTO:
        raise A.ErroAtendimento(f"Mensagem grande demais (máximo {A.MAX_TEXTO} letras).")
    garantir_tabelas()
    conn = A._conexao()
    try:
        cur = conn.cursor()
        s = _sugestao_da(cur, cid, sid)
        if s['status'] in (S_ENVIADA, S_EDITADA, S_ENVIANDO):
            raise A.ErroAtendimento("Essa sugestão já foi enviada.", 409)
        if s['status'] != S_PRONTA:
            raise A.ErroAtendimento("Essa sugestão não está mais valendo. Atualize a página.", 409)
        botao_id = s['botao_id'] if dados.get('botao', True) else None
        if not texto and not botao_id:
            raise A.ErroAtendimento("Escreva a mensagem.")
        # a tela pergunta a cada 3 s: num clique nesse meio-tempo, a conversa pode já ter andado
        andou = _quem_andou(cur, cid, s['ultima'])
        if andou == A.DE_LOJA:
            raise A.ErroAtendimento("Alguém da loja já respondeu esta conversa depois dessa sugestão. Leia a conversa antes "
                                    "de mandar.", 409)
        if andou:
            raise A.ErroAtendimento("O cliente escreveu de novo depois dessa sugestão. Leia a conversa (o Claude já prepara "
                                    "outra).", 409)
        cur.execute("UPDATE AtendimentoIASugestoes SET Status = ? WHERE SugestaoID = ? AND Status = ?", S_ENVIANDO, sid, S_PRONTA)
        if cur.rowcount != 1:
            conn.rollback()
            raise A.ErroAtendimento("Essa sugestão já foi enviada.", 409)
        conn.commit()
    finally:
        conn.close()
    try:
        r = A.enviar(cid, {'botao_id': botao_id, 'texto_antes': texto} if botao_id else {'texto': texto}, usuario, agora)
    except Exception:
        _voltar_pronta(sid)
        raise
    mudou = not _igual(texto, s['texto']) or (s['botao_id'] and not botao_id)
    conn = A._conexao()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE AtendimentoIASugestoes SET Status = ?, TextoFinal = ?, PorID = ?, PorNome = ?, ResolvidaEm = ? "
                    "WHERE SugestaoID = ?", S_EDITADA if mudou else S_ENVIADA, _cabe(texto, N_TEXTO) if mudou else None,
                    usuario['id'], _cabe(usuario['nome'], N_NOME), agora, sid)
        if mudou and texto and not _igual(texto, s['texto']) and s['pergunta']:
            # a lição vai junto em TODAS as próximas sugestões: sem o nome, os números e os e-mails deste cliente
            try:
                nome = A._conversa(cur, cid)['nome']
            except Exception:
                nome = ''
            cur.execute("INSERT INTO AtendimentoIALicoes (SugestaoID, Pergunta, Sugerida, Certa, Status, PorNome, CriadaEm) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)", sid, _cabe(_sem_nome(s['pergunta'], nome), N_PERGUNTA),
                        _cabe(_sem_nome(s['texto'], nome), N_TEXTO) or None, _cabe(_sem_nome(texto, nome), N_TEXTO),
                        L_PENDENTE, _cabe(usuario['nome'], N_NOME), agora)
        conn.commit()
    finally:
        conn.close()
    return dict(r, editada=bool(mudou))


def _voltar_pronta(sid):
    try:
        conn = A._conexao()
        try:
            cur = conn.cursor()
            cur.execute("UPDATE AtendimentoIASugestoes SET Status = ? WHERE SugestaoID = ? AND Status = ?", S_PRONTA, sid, S_ENVIANDO)
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        logger.error(f"[CLAUDE] Sugestão {sid} ficou presa em 'enviando': {e}")


def descartar(cid, sid, usuario, agora=None):
    agora = agora or A._agora()
    cid, sid = A._id(cid), A._id(sid, "a sugestão")
    garantir_tabelas()
    conn = A._conexao()
    try:
        cur = conn.cursor()
        s = _sugestao_da(cur, cid, sid)
        if s['status'] in (S_PRONTA, S_ERRO, S_GERANDO):
            # (a que ainda estava sendo escrita: quando o Claude responder, só o gasto é anotado)
            cur.execute("UPDATE AtendimentoIASugestoes SET Status = ?, PorID = ?, PorNome = ?, ResolvidaEm = ? "
                        "WHERE SugestaoID = ? AND Status = ?", S_DESCARTADA if s['status'] == S_PRONTA else S_VELHA,
                        usuario['id'], _cabe(usuario['nome'], N_NOME), agora, sid, s['status'])
            conn.commit()
    finally:
        conn.close()
    return {'ok': True}


def pedir(cid, dados, usuario):
    """🔄 Outra sugestão / 🤖 Pedir sugestão: faz agora (em segundo plano); a tela mostra quando ficar pronta."""
    cid = A._id(cid)
    dados = dados if isinstance(dados, dict) else {}
    cfg = _config()
    if not cfg['ligado']:
        raise A.ErroAtendimento("O Claude está desligado (Gestão › 🤖 Claude).", 409)
    if not cfg['chave']:
        raise A.ErroAtendimento("Falta guardar a chave do Claude (Gestão › 🤖 Claude).", 409)
    if _no_limite(cfg):
        raise A.ErroAtendimento("O Claude chegou no limite de gasto do mês (Gestão › 🤖 Claude).", 409)
    with _fila_trava:                                    # antes de mexer na de agora (ela pode estar sendo escrita)
        if cid in _gerando:
            raise A.ErroAtendimento("O Claude já está pensando nesta conversa. Espere um pouquinho.", 409)
    conn = A._conexao()
    try:
        cur = conn.cursor()
        c = A._conversa(cur, cid)
        if not A._pode_ver(c, usuario):
            raise A.ErroAtendimento(f"Esta conversa está com {c['atendente'] or 'outro atendente'}.", 403)
        if c['status'] == A.ST_ENCERRADA:
            raise A.ErroAtendimento("Esta conversa está encerrada.", 409)
        evitar = ''
        if dados.get('sugestao_id'):
            try:
                ant = _sugestao_da(cur, cid, A._id(dados.get('sugestao_id'), "a sugestão"))
            except A.ErroAtendimento:
                ant = None
            if ant:
                evitar = ant['texto']
                # 🔄 a atendente não quis esta: no placar conta como descartada (não como "não usada")
                cur.execute("UPDATE AtendimentoIASugestoes SET Status = ?, PorID = ?, PorNome = ?, ResolvidaEm = ? "
                            "WHERE SugestaoID = ? AND Status = ?", S_DESCARTADA, usuario['id'],
                            _cabe(usuario['nome'], N_NOME), A._agora(), ant['id'], S_PRONTA)
        _envelhecer(cid, cur)
        conn.commit()
    finally:
        conn.close()
    _agendar(cid, 0, por=usuario['nome'], evitar=evitar[:600])
    if not A.SEGUNDO_PLANO:
        rodar_fila()
    return {'ok': True}


# ------------------------------------------------------------------------------
# Gestão › 🤖 Claude
# ------------------------------------------------------------------------------
def _usd(v):
    v = _dinheiro(v)
    if Decimal('0') < v < Decimal('0.01'):
        return "menos de US$ 0,01"
    return "US$ " + f"{v.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')


def _biblioteca():
    try:
        import anthropic
        return {'ok': True, 'versao': str(getattr(anthropic, '__version__', ''))}
    except ImportError:
        return {'ok': False, 'versao': ''}


def _placar(cur, agora):
    segunda = (agora - timedelta(days=agora.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    inicio = segunda - timedelta(weeks=3)
    # "na tela": a última sugestão da conversa, pronta, conversa aberta e ninguém da loja respondeu depois
    # (a mesma regra do cartão). Ela ainda não conta; quando a pessoa decide (ou responde do jeito dela), entra no placar.
    automaticas = ', '.join('?' * len(PESSOAS_AUTOMATICAS))
    cur.execute("SELECT S.Status, S.CriadaEm, S.Erro, CASE WHEN S.Status = ? AND C.Status <> ? "
                "AND S.SugestaoID = (SELECT MAX(S2.SugestaoID) FROM AtendimentoIASugestoes S2 WHERE S2.ConversaID = S.ConversaID) "
                "AND NOT EXISTS (SELECT 1 FROM AtendimentoMensagens M WHERE M.ConversaID = S.ConversaID "
                "AND M.MensagemID > COALESCE(S.UltimaMsgID, 0) AND M.De = ? AND (M.Status IS NULL OR M.Status <> ?) "
                f"AND (M.PorNome IS NULL OR M.PorNome NOT IN ({automaticas}))) THEN 1 ELSE 0 END "
                "FROM AtendimentoIASugestoes S JOIN AtendimentoConversas C ON C.ConversaID = S.ConversaID WHERE S.CriadaEm >= ?",
                S_PRONTA, A.ST_ENCERRADA, A.DE_LOJA, A.M_FALHOU, *PESSOAS_AUTOMATICAS, inicio)
    semanas = [{'de': inicio + timedelta(weeks=k), 'geradas': 0, 'enviadas': 0, 'editadas': 0, 'descartadas': 0,
                'nao_usadas': 0, 'erros': 0} for k in range(4)]
    for st, criada, erro, na_tela in cur.fetchall():
        criada = A._dt(criada)
        if not criada:
            continue
        k = min(3, max(0, (criada - inicio).days // 7))
        s = semanas[k]
        if erro or st == S_ERRO or (st == S_GERANDO and (agora - criada).total_seconds() > ORFA_SEG):
            s['erros'] += 1                             # (o erro que ficou para trás muda para 'velha', mas conta aqui;
            continue                                    #  "escrevendo" largada quando o servidor reiniciou também)
        if st in (S_GERANDO, S_ENVIANDO) or na_tela:
            continue
        s['geradas'] += 1
        chave = {S_ENVIADA: 'enviadas', S_EDITADA: 'editadas', S_DESCARTADA: 'descartadas'}.get(st, 'nao_usadas')
        s[chave] += 1
    for s in semanas:
        usadas = s['enviadas'] + s['editadas'] + s['descartadas']
        s['pct'] = round(100 * s['enviadas'] / usadas) if usadas else None
        s['nome'] = f"{s['de']:%d/%m}"
        del s['de']
    semanas[-1]['nome'] = 'Esta semana'
    return list(reversed(semanas))


def _licao_json(r):
    return {'id': r[0], 'pergunta': r[1], 'sugerida': r[2] or '', 'certa': r[3], 'status': r[4], 'por': r[5] or '',
            'quando': A._quando(r[6], A._agora())}


def painel_gestao(usuario, agora=None):
    agora = agora or A._agora()
    cfg = _config()
    conn = A._conexao()
    try:
        cur = conn.cursor()
        dia, mes, n_mes = _gastos(cur, agora)
        saber = _saber(cur, cfg)
        cur.execute("SELECT TOP 50 LicaoID, Pergunta, Sugerida, Certa, Status, PorNome, CriadaEm FROM AtendimentoIALicoes "
                    "WHERE Status = ? ORDER BY LicaoID DESC", L_PENDENTE)
        pendentes = [_licao_json(r) for r in cur.fetchall()]
        cur.execute("SELECT TOP 100 LicaoID, Pergunta, Sugerida, Certa, Status, PorNome, CriadaEm FROM AtendimentoIALicoes "
                    "WHERE Status = ? ORDER BY DecididaEm DESC, LicaoID DESC", L_APROVADA)
        aprovadas = [_licao_json(r) for r in cur.fetchall()]
        placar = _placar(cur, agora)
    finally:
        conn.close()
    pct = int(min(100, (mes * 100 / cfg['limite']))) if cfg['limite'] > 0 else 100
    return {'ligado': cfg['ligado'], 'modo': cfg['modo'], 'modelo': cfg['modelo'],
            'modelos': [{'id': m[0], 'nome': m[1], 'preco': f"US$ {m[2].replace('.', ',')} / US$ {m[3].replace('.', ',')}"}
                        for m in MODELOS],
            'limite': f"{cfg['limite']:.2f}".replace('.', ','), 'gasto_hoje': _usd(dia), 'gasto_mes': _usd(mes),
            'pedidos_mes': n_mes, 'media': _usd(mes / n_mes) if n_mes else '',
            'mes_nome': MESES[agora.month - 1],
            'limite_txt': _usd(cfg['limite']), 'gasto_pct': pct, 'pausado': mes >= cfg['limite'],
            'chave': bool(cfg['chave']), 'chave_em': f"{cfg['chave_em']:%d/%m/%Y %H:%M}" if cfg['chave_em'] else '',
            'testada': ({'ok': cfg['testada_ok'], 'em': f"{cfg['testada_em']:%d/%m %H:%M}", 'txt': cfg['testada_txt']}
                        if cfg['testada_em'] else None),
            'biblioteca': _biblioteca(), 'conhecimento': cfg['conhecimento'], 'max_conhecimento': MAX_CONHECIMENTO,
            'sabe': saber['resumo'], 'licoes_pendentes': pendentes, 'licoes_aprovadas': aprovadas, 'placar': placar}


def texto_do_claude(usuario):
    """👀 Tudo o que o Claude lê antes de cada sugestão (a parte fixa), para a gestão conferir."""
    cfg = _config()
    conn = A._conexao()
    try:
        return {'texto': _saber(conn.cursor(), cfg)['texto']}
    finally:
        conn.close()


def _ler_dolar(valor):
    """'30', '30,00', '25.50', '1.000,00', 'US$ 30' -> Decimal (None se não for um valor)."""
    t = re.sub(r'\s+', '', str(valor if valor is not None else '')).replace('US$', '').replace('$', '')
    if ',' in t:
        t = t.replace('.', '').replace(',', '.')
    elif not re.fullmatch(r'\d+\.\d{1,2}', t):
        t = t.replace('.', '')
    if not re.fullmatch(r'\d{1,7}(\.\d{1,2})?', t):
        return None
    return Decimal(t)


def salvar_ajustes(dados, usuario):
    dados = dados if isinstance(dados, dict) else {}
    cfg = _config()
    valores = {}
    if 'ligado' in dados:
        ligar = bool(dados.get('ligado'))
        if ligar and not cfg['chave']:
            raise A.ErroAtendimento("Guarde a chave do Claude antes de ligar.", 409)
        valores['ligado'] = '1' if ligar else '0'
    if 'modelo' in dados:
        if dados.get('modelo') not in [m[0] for m in MODELOS]:
            raise A.ErroAtendimento("Escolha um dos modelos da lista.")
        valores['modelo'] = dados['modelo']
    if 'limite' in dados:
        limite = _ler_dolar(dados.get('limite'))
        if limite is None:
            raise A.ErroAtendimento("Limite do mês: escreva um valor em dólar, por exemplo 30 ou 30,00.")
        if not (Decimal('1') <= limite <= LIMITE_MAXIMO):
            raise A.ErroAtendimento(f"Limite do mês: de US$ 1 a US$ {LIMITE_MAXIMO:.0f}.")
        valores['limite_mes'] = f"{limite:.2f}"
    if 'conhecimento' in dados:
        texto = A._texto_limpo(dados.get('conhecimento'), MAX_CONHECIMENTO + 1)
        if len(texto) > MAX_CONHECIMENTO:
            raise A.ErroAtendimento(f"O texto passou de {MAX_CONHECIMENTO} letras. Deixe mais curto.")
        valores['conhecimento'] = texto
    if valores:
        _salvar_config(valores)
        logger.info(f"[CLAUDE] Ajustes salvos por {usuario.get('nome')}: {', '.join(sorted(valores))}.")
    return painel_gestao(usuario)


def salvar_chave(dados, usuario):
    """Guarda (ou apaga) a chave. Ela nunca mais volta para a tela."""
    dados = dados if isinstance(dados, dict) else {}
    if dados.get('apagar'):
        _salvar_config({'chave': None, 'chave_em': None, 'testada_em': None, 'testada_ok': None, 'testada_txt': None,
                        'ligado': '0'})
        _cliente_fora()
        logger.info(f"[CLAUDE] Chave apagada por {usuario.get('nome')} (o Claude foi desligado).")
        return painel_gestao(usuario)
    chave = re.sub(r'\s+', '', str(dados.get('chave') or ''))
    if not chave:
        raise A.ErroAtendimento("Cole a chave do Claude.")
    if chave.startswith('sk-ant-admin'):
        raise A.ErroAtendimento("Essa é uma chave de administrador. Crie uma chave comum em Claude Console › API Keys.")
    if not re.fullmatch(r'sk-ant-[A-Za-z0-9_\-]{10,300}', chave):
        raise A.ErroAtendimento("Isso não parece uma chave do Claude (ela começa com sk-ant-). Copie de novo do Claude Console.")
    _salvar_config({'chave': chave, 'chave_em': A._agora().isoformat(), 'testada_em': None, 'testada_ok': None,
                    'testada_txt': None})
    _cliente_fora()
    logger.info(f"[CLAUDE] Chave nova guardada por {usuario.get('nome')}.")
    r = testar_chave(usuario)
    return r


def _cliente_fora():
    with _cli_trava:
        for velho in list(_clientes):
            try:
                _clientes.pop(velho).close()
            except Exception:
                pass


def testar_chave(usuario):
    """🧪 Confere a chave sem gastar: pede a lista de modelos (não custa nada)."""
    cfg = _config()
    if not cfg['chave']:
        raise A.ErroAtendimento("Guarde a chave primeiro.", 409)
    try:
        _cliente(cfg['chave']).models.list(limit=1)
        ok, txt = True, "a chave funciona"
    except ImportError:
        ok, txt = False, "a biblioteca do Claude não está instalada no servidor (veja as instruções de instalação)"
    except Exception as e:
        ok, txt = False, _motivo_erro(e)
        logger.warning(f"[CLAUDE] Teste da chave: {type(e).__name__} {getattr(e, 'status_code', '')}".rstrip())
    _salvar_config({'testada_em': A._agora().isoformat(), 'testada_ok': '1' if ok else '0', 'testada_txt': txt})
    return painel_gestao(usuario)


def decidir_licao(licao_id, dados, usuario, agora=None):
    """✅ Virar lição (com o texto certo, se mudou) · Descartar · Tirar (uma aprovada deixa de valer)."""
    agora = agora or A._agora()
    licao_id = A._id(licao_id, "a lição")
    dados = dados if isinstance(dados, dict) else {}
    acao = dados.get('acao')
    garantir_tabelas()
    conn = A._conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT L.Status, L.Certa, C.Nome FROM AtendimentoIALicoes L "
                    "LEFT JOIN AtendimentoIASugestoes S ON S.SugestaoID = L.SugestaoID "
                    "LEFT JOIN AtendimentoConversas C ON C.ConversaID = S.ConversaID WHERE L.LicaoID = ?", licao_id)
        r = cur.fetchone()
        if not r:
            raise A.ErroAtendimento("Essa lição não existe mais. Atualize a página.", 404)
        if acao == 'aprovar':
            certa = A._texto_limpo(dados.get('certa') or r[1], A.MAX_TEXTO + 1)
            if not certa or len(certa) > A.MAX_TEXTO:
                raise A.ErroAtendimento(f"A resposta certa precisa ter de 1 a {A.MAX_TEXTO} letras.")
            # vai junto em TODAS as próximas sugestões: sem o nome, os números e os e-mails do cliente daquela conversa
            cur.execute("UPDATE AtendimentoIALicoes SET Status = ?, Certa = ?, DecididaEm = ?, DecididaPor = ? WHERE LicaoID = ?",
                        L_APROVADA, _cabe(_sem_nome(certa, r[2]), N_TEXTO), agora, _cabe(usuario.get('nome'), N_NOME),
                        licao_id)
        elif acao in ('descartar', 'tirar'):
            cur.execute("UPDATE AtendimentoIALicoes SET Status = ?, DecididaEm = ?, DecididaPor = ? WHERE LicaoID = ?",
                        L_DESCARTADA, agora, _cabe(usuario.get('nome'), N_NOME), licao_id)
        else:
            raise A.ErroAtendimento("Ação desconhecida.", 404)
        conn.commit()
    finally:
        conn.close()
    return painel_gestao(usuario)
