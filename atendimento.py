# ==============================================================================
# == atendimento.py - 💬 Central de Atendimento do WhatsApp ======================
# ==============================================================================
# A Central (página /atendimento, no computador da loja) atende os clientes pelo NÚMERO DOS CLIENTES
# (o mesmo das campanhas: 2ª instância da Z-API, nunca o número da loja):
#   - as mensagens chegam pelo webhook "Ao receber" que já existe (clientes.processar_webhook chama
#     do_webhook) e ficam guardadas aqui, uma conversa por WhatsApp;
#   - o atendente entra com o PRÓPRIO nome e PIN (não é gestor: não vê o resto da Gestão) e tudo o que ele
#     manda fica com o nome dele; quem abre uma conversa esperando assume o atendimento;
#   - botões prontos (🍧 Açaí, Complementos...) mandam a foto e os itens com os preços da tabela (os mesmos
#     do 99Food): no texto do botão, [Monte seu Açaí] vira a lista da categoria, só com o que tem hoje;
#   - [CARDÁPIO] o botão pode levar várias fotos (ex.: 📖 Cardápio com as páginas): vai o texto e depois as fotos,
#     uma depois da outra, na ordem (o WhatsApp do cliente junta num álbum);
#   - [FOTO] uma linha só com [foto] no texto do botão: a próxima foto vai ali, com o texto de baixo como legenda
#     (ex.: 🍭 Picolés = a foto das Frutas com os sabores de frutas, depois a do Leite com os de leite);
#   - a gestão vê as conversas, quem atendeu e o tempo de resposta; cliente esperando resposta há mais de
#     X minutos gera um aviso no grupo da gestão (tipo 💬 Atendimento em 📣 Avisos).
# O PIN usa a mesma conta (e o mesmo bloqueio depois de erros) do app de compras.
# ==============================================================================
import filecmp
import hmac
import logging
import math
import os
import re
import secrets
import threading
import time
import unicodedata
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

import database
import escala_regras as R

logger = logging.getLogger(__name__)

ST_ESPERANDO, ST_ATENDENDO, ST_ENCERRADA = 'esperando', 'atendendo', 'encerrada'
DE_CLIENTE, DE_LOJA, DE_SISTEMA = 'cliente', 'loja', 'sistema'
M_ENVIANDO, M_ENVIADA, M_ENTREGUE, M_LIDA, M_FALHOU = 'enviando', 'enviada', 'entregue', 'lida', 'falhou'
M_AGRADECEU = 'agradeceu'          # [AGRADECEU] mensagem do CLIENTE que só agradeceu (a 📊 Visão não conta como espera)
POR_AGENDA = '📅 Agenda'          # [AGENDA] confirmação, lembrete e pós-venda que a agenda mandou pelo número dos clientes
POR_HORARIO = '🕐 Horário'        # [HORÁRIO] a resposta automática com o horário de atendimento e o link do delivery
AUTOMATICAS_LOJA = (POR_AGENDA, POR_HORARIO)       # mandadas pelo sistema: não são "alguém respondeu"
GRUPOS = [('produtos', 'Produtos (foto + preços)'), ('servicos', 'Serviços (festas e eventos)'), ('entrega', 'Entrega e pagamento'),
          ('andamento', 'Andamento do pedido')]                  # [SERVIÇOS] na lateral, embaixo dos produtos
MAX_TEXTO = 1500                  # o que o atendente digita
MAX_TEXTO_BOTAO = 4000            # o botão já com a lista de itens
MAX_CONVERSAS = 300
MAX_MENSAGENS = 300
DIAS_ENCERRADAS = 7               # encerradas há mais tempo só aparecem na busca
ONLINE_SEG = 120                  # com a central aberta (ela pergunta a cada poucos segundos)
AVISO_MINUTOS_PADRAO = 5
MAX_PRECO = Decimal('10000')
MAX_FOTOS_BOTAO = 10              # [CARDÁPIO] fotos de um botão (as páginas do cardápio)
ERRO_PAROU = "esperou a de cima, que não foi"                       # [CARDÁPIO] a página seguinte nem sai
ERRO_REINICIOU = "o sistema reiniciou no meio do envio"                 # ficaria 🕓 para sempre
SEGUNDO_PLANO = True              # os testes desligam para conferir na hora

# Respostas que o 📢 Clientes já respondeu sozinho: entram na conversa, mas ninguém precisa responder
AUTOMATICAS = {
    'saiu': "Pediu para SAIR da lista de ofertas (a resposta automática já foi).",
    'voltou': "Voltou para a lista de ofertas (a resposta automática já foi).",
    'ja_recebe': "Pediu para voltar, mas já recebe as ofertas.",
    'reserva': "Reserva pela mensagem de oferta (a resposta automática com a posição na fila já foi).",
}

PRODUTOS_INICIAIS = (
    [('Monte seu Açaí', 'Açaí Cremoso 300ml + 2 Adicionais', '26.09', False),
     ('Monte seu Açaí', 'Açaí Cremoso 500ml + 3 Adicionais', '33.50', False),
     ('Monte seu Açaí', 'Açaí Cremoso 700ml + 3 Adicionais', '38.99', False)]
    + [('Complementos', n, p, True) for n, p in (
        ('Amendoim Triturado', '0'), ('Banana', '0'), ('Bombom Ouro Branco', '0'), ('Bombom Sonho de Valsa', '0'),
        ('Castanha de Cajú', '0'), ('Cereja Original', '0'), ('Choco Ball', '0'), ('Confete', '0'),
        ('Creme de Amendoim', '0'), ('Creme de avelã', '0'), ('Creme de Leitinho', '0'), ('Creme de morango', '0'),
        ('Gotas de Chocolate', '0'), ('Granola', '0'), ('Kiwi', '0'), ('Leite condensado', '0'), ('Leite em pó', '0'),
        ('Morango', '0'), ('Nutella', '6.00'), ('Negresco', '0'), ('Ovomaltine', '0'), ('Paçoca', '0'), ('Uva', '0'),
        ('Whey Baunilha 30gr (23g Proteína)', '9.80'))])

BOTOES_INICIAIS = [
    ('Açaí', 'produtos', "Olá, {nome}! 🍧 Escolha o tamanho do seu açaí:\n[Monte seu Açaí]\n\n"
                         "No de 300 ml você escolhe 2 complementos; no de 500 ml e no de 700 ml, 3."),
    ('Complementos', 'produtos', "Complementos (no de 300 ml escolha 2; no de 500 ml e no de 700 ml, 3):\n[Complementos]"),
    ('Endereço', 'entrega', "Para a entrega, me mande o endereço completo (rua, número, bairro e um ponto de referência) "
                            "ou a sua localização pelo clipe 📎 › Localização.\nSe preferir, pode retirar no balcão."),
    ('Pagamento', 'entrega', "Como você prefere pagar: Pix, cartão (a maquininha vai junto) ou dinheiro? "
                             "Se for dinheiro, precisa de troco para quanto?"),
    ('Pedido confirmado', 'andamento', "Pedido confirmado, {nome}! ✅ Já foi para o preparo."),
    ('Saiu para entrega', 'andamento', "Seu pedido saiu para entrega! 🛵"),
    ('Agradecer', 'andamento', "Obrigado pelo pedido, {nome}! Bom açaí! 💜"),
]
# [CENTRAL v2] botão que fica DENTRO de outro, como um "+" (Complementos dentro do Açaí)
DENTRO_INICIAIS = [('Complementos', 'Açaí')]
# [PICOLÉS] cadastrados uma vez só, ao reiniciar depois de instalar: os sabores do 99Food e o preço da LOJA (não o do 99Food).
# Os sabores ficam como "complemento" sem preço (na mensagem sai só o nome; desmarque "tem hoje" no que acabou) e o preço
# fica numa categoria só, que os 3 botões usam: mudou o preço? Muda só em "Preço dos picolés".
PICOLES_PRECO = ('Preço dos picolés', [('Unidade', '4.00'), ('A partir de 10 unidades (cada)', '3.00')])
PICOLES_SABORES = [
    ('Picolés de Frutas', ['Abacaxi', 'Abacaxi com hortelã', 'Açaí', 'Groselha', 'Laranja c/ Acerola', 'Limão', 'Maracujá',
                           'Melancia', 'Melão', 'Minissaia', 'Morango', 'Tangerina', 'Uva']),
    ('Picolés de Leite', ['Abacaxi ao Leite', 'Banana ao Leite', 'Blue Ice', 'Chocolate ao Leite', 'Coco Branco ao Leite',
                          'Doce de Leite', 'Flocos', 'Leite Condensado', 'Maracujá ao Leite', 'Milho Verde ao Leite',
                          'Morango ao Leite', 'Torta Alemã']),
]
# (nome, fotos de static/atendimento/picoles, texto); o 1º é o de fora (o cartão), os outros ficam dentro dele (+ Frutas, + Leite).
# [FOTO] No Picolés, cada [foto] é a vez da próxima foto, com o texto de baixo: a das Frutas com os sabores de frutas,
# depois a do Leite com os de leite (antes iam o texto inteiro e as 2 fotos soltas, sem dizer qual era qual).
PICOLES_BOTOES = [
    ('Picolés', ['frutas.jpg', 'leite.jpg'],
     "[foto]\nOlá, {nome}! 🍭 Nossos picolés\n[Preço dos picolés]\n\n🍓 Frutas:\n[Picolés de Frutas]\n"
     "[foto]\n🥛 Leite:\n[Picolés de Leite]\n\nQuais sabores e quantos de cada você quer? 😋"),
    ('Frutas', ['frutas.jpg'],
     "🍓 Picolés de Frutas\n[Preço dos picolés]\n\nSabores de hoje:\n[Picolés de Frutas]\n\nQuais sabores e quantos de cada você quer? 😋"),
    ('Leite', ['leite.jpg'],
     "🥛 Picolés de Leite\n[Preço dos picolés]\n\nSabores de hoje:\n[Picolés de Leite]\n\nQuais sabores e quantos de cada você quer? 😋"),
]
PASTA_PICOLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'atendimento', 'picoles')
# [PICOLÉS v2] como a 1ª versão cadastrou (para trocar no banco que já tinha os picolés, só se ninguém mexeu)
PICOLES_V1_TEXTO_PAI = ("Olá, {nome}! 🍭 Nossos picolés:\n[Preço dos picolés]\n\n🍓 Frutas:\n[Picolés de Frutas]\n\n🥛 Leite:\n"
                        "[Picolés de Leite]\n\nQuais sabores e quantos de cada você quer? 😋")
PICOLES_V1_ITEM = ('Acima de 10 unidades (cada)', 'A partir de 10 unidades (cada)')


def _lista_sabores(nomes, pausados=()):
    """[POTES] Sabores como os dos picolés: "complemento" sem preço (na mensagem sai só o nome). Pausado no 99Food: entra
    com "tem hoje" desmarcado (não sai na mensagem até marcar)."""
    return [(n, '0', True, n not in pausados) for n in nomes]


# [POTES] cadastrados uma vez só, ao reiniciar depois de instalar (como os picolés): o preço da LOJA e os sabores do 99Food.
# Cada linha tem o tamanho com o preço numa categoria e os sabores em outra: mudou o preço do POP? Muda só em
# "Preço do Pote POP" (o Potes e o + POP já mandam o preço novo). (categoria, [(nome, preço, é complemento, tem hoje)])
POTES_TABELA = [
    ('Preço do Pote POP', [('1,5 L', '34.99', False, True)]),
    ('Sabores do Pote POP', _lista_sabores(['Milho Verde', 'Maracujá', 'Coco Branco', 'Nata com Groselha', 'Leitinho',
                                            'Doce de Leite'])),
    ('Preço do Pote Clássico', [('2 L', '46.99', False, True)]),
    ('Sabores do Pote Clássico', _lista_sabores(['Brigadeiro', 'Napolitano', 'Creme', 'Morango', 'Uva ao Creme', 'Chocolate',
                                                 'Abacaxi', 'Passas ao Rum', 'Chocolate Branco', 'Torta de Morango', 'Bombom',
                                                 'Torta Alemã'], pausados=('Passas ao Rum',))),
    ('Preço do Pote Super', [('1,5 L', '46.99', False, True)]),
    ('Sabores do Pote Super', _lista_sabores(['Leitinho Trufado', 'Chocolate Belga', 'Iogurte Grego com Amarena',
                                              'Menta com Chocolate', 'Café', 'Paçoca', 'Manga com Maracujá'],
                                             pausados=('Manga com Maracujá',))),
    ('Potes de Açaí', [('Açaí Tradicional 2 L', '59.99', False, True), ('Açaí Tradicional 1 L', '39.99', False, True),
                       ('Açaí Trufado com Creme de Avelã 1 L', '42.99', False, True),
                       ('Açaí Trufado com Creme de Leitinho 1 L', '42.99', False, True)]),
    ('Acompanhamentos', [('Cascão (pacote com 10)', '11.99', False, True), ('Cestinha (pacote com 5)', '7.99', False, True),
                         ('Cobertura de Caramelo 300 g', '17.99', False, True),
                         ('Cobertura de Morango 300 g', '17.99', False, True),
                         ('Cobertura de Chocolate 300 g', '17.99', False, True)]),
]
# (nome, fotos de static/atendimento/potes, texto); o 1º é o cartão, os outros ficam dentro dele. No Potes, cada [foto] é a
# vez da próxima foto com o texto de baixo (a foto do POP com o preço e os sabores do POP, e assim por diante).
POTES_BOTOES = [
    ('Potes', ['pop.jpg', 'classico.jpg', 'super.jpg', 'acai.jpg'],
     "[foto]\nOlá, {nome}! 🍨 Nossos potes de sorvete\n\n🍦 Pote POP\n[Preço do Pote POP]\n\nSabores:\n[Sabores do Pote POP]\n"
     "[foto]\n🍨 Pote Clássico\n[Preço do Pote Clássico]\n\nSabores:\n[Sabores do Pote Clássico]\n"
     "[foto]\n⭐ Pote Super\n[Preço do Pote Super]\n\nSabores:\n[Sabores do Pote Super]\n"
     "[foto]\n💜 Potes de Açaí\n[Potes de Açaí]\n\n➕ Acompanhamentos:\n[Acompanhamentos]\n\n"
     "Qual pote e qual sabor você quer? 😋"),
    # [POTES v2] os de dentro mandam os acompanhamentos também (o Rodrigo pediu)
    ('POP', ['pop.jpg'],
     "🍦 Pote POP\n[Preço do Pote POP]\n\nSabores de hoje:\n[Sabores do Pote POP]\n\n"
     "➕ Acompanhamentos:\n[Acompanhamentos]\n\nQual sabor você quer? Vai querer algum acompanhamento? 😋"),
    ('Clássico', ['classico.jpg'],
     "🍨 Pote Clássico\n[Preço do Pote Clássico]\n\nSabores de hoje:\n[Sabores do Pote Clássico]\n\n"
     "➕ Acompanhamentos:\n[Acompanhamentos]\n\nQual sabor você quer? Vai querer algum acompanhamento? 😋"),
    ('Super', ['super.jpg'],
     "⭐ Pote Super\n[Preço do Pote Super]\n\nSabores de hoje:\n[Sabores do Pote Super]\n\n"
     "➕ Acompanhamentos:\n[Acompanhamentos]\n\nQual sabor você quer? Vai querer algum acompanhamento? 😋"),
    ('Pote de Açaí', ['acai.jpg'],
     "💜 Potes de Açaí\n[Potes de Açaí]\n\n"
     "➕ Acompanhamentos:\n[Acompanhamentos]\n\nQual você quer? Vai querer algum acompanhamento? 😋"),
    ('Acompanhamentos', [], "➕ Acompanhamentos para o seu pote:\n[Acompanhamentos]\n\nQuer algum? 😋"),
]
# [POTES v2] o texto dos de dentro na 1ª versão (sem os acompanhamentos): a atualização só troca o que continua assim
POTES_V1_TEXTOS = {
    'POP': "🍦 Pote POP\n[Preço do Pote POP]\n\nSabores de hoje:\n[Sabores do Pote POP]\n\nQual sabor você quer? 😋",
    'Clássico': "🍨 Pote Clássico\n[Preço do Pote Clássico]\n\nSabores de hoje:\n[Sabores do Pote Clássico]\n\nQual sabor você quer? 😋",
    'Super': "⭐ Pote Super\n[Preço do Pote Super]\n\nSabores de hoje:\n[Sabores do Pote Super]\n\nQual sabor você quer? 😋",
    'Pote de Açaí': "💜 Potes de Açaí\n[Potes de Açaí]\n\nQual você quer? 😋",
}
PASTA_POTES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'atendimento', 'potes')

# [SERVIÇOS] cadastrados uma vez só ao reiniciar (como os potes), cada um com a sua marca (um não espera o outro): um botão
# no grupo 🎉 Serviços (na lateral, embaixo dos produtos). O texto é o do Rodrigo; o preço do carrinho está no texto (mudou?
# muda no editor do botão). (marca, nome, fotos de static/atendimento/servicos, texto, nomes de botão feito à mão)
SERVICOS_BOTOES = [
    ('servicos_carrinho_v1', 'Carrinho para festas', ['carrinho.jpg'],
     "Que legal que você quer levar a Gela Boca para o seu evento! 🎉 Temos condições super especiais para deixar sua festa "
     "inesquecível. Olha só:\n\n"
     "✨ Preço Especial: Picolés de fruta e ao leite saem por apenas R$ 2,75 a unidade (em pedidos acima de 10).\n"
     "✨ Carrinho Grátis: Em pedidos acima de 100 picolés, o aluguel do nosso charmoso carrinho é CORTESIA!\n\n"
     "Uma informação importante: a retirada e a devolução do carrinho são feitas diretamente em nossa loja, combinado? 😉\n\n"
     "Para garantir sua reserva, é só me confirmar aqui:\n"
     "📅 Data do evento:\n⏰ Horário que gostaria de retirar:\n🍦 Quantidade total de picolés:\n"
     "🍓 Sabores e suas quantidades: (Ex: 20 de morango, 15 de uva...)\n\n"
     "Se preferir, pode me passar os sabores depois que acertarmos os detalhes da data e horário. Fico no aguardo para "
     "deixarmos seu evento ainda mais delicioso! 😊",
     ('carrinho para festas', 'carrinho', 'carrinho de picole', 'carrinho de picoles', 'carrinho para festa',
      'carrinho para eventos', 'carrinho de festa', 'carrinho para festas e eventos')),
    ('servicos_aniversario_v1', 'Aniversário na loja', [],
     "Vamos adorar comemorar o seu dia com você! 🥳🎂\n\n"
     "Veja como é uma festa aqui na Gela Boca:\n🎥 https://www.instagram.com/reel/DMjNenOio_4/\n\n"
     "✅ Você pode trazer: decoração, bolo e vela.\n\n"
     "🍦 Aqui você encontra: buffet de sorvete, picolés, tortas de sorvete, docinhos, crepes, caldos, palitos de queijo e "
     "bebidas. E os brinquedos são gratuitos para a criançada!\n\n"
     "💰 Para reservar, o consumo mínimo na loja é de R$ 300.\n\n"
     "Para eu ver a disponibilidade, me conta:\n📅 Data:\n⏰ Horário:\n👥 Número de convidados:",
     ('aniversario na loja', 'aniversario', 'aniversarios', 'festa de aniversario', 'festa na loja',
      'aniversario na gela boca')),
]
PASTA_SERVICOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'atendimento', 'servicos')

_tabelas_ok = False
_trava = threading.Lock()
_travas_envio = {}                # [CARDÁPIO] {telefone: Lock}: o que vai para o mesmo cliente sai na ordem
_trava_travas = threading.Lock()
_em_voo = {}                      # [CARDÁPIO] {MensagemID: quantas vezes na fila} o que está na fila de envio (neste processo)
_saindo = set()                   # [CARDÁPIO] a que está na Z-API agora (do envio até gravar o número dela)
_recentes = {}                    # [CARDÁPIO] {MensagemID: quando saiu da fila}: o eco do texto chega uns segundos depois
_sem_registro = {}                # [CARDÁPIO] {MensagemID: quando}: foi pela Z-API mas o banco não gravou o número dela
RECENTE_SEG = 180
_vistos = {}                      # {chave do usuário: (monotonic, datetime)}: "online" sem gravar a cada pergunta


class ErroAtendimento(Exception):
    def __init__(self, mensagem, status=400):
        super().__init__(mensagem)
        self.status = status


# ------------------------------------------------------------------------------
# Banco
# ------------------------------------------------------------------------------
def _conexao():
    conn = database.get_db_connection()
    if not conn:
        raise ErroAtendimento("Sem conexão com o banco de dados.", 503)
    return conn


def garantir_tabelas():
    global _tabelas_ok
    if _tabelas_ok:
        return
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'AtendimentoConversas')
            CREATE TABLE AtendimentoConversas (
                ConversaID INT IDENTITY(1,1) PRIMARY KEY,
                Telefone VARCHAR(20) NOT NULL UNIQUE,
                Nome NVARCHAR(150) NULL,
                ClienteID INT NULL,
                Status VARCHAR(12) NOT NULL,
                AtendenteID INT NULL,
                AtendenteNome NVARCHAR(60) NULL,
                EsperandoDesde DATETIME NULL,
                AvisadoEm DATETIME NULL,
                NaoLidas INT NOT NULL DEFAULT 0,
                UltimaEm DATETIME NULL,
                UltimaPrevia NVARCHAR(200) NULL,
                CriadaEm DATETIME NOT NULL,
                EncerradaEm DATETIME NULL,
                Lid VARCHAR(30) NULL,
                LidConferidoEm DATETIME NULL
            )
        """)
        cur.execute("""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'AtendimentoMensagens')
            CREATE TABLE AtendimentoMensagens (
                MensagemID INT IDENTITY(1,1) PRIMARY KEY,
                ConversaID INT NOT NULL,
                De VARCHAR(8) NOT NULL,
                Tipo VARCHAR(12) NOT NULL,
                Texto NVARCHAR(4000) NULL,
                MidiaUrl NVARCHAR(600) NULL,
                Foto VARCHAR(60) NULL,
                PorID INT NULL,
                PorNome NVARCHAR(60) NULL,
                BotaoID INT NULL,
                ZapiID VARCHAR(80) NULL,
                Status VARCHAR(12) NULL,
                Erro NVARCHAR(200) NULL,
                CriadaEm DATETIME NOT NULL
            )
        """)
        cur.execute("""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'AtendimentoAtendentes')
            CREATE TABLE AtendimentoAtendentes (
                FuncionarioID INT NOT NULL PRIMARY KEY,
                PinHash VARCHAR(64) NOT NULL,
                PinSalt VARCHAR(32) NOT NULL,
                Ativo BIT NOT NULL DEFAULT 1,
                VerTodas BIT NOT NULL DEFAULT 1,
                EditarBotoes BIT NOT NULL DEFAULT 0,
                VerGestao BIT NOT NULL DEFAULT 0,
                ErrosSeguidos INT NOT NULL DEFAULT 0,
                BloqueadoAte DATETIME NULL,
                VistoEm DATETIME NULL,
                CriadoEm DATETIME NULL,
                AtualizadoEm DATETIME NULL
            )
        """)
        cur.execute("""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'AtendimentoProdutos')
            CREATE TABLE AtendimentoProdutos (
                ProdutoID INT IDENTITY(1,1) PRIMARY KEY,
                Categoria NVARCHAR(60) NOT NULL,
                Nome NVARCHAR(120) NOT NULL,
                Preco DECIMAL(10, 2) NOT NULL,
                Adicional BIT NOT NULL DEFAULT 0,
                TemHoje BIT NOT NULL DEFAULT 1,
                Ordem INT NOT NULL DEFAULT 0
            )
        """)
        cur.execute("""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'AtendimentoBotoes')
            CREATE TABLE AtendimentoBotoes (
                BotaoID INT IDENTITY(1,1) PRIMARY KEY,
                Nome NVARCHAR(40) NOT NULL,
                Grupo VARCHAR(12) NOT NULL,
                Texto NVARCHAR(1500) NOT NULL,
                Foto VARCHAR(60) NULL,
                Ordem INT NOT NULL DEFAULT 0,
                Ativo BIT NOT NULL DEFAULT 1,
                PaiID INT NULL
            )
        """)
        cur.execute("""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'ParametrosAtendimento')
            CREATE TABLE ParametrosAtendimento (
                Chave VARCHAR(40) NOT NULL PRIMARY KEY,
                Valor NVARCHAR(400) NULL
            )
        """)
        cur.execute("SELECT Valor FROM ParametrosAtendimento WHERE Chave = 'iniciado'")
        if not cur.fetchone():                    # uma vez só: a tabela do 99Food (açaís) e os botões
            for k, (cat, nome, preco, adic) in enumerate(PRODUTOS_INICIAIS):
                cur.execute("INSERT INTO AtendimentoProdutos (Categoria, Nome, Preco, Adicional, TemHoje, Ordem) VALUES (?, ?, ?, ?, 1, ?)",
                            cat, nome, Decimal(preco), 1 if adic else 0, k)
            for k, (nome, grupo, texto) in enumerate(BOTOES_INICIAIS):
                cur.execute("INSERT INTO AtendimentoBotoes (Nome, Grupo, Texto, Foto, Ordem, Ativo) VALUES (?, ?, ?, NULL, ?, 1)",
                            nome, grupo, texto, k)
            cur.execute("INSERT INTO ParametrosAtendimento (Chave, Valor) VALUES ('iniciado', ?)", _agora().isoformat())
        # [CENTRAL v2] botão dentro de outro (o "+ Complementos" no Açaí)
        cur.execute("IF COL_LENGTH('AtendimentoBotoes', 'PaiID') IS NULL ALTER TABLE AtendimentoBotoes ADD PaiID INT NULL")
        # [CARDÁPIO] as fotos do botão, na ordem, separadas por vírgula (a 1ª também fica em Foto, como antes)
        cur.execute("IF COL_LENGTH('AtendimentoBotoes', 'Fotos') IS NULL ALTER TABLE AtendimentoBotoes ADD Fotos NVARCHAR(1000) NULL")
        # [CELULAR] o código @lid da conversa: a mensagem mandada pelo celular às vezes vem com ele no lugar do número
        cur.execute("IF COL_LENGTH('AtendimentoConversas', 'Lid') IS NULL ALTER TABLE AtendimentoConversas ADD Lid VARCHAR(30) NULL")
        cur.execute("IF COL_LENGTH('AtendimentoConversas', 'LidConferidoEm') IS NULL "
                    "ALTER TABLE AtendimentoConversas ADD LidConferidoEm DATETIME NULL")
        cur.execute("SELECT Valor FROM ParametrosAtendimento WHERE Chave = 'botoes_v2'")
        if not cur.fetchone():                    # uma vez só: Complementos vai para dentro do Açaí; "Em preparo" sai
            for filho, pai in DENTRO_INICIAIS:
                cur.execute("SELECT BotaoID, Grupo FROM AtendimentoBotoes WHERE Nome = ? AND PaiID IS NULL", pai)
                r = cur.fetchone()
                if r:
                    cur.execute("UPDATE AtendimentoBotoes SET PaiID = ? WHERE Nome = ? AND Grupo = ? AND PaiID IS NULL AND BotaoID <> ?",
                                r[0], filho, r[1], r[0])
            cur.execute("DELETE FROM AtendimentoBotoes WHERE Nome = 'Em preparo' AND Grupo = 'andamento' AND Texto = ?",
                        "Seu pedido está sendo preparado 🍧")
            cur.execute("INSERT INTO ParametrosAtendimento (Chave, Valor) VALUES ('botoes_v2', ?)", _agora().isoformat())
        conn.commit()
        cur.execute("SELECT Valor FROM ParametrosAtendimento WHERE Chave = 'picoles_v1'")
        if not cur.fetchone():
            _cadastrar_picoles(conn, cur)                 # já cadastra do jeito novo (marca picoles_v1 e picoles_v2)
        else:
            cur.execute("SELECT Valor FROM ParametrosAtendimento WHERE Chave = 'picoles_v2'")
            if not cur.fetchone():
                _atualizar_picoles_v2(conn, cur)
        cur.execute("SELECT Valor FROM ParametrosAtendimento WHERE Chave = 'potes_v1'")
        if not cur.fetchone():
            _cadastrar_potes(conn, cur)                   # [POTES] depois dos picolés; já do jeito novo (potes_v1 e potes_v2)
        else:
            cur.execute("SELECT Valor FROM ParametrosAtendimento WHERE Chave = 'potes_v2'")
            if not cur.fetchone():
                _atualizar_potes_v2(conn, cur)            # [POTES v2] os de dentro mandam os acompanhamentos também
        for marca, nome, fotos, texto, ja_tem in SERVICOS_BOTOES:     # [SERVIÇOS] cada um com a sua marca
            cur.execute("SELECT Valor FROM ParametrosAtendimento WHERE Chave = ?", marca)
            if not cur.fetchone():
                _cadastrar_uma_vez(conn, cur, marca, 'Serviços', PASTA_SERVICOS, 'static/atendimento/servicos', [],
                                   [(nome, fotos, texto)], ja_tem, grupo='servicos')
        _tabelas_ok = True
    finally:
        conn.close()


def _comparavel(texto):
    """[PICOLÉS v2] [POTES v2] O texto para saber se continua o mesmo: sem emoji (o banco antigo pode ter trocado por "?"), sem "?" e
    sem espaço. Maiúscula e *negrito* contam: quem mudou isso à mão mudou o texto."""
    t = unicodedata.normalize('NFC', str(texto or ''))
    return ''.join(ch for ch in t if ord(ch) <= 0xFFFF and ch not in '?\ufe0f\u200d' and not ch.isspace())


def _mesma_foto(nome_foto, arquivo_picoles):
    """[PICOLÉS v2] A foto do botão é a mesma (byte a byte) que veio na instalação? (a ordem ou a foto foi mudada à mão?)"""
    import clientes
    try:
        return filecmp.cmp(os.path.join(clientes.PASTA_FOTOS, os.path.basename(str(nome_foto))),
                           os.path.join(PASTA_PICOLES, arquivo_picoles), shallow=False)
    except OSError:
        return False


def _atualizar_picoles_v2(conn, cur):
    """[PICOLÉS v2] Uma vez só, no banco que já tinha os picolés da 1ª versão: o botão Picolés passa a mandar cada foto
    com os seus sabores ([foto] no texto) e o preço de 10 diz "A partir de 10". Só troca o que continua como foi
    cadastrado: texto, item ou fotos mudados à mão (até a ordem das fotos: a 1ª [foto] é a das Frutas) ficam como estão.
    Se der errado, desfaz e tenta de novo ao reiniciar."""
    try:
        # a marca vai PRIMEIRO: API e agendador subindo juntos não fazem duas vezes (a chave não repete)
        cur.execute("INSERT INTO ParametrosAtendimento (Chave, Valor) VALUES ('picoles_v2', ?)", _agora().isoformat())
        feito = []
        velho, novo = PICOLES_V1_ITEM
        cur.execute("SELECT ProdutoID FROM AtendimentoProdutos WHERE Categoria = ? AND Nome = ?", PICOLES_PRECO[0], velho)
        for (pid,) in cur.fetchall():
            cur.execute("UPDATE AtendimentoProdutos SET Nome = ? WHERE ProdutoID = ?", novo, pid)
            feito.append(f'"{velho}" agora é "{novo}"')
        lista = PICOLES_BOTOES[0][1]                      # a ordem das fotos do cadastro: a 1ª [foto] é a das Frutas
        trocou = fotos_mudadas = 0
        for b in _botoes(cur):                            # pelo texto (o nome pode ter mudado: "🍭 Picolés")
            if b['pai_id'] is not None or _comparavel(b['texto']) != _comparavel(PICOLES_V1_TEXTO_PAI):
                continue
            if len(b['fotos']) == len(lista) and all(_mesma_foto(f, a) for f, a in zip(b['fotos'], lista)):
                cur.execute("UPDATE AtendimentoBotoes SET Texto = ? WHERE BotaoID = ?", PICOLES_BOTOES[0][2], b['id'])
                trocou += 1
            else:
                fotos_mudadas += 1
        feito.append("o botão Picolés manda cada foto com os seus sabores" if trocou
                     else "o texto do botão Picolés ficou como está (as fotos dele foram mudadas à mão)" if fotos_mudadas
                     else "o texto do botão Picolés ficou como está (foi mudado à mão)")
        conn.commit()
        logger.info(f"[ATENDIMENTO] Picolés (2ª versão): {'; '.join(feito)}.")
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        try:                                              # o outro processo fez junto: não é erro
            cur.execute("SELECT Valor FROM ParametrosAtendimento WHERE Chave = 'picoles_v2'")
            if cur.fetchone():
                return
        except Exception:
            pass
        logger.warning(f"[ATENDIMENTO] Picolés (2ª versão) não atualizados agora (tenta de novo ao reiniciar): {type(e).__name__}")


def _foto_jpg_ok(caminho, maximo):
    """[PICOLÉS] A foto que veio na instalação é um JPG inteiro? (o wget deixa 0 byte num erro 404, uma página HTML num link
    errado, ou só a metade se a internet cair no meio)"""
    try:
        tamanho = os.path.getsize(caminho)
        if not 0 < tamanho <= maximo:
            return False
        with open(caminho, 'rb') as f:
            inicio = f.read(3)
            f.seek(-2, os.SEEK_END)
            return inicio == b'\xff\xd8\xff' and f.read(2) == b'\xff\xd9'
    except OSError:
        return False


def _cadastrar_picoles(conn, cur):
    """[PICOLÉS] Uma vez só: a tabela (preço + sabores) e o botão Picolés com + Frutas e + Leite, com as fotos do 99Food."""
    tabela = [(PICOLES_PRECO[0], [(n, v, False, True) for n, v in PICOLES_PRECO[1]])] + \
        [(cat, [(n, '0', True, True) for n in nomes]) for cat, nomes in PICOLES_SABORES]
    _cadastrar_uma_vez(conn, cur, 'picoles_v1', 'Picolés', PASTA_PICOLES, 'static/atendimento/picoles', tabela,
                       PICOLES_BOTOES, ('picoles', 'picole'), outras_marcas=('picoles_v2',))   # já é a 2ª versão


def _cadastrar_potes(conn, cur):
    """[POTES] Uma vez só: a tabela (o preço e os sabores de cada linha, os potes de açaí e os acompanhamentos) e o botão
    Potes com + POP, + Clássico, + Super, + Pote de Açaí e + Acompanhamentos, com as fotos dos potes."""
    _cadastrar_uma_vez(conn, cur, 'potes_v1', 'Potes', PASTA_POTES, 'static/atendimento/potes', POTES_TABELA, POTES_BOTOES,
                       ('potes', 'pote', 'potes de sorvete', 'pote de sorvete'), outras_marcas=('potes_v2',))   # já é a 2ª


def _atualizar_potes_v2(conn, cur):
    """[POTES v2] Uma vez só, no banco que já tinha os potes da 1ª versão: + POP, + Clássico, + Super e + Pote de Açaí
    passam a mandar os acompanhamentos também. Acha pelo texto (o nome pode ter mudado) e só troca o que continua como foi
    cadastrado: texto mudado à mão (ou botão apagado) fica como está. Se der errado, desfaz e tenta de novo ao reiniciar."""
    try:
        # a marca vai PRIMEIRO: API e agendador subindo juntos não fazem duas vezes (a chave não repete)
        cur.execute("INSERT INTO ParametrosAtendimento (Chave, Valor) VALUES ('potes_v2', ?)", _agora().isoformat())
        novo = {nome: texto for nome, _, texto in POTES_BOTOES}
        da_v1 = {_comparavel(t): nome for nome, t in POTES_V1_TEXTOS.items()}
        trocados, achados = [], set()
        for b in _botoes(cur):
            nome = da_v1.get(_comparavel(b['texto']))
            if nome is None:
                continue
            cur.execute("UPDATE AtendimentoBotoes SET Texto = ? WHERE BotaoID = ?", novo[nome], b['id'])
            trocados.append(f"+ {b['nome']}")
            achados.add(nome)
        faltam = [f"+ {n}" for n in POTES_V1_TEXTOS if n not in achados]
        conn.commit()
        if not trocados:
            feito = "os botões dos potes ficaram como estão (mudados à mão ou apagados)"
        else:
            feito = f"{', '.join(trocados)} agora {'manda' if len(trocados) == 1 else 'mandam'} os acompanhamentos também"
            if faltam:
                feito += f"; ficou como está (mudado à mão ou apagado): {', '.join(faltam)}"
        logger.info(f"[ATENDIMENTO] Potes (2ª versão): {feito}.")
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        try:                                              # o outro processo fez junto: não é erro
            cur.execute("SELECT Valor FROM ParametrosAtendimento WHERE Chave = 'potes_v2'")
            if cur.fetchone():
                return
        except Exception:
            pass
        logger.warning(f"[ATENDIMENTO] Potes (2ª versão) não atualizados agora (tenta de novo ao reiniciar): {type(e).__name__}")


def _cadastrar_uma_vez(conn, cur, marca, titulo, pasta, nome_pasta, tabela, botoes, ja_tem_botao, outras_marcas=(),
                       grupo='produtos'):
    """[PICOLÉS] [POTES] [SERVIÇOS] Uma vez só (a marca): os itens da tabela e o botão com os de dentro (no grupo), com as
    fotos que vieram na instalação. O que já existe não é repetido (categoria com item / botão ligado com esse nome criado à
    mão) e o log diz o que ficou como estava. Foto faltando ou com defeito: nada é cadastrado (aviso no log) e tenta de novo
    quando reiniciar. Se der errado no meio, desfaz tudo e a Central continua."""
    import clientes
    import shutil
    import uuid
    copiadas = []
    try:
        # botão já feito à mão (e ligado): "Potes", "🍨 Potes", "POTES!"… (sem acento, emoji e sinal) → não cria outro
        existente = next((b['nome'] for b in _botoes(cur, so_ativos=True)
                          if ' '.join(re.sub(r'[^0-9a-z]+', ' ', _chave_cat(b['nome'])).split()) in ja_tem_botao), None)
        criar_botao = existente is None
        arquivos = sorted({a for _, lista, _ in botoes for a in lista}) if criar_botao else []
        ruins = [a for a in arquivos if not _foto_jpg_ok(os.path.join(pasta, a), clientes.MAX_FOTO_BYTES)]
        if ruins:
            logger.warning(f"[ATENDIMENTO] {titulo} ainda não cadastrados: falta a foto (ou veio com defeito) em "
                           f"{nome_pasta}: {', '.join(ruins)}. Baixe de novo e reinicie.")
            return
        # a marca vai PRIMEIRO: se o agendador estiver cadastrando junto, o segundo para aqui (a chave não repete)
        cur.execute("INSERT INTO ParametrosAtendimento (Chave, Valor) VALUES (?, ?)", marca, _agora().isoformat())
        tem = {_chave_cat(p['categoria']) for p in _produtos(cur)}
        cur.execute("SELECT MAX(Ordem) FROM AtendimentoProdutos")
        r = cur.fetchone()
        ordem = int((r[0] if r else 0) or 0) + 1              # depois do que já tem (o Açaí continua em cima)
        novos, puladas, avisos = 0, [], []
        for cat, itens in tabela:
            if _chave_cat(cat) in tem:
                puladas.append(cat)
                continue
            for nome, preco, adic, hoje in itens:
                cur.execute("INSERT INTO AtendimentoProdutos (Categoria, Nome, Preco, Adicional, TemHoje, Ordem) VALUES (?, ?, ?, ?, ?, ?)",
                            cat, nome, Decimal(preco), 1 if adic else 0, 1 if hoje else 0, ordem)
                ordem += 1
                novos += 1
        if criar_botao:
            fotos = {}
            os.makedirs(clientes.PASTA_FOTOS, exist_ok=True)
            for arq in arquivos:
                nome_foto = f"{uuid.uuid4().hex}.jpg"
                copiadas.append(nome_foto)                    # antes de copiar: a cópia que parar no meio também é apagada
                shutil.copyfile(os.path.join(pasta, arq), os.path.join(clientes.PASTA_FOTOS, nome_foto))
                fotos[arq] = nome_foto
            cur.execute("SELECT MAX(Ordem) FROM AtendimentoBotoes")
            r = cur.fetchone()
            pai_id = None
            for k, (nome, lista, texto) in enumerate(botoes):
                fs = [fotos[a] for a in lista]
                foto, todas = (fs[0] if fs else None), (','.join(fs) or None)   # [POTES] + Acompanhamentos: sem foto
                if pai_id is None:                            # o de fora (o cartão): o número dele vai nos de dentro
                    cur.execute("INSERT INTO AtendimentoBotoes (Nome, Grupo, Texto, Foto, Fotos, Ordem, Ativo, PaiID) "
                                "VALUES (?, ?, ?, ?, ?, ?, 1, NULL); SELECT SCOPE_IDENTITY();",
                                nome, grupo, texto, foto, todas, int((r[0] if r else 0) or 0) + 1)
                    cur.nextset()
                    pai_id = int(cur.fetchone()[0])
                else:
                    cur.execute("INSERT INTO AtendimentoBotoes (Nome, Grupo, Texto, Foto, Fotos, Ordem, Ativo, PaiID) "
                                "VALUES (?, ?, ?, ?, ?, ?, 1, ?)", nome, grupo, texto, foto, todas, k - 1, pai_id)
            dentro = ', '.join(f"+ {nome}" for nome, _, _ in botoes[1:])
            avisos.append(f"[ATENDIMENTO] {titulo}: botão {botoes[0][0]}" + (f" ({dentro})" if dentro else '')
                          + (f" criado com {len(fotos)} foto(s)." if fotos else " criado (só o texto)."))
        else:
            avisos.append(f'[ATENDIMENTO] {titulo}: já tinha o botão "{existente}" (feito à mão): ficou como está, não criei outro.')
        if puladas:
            avisos.append(f"[ATENDIMENTO] {titulo}: a tabela já tinha " + ', '.join(f'"{c}"' for c in puladas)
                          + ": ficou como estava (os itens novos dessa categoria não entraram).")
        for m in outras_marcas:
            cur.execute("SELECT Valor FROM ParametrosAtendimento WHERE Chave = ?", m)
            if not cur.fetchone():
                cur.execute("INSERT INTO ParametrosAtendimento (Chave, Valor) VALUES (?, ?)", m, _agora().isoformat())
        conn.commit()
        for a in avisos:                                  # só depois de gravar: o log não diz "criado" se não gravou
            logger.info(a)
        if tabela:                                        # [SERVIÇOS] sem tabela: só o botão
            logger.info(f"[ATENDIMENTO] {titulo}: {novos} item(ns) na tabela de preços.")
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        for nome_foto in copiadas:
            try:
                os.remove(os.path.join(clientes.PASTA_FOTOS, nome_foto))
            except OSError:
                pass
        try:                                              # o outro processo cadastrou junto: não é erro
            cur.execute("SELECT Valor FROM ParametrosAtendimento WHERE Chave = ?", marca)
            if cur.fetchone():
                return
        except Exception:
            pass
        logger.warning(f"[ATENDIMENTO] {titulo} não cadastrados agora (tenta de novo ao reiniciar): {type(e).__name__}"
                       + (f": {e}" if isinstance(e, ErroAtendimento) else ''))


def _param(chave, padrao=None):
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT Valor FROM ParametrosAtendimento WHERE Chave = ?", chave)
        r = cur.fetchone()
        return r[0] if r and r[0] is not None else padrao
    finally:
        conn.close()


def _params_todos():
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT Chave, Valor FROM ParametrosAtendimento")
        return {c: v for c, v in cur.fetchall()}
    finally:
        conn.close()


def _salvar_params(valores):
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        for chave, valor in valores.items():
            cur.execute("DELETE FROM ParametrosAtendimento WHERE Chave = ?", chave)
            cur.execute("INSERT INTO ParametrosAtendimento (Chave, Valor) VALUES (?, ?)", chave, str(valor)[:400])
        conn.commit()
    finally:
        conn.close()


def _salvar_param(chave, valor):
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM ParametrosAtendimento WHERE Chave = ?", chave)
        cur.execute("INSERT INTO ParametrosAtendimento (Chave, Valor) VALUES (?, ?)", chave, str(valor)[:400])
        conn.commit()
    finally:
        conn.close()


# ------------------------------------------------------------------------------
# Ajudantes
# ------------------------------------------------------------------------------
def _agora():
    return datetime.now().replace(microsecond=0)


def _dt(v):
    if v is None or isinstance(v, datetime):
        return v
    try:
        return datetime.fromisoformat(str(v)[:19])
    except ValueError:
        return None


def _quando(v, agora):
    v = _dt(v)
    if not v:
        return ''
    return f"{v:%H:%M}" if v.date() == agora.date() else f"{v:%d/%m %H:%M}"


def _minutos(desde, agora):
    desde = _dt(desde)
    return max(0, int((agora - desde).total_seconds() // 60)) if desde else None


def _primeiro(nome):
    p = str(nome or '').strip().split(' ')[0]
    return p[:1].upper() + p[1:].lower() if p else ''


def _sem_acento(t):
    return ''.join(c for c in unicodedata.normalize('NFD', str(t or '')) if unicodedata.category(c) != 'Mn')


def _chave_cat(t):
    return ' '.join(_sem_acento(t).lower().split())


def _texto_limpo(texto, tamanho):
    linhas = [re.sub(r'[ \t]+', ' ', l).rstrip() for l in str(texto or '').replace('\r\n', '\n').split('\n')]
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(linhas)).strip()[:tamanho]


def _previa(texto):
    return (str(texto or '').strip().split('\n')[0])[:120]


def _id(valor, nome="a conversa"):
    try:
        n = int(valor)
    except (TypeError, ValueError):
        raise ErroAtendimento(f"Escolha {nome} de novo. Atualize a página.")
    if n <= 0:
        raise ErroAtendimento(f"Escolha {nome} de novo. Atualize a página.")
    return n


def _rodar(funcao, *args):
    if SEGUNDO_PLANO:
        threading.Thread(target=funcao, args=args, daemon=True).start()
    else:
        funcao(*args)


# ------------------------------------------------------------------------------
# Quem usa a central: atendentes (PIN próprio) e gestores (o login da Gestão)
# ------------------------------------------------------------------------------
def _perfil_atendente(fid, nome, ver_todas, editar, ver_gestao):
    return {'tipo': 'atendente', 'id': int(fid), 'nome': _primeiro(nome) or f"Atendente {fid}", 'gestor': False,
            'ver_todas': bool(ver_todas), 'editar': bool(editar), 'ver_gestao': bool(ver_gestao)}


def _perfil_gestor(fid, nome):
    return {'tipo': 'gestor', 'id': int(fid), 'nome': _primeiro(nome) or f"Gestor {fid}", 'gestor': True,
            'ver_todas': True, 'editar': True, 'ver_gestao': True}


def usuarios_login():
    """A lista da tela de entrar: os atendentes e os gestores (com o PIN do app de compras)."""
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("""SELECT A.FuncionarioID, F.NomeCompleto FROM AtendimentoAtendentes A
                       JOIN Funcionarios F ON F.FuncionarioID = A.FuncionarioID WHERE A.Ativo = 1""")
        atendentes = [{'chave': f"a{r[0]}", 'nome': _primeiro(r[1]) or f"Atendente {r[0]}", 'completo': r[1] or ''}
                      for r in cur.fetchall()]
        gestores = []
        try:
            cur.execute("""SELECT U.FuncionarioID, F.NomeCompleto FROM CompraUsuariosApp U
                           JOIN Funcionarios F ON F.FuncionarioID = U.FuncionarioID WHERE U.Ativo = 1 AND U.EhGestor = 1""")
            gestores = [{'chave': f"g{r[0]}", 'nome': f"{_primeiro(r[1]) or f'Gestor {r[0]}'} (gestão)", 'completo': r[1] or ''}
                        for r in cur.fetchall()]
        except Exception as e:                    # app de compras ainda sem a tabela: só os atendentes
            logger.warning(f"[ATENDIMENTO] Gestores para o login indisponíveis: {e}")
    finally:
        conn.close()
    atendentes.sort(key=lambda u: u['completo'].lower())
    gestores.sort(key=lambda u: u['completo'].lower())
    return [{'chave': u['chave'], 'nome': u['nome']} for u in atendentes + gestores]


def login(chave, pin, agora=None):
    """'a10' (atendente) ou 'g2' (gestor) + PIN -> o usuário com as permissões. ErroAtendimento se não der."""
    import compras_database as CD
    agora = agora or datetime.now()
    m = re.fullmatch(r'([ag])(\d{1,9})', str(chave or ''))
    if not m:
        raise ErroAtendimento("Escolha o seu nome na lista.")
    fid = int(m.group(2))
    if m.group(1) == 'g':
        try:
            u = CD.verificar_pin(fid, pin)
        except CD.ErroCompras as e:
            raise ErroAtendimento(str(e), 401)
        if not u['gestor']:
            raise ErroAtendimento("Esse nome não é de gestor. Escolha o seu nome de atendente.", 403)
        return _perfil_gestor(fid, u.get('nome_completo') or u['nome'])
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("""SELECT A.PinHash, A.PinSalt, A.Ativo, A.ErrosSeguidos, A.BloqueadoAte, F.NomeCompleto, A.VerTodas,
                              A.EditarBotoes, A.VerGestao
                       FROM AtendimentoAtendentes A JOIN Funcionarios F ON F.FuncionarioID = A.FuncionarioID
                       WHERE A.FuncionarioID = ?""", fid)
        r = cur.fetchone()
        if not r or not r[2]:
            raise ErroAtendimento("Sem acesso à central. Peça para a gestão cadastrar o seu PIN.", 401)
        bloqueado = _dt(r[4])
        if bloqueado and bloqueado > agora:
            minutos = max(1, math.ceil((bloqueado - agora).total_seconds() / 60))
            raise ErroAtendimento(f"Muitas tentativas erradas. Tente de novo em {minutos} min.", 401)
        pin = str(pin or '').strip()
        certo = bool(re.fullmatch(r'\d+', pin)) and hmac.compare_digest(CD._hash_pin(pin, r[1]), r[0])
        if certo:
            cur.execute("UPDATE AtendimentoAtendentes SET ErrosSeguidos = 0, BloqueadoAte = NULL WHERE FuncionarioID = ?", fid)
            conn.commit()
            return _perfil_atendente(fid, r[5], r[6], r[7], r[8])
        erros = int(r[3] or 0) + 1
        if erros >= CD.PIN_MAX_ERROS:
            cur.execute("UPDATE AtendimentoAtendentes SET ErrosSeguidos = 0, BloqueadoAte = ? WHERE FuncionarioID = ?",
                        agora + timedelta(minutes=CD.PIN_BLOQUEIO_MINUTOS), fid)
            conn.commit()
            raise ErroAtendimento(f"PIN errado {CD.PIN_MAX_ERROS} vezes. Acesso bloqueado por {CD.PIN_BLOQUEIO_MINUTOS} minutos.", 401)
        cur.execute("UPDATE AtendimentoAtendentes SET ErrosSeguidos = ? WHERE FuncionarioID = ?", erros, fid)
        conn.commit()
        raise ErroAtendimento(f"PIN errado. Restam {CD.PIN_MAX_ERROS - erros} tentativa(s).", 401)
    finally:
        conn.close()


def usuario_da_sessao(atendente, gestor):
    """
    A cada pedido: o usuário com as permissões de AGORA (o gestor pode ter mudado), ou None se o acesso caiu.
    atendente = session['atendente'], gestor = session['compras_usuario'] (o login da Gestão também vale aqui).
    """
    if atendente:
        garantir_tabelas()
        conn = _conexao()
        try:
            cur = conn.cursor()
            cur.execute("""SELECT A.Ativo, A.VerTodas, A.EditarBotoes, A.VerGestao, F.NomeCompleto
                           FROM AtendimentoAtendentes A JOIN Funcionarios F ON F.FuncionarioID = A.FuncionarioID
                           WHERE A.FuncionarioID = ?""", int(atendente['id']))
            r = cur.fetchone()
        finally:
            conn.close()
        return _perfil_atendente(atendente['id'], r[4], r[1], r[2], r[3]) if r and r[0] else None
    if gestor:
        import compras_database as CD
        atual = CD.usuario_ainda_ativo(gestor['id'])
        if atual and atual['gestor']:
            return _perfil_gestor(gestor['id'], gestor.get('nome'))
    return None


def _visto(usuario, agora):
    """'Com a central aberta': grava no máximo uma vez por minuto."""
    chave = (usuario['tipo'], usuario['id'])
    antes = _vistos.get(chave)
    _vistos[chave] = (time.monotonic(), agora)
    if usuario['tipo'] != 'atendente' or (antes and time.monotonic() - antes[0] < 60):
        return
    try:
        conn = _conexao()
        try:
            cur = conn.cursor()
            cur.execute("UPDATE AtendimentoAtendentes SET VistoEm = ? WHERE FuncionarioID = ?", agora, usuario['id'])
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"[ATENDIMENTO] 'Online' de {usuario['nome']} não gravado: {e}")


def _online(tipo, fid, visto_em, agora):
    v = _vistos.get((tipo, fid))
    if v and (agora - v[1]).total_seconds() <= ONLINE_SEG:
        return True
    v = _dt(visto_em)
    return bool(v and (agora - v).total_seconds() <= ONLINE_SEG)


# ------------------------------------------------------------------------------
# Tabela de preços e botões
# ------------------------------------------------------------------------------
def _produtos(cur, so_hoje=False):
    cur.execute("SELECT ProdutoID, Categoria, Nome, Preco, Adicional, TemHoje, Ordem FROM AtendimentoProdutos")
    linhas = sorted(cur.fetchall(), key=lambda r: (int(r[6] or 0), r[0]))
    return [{'id': r[0], 'categoria': r[1], 'nome': r[2], 'preco': Decimal(str(r[3] or 0)), 'adicional': bool(r[4]),
             'tem_hoje': bool(r[5])} for r in linhas if r[5] or not so_hoje]


def _linha_item(p):
    if p['preco'] <= 0:                                   # [PICOLÉS] sabor (ou item) sem preço: só o nome, nunca "R$ 0,00"
        return f"• {p['nome']}"
    if p['adicional']:
        return f"• {p['nome']}" + (f" (+{R.fmt_reais(p['preco'])})" if p['preco'] > 0 else '')
    return f"• {p['nome']} — {R.fmt_reais(p['preco'])}"


def renderizar(texto, nome_cliente, produtos):
    """{nome} vira o primeiro nome do cliente; [Categoria] vira a lista dos itens dela que tem hoje, com o preço."""
    pn = _primeiro(nome_cliente)
    t = re.sub(r'\{\s*nome\s*\}', pn, str(texto or ''), flags=re.I)
    if not pn:                                          # "Olá, !" -> "Olá!"
        t = re.sub(r'[ \t]+([,!?.])', r'\1', t)
        t = re.sub(r',\s*([!?.])', r'\1', t)
    por_cat = {}
    for p in produtos:
        por_cat.setdefault(_chave_cat(p['categoria']), []).append(p)

    def trocar(m):
        chave = _chave_cat(m.group(1))
        if chave not in por_cat:
            return m.group(0)                           # não é uma categoria: fica como está
        itens = [p for p in por_cat[chave] if p['tem_hoje']]
        return "\n".join(_linha_item(p) for p in itens) if itens else "(nenhum item disponível hoje)"
    return re.sub(r'\[([^\[\]\n]{1,60})\]', trocar, t).strip()


# [FOTO] uma linha só com [foto] (maiúscula ou minúscula, com espaço em volta ou não)
_RE_FOTO = re.compile(r'^[ \t]*\[[ \t]*foto[ \t]*\][ \t\r]*$', re.I | re.M)


def _partes_foto(texto):
    """[FOTO] (texto antes da 1ª [foto], [texto de cada foto]) ou None quando o texto não tem [foto] (vai inteiro)."""
    pedacos = _RE_FOTO.split(str(texto or ''))
    return (pedacos[0], pedacos[1:]) if len(pedacos) > 1 else None


def _envios_botao(b, nome_cliente, produtos):
    """O que o botão manda, na ordem: [(texto, foto)].
    - sem [foto]: 1 foto = a foto com o texto de legenda; 2 ou mais = o texto e depois as fotos sem legenda (álbum);
    - [FOTO] com [foto]: o texto de antes da 1ª [foto] vai sozinho (se tiver); cada [foto] é a próxima foto com o texto
      de baixo como legenda; [foto] a mais que fotos = o texto vai sem foto; foto a mais que [foto] = vai no fim, sem
      legenda."""
    fotos = b['fotos']
    partes = _partes_foto(b['texto'])
    if partes is None:
        texto = renderizar(b['texto'], nome_cliente, produtos)[:MAX_TEXTO_BOTAO]
        if len(fotos) <= 1:
            return [(texto, fotos[0] if fotos else None)]
        return ([(texto, None)] if texto else []) + [('', f) for f in fotos]   # [CARDÁPIO] o texto e depois o álbum
    antes, legendas = partes
    envios = []
    texto = renderizar(antes, nome_cliente, produtos)[:MAX_TEXTO_BOTAO]
    if texto:
        envios.append((texto, None))
    for k, legenda in enumerate(legendas):
        texto = renderizar(legenda, nome_cliente, produtos)[:MAX_TEXTO_BOTAO]
        foto = fotos[k] if k < len(fotos) else None
        if texto or foto:
            envios.append((texto, foto))
    return envios + [('', f) for f in fotos[len(legendas):]]


def _lista_fotos(foto, fotos):
    """[CARDÁPIO] As fotos do botão, na ordem. Botão de antes (só a coluna Foto): a foto dele."""
    lista = [x.strip() for x in str(fotos or '').split(',') if x.strip()]
    return lista or ([foto] if foto else [])


def _botao_json(r):
    fotos = _lista_fotos(r[4], r[8])
    urls = [f"/api/atendimento/foto/{f}" for f in fotos]
    return {'id': r[0], 'nome': r[1], 'grupo': r[2], 'texto': r[3], 'foto': fotos[0] if fotos else '', 'ordem': int(r[5] or 0),
            'ativo': bool(r[6]), 'foto_url': urls[0] if urls else '', 'pai_id': r[7], 'fotos': fotos, 'fotos_url': urls}


def _botoes(cur, so_ativos=False):
    cur.execute("SELECT BotaoID, Nome, Grupo, Texto, Foto, Ordem, Ativo, PaiID, Fotos FROM AtendimentoBotoes")
    linhas = sorted(cur.fetchall(), key=lambda r: ([g for g, _ in GRUPOS].index(r[2]) if r[2] in dict(GRUPOS) else 9,
                                                   int(r[5] or 0), r[0]))
    return [_botao_json(r) for r in linhas if r[6] or not so_ativos]


def _produto_json(p):
    return {'id': p['id'], 'categoria': p['categoria'], 'nome': p['nome'], 'preco': f"{p['preco']:.2f}".replace('.', ','),
            'preco_txt': R.fmt_reais(p['preco']), 'adicional': p['adicional'], 'tem_hoje': p['tem_hoje']}


def _categorias(produtos):
    vistas = []
    for p in produtos:
        if p['categoria'] not in vistas:
            vistas.append(p['categoria'])
    return vistas


def cardapio(usuario):
    """Para a tela 🍧 Botões e preços: a tabela, as categorias (os [marcadores]) e os botões."""
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        produtos, botoes = _produtos(cur), _botoes(cur)
    finally:
        conn.close()
    return {'produtos': [_produto_json(p) for p in produtos], 'categorias': _categorias(produtos), 'botoes': botoes,
            'grupos': [{'chave': g, 'nome': n} for g, n in GRUPOS], 'pode_editar': bool(usuario['editar']),
            'max_fotos': MAX_FOTOS_BOTAO}


def _exigir(usuario, permissao, mensagem):
    if not usuario.get(permissao):
        raise ErroAtendimento(mensagem, 403)


def salvar_produtos(dados, usuario):
    """A tabela inteira de uma vez (a ordem da lista vale). Item sem id = novo; item que sumiu da lista = apagado."""
    _exigir(usuario, 'editar', "Você não pode mudar os preços. Peça para a gestão.")
    itens = dados.get('produtos')
    if not isinstance(itens, list) or len(itens) > 500:
        raise ErroAtendimento("Tabela inválida. Atualize a página.")
    # [PICOLÉS] os itens que a tabela da página mostrava. Página de antes (não manda): pede para atualizar, para não apagar o que entrou
    # depois que ela abriu (ex.: os picolés que a instalação cadastrou)
    vistos = dados.get('vistos')
    if not isinstance(vistos, list) or len(vistos) > 1000:
        raise ErroAtendimento("Esta página é de antes da atualização do sistema. Atualize a página e faça a mudança de novo.", 409)
    vistos = {_id(v, "o item") for v in vistos}
    lidos = []
    for it in itens:
        if not isinstance(it, dict):
            raise ErroAtendimento("Tabela inválida. Atualize a página.")
        nome = ' '.join(str(it.get('nome') or '').split())[:120]
        cat = ' '.join(str(it.get('categoria') or '').split())[:60]
        if not nome:
            raise ErroAtendimento("Tem item sem nome na tabela.")
        if not cat:
            raise ErroAtendimento(f"{nome}: escolha a categoria.")
        if '[' in cat or ']' in cat:
            raise ErroAtendimento(f"{cat}: a categoria não pode ter [ ].")
        try:
            preco = R.para_decimal_br(it.get('preco'), f"o preço de {nome}")
        except ValueError as e:
            raise ErroAtendimento(str(e))
        if preco > MAX_PRECO:
            raise ErroAtendimento(f"{nome}: preço alto demais ({R.fmt_reais(preco)}). Confira o número.")
        pid = it.get('id')
        pid = _id(pid, "o item") if pid not in (None, '') else None
        lidos.append((pid, cat, nome, preco.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP), bool(it.get('adicional')),
                      bool(it.get('tem_hoje', True))))
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        existentes = {p['id'] for p in _produtos(cur)}
        if any(pid and pid not in existentes for pid, *_ in lidos):
            raise ErroAtendimento("A tabela mudou em outro computador. Atualize a página.", 409)
        if existentes - vistos:
            raise ErroAtendimento("Entraram itens novos na tabela (de outro computador ou de uma atualização). "
                                  "Atualize a página e faça a mudança de novo.", 409)
        manter = {pid for pid, *_ in lidos if pid}
        for pid in existentes - manter:
            cur.execute("DELETE FROM AtendimentoProdutos WHERE ProdutoID = ?", pid)
        for ordem, (pid, cat, nome, preco, adic, hoje) in enumerate(lidos):
            if pid:
                cur.execute("UPDATE AtendimentoProdutos SET Categoria = ?, Nome = ?, Preco = ?, Adicional = ?, TemHoje = ?, Ordem = ? "
                            "WHERE ProdutoID = ?", cat, nome, preco, 1 if adic else 0, 1 if hoje else 0, ordem, pid)
            else:
                cur.execute("INSERT INTO AtendimentoProdutos (Categoria, Nome, Preco, Adicional, TemHoje, Ordem) VALUES (?, ?, ?, ?, ?, ?)",
                            cat, nome, preco, 1 if adic else 0, 1 if hoje else 0, ordem)
        conn.commit()
    finally:
        conn.close()
    logger.info(f"[ATENDIMENTO] {usuario['nome']}: tabela de preços salva ({len(lidos)} itens).")
    r = cardapio(usuario)
    r['mensagem'] = f"Tabela salva: {len(lidos)} itens. Os botões já mandam os preços novos."
    return r


def _ler_foto(nome):
    """Nome de uma foto já enviada (📢 Clientes guarda as fotos) ou None."""
    import clientes
    nome = str(nome or '').strip()
    if not nome:
        return None
    try:
        clientes.caminho_foto(nome)
    except clientes.ErroClientes as e:
        raise ErroAtendimento(str(e), e.status)
    return nome


def _fotos_do_botao(dados):
    """[CARDÁPIO] A lista 'fotos' (na ordem); a página de antes mandava só 'foto'. Repetida conta uma vez."""
    fotos = dados.get('fotos')
    if fotos is None:
        fotos = [dados.get('foto')] if dados.get('foto') else []
    if not isinstance(fotos, list) or not all(isinstance(f, str) for f in fotos):
        raise ErroAtendimento("Fotos inválidas. Atualize a página.")
    lista = []
    for f in fotos:
        nome = _ler_foto(f)
        if nome and nome not in lista:
            lista.append(nome)
    if len(lista) > MAX_FOTOS_BOTAO:
        raise ErroAtendimento(f"No máximo {MAX_FOTOS_BOTAO} fotos por botão (este tem {len(lista)}).")
    return lista


def salvar_botao(botao_id, dados, usuario):
    _exigir(usuario, 'editar', "Você não pode mudar os botões. Peça para a gestão.")
    nome = ' '.join(str(dados.get('nome') or '').split())[:30]
    grupo = dados.get('grupo') if dados.get('grupo') in dict(GRUPOS) else None
    texto = _texto_limpo(dados.get('texto'), 1500)
    if not nome:
        raise ErroAtendimento("Escreva o nome do botão.")
    if not grupo:
        raise ErroAtendimento("Escolha o grupo do botão.")
    if not texto:
        raise ErroAtendimento("Escreva o texto da mensagem.")
    fotos = _fotos_do_botao(dados)
    if not fotos and not _RE_FOTO.sub('', texto).strip():     # [FOTO] só "[foto]" e nenhuma foto: o botão não mandaria nada
        raise ErroAtendimento("Escreva o texto da mensagem (só o [foto], sem foto, não manda nada).")
    foto = fotos[0] if fotos else None
    ativo = bool(dados.get('ativo', True))
    pai_id = dados.get('pai_id')
    pai_id = _id(pai_id, "o botão de fora") if pai_id not in (None, '', 0, '0') else None
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        if pai_id:                                  # [CENTRAL v2] fica dentro de outro botão (um nível só)
            todos = _botoes(cur)
            pai = next((x for x in todos if x['id'] == pai_id), None)
            if not pai or pai_id == botao_id:
                raise ErroAtendimento("O botão de fora não existe mais. Atualize a página.", 409)
            if pai['pai_id']:
                raise ErroAtendimento(f"{pai['nome']} já fica dentro de outro botão. Escolha um botão principal.")
            if botao_id and any(x['pai_id'] == botao_id for x in todos):
                raise ErroAtendimento(f"{nome} tem botões dentro dele: ele não pode ficar dentro de outro.")
            grupo = pai['grupo']                    # aparece junto com o de fora
        if botao_id:
            cur.execute("UPDATE AtendimentoBotoes SET Nome = ?, Grupo = ?, Texto = ?, Foto = ?, Fotos = ?, Ativo = ?, PaiID = ? "
                        "WHERE BotaoID = ?", nome, grupo, texto, foto, ','.join(fotos) or None, 1 if ativo else 0, pai_id, botao_id)
            if cur.rowcount != 1:
                raise ErroAtendimento("Botão não encontrado. Atualize a página.", 404)
            cur.execute("UPDATE AtendimentoBotoes SET Grupo = ? WHERE PaiID = ?", grupo, botao_id)   # os de dentro vão junto
        else:
            cur.execute("SELECT MAX(Ordem) FROM AtendimentoBotoes")
            r = cur.fetchone()
            cur.execute("INSERT INTO AtendimentoBotoes (Nome, Grupo, Texto, Foto, Fotos, Ordem, Ativo, PaiID) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        nome, grupo, texto, foto, ','.join(fotos) or None, int((r[0] if r else 0) or 0) + 1, 1 if ativo else 0, pai_id)
        conn.commit()
    finally:
        conn.close()
    logger.info(f"[ATENDIMENTO] {usuario['nome']}: botão {nome} {'alterado' if botao_id else 'criado'}.")
    r = cardapio(usuario)
    r['mensagem'] = f"Botão {nome} salvo."
    return r


def excluir_botao(botao_id, usuario):
    _exigir(usuario, 'editar', "Você não pode mudar os botões. Peça para a gestão.")
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM AtendimentoBotoes WHERE BotaoID = ?", botao_id)
        apagou = cur.rowcount == 1
        if apagou:
            cur.execute("UPDATE AtendimentoBotoes SET PaiID = NULL WHERE PaiID = ?", botao_id)
        conn.commit()
    finally:
        conn.close()
    if not apagou:
        raise ErroAtendimento("Botão não encontrado. Atualize a página.", 404)
    r = cardapio(usuario)
    r['mensagem'] = "Botão apagado."
    return r


def mover_botao(botao_id, dados, usuario):
    """Sobe ou desce o botão dentro do grupo dele."""
    _exigir(usuario, 'editar', "Você não pode mudar os botões. Peça para a gestão.")
    passo = -1 if dados.get('direcao') == 'cima' else 1
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        todos = _botoes(cur)
        b = next((x for x in todos if x['id'] == botao_id), None)
        if not b:
            raise ErroAtendimento("Botão não encontrado. Atualize a página.", 404)
        grupo = [x for x in todos if x['grupo'] == b['grupo'] and x['pai_id'] == b['pai_id']]   # mesmo lugar
        i = grupo.index(b)
        j = i + passo
        if 0 <= j < len(grupo):
            grupo[i], grupo[j] = grupo[j], grupo[i]
            for ordem, x in enumerate(grupo):
                cur.execute("UPDATE AtendimentoBotoes SET Ordem = ? WHERE BotaoID = ?", ordem, x['id'])
            conn.commit()
    finally:
        conn.close()
    return cardapio(usuario)


def previa(dados):
    """Como o cliente recebe o texto do botão (com 'Maria' no lugar do {nome})."""
    garantir_tabelas()
    conn = _conexao()
    try:
        produtos = _produtos(conn.cursor())
    finally:
        conn.close()
    texto, nome = _texto_limpo(dados.get('texto'), 1500), dados.get('nome') or 'Maria'
    r = {'texto': renderizar(texto, nome, produtos)}
    partes = _partes_foto(texto)
    if partes is not None:                          # [FOTO] cada foto com o seu texto (a página monta a prévia na ordem)
        r['antes'] = renderizar(partes[0], nome, produtos)
        r['legendas'] = [renderizar(x, nome, produtos) for x in partes[1]]
    return r


# ------------------------------------------------------------------------------
# Atendentes (só a gestão cadastra)
# ------------------------------------------------------------------------------
def atendentes(usuario, agora=None):
    _exigir(usuario, 'gestor', "Só a gestão cadastra atendentes.")
    agora = agora or _agora()
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("""SELECT A.FuncionarioID, F.NomeCompleto, A.Ativo, A.VerTodas, A.EditarBotoes, A.VerGestao, A.BloqueadoAte,
                              A.VistoEm
                       FROM AtendimentoAtendentes A JOIN Funcionarios F ON F.FuncionarioID = A.FuncionarioID""")
        lista = [{'id': r[0], 'nome': r[1] or f"Funcionário {r[0]}", 'ativo': bool(r[2]), 'ver_todas': bool(r[3]),
                  'editar': bool(r[4]), 'ver_gestao': bool(r[5]),
                  'bloqueado': bool(_dt(r[6]) and _dt(r[6]) > agora), 'online': _online('atendente', r[0], r[7], agora)}
                 for r in cur.fetchall()]
        cur.execute("SELECT FuncionarioID, NomeCompleto FROM Funcionarios")
        ja = {a['id'] for a in lista}
        funcionarios = [{'id': r[0], 'nome': r[1] or f"Funcionário {r[0]}"} for r in cur.fetchall() if r[0] not in ja]
    finally:
        conn.close()
    lista.sort(key=lambda a: a['nome'].lower())
    funcionarios.sort(key=lambda f: f['nome'].lower())
    return {'atendentes': lista, 'funcionarios': funcionarios}


def salvar_atendente(funcionario_id, dados, usuario, novo=False):
    """Cria (novo=True, com PIN) ou muda as permissões; PIN preenchido = troca o PIN (e desbloqueia)."""
    import compras_database as CD
    _exigir(usuario, 'gestor', "Só a gestão cadastra atendentes.")
    pin = str(dados.get('pin') or '').strip()
    if pin or novo:
        try:
            pin = CD.validar_formato_pin(pin)
        except CD.ErroCompras as e:
            raise ErroAtendimento(str(e))
    agora = _agora()
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT NomeCompleto FROM Funcionarios WHERE FuncionarioID = ?", funcionario_id)
        f = cur.fetchone()
        if not f:
            raise ErroAtendimento("Funcionário não encontrado no cadastro. Atualize a página.", 404)
        cur.execute("SELECT 1 FROM AtendimentoAtendentes WHERE FuncionarioID = ?", funcionario_id)
        existe = bool(cur.fetchone())
        if novo and existe:
            raise ErroAtendimento(f"{f[0]} já é atendente.", 409)
        if not novo and not existe:
            raise ErroAtendimento("Atendente não encontrado. Atualize a página.", 404)
        perms = [1 if dados.get(k, padrao) else 0 for k, padrao in
                 (('ativo', True), ('ver_todas', True), ('editar', False), ('ver_gestao', False))]
        if novo:
            salt = secrets.token_hex(16)
            cur.execute("""INSERT INTO AtendimentoAtendentes (FuncionarioID, PinHash, PinSalt, Ativo, VerTodas, EditarBotoes, VerGestao,
                                                              ErrosSeguidos, BloqueadoAte, CriadoEm, AtualizadoEm)
                           VALUES (?, ?, ?, ?, ?, ?, ?, 0, NULL, ?, ?)""",
                        funcionario_id, CD._hash_pin(pin, salt), salt, *perms, agora, agora)
        else:
            cur.execute("UPDATE AtendimentoAtendentes SET Ativo = ?, VerTodas = ?, EditarBotoes = ?, VerGestao = ?, AtualizadoEm = ? "
                        "WHERE FuncionarioID = ?", *perms, agora, funcionario_id)
            if pin:
                salt = secrets.token_hex(16)
                cur.execute("UPDATE AtendimentoAtendentes SET PinHash = ?, PinSalt = ?, ErrosSeguidos = 0, BloqueadoAte = NULL "
                            "WHERE FuncionarioID = ?", CD._hash_pin(pin, salt), salt, funcionario_id)
        conn.commit()
    finally:
        conn.close()
    logger.info(f"[ATENDIMENTO] {usuario['nome']}: atendente {f[0]} {'cadastrado' if novo else 'alterado'}"
                f"{' (PIN novo)' if pin and not novo else ''}.")
    r = atendentes(usuario)
    r['mensagem'] = (f"{_primeiro(f[0])} já pode entrar na central com o PIN." if novo
                     else f"{_primeiro(f[0])}: salvo" + (" (PIN novo)." if pin else "."))
    return r


def excluir_atendente(funcionario_id, usuario):
    _exigir(usuario, 'gestor', "Só a gestão cadastra atendentes.")
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM AtendimentoAtendentes WHERE FuncionarioID = ?", funcionario_id)
        apagou = cur.rowcount == 1
        conn.commit()
    finally:
        conn.close()
    if not apagou:
        raise ErroAtendimento("Atendente não encontrado. Atualize a página.", 404)
    r = atendentes(usuario)
    r['mensagem'] = "Atendente removido: não entra mais na central (as mensagens dele continuam no histórico)."
    return r


# ------------------------------------------------------------------------------
# Mensagens que chegam (webhook do número dos clientes)
# ------------------------------------------------------------------------------
def _midia(p, tipo):
    """O link da foto/áudio/vídeo/arquivo que a Z-API guarda (só https), ou o mapa da localização."""
    if tipo == 'local':
        loc = p.get('location') if isinstance(p.get('location'), dict) else {}
        try:
            return f"https://www.google.com/maps?q={float(loc.get('latitude')):.6f},{float(loc.get('longitude')):.6f}"
        except (TypeError, ValueError):
            return None
    chaves = {'foto': ('image', ('imageUrl', 'url')), 'video': ('video', ('videoUrl', 'url')),
              'audio': ('audio', ('audioUrl', 'url')), 'documento': ('document', ('documentUrl', 'url')),
              'figurinha': ('sticker', ('stickerUrl', 'url'))}
    if tipo not in chaves:
        return None
    obj = p.get(chaves[tipo][0]) if isinstance(p.get(chaves[tipo][0]), dict) else {}
    for k in chaves[tipo][1]:
        u = str(obj.get(k) or '').strip()
        if re.fullmatch(r'https://[^\s"<>\'`]+', u) and len(u) <= 600:
            return u
    return None


def _texto_recebido(p, texto, tipo):
    if tipo == 'local':
        loc = p.get('location') if isinstance(p.get('location'), dict) else {}
        end = ' '.join(str(loc.get('address') or loc.get('name') or '').split())
        return f"📍 localização{': ' + end if end else ''}"
    if tipo == 'documento':
        doc = p.get('document') if isinstance(p.get('document'), dict) else {}
        nome = ' '.join(str(doc.get('fileName') or '').split())
        if nome and nome not in texto:
            return f"{texto} ({nome})"
    return texto


# ------------------------------------------------------------------------------
# [AGRADECEU] "Obrigada!", "Valeu 🙏", "Muito obrigado pelo atendimento ❤️" depois de a loja já ter respondido: a
# conversa continua como estava (sem bolinha vermelha, sem ⏱, sem aviso no grupo). Na dúvida, NÃO é agradecimento
# (a conversa espera como antes): qualquer palavra fora da lista, "?", número, "sim"/"não"/"ok" sozinhos...
# ------------------------------------------------------------------------------
def _enxuto(palavra):
    return re.sub(r'(.)\1+', r'\1', palavra)       # "obrigadaaa" / "valeuuu" / "vlww" -> uma letra só


def _conjunto(texto):
    return {_enxuto(p) for p in texto.split()}


_OBRIGADO = _conjunto(
    "obrigado obrigada obrigadao obrigadona obrigadinho obrigadinha obrigadu obrigados obrigadas obg obgd obgda obgdo "
    "obgado obgada brigado brigada brigadao brigadu valeu vlw vlu valew agradeco agradecemos agradecido agradecida "
    "agradecidos agradecidas grato grata gratos gratas gratidao thanks thank thx tks gracias")
# Valem em qualquer lugar, mas só numa frase que tem um obrigado ("Ok, obrigada" fecha a conversa; "Ok" sozinho pode
# ser o cliente confirmando o pedido). Nada de produto, quantidade, horário ou "sim"/"não" aqui: "Mais um açaí,
# obrigada" e "Entrega, obrigada" são pedido, não agradecimento.
_SOLTAS = _conjunto(
    "ok okay blz beleza certo certinho amei adorei amo perfeito perfeita otimo otima excelente maravilha maravilhoso "
    "maravilhosa show top lindo linda lindos lindas delicia delicioso deliciosa bom boa muito muita muitos muitas "
    "muitissimo muitissima mto mt mta demais sempre k rs rsrs haha hehe moca moco querida querido amiga amigo flor "
    "equipe pessoal gente galera viu ai deus te abencoe abencoa chegou chegaram recebi recebido recebida tambem tb tbm "
    "sucesso tchau bjs bj beijo beijos abraco abracos abs")
_SOLTAS_SEM_OBRIGADO = _conjunto("amei adorei amo deus te abencoe abencoa muito demais")    # "Amei ❤️", "Deus abençoe 🙏"
_PELO = _conjunto("pelo pela pelos pelas por")
# o assunto do obrigado só vale logo depois de pelo/pela/por: "Obrigada pela entrega" sim; "Entrega, obrigada" não
_ASSUNTO = _conjunto(
    "entrega sorvete sorvetes acai presente mensagem lembranca parabens cupom brinde atendimento atencao carinho "
    "gentileza ajuda paciencia tudo")
_DEPOIS_DO_E = _OBRIGADO | _PELO | _conjunto(
    "boa bom ate tchau deus bjs bj beijo beijos abraco abracos abs sucesso tenha tenham muito muita")
_BEM = _conjunto("certo certinho otimo perfeito bem")
_VOCE = ('voce', 'vc', 'vcs', 'voces')
_ANTES_DE_VOCE = ('amo', 'abencoe', 'abencoa')                         # "Amo vocês ❤️", "Deus abençoe vocês 🙏"
_RISADA = _conjunto("k rs rsrs haha hehe")
# palavra -> vale só neste lugar (anterior, a de antes dela, seguinte, a de depois dela)
_NO_LUGAR = {
    'dia': lambda a, a2, s, s2: a in ('bom', 'boa'),                     # "bom dia" (e não "que dia")
    'tarde': lambda a, a2, s, s2: a == 'boa',                          # "boa tarde" (e não "entrega à tarde")
    'noite': lambda a, a2, s, s2: a == 'boa',
    'semana': lambda a, a2, s, s2: a == 'boa',
    'um': lambda a, a2, s, s2: s in ('bom', 'otimo', 'excelente', 'beijo', 'abraco', 'cheiro'),
    'uma': lambda a, a2, s, s2: s in ('boa', 'otima', 'excelente') or (a == 'mais' and s == 'vez'),
    'cheiro': lambda a, a2, s, s2: a == 'um',
    'mais': lambda a, a2, s, s2: a == 'ate' or (s == 'uma' and s2 == 'vez'),        # "até mais", "mais uma vez"
    'vez': lambda a, a2, s, s2: a == 'uma' and a2 == 'mais',
    'ate': lambda a, a2, s, s2: s in ('mais', 'logo', 'amanha', 'breve'),
    'logo': lambda a, a2, s, s2: a == 'ate',
    'amanha': lambda a, a2, s, s2: a == 'ate',
    'breve': lambda a, a2, s, s2: a == 'ate',
    'ta': lambda a, a2, s, s2: s in ('bom', 'otimo', 'certo', 'perfeito') or a == 'entao',   # "tá bom", "então tá"
    'entao': lambda a, a2, s, s2: s == 'ta' or s in _OBRIGADO,
    'ja': lambda a, a2, s, s2: s in ('chegou', 'chegaram', 'recebi', 'recebido', 'recebida'),
    'mesmo': lambda a, a2, s, s2: a in _OBRIGADO,                         # "obrigada mesmo" (e não "o mesmo de sempre")
    'de': lambda a, a2, s, s2: s == 'coracao',                            # "obrigada de coração"
    'coracao': lambda a, a2, s, s2: a == 'de',
    'e': lambda a, a2, s, s2: s in _DEPOIS_DO_E or (a in _ASSUNTO and s in _ASSUNTO),   # "e boa noite" (não "e o cupom")
    'tenha': lambda a, a2, s, s2: s in ('um', 'uma', 'bom', 'boa', 'otimo', 'otima', 'excelente'),
    'tenham': lambda a, a2, s, s2: s in ('um', 'uma', 'bom', 'boa', 'otimo', 'otima', 'excelente'),
    'you': lambda a, a2, s, s2: a == 'thank',
    # "Chegou tudo certinho", "Deu tudo certo", "Tudo ótimo" (e "por tudo"); não "tudo de morango"
    'tudo': lambda a, a2, s, s2: a in _PELO or a in ('chegou', 'recebi', 'veio', 'deu') or s in _BEM,
    'veio': lambda a, a2, s, s2: s == 'tudo',
    'deu': lambda a, a2, s, s2: s == 'tudo',
    'bem': lambda a, a2, s, s2: a == 'tudo',
    'que': lambda a, a2, s, s2: a == '' and s == 'bom',                   # "Que bom, obrigada"
    **{x: (lambda a, a2, s, s2: a == '' and s in _OBRIGADO) for x in ('ah', 'opa', 'oba', 'eba')},   # "Opa, valeu"
    'feliz': lambda a, a2, s, s2: s in ('natal', 'ano', 'pascoa'),      # "Obrigada, feliz Natal"
    'natal': lambda a, a2, s, s2: a == 'feliz',
    'pascoa': lambda a, a2, s, s2: a == 'feliz',
    'ano': lambda a, a2, s, s2: a == 'feliz' and s == 'novo',
    'novo': lambda a, a2, s, s2: a == 'ano',
    'boas': lambda a, a2, s, s2: s == 'festas',
    'festas': lambda a, a2, s, s2: a == 'boas',
    **{v: (lambda a, a2, s, s2: a in _OBRIGADO or a in _ANTES_DE_VOCE) for v in _VOCE},
    **{p: (lambda a, a2, s, s2: s in _ASSUNTO) for p in ('pelo', 'pela', 'pelos', 'pelas')},
    'por': lambda a, a2, s, s2: s == 'tudo',                              # "por tudo" (e não "por entrega")
}
_EMOJI_CARINHO = set("🙏❤♥💖💕💗💓💞💝💘❣💜💙💚🧡💛🤍🤎😍🥰😘😙😚😊☺🤗😁😀😃😄😉🙂👏🙌🫶✨🌹🌷🌸💐😋🤩🎄")
_EMOJI_JOIA = '👍'                                  # sozinho conta (o dono pediu); 👌 ✌ 🤝 só junto de um obrigado
_EMOJI_SO_COM_OBRIGADO = set("👌✌🤝")
_ENFEITE = set("\ufe0f\ufe0e\u200d.,!;:~-_*()…\"'´`^")
MAX_AGRADECEU = 160


def _emoji_enfeite(ch):
    return ch in _ENFEITE or ch.isspace() or 0x1F3FB <= ord(ch) <= 0x1F3FF          # tom de pele do 👍🏽


def _so_agradeceu(texto, tipo):
    """True: a mensagem do cliente é só um agradecimento (ou uma reação ❤️ 🙏 👍 a uma mensagem da loja).
    Na dúvida, False: a conversa espera resposta como antes."""
    t = str(texto or '').strip()
    if tipo == 'reacao':                            # "reagiu ❤️"; "reagiu" sozinho = tirou a reação
        resto = t[len('reagiu'):] if t.startswith('reagiu') else t
        return all(ch in _EMOJI_CARINHO or ch == _EMOJI_JOIA or _emoji_enfeite(ch) for ch in resto)
    if tipo != 'texto' or not t or len(t) > MAX_AGRADECEU or '?' in t:
        return False
    palavras, emojis, so_com_obrigado, atual = [], 0, 0, []
    for ch in _sem_acento(t).lower() + ' ':
        if ch.isalpha():
            atual.append(ch)
            continue
        if atual:
            palavras.append(_enxuto(''.join(atual)))
            atual = []
        if ch in _EMOJI_CARINHO or ch == _EMOJI_JOIA:
            emojis += 1
        elif ch in _EMOJI_SO_COM_OBRIGADO:
            so_com_obrigado += 1
        elif not _emoji_enfeite(ch):
            return False                            # número, 😂, 😡, @, /...: na dúvida, espera resposta
    if len(palavras) > 15:
        return False
    obrigado = any(p in _OBRIGADO for p in palavras)
    if not obrigado and (not emojis or so_com_obrigado):
        return False
    if any(p in _RISADA for p in palavras) and any(p in _ASSUNTO for p in palavras):
        return False                                # "Obrigada pela entrega kkkk" depois de um atraso: ironia
    soltas = _SOLTAS if obrigado else _SOLTAS_SEM_OBRIGADO
    for i, w in enumerate(palavras):
        a, a2 = (palavras[i - 1] if i else ''), (palavras[i - 2] if i > 1 else '')
        s, s2 = (palavras[i + 1] if i + 1 < len(palavras) else ''), (palavras[i + 2] if i + 2 < len(palavras) else '')
        if w in _OBRIGADO:
            continue
        if not obrigado and w not in _SOLTAS_SEM_OBRIGADO and not (w in _VOCE and a in _ANTES_DE_VOCE):
            return False                            # sem um obrigado: só "Amei ❤️", "Deus abençoe 🙏"... ("Então tá 👍" não)
        if w in _NO_LUGAR:
            if not _NO_LUGAR[w](a, a2, s, s2):
                return False
        elif w in _ASSUNTO:
            if not (a in _PELO or (a == 'e' and a2 in _ASSUNTO)):
                return False
        elif w not in soltas:
            return False
    return True


_URL = re.compile(r'https?://\S+|www\.\S+', re.I)
# pergunta sem "?" (no celular quase ninguém põe): "Oi Ana, posso fechar o pedido", "Vai ser entrega ou retirada".
# Em qualquer lugar da frase: se pegar demais, a conversa só espera, como antes.
_JEITO_DE_PERGUNTA = re.compile(r'\b(posso|podemos|pode(?! deixar)|quer|qual|quais|prefere|confirma|vai ser|vai querer|'
                                r'me (manda|mande|passa|passe|envia|envie|fala|diz))\b')
GRUPOS_PERGUNTA = ('produtos', 'servicos', 'entrega')   # "Escolha o tamanho", "Me conta a data", "Me mande o endereço"…


def _loja_perguntou(cur, cid):
    """[AGRADECEU] Alguma fala da loja desde a última mensagem do cliente pede resposta? Então o "Ok, obrigada" /
    "👍" é resposta (confirmação de pedido), não agradecimento: espera, como antes. Conta: "?" (fora de link), jeito de
    pergunta sem "?", áudio/vídeo (não dá para ler) e os botões de produtos, de serviços e de entrega/pagamento. Não conta a 🕐
    resposta automática do horário ("Quer pedir agora?"): ela só sai quando o cliente já esperava."""
    cur.execute("SELECT TOP 15 m.De, m.Texto, m.Tipo, m.PorNome, b.Grupo FROM AtendimentoMensagens m "
                "LEFT JOIN AtendimentoBotoes b ON b.BotaoID = m.BotaoID WHERE m.ConversaID = ? ORDER BY m.MensagemID DESC", cid)
    for de, texto, tipo, por_nome, grupo in cur.fetchall():
        if de == DE_CLIENTE:
            return False
        if de != DE_LOJA or por_nome == POR_HORARIO:
            continue
        t = _sem_acento(_URL.sub(' ', str(texto or ''))).lower()
        if '?' in t or _JEITO_DE_PERGUNTA.search(t) or tipo in ('audio', 'video') or grupo in GRUPOS_PERGUNTA:
            return True
    return False


def _campanha_perguntou(cur, tel, agora):
    """[AGRADECEU] Número que ainda não tem conversa: a campanha / o parabéns que ele recebeu nos últimos 3 dias tinha
    pergunta ("Quer que a gente separe um pra você?")? Então o "👍" é pedido: espera. Na dúvida (erro), espera."""
    try:
        cur.execute("SELECT C.Texto FROM CampanhaEnvios E JOIN CampanhasClientes C ON C.CampanhaID = E.CampanhaID "
                    "WHERE E.Telefone = ? AND E.Status = 'enviado' AND E.EnviadoEm >= ?", tel, agora - timedelta(days=3))
        return any('?' in t or _JEITO_DE_PERGUNTA.search(t)
                   for t in (_sem_acento(_URL.sub(' ', str(r[0] or ''))).lower() for r in cur.fetchall()))
    except Exception as e:
        logger.warning(f"[ATENDIMENTO] Campanhas indisponíveis para conferir o agradecimento: {e}")
        return True


def do_webhook(p, acao=None):
    """Chamado pelo clientes.processar_webhook (o segredo já foi conferido). Nunca atrapalha o 📢 Clientes."""
    try:
        if _do_webhook(p if isinstance(p, dict) else {}, acao) == PROCURAR_LID:
            _rodar(_procurar_lid, dict(p))
    except Exception as e:
        logger.error(f"[ATENDIMENTO] Mensagem do webhook não entrou na central: {e}", exc_info=True)
        # [DEPURAÇÃO CENTRAL] antes ficava só no log: a gestão via a central vazia sem saber por quê
        try:
            _salvar_params({'erro_em': _agora().isoformat(), 'erro_txt': str(e)[:300]})
        except Exception as e2:
            logger.error(f"[ATENDIMENTO] Nem o erro foi gravado: {e2}")
        if isinstance(p, dict) and p.get('fromMe'):
            _anotar_celular(f"não entrou: erro ao gravar ({str(e)[:120]})", p)


def _telefone(p):
    """O WhatsApp do cliente; [DEPURAÇÃO CENTRAL] número oculto pelo WhatsApp ('...@lid') também vale (antes a mensagem sumia)."""
    import clientes
    fone = str(p.get('phone') or '').strip()
    if '@' not in fone:                     # [CELULAR] '5544...@lid' é código, não número (antes virava um telefone falso)
        try:
            return clientes.normalizar_telefone(fone)
        except clientes.ErroClientes:
            pass
    for v in (fone, p.get('chatLid')):
        v = str(v or '').strip()
        if _LID.fullmatch(v):
            return v
    return None


_LID = re.compile(r'\d{6,20}@lid')


def _lid_do_chat(p, tel):
    """[CELULAR] O código @lid da conversa (o WhatsApp usa no lugar do número). Na mensagem que a LOJA mandou,
    só o chatLid é do cliente (o senderLid é o da própria loja)."""
    for v in ((tel, p.get('chatLid')) if p.get('fromMe') else (tel, p.get('chatLid'), p.get('senderLid'))):
        v = str(v or '').strip()
        if _LID.fullmatch(v):
            return v
    return None


def _achar_conversa(cur, tel, p):
    """[CELULAR] A conversa da mensagem que a loja mandou pelo celular: o número igual; senão o mesmo celular com
    ou sem o 9 (o WhatsApp manda dos dois jeitos); senão pelo código @lid. (ConversaID, Status, EsperandoDesde, Nome, Telefone)"""
    cols = "ConversaID, Status, EsperandoDesde, Nome, Telefone"
    cur.execute(f"SELECT {cols} FROM AtendimentoConversas WHERE Telefone = ?", tel)
    c = cur.fetchone()
    if not c and '@lid' not in tel and len(tel) >= 12:
        cur.execute(f"SELECT {cols} FROM AtendimentoConversas WHERE Telefone LIKE ?", tel[:4] + '%' + tel[-8:])
        achadas = [x for x in cur.fetchall() if '@lid' not in x[4] and x[4][:4] == tel[:4] and x[4][-8:] == tel[-8:]]
        c = achadas[0] if len(achadas) == 1 else None
    lid = _lid_do_chat(p, tel)
    if not c and lid:
        cur.execute(f"SELECT TOP 1 {cols} FROM AtendimentoConversas WHERE Lid = ? ORDER BY UltimaEm DESC", lid)
        c = cur.fetchone()
    return c


def _do_sistema(cur, tel, mid, texto, agora):
    """[CELULAR] A cópia marcada 'fromApi' é de algo que o sistema mandou? (campanha ou resposta automática do 📢 Clientes)
    O que não for reconhecido é tratado como mandado pelo celular: antes TUDO com 'fromApi' era jogado fora."""
    import clientes
    if texto in (_texto_limpo(clientes.TEXTO_SAIU, MAX_TEXTO_BOTAO), _texto_limpo(clientes.TEXTO_VOLTOU, MAX_TEXTO_BOTAO)):
        return True
    cur.execute("SELECT 1 FROM AtendimentoMensagens WHERE PorNome IN (?, ?) AND Texto = ? AND CriadaEm >= ?",   # [AGENDA] [HORÁRIO]
                *AUTOMATICAS_LOJA, texto, agora - timedelta(minutes=10))
    if cur.fetchone():
        return True
    try:
        cur.execute("SELECT 1 FROM CampanhaEnvios WHERE MensagemID = ? OR (Telefone = ? AND EnviadoEm >= ?)",
                    mid or '-', tel, agora - timedelta(minutes=10))
        return bool(cur.fetchone())
    except Exception as e:
        logger.warning(f"[ATENDIMENTO] Campanhas indisponíveis para conferir a cópia: {e}")
        return False


def _fim_tel(tel):
    t = str(tel or '')
    return f"código @lid …{t.split('@')[0][-4:]} (sem o número)" if '@lid' in t else f"…{t[-4:]}"


PROCURAR_LID, LID_DE_NOVO = 'procurar_lid', 'lid_de_novo'


def _guardar_lid(cur, cid, lid):
    cur.execute("UPDATE AtendimentoConversas SET Lid = ? WHERE ConversaID = ? AND (Lid IS NULL OR Lid <> ?)", lid, cid, lid)


def _lid_por_telefone(tel):
    """[CELULAR] O código @lid deste WhatsApp, perguntando à Z-API (o 'phone-exists' devolve o 'lid'). None se não deu."""
    import clientes
    ok, r = clientes._zapi('GET', f"phone-exists/{tel}", timeout=8)
    lid = str((r.get('lid') if ok and isinstance(r, dict) else '') or '').strip()
    if re.fullmatch(r'\d{6,20}', lid):
        lid += '@lid'
    return lid if _LID.fullmatch(lid) else None


def completar_lids(limite=10, agora=None):
    """[CELULAR] Conversas (últimos 30 dias) que ainda não sabem o próprio @lid: pergunta à Z-API, no máximo uma vez
    por dia cada uma. Devolve quantas aprenderam."""
    agora = agora or _agora()
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT TOP {int(limite)} ConversaID, Telefone FROM AtendimentoConversas WHERE Lid IS NULL "
                    "AND Telefone NOT LIKE ? AND UltimaEm >= ? AND (LidConferidoEm IS NULL OR LidConferidoEm < ?) "
                    "ORDER BY UltimaEm DESC", '%@lid', agora - timedelta(days=30), agora - timedelta(days=1))
        lista = cur.fetchall()
    finally:
        conn.close()
    aprendeu = 0
    for cid, tel in lista:
        lid = _lid_por_telefone(tel)
        conn = _conexao()
        try:
            conn.cursor().execute("UPDATE AtendimentoConversas SET Lid = COALESCE(?, Lid), LidConferidoEm = ? WHERE ConversaID = ?",
                                  lid, agora, cid)
            conn.commit()
        finally:
            conn.close()
        aprendeu += bool(lid)
    return aprendeu


def _procurar_lid(p):
    """[CELULAR] A resposta do celular veio só com o @lid e nenhuma conversa conhece esse código: pergunta à Z-API o
    @lid das conversas que ainda não têm e tenta de novo (uma vez). Em segundo plano: o webhook responde na hora."""
    try:
        n = completar_lids()
        logger.info(f"[ATENDIMENTO] @lid de {n} conversa(s) aprendido(s) para achar a resposta do celular.")
    except Exception as e:
        logger.error(f"[ATENDIMENTO] Não deu para perguntar o @lid das conversas: {e}")
    do_webhook(p, LID_DE_NOVO)


def _conferir_lid(cid, tel):
    """[CELULAR] Conversa nova sem o @lid na mensagem do cliente: pergunta à Z-API (para casar a resposta do celular)."""
    try:
        lid = _lid_por_telefone(tel)
        conn = _conexao()
        try:
            conn.cursor().execute("UPDATE AtendimentoConversas SET Lid = COALESCE(?, Lid), LidConferidoEm = ? WHERE ConversaID = ?",
                                  lid, _agora(), cid)
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"[ATENDIMENTO] @lid da conversa {cid} não conferido: {e}")


def _anotar_celular(resultado, p):
    """[CELULAR] O que aconteceu com a última mensagem que a loja mandou pelo celular (a gestão vê no 📡; vai no log)."""
    p = p if isinstance(p, dict) else {}
    logger.info(f"[ATENDIMENTO] Mandada pelo celular: {resultado} (fromApi={bool(p.get('fromApi'))}, "
                f"phone={'@lid' if '@lid' in str(p.get('phone') or '') else 'número'}, chatLid={'sim' if p.get('chatLid') else 'não'})")
    try:
        _salvar_params({'celular_em': _agora().isoformat(), 'celular_res': str(resultado)[:200]})
    except Exception as e:
        logger.error(f"[ATENDIMENTO] Diagnóstico do celular não gravado: {e}")


def _tel_txt(tel):
    import clientes
    return "número oculto pelo WhatsApp" if '@lid' in str(tel or '') else clientes.fmt_telefone(tel)


def anotar_webhook(p, motivo, agora=None):
    """[DEPURAÇÃO CENTRAL] O que chegou da Z-API por último: a central mostra para a gestão (diagnóstico)."""
    agora = agora or _agora()
    p = p if isinstance(p, dict) else {}
    valores = {'webhook_em': agora.isoformat(), 'webhook_motivo': str(motivo or '')[:40]}
    if motivo == 'outra_instancia':
        valores.update(outra_instancia_em=agora.isoformat(), outra_instancia_fim=str(p.get('instanceId') or '')[-4:])
    elif (p.get('type') in (None, 'ReceivedCallback') and not p.get('fromMe') and not p.get('isGroup')
          and not (p.get('ids') and p.get('status'))):
        valores['webhook_msg_em'] = agora.isoformat()
    _salvar_params(valores)


def diagnostico(agora=None):
    """Para a gestão: chegou mensagem? de qual instância? deu erro ao gravar?"""
    agora = agora or _agora()
    p = _params_todos()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT MAX(CriadaEm) FROM AtendimentoMensagens WHERE De = ?", DE_CLIENTE)
        r = cur.fetchone()
    finally:
        conn.close()
    # [CENTRAL v2] vale também a mensagem de cliente que já está na central (chegou antes desta versão, ou o aviso
    # da Z-API veio diferente): antes a tela dizia "nenhuma mensagem chegou" com as conversas ali na lista
    datas = [x for x in (_dt(p.get('webhook_msg_em')), _dt(p.get('central_ok_em')), _dt(r[0] if r else None)) if x]
    msg_em, ult_em = (max(datas) if datas else None), _dt(p.get('webhook_em'))
    erro_em, ok_em, outra_em = _dt(p.get('erro_em')), _dt(p.get('central_ok_em')), _dt(p.get('outra_instancia_em'))
    d = {'nunca': not msg_em, 'so_status': bool(ult_em and not msg_em), 'msg': _quando(msg_em, agora) if msg_em else ''}
    if erro_em and (not ok_em or erro_em > ok_em) and agora - erro_em < timedelta(days=1):
        d['erro'], d['erro_em'] = p.get('erro_txt') or '?', _quando(erro_em, agora)
    if outra_em and (not msg_em or outra_em >= msg_em) and agora - outra_em < timedelta(days=1):
        d['outra_instancia'] = p.get('outra_instancia_fim') or '?'
    cel_em = _dt(p.get('celular_em'))                # [CELULAR] a última mandada pelo celular: entrou? por que não?
    d['celular'] = {'quando': _quando(cel_em, agora), 'res': p.get('celular_res') or ''} if cel_em else None
    return d


def _do_webhook(p, acao):
    if p.get('type') == 'MessageStatusCallback' or (p.get('ids') and p.get('status') and 'text' not in p):
        return _status_entrega(p)
    if p.get('isGroup') or p.get('isNewsletter') or p.get('broadcast') or p.get('isStatusReply'):
        return
    if p.get('type') and p.get('type') != 'ReceivedCallback':
        return
    if acao == 'repetida':
        return
    import clientes
    texto, tipo = clientes._conteudo(p)
    if not tipo:
        return
    tel = _telefone(p)
    if not tel:
        if p.get('fromMe'):
            _anotar_celular("não entrou: a Z-API não mandou o número do cliente", p)
        return
    texto = _texto_limpo(_texto_recebido(p, texto, tipo), MAX_TEXTO_BOTAO)
    midia = _midia(p, tipo)
    mid = str(p.get('messageId') or '')[:80] or None
    agora = _agora()
    garantir_tabelas()
    cfg_horario = None if p.get('fromMe') or acao in AUTOMATICAS else horario()     # [HORÁRIO]
    resposta_horario = claude_cid = None
    with _trava:
        conn = _conexao()
        try:
            cur = conn.cursor()
            if mid:
                cur.execute("SELECT ConversaID FROM AtendimentoMensagens WHERE ZapiID = ?", mid)
                ja = cur.fetchone()
                if ja:                              # já está (a mesma mensagem duas vezes, ou foi a central que mandou)
                    lid = _lid_do_chat(p, tel) if p.get('fromMe') else None
                    if lid:                         # [CELULAR] a cópia do que a central mandou ensina o @lid da conversa
                        _guardar_lid(cur, ja[0], lid)
                        conn.commit()
                    return
            if p.get('fromMe'):
                # Mandada pelo celular: entra numa conversa que já existe. Nunca cria conversa nova (senão cada
                # mensagem das campanhas viraria uma conversa). [CELULAR] Antes, tudo o que vinha marcado 'fromApi'
                # era jogado fora e a conversa só era achada pelo número exato: as respostas do celular sumiam.
                # Agora só fica de fora o que é do próprio sistema (a cópia da central, campanha, resposta automática).
                c = _achar_conversa(cur, tel, p)
                if not c:
                    if p.get('fromApi') and _do_sistema(cur, tel, mid, texto, agora):
                        return
                    if _lid_do_chat(p, tel) and acao != LID_DE_NOVO:
                        return PROCURAR_LID         # só o @lid: pergunta à Z-API de quem é e tenta de novo (fora da trava)
                    _anotar_celular(f"não entrou: nenhuma conversa na central com {_fim_tel(tel)}"
                                    + (" (a Z-API não disse de qual conversa é esse código)" if acao == LID_DE_NOVO else ''), p)
                    return
                img = p.get('image') if isinstance(p.get('image'), dict) else {}
                legenda = _texto_limpo(img.get('caption'), MAX_TEXTO_BOTAO) if img else ''
                ecos = [e for e in ([texto, legenda] if img else [texto]) if e]
                # [CARDÁPIO] A cópia pode chegar antes de a central gravar o número dela (ZapiID), ou ser do 2º pedaço
                # (texto maior que a legenda vai depois da foto e o número guardado é o da foto). Texto igual: vale nos
                # 2 min do clique, ou se está na fila / saiu há pouco (o "Mandar de novo" tem a hora antiga do clique).
                # Foto SEM legenda não tem texto para comparar: só a que está na Z-API agora (ou a marcada 'fromApi'
                # no minuto do envio); senão uma foto mandada do celular durante ou logo depois do cardápio sumiria.
                saindo, fila = _no_ar()
                partes, args = [], []
                if ecos:
                    partes.append(f"(Texto IN ({','.join('?' * len(ecos))}) AND (CriadaEm >= ? OR ZapiID = ?"
                                  + (f" OR MensagemID IN ({','.join('?' * len(fila))})" if fila else '') + "))")
                    args += [*ecos, agora - timedelta(minutes=2), mid, *fila]
                if img and not legenda:
                    partes.append("(Foto IS NOT NULL AND (ZapiID = ?"
                                  + (f" OR MensagemID IN ({','.join('?' * len(saindo))})" if saindo else '') + "))")
                    args += [mid, *saindo]
                    if p.get('fromApi'):
                        partes.append("(Foto IS NOT NULL AND Texto = '' AND CriadaEm >= ?)")
                        args.append(agora - timedelta(minutes=2))
                if partes:
                    cur.execute("SELECT 1 FROM AtendimentoMensagens WHERE ConversaID = ? AND De = ? AND (PorID IS NOT NULL OR PorNome IN (?, ?)) "
                                f"AND ({' OR '.join(partes)})", c[0], DE_LOJA, *AUTOMATICAS_LOJA, *args)
                    if cur.fetchone():
                        return                      # a cópia do que a central (ou a 📅 agenda / 🕐 horário) acabou de mandar
                sistema = bool(p.get('fromApi')) and _do_sistema(cur, tel, mid, texto, agora)
                cur.execute("INSERT INTO AtendimentoMensagens (ConversaID, De, Tipo, Texto, MidiaUrl, PorNome, ZapiID, Status, CriadaEm) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", c[0], DE_LOJA, tipo, texto, midia,
                            'Automática' if sistema else 'Pelo celular', mid, M_ENVIADA, agora)
                if sistema:                         # campanha / resposta automática: não é alguém respondendo
                    cur.execute("UPDATE AtendimentoConversas SET UltimaEm = ?, UltimaPrevia = ? WHERE ConversaID = ?",
                                agora, _previa(texto), c[0])
                else:                               # alguém respondeu pelo celular: o cliente não está mais esperando
                    # [AGRADECEU] e quem respondeu pelo celular leu as mensagens: sem bolinha vermelha (se ninguém da
                    # central está com a conversa; antes a bolinha do "Celular" ficava para sempre). A cópia marcada
                    # 'fromApi' que o _do_sistema não reconheceu (campanha que ainda não foi anotada, resposta da
                    # reserva) NÃO zera: aí a bolinha é o único sinal de que o cliente ainda espera.
                    cur.execute("UPDATE AtendimentoConversas SET UltimaEm = ?, UltimaPrevia = ?, EsperandoDesde = NULL, "
                                "AvisadoEm = NULL, NaoLidas = CASE WHEN AtendenteID IS NULL AND ? = 0 THEN 0 ELSE NaoLidas END "
                                "WHERE ConversaID = ?", agora, _previa(texto), 1 if p.get('fromApi') else 0, c[0])
                    cur.execute("UPDATE AtendimentoConversas SET Status = ?, AtendenteNome = ? WHERE ConversaID = ? AND Status = ?",
                                ST_ATENDENDO, 'Celular', c[0], ST_ESPERANDO)
                conn.commit()
                if not sistema:
                    _anotar_celular(f"entrou na conversa de {c[3] or _tel_txt(c[4])}", p)
                return
            cur.execute("SELECT ConversaID, Status, EsperandoDesde, Nome, AtendenteID FROM AtendimentoConversas WHERE Telefone = ?", tel)
            c = cur.fetchone()
            cli = clientes._achar_cliente(cur, tel) if '@lid' not in tel else None
            perfil = clientes._limpo(p.get('senderName') or p.get('chatName'), 150) or None
            nome = (cli[1] if cli else None) or (c[3] if c else None) or perfil    # o cadastro vale; senão, o 1º nome visto
            auto = acao in AUTOMATICAS
            # [AGRADECEU] só agradeceu (ou reagiu) e ninguém devia resposta a ele: a conversa fica como estava. Se ele
            # ainda espera resposta de antes, continua esperando (o "obrigada" não apaga a pergunta). Conversa nova
            # (respondeu a uma campanha / ao parabéns do aniversário) já entra encerrada: não há o que responder.
            # A loja acabou de perguntar algo ("Entrega ou retirada?", "Posso confirmar?"): é resposta, espera.
            agradeceu = (not auto and (not c or not c[2]) and _so_agradeceu(texto, tipo)
                         and not (_loja_perguntou(cur, c[0]) if c else _campanha_perguntou(cur, tel, agora)))
            previa = _previa(f"👍 agradeceu: {texto}" if agradeceu and tipo == 'texto' else texto)
            if not c:
                cur.execute("INSERT INTO AtendimentoConversas (Telefone, Nome, ClienteID, Status, EsperandoDesde, NaoLidas, UltimaEm, "
                            "UltimaPrevia, CriadaEm) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?); SELECT SCOPE_IDENTITY();",
                            tel, nome, cli[0] if cli else None, ST_ENCERRADA if auto or agradeceu else ST_ESPERANDO,
                            None if auto or agradeceu else agora, 0 if agradeceu else 1, agora, previa, agora)
                cur.nextset()
                cid = int(cur.fetchone()[0])
            else:
                cid, st, desde = c[0], c[1], c[2]
                if agradeceu:
                    cur.execute("UPDATE AtendimentoConversas SET UltimaEm = ?, UltimaPrevia = ?, Nome = ?, ClienteID = ? "
                                "WHERE ConversaID = ?", agora, previa, nome, cli[0] if cli else None, cid)
                # voltou a falar depois de encerrada (ou depois da resposta pelo celular, que ninguém da central
                # assumiu): espera alguém de novo
                elif not auto and (st == ST_ENCERRADA or (st == ST_ATENDENDO and c[4] is None)):
                    cur.execute("UPDATE AtendimentoConversas SET Status = ?, AtendenteID = NULL, AtendenteNome = NULL, EsperandoDesde = ?, "
                                "AvisadoEm = NULL, EncerradaEm = NULL, NaoLidas = NaoLidas + 1, UltimaEm = ?, UltimaPrevia = ?, "
                                "Nome = ?, ClienteID = ? WHERE ConversaID = ?",
                                ST_ESPERANDO, agora, agora, previa, nome, cli[0] if cli else None, cid)
                else:
                    cur.execute("UPDATE AtendimentoConversas SET EsperandoDesde = ?, NaoLidas = NaoLidas + 1, UltimaEm = ?, "
                                "UltimaPrevia = ?, Nome = ?, ClienteID = ? WHERE ConversaID = ?",
                                desde if (auto or desde) else agora, agora, previa, nome, cli[0] if cli else None, cid)
                    if not auto:                    # [LIMPEZA] a limpeza das 3h encerrou no meio: volta a esperar
                        cur.execute("UPDATE AtendimentoConversas SET Status = ?, AtendenteID = NULL, AtendenteNome = NULL, "
                                    "EncerradaEm = NULL WHERE ConversaID = ? AND Status = ? AND EsperandoDesde IS NOT NULL",
                                    ST_ESPERANDO, cid, ST_ENCERRADA)
            cur.execute("INSERT INTO AtendimentoMensagens (ConversaID, De, Tipo, Texto, MidiaUrl, ZapiID, Status, CriadaEm) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", cid, DE_CLIENTE, tipo, texto, midia, mid,
                        M_AGRADECEU if agradeceu else None, agora)
            lid = _lid_do_chat(p, tel)               # [CELULAR] para achar a conversa quando a resposta vier com o @lid
            conferir_lid = False
            if lid:
                _guardar_lid(cur, cid, lid)
            elif '@lid' not in tel:                 # a mensagem não trouxe o @lid: pergunta à Z-API (depois de gravar)
                cur.execute("SELECT 1 FROM AtendimentoConversas WHERE ConversaID = ? AND Lid IS NULL "
                            "AND (LidConferidoEm IS NULL OR LidConferidoEm < ?)", cid, agora - timedelta(days=1))
                conferir_lid = bool(cur.fetchone())
            if auto:
                cur.execute("INSERT INTO AtendimentoMensagens (ConversaID, De, Tipo, Texto, CriadaEm) VALUES (?, ?, 'texto', ?, ?)",
                            cid, DE_SISTEMA, AUTOMATICAS[acao], agora)
            elif cfg_horario and cfg_horario['ligado'] and not agradeceu:   # [HORÁRIO] fora do horário: avisa o horário e o link do delivery
                th = _texto_horario(cur, cid, cfg_horario, nome, agora)
                if th:
                    cur.execute("INSERT INTO AtendimentoMensagens (ConversaID, De, Tipo, Texto, PorNome, Status, CriadaEm) "
                                "VALUES (?, ?, 'texto', ?, ?, ?, ?); SELECT SCOPE_IDENTITY();",
                                cid, DE_LOJA, th, POR_HORARIO, M_ENVIANDO, agora)
                    cur.nextset()
                    resposta_horario = (int(cur.fetchone()[0]), th)
            conn.commit()
            claude_cid = None if auto or agradeceu else cid      # [CLAUDE] o cliente espera resposta: sugestão
            cur.execute("DELETE FROM ParametrosAtendimento WHERE Chave = 'central_ok_em'")
            cur.execute("INSERT INTO ParametrosAtendimento (Chave, Valor) VALUES ('central_ok_em', ?)", agora.isoformat())
            conn.commit()
            if conferir_lid:
                _rodar(_conferir_lid, cid, tel)
        finally:
            conn.close()
    if resposta_horario:
        logger.info(f"[ATENDIMENTO] 🕐 Resposta automática do horário para {_fim_tel(tel)}.")
        _rodar(_mandar, resposta_horario[0], tel, resposta_horario[1], None)
    if claude_cid:
        _avisar_claude(claude_cid)


def _avisar_claude(cid):
    """[CLAUDE] O cliente escreveu: se o 🤖 Claude estiver ligado, ele prepara uma SUGESTÃO (uns segundos depois).
    Nunca manda nada para o cliente e nunca atrapalha a mensagem que acabou de entrar."""
    try:
        import atendimento_ia
        atendimento_ia.cliente_escreveu(cid)
    except Exception as e:
        logger.warning(f"[ATENDIMENTO] 🤖 Claude: sugestão não agendada para a conversa {cid}: {type(e).__name__}")


def _status_entrega(p):
    """✔️✔️: a Z-API avisa quando a mensagem foi entregue e lida."""
    st = str(p.get('status') or '').upper()
    novo = {'RECEIVED': M_ENTREGUE, 'READ': M_LIDA, 'PLAYED': M_LIDA}.get(st)
    ids = p.get('ids') if isinstance(p.get('ids'), list) else ([p.get('messageId')] if p.get('messageId') else [])
    ids = [str(i)[:80] for i in ids if i][:50]
    if not novo or not ids:
        return
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        antes = (M_ENVIADA,) if novo == M_ENTREGUE else (M_ENVIADA, M_ENTREGUE)
        for i in ids:
            cur.execute(f"UPDATE AtendimentoMensagens SET Status = ? WHERE ZapiID = ? AND Status IN ({','.join('?' * len(antes))})",
                        novo, i, *antes)
        lid = _lid_do_chat({'fromMe': True, 'chatLid': p.get('chatLid')}, str(p.get('phone') or '').strip())
        if lid:                                     # [CELULAR] o aviso de entregue/lida também ensina o @lid da conversa
            cur.execute(f"SELECT ConversaID FROM AtendimentoMensagens WHERE De = ? AND ZapiID IN ({','.join('?' * len(ids))})",
                        DE_LOJA, *ids)
            r = cur.fetchone()
            if r:
                _guardar_lid(cur, r[0], lid)
        conn.commit()
    finally:
        conn.close()


# ------------------------------------------------------------------------------
# A lista de conversas e uma conversa
# ------------------------------------------------------------------------------
_COLS_CONV = ("ConversaID, Telefone, Nome, ClienteID, Status, AtendenteID, AtendenteNome, EsperandoDesde, NaoLidas, UltimaEm, "
              "UltimaPrevia, CriadaEm, EncerradaEm")


def _conv(r):
    return {'id': r[0], 'telefone': r[1], 'nome': r[2], 'cliente_id': r[3], 'status': r[4], 'atendente_id': r[5],
            'atendente': r[6] or '', 'esperando_desde': _dt(r[7]), 'nao_lidas': int(r[8] or 0), 'ultima': _dt(r[9]),
            'previa': r[10] or '', 'criada': _dt(r[11]), 'encerrada': _dt(r[12])}


def _conversa(cur, cid):
    cur.execute(f"SELECT {_COLS_CONV} FROM AtendimentoConversas WHERE ConversaID = ?", cid)
    r = cur.fetchone()
    if not r:
        raise ErroAtendimento("Conversa não encontrada. Atualize a página.", 404)
    return _conv(r)


def _pode_ver(c, usuario):
    return usuario['ver_todas'] or c['status'] == ST_ESPERANDO or c['atendente_id'] == usuario['id']


def _conv_json(c, usuario, agora):
    import clientes
    return {'id': c['id'], 'nome': c['nome'] or _tel_txt(c['telefone']), 'telefone': _tel_txt(c['telefone']),
            'status': c['status'], 'atendente': c['atendente'], 'minha': c['atendente_id'] == usuario['id'],
            'aguardando_min': _minutos(c['esperando_desde'], agora) if c['status'] != ST_ENCERRADA else None,
            'nao_lidas': c['nao_lidas'], 'hora': _quando(c['ultima'], agora), 'previa': c['previa'],
            'oculto': '@lid' in str(c['telefone'] or ''),
            'cadastrado': bool(c['cliente_id'])}


def painel(usuario, busca='', agora=None):
    """A coluna da esquerda: esperando (o mais antigo primeiro), em atendimento e encerradas (mais novas primeiro)."""
    agora = agora or _agora()
    garantir_tabelas()
    _visto(usuario, agora)
    busca = ' '.join(str(busca or '').split())[:60]
    conn = _conexao()
    try:
        cur = conn.cursor()
        if busca:
            digitos = re.sub(r'\D', '', busca)
            if len(digitos) >= 4:
                cur.execute(f"SELECT {_COLS_CONV} FROM AtendimentoConversas WHERE Telefone LIKE ?", f"%{digitos}%")
            else:
                cur.execute(f"SELECT {_COLS_CONV} FROM AtendimentoConversas")
        else:
            cur.execute(f"SELECT {_COLS_CONV} FROM AtendimentoConversas WHERE Status <> ? OR UltimaEm >= ?",
                        ST_ENCERRADA, agora - timedelta(days=DIAS_ENCERRADAS))
        lista = [_conv(r) for r in cur.fetchall()]
        cur.execute("""SELECT A.FuncionarioID, F.NomeCompleto, A.VistoEm FROM AtendimentoAtendentes A
                       JOIN Funcionarios F ON F.FuncionarioID = A.FuncionarioID WHERE A.Ativo = 1""")
        equipe = [{'chave': f"a{r[0]}", 'nome': _primeiro(r[1]), 'online': _online('atendente', r[0], r[2], agora)}
                  for r in cur.fetchall()]
    finally:
        conn.close()
    if busca and not re.sub(r'\D', '', busca)[3:]:
        alvo = _sem_acento(busca).lower()
        lista = [c for c in lista if alvo in _sem_acento(c['nome'] or '').lower()]
    lista = [c for c in lista if _pode_ver(c, usuario)]
    ordem = {ST_ESPERANDO: 0, ST_ATENDENDO: 1, ST_ENCERRADA: 2}
    lista.sort(key=lambda c: (ordem.get(c['status'], 3),
                              (c['esperando_desde'] or agora).timestamp() if c['status'] == ST_ESPERANDO
                              else -(c['ultima'] or c['criada'] or agora).timestamp()))
    conversas = [_conv_json(c, usuario, agora) for c in lista[:MAX_CONVERSAS]]
    claude = _claude('resumo_painel', usuario)           # [CLAUDE] o chip do topo e o selo "🤖 sugestão pronta"
    prontas = set(claude['prontas']) if claude else set()
    for c in conversas:
        c['claude'] = c['id'] in prontas
    return {'conversas': conversas,
            'esperando': sum(1 for c in lista if c['status'] == ST_ESPERANDO),
            'aguardando': sum(1 for c in lista if c['status'] != ST_ENCERRADA and c['esperando_desde']),
            'minhas': sum(1 for c in lista if c['status'] == ST_ATENDENDO and c['atendente_id'] == usuario['id']),
            'equipe': [e for e in equipe if e['chave'] != f"a{usuario['id']}" or usuario['tipo'] != 'atendente'],
            'eu': usuario, 'hora': f"{agora:%H:%M}", 'diagnostico': diagnostico(agora) if usuario['gestor'] else None,
            'claude': {'chip': claude['chip'], 'alerta': claude['alerta']} if claude and claude['chip'] else None}


_claude_avisado = {}              # [CLAUDE] {função: monotonic}: o mesmo problema vai para o log no máximo a cada 10 min


def _claude(funcao, *args):
    """[CLAUDE] O 🤖 Claude com problema (biblioteca, tabela, banco) nunca derruba a Central: fica sem o cartão."""
    try:
        import atendimento_ia
        return getattr(atendimento_ia, funcao)(*args)
    except Exception as e:
        if time.monotonic() - _claude_avisado.get(funcao, -1e9) > 600:
            _claude_avisado[funcao] = time.monotonic()
            motivo = re.sub(r'sk-ant-[A-Za-z0-9_\-]+', 'sk-ant-***', str(e))[:120]
            logger.warning(f"[ATENDIMENTO] 🤖 Claude ({funcao}) indisponível: {type(e).__name__}: {motivo}")
        return None


def _msg_json(r, agora):
    mid, de, tipo, texto, midia, foto, por, status, erro, criada, botao = r
    return {'id': mid, 'de': de, 'tipo': tipo, 'texto': texto or '', 'midia': midia or '',
            'foto': f"/api/atendimento/foto/{foto}" if foto else '', 'por': por or '', 'status': status or '',
            'erro': erro or '', 'hora': _quando(criada, agora),
            # [CARDÁPIO] de qual botão veio e há quantos minutos (o 💡 não oferece o cardápio que acabou de ir)
            'botao_id': botao, 'min': max(0, int((agora - criada).total_seconds() // 60)) if criada else None}


def _cliente_info(cur, cid):
    if not cid:
        return {'cadastrado': False}
    try:
        cur.execute("SELECT Nome, AniversarioDia, AniversarioMes, Aceite, SaiuEm FROM Clientes WHERE ClienteID = ?", cid)
        r = cur.fetchone()
        if not r:
            return {'cadastrado': False}
        cur.execute("SELECT Etiqueta FROM ClienteEtiquetas WHERE ClienteID = ?", cid)
        etiquetas = sorted(x[0] for x in cur.fetchall())
    except Exception as e:
        logger.warning(f"[ATENDIMENTO] Cadastro do cliente {cid} indisponível: {e}")
        return {'cadastrado': False}
    return {'cadastrado': True, 'nome': r[0] or '', 'aniversario': f"{int(r[1]):02d}/{int(r[2]):02d}" if r[1] and r[2] else '',
            'recebe_ofertas': bool(r[3]) and not r[4], 'etiquetas': etiquetas}


def conversa(cid, usuario, abrir=False, agora=None):
    """
    Uma conversa com as últimas mensagens. abrir=True (o atendente clicou nela): se estava esperando, ele assume;
    as não lidas zeram para quem está atendendo. A página pergunta de novo a cada poucos segundos (abrir=False).
    """
    agora = agora or _agora()
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        c = _conversa(cur, cid)
        if not _pode_ver(c, usuario):
            raise ErroAtendimento(f"Esta conversa está com {c['atendente'] or 'outro atendente'}.", 403)
        if _soltar_presas(cur, cid, agora):
            conn.commit()                       # transação curta: não segura as linhas enquanto lê a conversa
        if abrir and c['status'] == ST_ESPERANDO and usuario['tipo'] == 'atendente':
            cur.execute("UPDATE AtendimentoConversas SET Status = ?, AtendenteID = ?, AtendenteNome = ? WHERE ConversaID = ? AND Status = ?",
                        ST_ATENDENDO, usuario['id'], usuario['nome'], cid, ST_ESPERANDO)
            if cur.rowcount == 1:
                cur.execute("INSERT INTO AtendimentoMensagens (ConversaID, De, Tipo, Texto, PorID, PorNome, CriadaEm) "
                            "VALUES (?, ?, 'texto', ?, ?, ?, ?)", cid, DE_SISTEMA, f"{usuario['nome']} assumiu a conversa.",
                            usuario['id'], usuario['nome'], agora)
                c.update(status=ST_ATENDENDO, atendente_id=usuario['id'], atendente=usuario['nome'])
        # [AGRADECEU] também a do "Celular" (e a encerrada): ninguém da central vai assumir, quem abriu já leu
        if c['nao_lidas'] and (c['atendente_id'] == usuario['id'] or (c['status'] != ST_ESPERANDO and (
                c['atendente_id'] is None or c['status'] == ST_ENCERRADA))):
            cur.execute("UPDATE AtendimentoConversas SET NaoLidas = 0 WHERE ConversaID = ?", cid)
            c['nao_lidas'] = 0
        cur.execute(f"SELECT TOP {MAX_MENSAGENS} MensagemID, De, Tipo, Texto, MidiaUrl, Foto, PorNome, Status, Erro, CriadaEm, BotaoID "
                    "FROM AtendimentoMensagens WHERE ConversaID = ? ORDER BY MensagemID DESC", cid)
        mensagens = [_msg_json(r, agora) for r in reversed(cur.fetchall())]
        import clientes
        cli = clientes._achar_cliente(cur, c['telefone']) if '@lid' not in c['telefone'] else None
        if cli and cli[0] != c['cliente_id']:          # cadastrou depois (QR do balcão): a conversa passa a saber
            cur.execute("UPDATE AtendimentoConversas SET ClienteID = ?, Nome = ? WHERE ConversaID = ?", cli[0], cli[1], cid)
            c.update(cliente_id=cli[0], nome=cli[1])
        info = _cliente_info(cur, c['cliente_id'])
        conn.commit()
    finally:
        conn.close()
    de_outro = c['status'] == ST_ATENDENDO and c['atendente_id'] != usuario['id']
    return {'conversa': _conv_json(c, usuario, agora), 'mensagens': mensagens, 'cliente': info, 'de_outro': de_outro,
            'claude': _claude('cartao', c, mensagens, usuario, de_outro)}      # [CLAUDE] o cartão da sugestão


# ------------------------------------------------------------------------------
# Mandar (texto, foto ou botão) e ações da conversa
# ------------------------------------------------------------------------------
def _mandar(msg_id, telefone, texto, foto):
    import clientes
    with _trava_travas:
        _saindo.add(msg_id)
    try:
        try:
            ok, r = clientes.enviar_para(telefone, texto, foto)
        except clientes.ErroClientes as e:
            ok, r = False, str(e)
        except Exception as e:
            ok, r = False, f"erro no envio ({e})"
        for tentativa in range(3):              # [CARDÁPIO] o banco engasgou: tenta de novo (senão a que FOI parece que não foi)
            try:
                conn = _conexao()
                try:
                    cur = conn.cursor()
                    if ok:
                        cur.execute("UPDATE AtendimentoMensagens SET Status = ?, ZapiID = ?, Erro = NULL WHERE MensagemID = ?",
                                    M_ENVIADA, (str(r or '')[:80] or None), msg_id)
                    else:
                        cur.execute("UPDATE AtendimentoMensagens SET Status = ?, Erro = ? WHERE MensagemID = ?",
                                    M_FALHOU, clientes._sem_segredo(r)[:200], msg_id)
                    conn.commit()
                finally:
                    conn.close()
                break
            except Exception as e:
                if tentativa < 2:
                    time.sleep(1)
                    continue
                logger.error(f"[ATENDIMENTO] Situação da mensagem {msg_id} não gravada: {e}", exc_info=True)
                if ok:                          # foi, mas o banco não sabe: fica 🕓 (sem o "Mandar de novo", que duplicaria)
                    _reservar([msg_id])         # e o eco dela (sem o número gravado) ainda é reconhecido por uns minutos
                    with _trava_travas:
                        _sem_registro[msg_id] = time.monotonic()
    finally:
        with _trava_travas:
            _saindo.discard(msg_id)
    if not ok:
        logger.error(f"[ATENDIMENTO] Mensagem {msg_id} não foi: {clientes._sem_segredo(r)}")
    return ok


def _trava_do(telefone):
    with _trava_travas:
        return _travas_envio.setdefault(telefone, threading.Lock())


def _mandar_lista(telefone, lista):
    """[CARDÁPIO] [(msg_id, texto, foto), ...] uma depois da outra, na ordem, e nada do mesmo cliente no meio (o que
    o atendente mandar em seguida espera a vez). Se uma não vai, as seguintes não saem: ficam '⚠️ não foi' (senão o
    cliente recebe o cardápio faltando página ou fora de ordem)."""
    try:
        with _trava_do(telefone):
            for k, (msg_id, texto, foto) in enumerate(lista):
                if _mandar(msg_id, telefone, texto, foto):
                    continue
                resto = [m for m, _, _ in lista[k + 1:]]
                if resto:
                    try:
                        conn = _conexao()
                        try:
                            cur = conn.cursor()
                            cur.execute(f"UPDATE AtendimentoMensagens SET Status = ?, Erro = ? WHERE MensagemID IN ({','.join('?' * len(resto))})",
                                        M_FALHOU, ERRO_PAROU, *resto)
                            conn.commit()
                        finally:
                            conn.close()
                    except Exception as e:
                        logger.error(f"[ATENDIMENTO] Mensagens {resto} não marcadas como não enviadas: {e}", exc_info=True)
                return
    finally:
        _liberar([m for m, _, _ in lista])


def _reservar(ids):
    """[CARDÁPIO] Na fila de envio (antes de gravar 'enviando'): o eco da Z-API e o _soltar_presas sabem que está saindo."""
    with _trava_travas:
        for m in ids:
            _em_voo[m] = _em_voo.get(m, 0) + 1


def _liberar(ids):
    agora = time.monotonic()
    with _trava_travas:
        for m in ids:
            if _em_voo.get(m, 0) > 1:
                _em_voo[m] -= 1
            else:
                _em_voo.pop(m, None)
                _recentes[m] = agora
        for m in [m for m, t in _recentes.items() if agora - t > RECENTE_SEG]:
            del _recentes[m]


def _no_ar():
    """[CARDÁPIO] Para reconhecer o eco: (as que estão na Z-API agora, as da fila + as que saíram há pouco)."""
    agora = time.monotonic()
    with _trava_travas:
        for m in [m for m, t in _sem_registro.items() if agora - t > RECENTE_SEG]:
            del _sem_registro[m]
        saindo = _saindo | set(_sem_registro)
        fila = set(_em_voo) | {m for m, t in _recentes.items() if agora - t <= RECENTE_SEG}
    return sorted(saindo)[-200:], sorted(fila)[-500:]


def _despachar(telefone, lista):
    if not SEGUNDO_PLANO:
        _mandar_lista(telefone, lista)
        return
    try:
        threading.Thread(target=_mandar_lista, args=(telefone, lista), daemon=True).start()
    except Exception:                               # nem começou: tira da fila
        _liberar([m for m, _, _ in lista])
        raise


def _soltar_presas(cur, cid, agora):
    """[CARDÁPIO] A fila de envio fica na memória: se o sistema reinicia no meio (atualização), o resto ficaria 🕓 para
    sempre, sem o 'Mandar de novo'. Vira '⚠️ não foi'. Só o que alguém mandou pela central (a 📅 agenda tem o seu
    próprio jeito), que não está na fila e tem mais de 2 minutos. Confere a fila de novo depois de marcar: um
    "Mandar de novo" que entrou nesse meio (a hora do clique é antiga) volta para 🕓 antes de gravar."""
    cur.execute("SELECT MensagemID FROM AtendimentoMensagens WHERE ConversaID = ? AND De = ? AND Status = ? "
                "AND ZapiID IS NULL AND PorID IS NOT NULL AND CriadaEm < ?", cid, DE_LOJA, M_ENVIANDO, agora - timedelta(minutes=2))
    candidatas = [int(r[0]) for r in cur.fetchall()]
    with _trava_travas:
        presas = [m for m in candidatas if m not in _em_voo][:500]
    if not presas:
        return False
    cur.execute(f"UPDATE AtendimentoMensagens SET Status = ?, Erro = ? WHERE MensagemID IN ({','.join('?' * len(presas))}) "
                "AND Status = ? AND ZapiID IS NULL", M_FALHOU, ERRO_REINICIOU, *presas, M_ENVIANDO)
    with _trava_travas:
        voltam = [m for m in presas if m in _em_voo]
    if voltam:
        cur.execute(f"UPDATE AtendimentoMensagens SET Status = ?, Erro = NULL WHERE MensagemID IN ({','.join('?' * len(voltam))}) "
                    "AND Status = ? AND Erro = ?", M_ENVIANDO, *voltam, M_FALHOU, ERRO_REINICIOU)
    return True


# ------------------------------------------------------------------------------
# [AGENDA] Confirmação, lembrete e pós-venda da agenda (mandados pelo agenda_whatsapp.py)
# ------------------------------------------------------------------------------
def agenda_antes(telefone, texto, nome=None, agora=None):
    """
    Antes de mandar: a mensagem entra na conversa do cliente como "📅 Agenda" (sem conversa, cria uma já encerrada:
    ninguém fica esperando). Assim a cópia que a Z-API devolve não vira "respondida pelo celular" e, quando o cliente
    responder, quem atender já vê o que foi mandado. Devolve o MensagemID.
    """
    import clientes
    agora = agora or _agora()
    texto = _texto_limpo(texto, MAX_TEXTO_BOTAO)
    garantir_tabelas()
    with _trava:
        conn = _conexao()
        try:
            cur = conn.cursor()
            cur.execute("SELECT ConversaID FROM AtendimentoConversas WHERE Telefone = ?", telefone)
            c = cur.fetchone()
            if c:
                cid = int(c[0])
                cur.execute("UPDATE AtendimentoConversas SET UltimaEm = ?, UltimaPrevia = ? WHERE ConversaID = ?",
                            agora, _previa(texto), cid)
            else:
                cli = clientes._achar_cliente(cur, telefone)
                nome = (cli[1] if cli else None) or clientes._limpo(nome, 150) or None
                cur.execute("INSERT INTO AtendimentoConversas (Telefone, Nome, ClienteID, Status, NaoLidas, UltimaEm, UltimaPrevia, "
                            "CriadaEm, EncerradaEm) VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?); SELECT SCOPE_IDENTITY();",
                            telefone, nome, cli[0] if cli else None, ST_ENCERRADA, agora, _previa(texto), agora, agora)
                cur.nextset()
                cid = int(cur.fetchone()[0])
            cur.execute("INSERT INTO AtendimentoMensagens (ConversaID, De, Tipo, Texto, PorNome, Status, CriadaEm) "
                        "VALUES (?, ?, 'texto', ?, ?, ?, ?); SELECT SCOPE_IDENTITY();",
                        cid, DE_LOJA, texto, POR_AGENDA, M_ENVIANDO, agora)
            cur.nextset()
            msg_id = int(cur.fetchone()[0])
            conn.commit()
            return msg_id
        finally:
            conn.close()


def agenda_depois(msg_id, ok, zapi_id=None):
    """Depois de mandar: guarda o número da mensagem (para o ✔️✔️ entregue/lida). Se não foi, tira a mensagem (e a
    conversa criada só para ela): o robô da agenda tenta de novo mais tarde."""
    with _trava:
        conn = _conexao()
        try:
            cur = conn.cursor()
            if ok:
                cur.execute("UPDATE AtendimentoMensagens SET Status = ?, ZapiID = ? WHERE MensagemID = ?",
                            M_ENVIADA, str(zapi_id or '')[:80] or None, int(msg_id))
            else:
                cur.execute("SELECT ConversaID FROM AtendimentoMensagens WHERE MensagemID = ?", int(msg_id))
                c = cur.fetchone()
                cur.execute("DELETE FROM AtendimentoMensagens WHERE MensagemID = ?", int(msg_id))
                if c:
                    cur.execute("DELETE FROM AtendimentoConversas WHERE ConversaID = ? AND NOT EXISTS "
                                "(SELECT 1 FROM AtendimentoMensagens WHERE ConversaID = ?)", c[0], c[0])
            conn.commit()
        finally:
            conn.close()


def _exigir_numero():
    import clientes
    if not clientes.configurado():
        raise ErroAtendimento("O número dos clientes (Z-API) não está configurado: Gestão › 📢 Clientes › ⚙️ Ajustes.", 409)


def enviar(cid, dados, usuario, agora=None):
    """Manda pelo número dos clientes. Quem manda assume a conversa (e para de contar o tempo de espera)."""
    agora = agora or _agora()
    _exigir_numero()
    garantir_tabelas()
    botao_id = dados.get('botao_id')
    botao_id = _id(botao_id, "o botão") if botao_id not in (None, '', 0) else None
    lista = []                                      # [(MensagemID, texto, foto)] na ordem em que saem
    conn = _conexao()
    try:
        cur = conn.cursor()
        c = _conversa(cur, cid)
        if not _pode_ver(c, usuario):
            raise ErroAtendimento(f"Esta conversa está com {c['atendente'] or 'outro atendente'}.", 403)
        if botao_id:
            b = next((x for x in _botoes(cur) if x['id'] == botao_id), None)
            if not b or not b['ativo']:
                raise ErroAtendimento("Esse botão não existe mais. Atualize a página.", 409)
            envios = [(t, f) for t, f in _envios_botao(b, c['nome'], _produtos(cur)) if t or f]
            if not envios:
                raise ErroAtendimento("Esse botão está sem texto e sem foto. Arrume em ✏️ Editar botões.", 409)
            # [CLAUDE] a sugestão com botão: a frase dela vai antes, no mesmo envio (assim sai sempre na ordem)
            antes = _texto_limpo(dados.get('texto_antes'), MAX_TEXTO + 1)
            if len(antes) > MAX_TEXTO:
                raise ErroAtendimento(f"Mensagem grande demais (máximo {MAX_TEXTO} letras).")
            if antes:
                envios = [(antes, None)] + envios
            texto = next((t for t, _ in envios if t), '')
        else:
            texto = _texto_limpo(dados.get('texto'), MAX_TEXTO + 1)
            if len(texto) > MAX_TEXTO:
                raise ErroAtendimento(f"Mensagem grande demais (máximo {MAX_TEXTO} letras).")
            foto = _ler_foto(dados.get('foto'))
            if not texto and not foto:
                raise ErroAtendimento("Escreva a mensagem.")
            envios = [(texto, foto)]
        for t, f in envios:
            cur.execute("INSERT INTO AtendimentoMensagens (ConversaID, De, Tipo, Texto, Foto, PorID, PorNome, BotaoID, Status, CriadaEm) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?); SELECT SCOPE_IDENTITY();",
                        cid, DE_LOJA, 'foto' if f else 'texto', t, f, usuario['id'], usuario['nome'], botao_id,
                        M_ENVIANDO, agora)
            cur.nextset()
            lista.append((int(cur.fetchone()[0]), t, f))
            _reservar([lista[-1][0]])
        assumiu = c['status'] == ST_ATENDENDO and c['atendente_id'] not in (None, usuario['id'])
        cur.execute("UPDATE AtendimentoConversas SET Status = ?, AtendenteID = ?, AtendenteNome = ?, EsperandoDesde = NULL, "
                    "AvisadoEm = NULL, EncerradaEm = NULL, NaoLidas = 0, UltimaEm = ?, UltimaPrevia = ? WHERE ConversaID = ?",
                    ST_ATENDENDO, usuario['id'], usuario['nome'], agora, _previa(texto or '📷 foto'), cid)
        if assumiu:
            cur.execute("INSERT INTO AtendimentoMensagens (ConversaID, De, Tipo, Texto, PorID, PorNome, CriadaEm) "
                        "VALUES (?, ?, 'texto', ?, ?, ?, ?)", cid, DE_SISTEMA,
                        f"{usuario['nome']} assumiu a conversa (estava com {c['atendente']}).", usuario['id'], usuario['nome'], agora)
        conn.commit()
    except Exception:
        _liberar([m for m, _, _ in lista])
        raise
    finally:
        conn.close()
    _despachar(c['telefone'], lista)
    return {'ok': True, 'id': lista[0][0], 'ids': [m for m, _, _ in lista], 'fotos': sum(1 for _, _, f in lista if f)}


def reenviar(cid, msg_id, usuario):
    """⚠️ não foi: manda de novo a mesma mensagem."""
    _exigir_numero()
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        c = _conversa(cur, cid)
        if not _pode_ver(c, usuario):
            raise ErroAtendimento(f"Esta conversa está com {c['atendente'] or 'outro atendente'}.", 403)
        cur.execute("SELECT Texto, Foto, Status, BotaoID, CriadaEm FROM AtendimentoMensagens WHERE MensagemID = ? AND ConversaID = ? AND De = ?",
                    msg_id, cid, DE_LOJA)
        r = cur.fetchone()
        if not r or r[2] != M_FALHOU:
            raise ErroAtendimento("Só dá para mandar de novo a mensagem que não foi.", 409)
        lista = [(msg_id, r[0] or '', r[1] or None)]
        if r[3]:
            # [CARDÁPIO] o clique inteiro: todas as que não foram (as de antes desta também), na ordem. Em qualquer
            # "Mandar de novo" que clicar, o cliente recebe as páginas na ordem certa.
            cur.execute("SELECT MensagemID, Texto, Foto FROM AtendimentoMensagens WHERE ConversaID = ? AND De = ? AND BotaoID = ? "
                        "AND CriadaEm = ? AND Status = ?", cid, DE_LOJA, r[3], r[4], M_FALHOU)
            lista = [(int(x[0]), x[1] or '', x[2] or None) for x in sorted(cur.fetchall(), key=lambda x: x[0])] or lista
        ids = [m for m, _, _ in lista]
        _reservar(ids)
        try:
            cur.execute(f"UPDATE AtendimentoMensagens SET Status = ?, Erro = NULL WHERE MensagemID IN ({','.join('?' * len(ids))}) "
                        "AND Status = ?", M_ENVIANDO, *ids, M_FALHOU)
            if cur.rowcount != len(ids):            # dois cliques ao mesmo tempo: o outro já está mandando
                conn.rollback()
                raise ErroAtendimento("Essa mensagem já está sendo mandada de novo.", 409)
            conn.commit()
        except Exception:
            _liberar(ids)
            raise
    finally:
        conn.close()
    _despachar(c['telefone'], lista)
    return {'ok': True, 'quantas': len(lista)}


def acao(cid, nome_acao, dados, usuario, agora=None):
    """assumir · encerrar · transferir (para outro atendente ou gestor)."""
    agora = agora or _agora()
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        c = _conversa(cur, cid)
        if not _pode_ver(c, usuario):
            raise ErroAtendimento(f"Esta conversa está com {c['atendente'] or 'outro atendente'}.", 403)
        if nome_acao == 'assumir':
            if c['status'] == ST_ATENDENDO and c['atendente_id'] == usuario['id']:
                return {'ok': True, 'mensagem': "A conversa já está com você."}
            nota = f"{usuario['nome']} assumiu a conversa" + (f" (estava com {c['atendente']})." if c['atendente'] and
                                                               c['status'] == ST_ATENDENDO else ".")
            cur.execute("UPDATE AtendimentoConversas SET Status = ?, AtendenteID = ?, AtendenteNome = ?, EncerradaEm = NULL, NaoLidas = 0 "
                        "WHERE ConversaID = ?", ST_ATENDENDO, usuario['id'], usuario['nome'], cid)
            mensagem = "Agora a conversa é sua."
        elif nome_acao == 'encerrar':
            if c['status'] == ST_ENCERRADA:
                return {'ok': True, 'mensagem': "A conversa já estava encerrada."}
            nota = f"Conversa encerrada por {usuario['nome']}."
            cur.execute("UPDATE AtendimentoConversas SET Status = ?, EsperandoDesde = NULL, AvisadoEm = NULL, NaoLidas = 0, "
                        "EncerradaEm = ?, AtendenteNome = CASE WHEN AtendenteID IS NULL THEN ? ELSE AtendenteNome END, "
                        "AtendenteID = COALESCE(AtendenteID, ?) WHERE ConversaID = ?",          # [CELULAR] 'Celular' vira quem encerrou
                        ST_ENCERRADA, agora, usuario['nome'], usuario['id'], cid)
            mensagem = "Conversa encerrada. Se o cliente escrever de novo, ela volta para 'esperando'."
        elif nome_acao == 'transferir':
            m = re.fullmatch(r'([ag])(\d{1,9})', str(dados.get('para') or ''))
            alvo = next((u for u in usuarios_login() if m and u['chave'] == m.group(0)), None)
            if not alvo:
                raise ErroAtendimento("Escolha para quem passar a conversa.")
            para_id, para_nome = int(m.group(2)), alvo['nome'].replace(' (gestão)', '')
            if para_id == usuario['id']:
                raise ErroAtendimento("Escolha outra pessoa.")
            nota = f"{usuario['nome']} passou a conversa para {para_nome}."
            cur.execute("UPDATE AtendimentoConversas SET Status = ?, AtendenteID = ?, AtendenteNome = ?, EncerradaEm = NULL "
                        "WHERE ConversaID = ?", ST_ATENDENDO, para_id, para_nome, cid)
            mensagem = f"Conversa passada para {para_nome}."
        else:
            raise ErroAtendimento("Ação desconhecida.", 404)
        cur.execute("INSERT INTO AtendimentoMensagens (ConversaID, De, Tipo, Texto, PorID, PorNome, CriadaEm) "
                    "VALUES (?, ?, 'texto', ?, ?, ?, ?)", cid, DE_SISTEMA, nota, usuario['id'], usuario['nome'], agora)
        conn.commit()
    finally:
        conn.close()
    logger.info(f"[ATENDIMENTO] {nota} (conversa {cid})")
    return {'ok': True, 'mensagem': mensagem}


# ------------------------------------------------------------------------------
# [CENTRAL v2] 💾 Salvar o contato: no cadastro do 📢 Clientes e na agenda do celular dos clientes
# ------------------------------------------------------------------------------
def _agenda_celular(telefone, nome):
    """Põe o contato na agenda do celular do número dos clientes (com os dois salvos, o cliente vê o status da loja).
    (True, '') ou (False, motivo). Se a Z-API não aceitar, o cadastro vale do mesmo jeito."""
    import clientes
    primeiro, _, resto = nome.partition(' ')
    ok, r = clientes._zapi('POST', 'contacts/add', [{'firstName': primeiro, 'lastName': resto, 'phone': telefone}], timeout=15)
    if ok and isinstance(r, dict) and r.get('success') is False:
        ok, r = False, '; '.join(str(e) for e in (r.get('errors') or [])[:3]) or "a Z-API não confirmou"
    return ok, ('' if ok else clientes._sem_segredo(str(r or ''))[:150])


def salvar_contato(cid, dados, usuario, agora=None):
    """O cliente da conversa entra no cadastro de clientes (nome e WhatsApp já preenchidos) e, se marcado, na agenda
    do celular. Receber as ofertas só com a autorização dele (a caixinha)."""
    agora = agora or _agora()
    import clientes
    garantir_tabelas()
    clientes.garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        c = _conversa(cur, cid)
        if not _pode_ver(c, usuario):
            raise ErroAtendimento(f"Esta conversa está com {c['atendente'] or 'outro atendente'}.", 403)
        if '@lid' in c['telefone']:
            raise ErroAtendimento("O WhatsApp escondeu o número deste cliente: peça o número a ele para salvar o contato.", 409)
        ja = clientes._achar_cliente(cur, c['telefone'])
    finally:
        conn.close()
    if ja:
        raise ErroAtendimento(f"Já está no cadastro de clientes como {ja[1]}. Atualize a página.", 409)
    nome = clientes._limpo(dados.get('nome'), 120) or clientes._limpo(c['nome'], 120)
    aceite = bool(dados.get('aceite'))
    r = clientes.salvar(None, {'nome': nome, 'telefone': c['telefone'], 'aniversario': dados.get('aniversario'),
                               'aceite': aceite}, usuario)
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE Clientes SET Origem = 'whatsapp' WHERE ClienteID = ?", r['id'])
        cur.execute("UPDATE AtendimentoConversas SET ClienteID = ?, Nome = ? WHERE ConversaID = ?", r['id'], nome, cid)
        cur.execute("INSERT INTO AtendimentoMensagens (ConversaID, De, Tipo, Texto, PorID, PorNome, CriadaEm) "
                    "VALUES (?, ?, 'texto', ?, ?, ?, ?)", cid, DE_SISTEMA, f"{usuario['nome']} salvou o contato.",
                    usuario['id'], usuario['nome'], agora)
        conn.commit()
    finally:
        conn.close()
    agenda, motivo = _agenda_celular(c['telefone'], nome) if dados.get('agenda', True) else (None, '')
    logger.info(f"[ATENDIMENTO] {usuario['nome']}: salvou o contato da conversa {cid} (cliente {r['id']}; "
                f"agenda: {'sim' if agenda else 'não' if agenda is False else 'não pediu'}).")
    mensagem = f"{nome} salvo no cadastro de clientes" + (" e na agenda do celular." if agenda else ".")
    if agenda is False:
        mensagem += f" Na agenda do celular não deu ({motivo}): salve pelo celular, se quiser."
    if not aceite:
        mensagem += " Ainda não recebe as ofertas (não autorizou)."
    return {'ok': True, 'mensagem': mensagem, 'agenda': agenda, 'cliente_id': r['id']}


# ------------------------------------------------------------------------------
# 📊 Visão da gestão e o aviso de cliente esperando
# ------------------------------------------------------------------------------
PERIODOS = {'hoje': 0, '7': 6, 'mes': None}


def _inicio(periodo, agora):
    hoje = agora.replace(hour=0, minute=0, second=0)
    if periodo == 'mes':
        return hoje.replace(day=1)
    return hoje - timedelta(days=PERIODOS.get(periodo, 0))


def _fmt_espera(minutos):
    """Há quanto tempo espera, curto: 12 min · 2h15 · 1 dia · 3 dias (antes: "1560 min")."""
    m = max(0, int(minutos or 0))
    if m < 60:
        return f"{m} min"
    if m < 1440:
        return f"{m // 60}h{m % 60:02d}" if m % 60 else f"{m // 60}h"
    return f"{m // 1440} dia{'s' if m >= 2880 else ''}"


def _fmt_min(segundos):
    if segundos is None:
        return '—'
    m = int(round(segundos / 60))
    return "menos de 1 min" if m < 1 else (f"{m} min" if m < 60 else f"{m // 60}h{m % 60:02d}")


def visao(usuario, periodo='hoje', agora=None):
    _exigir(usuario, 'ver_gestao', "Só a gestão vê este resumo.")
    agora = agora or _agora()
    periodo = periodo if periodo in PERIODOS else 'hoje'
    ini = _inicio(periodo, agora)
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute("SELECT ConversaID, De, PorID, PorNome, CriadaEm, BotaoID, Tipo, Texto, Status FROM AtendimentoMensagens "
                    "WHERE CriadaEm >= ?", ini)
        msgs = sorted(cur.fetchall(), key=lambda r: (r[0], _dt(r[4]) or agora))
        cur.execute(f"SELECT {_COLS_CONV} FROM AtendimentoConversas WHERE Status <> ?", ST_ENCERRADA)
        abertas = [_conv(r) for r in cur.fetchall()]
        cur.execute("""SELECT A.FuncionarioID, F.NomeCompleto, A.VistoEm, A.Ativo FROM AtendimentoAtendentes A
                       JOIN Funcionarios F ON F.FuncionarioID = A.FuncionarioID""")
        cadastro = {r[0]: (_primeiro(r[1]), r[2], bool(r[3])) for r in cur.fetchall()}
    finally:
        conn.close()
    pessoas = {fid: {'nome': nome, 'mensagens': 0, 'conversas': set(), 'tempos': [],
                     'online': _online('atendente', fid, visto, agora), 'atendente': True}
               for fid, (nome, visto, ativo) in cadastro.items() if ativo}
    conversas, tempos, pend, atual = set(), [], None, None
    for conv_id, de, por_id, por_nome, criada, botao_id, tipo, texto, st_msg in msgs:
        if conv_id != atual:
            atual, pend = conv_id, None
        criada = _dt(criada)
        if de == DE_CLIENTE:
            conversas.add(conv_id)
            if st_msg == M_AGRADECEU:
                continue                                 # [AGRADECEU] só agradeceu depois da resposta: ninguém esperou
            pend = pend or criada
        elif de == DE_LOJA and por_nome in AUTOMATICAS_LOJA:
            continue                                     # [AGENDA] [HORÁRIO] mensagem automática: ninguém respondeu
        elif de == DE_LOJA and not por_id:
            pend = None                                  # respondeu pelo celular (ou automática): o cliente foi atendido
        elif de == DE_LOJA and botao_id and tipo == 'foto' and not texto:
            continue                                     # [CARDÁPIO] as fotos do mesmo clique: conta uma mensagem só
        elif de == DE_LOJA:
            p = pessoas.setdefault(por_id, {'nome': por_nome or '?', 'mensagens': 0, 'conversas': set(), 'tempos': [],
                                            'online': _online('gestor', por_id, None, agora), 'atendente': False})
            p['mensagens'] += 1
            p['conversas'].add(conv_id)
            if pend and criada:
                seg = max(0, (criada - pend).total_seconds())
                tempos.append(seg)
                p['tempos'].append(seg)
            pend = None
    media = (sum(tempos) / len(tempos)) if tempos else None
    import clientes
    abertas.sort(key=lambda c: (c['status'] != ST_ESPERANDO, -(_minutos(c['esperando_desde'], agora) or -1)))
    return {
        'periodo': periodo,
        'numeros': {'conversas': len(conversas), 'aguardando': sum(1 for c in abertas if c['esperando_desde']),
                    'resposta_media': _fmt_min(media), 'mensagens': sum(p['mensagens'] for p in pessoas.values())},
        'agora': [{'id': c['id'], 'nome': c['nome'] or _tel_txt(c['telefone']), 'status': c['status'],
                   'atendente': c['atendente'], 'aguardando_min': _minutos(c['esperando_desde'], agora), 'previa': c['previa']}
                  for c in abertas[:100]],
        'pessoas': sorted(({'nome': p['nome'], 'mensagens': p['mensagens'], 'conversas': len(p['conversas']),
                            'resposta_media': _fmt_min(sum(p['tempos']) / len(p['tempos']) if p['tempos'] else None),
                            'online': p['online'], 'atendente': p['atendente']} for p in pessoas.values()),
                          key=lambda p: (-p['mensagens'], p['nome'].lower())),
        'aviso_minutos': aviso_minutos()}


def aviso_minutos():
    try:
        return max(0, int(_param('aviso_minutos', AVISO_MINUTOS_PADRAO)))
    except (TypeError, ValueError):
        return AVISO_MINUTOS_PADRAO


def salvar_aviso(dados, usuario):
    _exigir(usuario, 'ver_gestao', "Só a gestão muda o aviso.")
    try:
        minutos = int(str(dados.get('minutos')).strip())
    except (TypeError, ValueError):
        raise ErroAtendimento("Minutos: use um número (0 desliga o aviso).")
    if not 0 <= minutos <= 240:
        raise ErroAtendimento("Minutos: de 0 (desligado) a 240.")
    _salvar_param('aviso_minutos', minutos)
    logger.info(f"[ATENDIMENTO] {usuario['nome']}: aviso de cliente esperando = {minutos} min.")
    return {'ok': True, 'aviso_minutos': minutos,
            'mensagem': f"Aviso no grupo da gestão depois de {minutos} min sem resposta." if minutos else "Aviso desligado."}


def _esc(t):
    import html
    return html.escape(str(t or ''), quote=False)


# ------------------------------------------------------------------------------
# [HORÁRIO] Horário de atendimento no WhatsApp + resposta automática com o link do delivery
# ------------------------------------------------------------------------------
# Quem escreve fora do horário recebe na hora uma mensagem com o horário e o link do delivery (no modo "sempre",
# também dentro do horário). Uma vez por período fechado (ou por dia, dentro do horário) para cada cliente, e nunca
# no meio de uma conversa que a loja respondeu há pouco. A mensagem entra na conversa como "🕐 Horário" e a conversa
# continua esperando: quem abrir a central responde. Fora do horário, o aviso de "cliente esperando" no grupo da
# gestão espera abrir.
HORARIO_PADRAO = ('13:00', '21:20')
MODOS_HORARIO = {'fora': "Só fora do horário", 'sempre': "Sempre (também dentro do horário, 1 vez por dia)"}
MAX_TEXTO_HORARIO = 400
SEM_RESPONDER_MIN = 60            # a loja respondeu há menos que isso: é conversa em andamento, não manda
TEXTO_FORA_PADRAO = ("Olá, {nome}! 👋 Nosso atendimento pelo WhatsApp é das *{inicio} às {fim}*. "
                     "Assim que abrirmos, respondemos você por aqui. 😊\n\n"
                     "🛵 Quer pedir agora? Faça seu pedido pelo nosso delivery:\n{link}")
TEXTO_DENTRO_PADRAO = ("Olá, {nome}! 👋 Recebemos sua mensagem e já vamos te atender. "
                       "Nosso atendimento pelo WhatsApp é das *{inicio} às {fim}*.\n\n"
                       "🛵 Para pedir mais rápido, use nosso delivery:\n{link}")


def _hora(txt, padrao):
    m = re.fullmatch(r'(\d{1,2})[:h](\d{2})', str(txt or '').strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return padrao
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _hora_txt(hhmm):
    """'13:00' -> '13h00' (como a loja escreve)."""
    return hhmm.replace(':', 'h')


def horario():
    p = _params_todos()
    return {'ligado': p.get('horario_ligado') == '1',
            'inicio': _hora(p.get('horario_inicio'), HORARIO_PADRAO[0]),
            'fim': _hora(p.get('horario_fim'), HORARIO_PADRAO[1]),
            'modo': p.get('horario_modo') if p.get('horario_modo') in MODOS_HORARIO else 'fora',
            'link': p.get('delivery_link') or '',
            'texto_fora': p.get('horario_texto_fora') or TEXTO_FORA_PADRAO,
            'texto_dentro': p.get('horario_texto_dentro') or TEXTO_DENTRO_PADRAO}


def _minuto(hhmm):
    h, m = hhmm.split(':')
    return int(h) * 60 + int(m)


def _no_horario(h, agora):
    ini, fim, ag = _minuto(h['inicio']), _minuto(h['fim']), agora.hour * 60 + agora.minute
    return ini <= ag < fim if ini < fim else (ag >= ini or ag < fim)      # fim antes do início: passa da meia-noite


def _inicio_periodo(h, agora):
    """Desde quando conta "já avisou": dentro do horário, desde que abriu; fora, desde que fechou."""
    dentro = _no_horario(h, agora)
    marco = h['inicio'] if dentro else h['fim']
    hh, mm = (int(x) for x in marco.split(':'))
    m = agora.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return m if m <= agora else m - timedelta(days=1)


def montar_texto_horario(h, nome=None, dentro=False):
    """O texto com {nome}, {inicio}, {fim} e {link}. Sem link: tira o parágrafo do delivery."""
    import clientes
    t = (h['texto_dentro'] if dentro else h['texto_fora']).replace('\r\n', '\n')
    if not h['link']:
        t = '\n\n'.join(x for x in t.split('\n\n') if '{link}' not in x)
    t = t.replace('{inicio}', _hora_txt(h['inicio'])).replace('{fim}', _hora_txt(h['fim'])).replace('{link}', h['link'])
    return clientes.personalizar(t, nome, rodape=False)


def _texto_horario(cur, cid, h, nome, agora):
    """O que mandar agora para esta conversa (None: não manda)."""
    dentro = _no_horario(h, agora)
    if dentro and h['modo'] != 'sempre':
        return None
    cur.execute("SELECT 1 FROM AtendimentoMensagens WHERE ConversaID = ? AND PorNome = ? AND CriadaEm >= ?",
                cid, POR_HORARIO, _inicio_periodo(h, agora))
    if cur.fetchone():
        return None                                   # já avisou neste período
    cur.execute("SELECT 1 FROM AtendimentoMensagens WHERE ConversaID = ? AND De = ? AND CriadaEm >= ? "
                "AND (PorNome IS NULL OR PorNome NOT IN (?, ?, 'Automática'))",
                cid, DE_LOJA, agora - timedelta(minutes=SEM_RESPONDER_MIN), *AUTOMATICAS_LOJA)
    if cur.fetchone():
        return None                                   # conversa em andamento: alguém da loja respondeu há pouco
    return _texto_limpo(montar_texto_horario(h, nome, dentro), MAX_TEXTO_BOTAO) or None


def horario_tela(agora=None):
    h = horario()
    agora = agora or _agora()
    return dict(h, modos=[{'chave': k, 'nome': n} for k, n in MODOS_HORARIO.items()], agora_aberto=_no_horario(h, agora),
                previa_fora=montar_texto_horario(h, 'Maria'), previa_dentro=montar_texto_horario(h, 'Maria', True),
                texto_fora_padrao=TEXTO_FORA_PADRAO, texto_dentro_padrao=TEXTO_DENTRO_PADRAO)


def salvar_horario(dados, usuario):
    _exigir(usuario, 'ver_gestao', "Só a gestão muda o horário de atendimento.")
    dados = dados if isinstance(dados, dict) else {}
    ini, fim = _hora(dados.get('inicio'), None), _hora(dados.get('fim'), None)
    if not ini or not fim:
        raise ErroAtendimento("Horário inválido. Use o formato 13:00.")
    if ini == fim:
        raise ErroAtendimento("O horário de abrir e o de fechar não podem ser iguais.")
    modo = dados.get('modo') if dados.get('modo') in MODOS_HORARIO else None
    if not modo:
        raise ErroAtendimento("Escolha quando a mensagem vai.")
    link = re.sub(r'\s+', '', str(dados.get('link') or ''))[:300]
    if link and not re.fullmatch(r'https?://[^\s<>"]+\.[^\s<>"]+', link):
        raise ErroAtendimento("Link do delivery inválido: copie o endereço completo (começa com https://).")
    textos = {}
    for chave, padrao in (('texto_fora', TEXTO_FORA_PADRAO), ('texto_dentro', TEXTO_DENTRO_PADRAO)):
        t = _texto_limpo(dados.get(chave), MAX_TEXTO_HORARIO + 1)
        if len(t) > MAX_TEXTO_HORARIO:
            raise ErroAtendimento(f"A mensagem pode ter no máximo {MAX_TEXTO_HORARIO} letras.")
        textos[chave] = t if t and t != _texto_limpo(padrao, MAX_TEXTO_BOTAO) else ''
    ligado = bool(dados.get('ligado'))
    if ligado and '{link}' in (textos['texto_fora'] or TEXTO_FORA_PADRAO) and not link:
        raise ErroAtendimento("Cole o link do delivery (ou tire o {link} da mensagem).")
    _salvar_params({'horario_ligado': '1' if ligado else '0', 'horario_inicio': ini, 'horario_fim': fim, 'horario_modo': modo,
                    'delivery_link': link, 'horario_texto_fora': textos['texto_fora'],
                    'horario_texto_dentro': textos['texto_dentro']})
    logger.info(f"[ATENDIMENTO] {usuario['nome']}: horário de atendimento {ini}–{fim} ({modo}), resposta automática "
                f"{'ligada' if ligado else 'desligada'}.")
    return dict(horario_tela(), ok=True,
                mensagem=(f"Resposta automática ligada: horário {_hora_txt(ini)} às {_hora_txt(fim)}." if ligado
                          else "Horário salvo. A resposta automática está desligada."))


HORA_LIMPEZA = 3                   # [LIMPEZA] a partir das 3h, uma vez por dia
HORAS_PARADA = 24                  # sem mensagem há mais que isso, e sem cliente esperando: vai para Encerradas
NOTA_PARADA = "Encerrada sozinha: mais de 24 h sem mensagem (ninguém estava esperando resposta)."


def encerrar_paradas(agora=None):
    """
    [LIMPEZA] Uma vez por dia, a partir das 3h (se o servidor estava desligado, na primeira vez que rodar depois):
    conversa em atendimento ("Com você", "Celular"...) sem mensagem há mais de 24 h, e em que o cliente NÃO está
    esperando resposta, vai para Encerradas (sem bolinha vermelha). Quem está esperando nunca é encerrado. Se o
    cliente escrever de novo, ela volta para "esperando", como qualquer encerrada. Devolve quantas encerrou.
    """
    agora = agora or _agora()
    hoje = agora.date().isoformat()
    params = _params_todos()
    if agora.hour < HORA_LIMPEZA or params.get('paradas_dia') == hoje:
        return 0
    # Bolinha vermelha = alguém ainda não leu: fica. Só na 1ª vez encerra também as do "Celular" com bolinha (as de
    # antes desta versão, em que a bolinha nunca sumia); as de um atendente com bolinha ficam (ele ainda não leu).
    legado = params.get('paradas_legado') != '1'
    _salvar_params({'paradas_dia': hoje, 'paradas_legado': '1'})   # antes: se der erro, não tenta de minuto em minuto
    limite = agora - timedelta(hours=HORAS_PARADA)
    filtro = ("Status = ? AND EsperandoDesde IS NULL AND COALESCE(UltimaEm, CriadaEm) < ?"
              + (" AND (NaoLidas = 0 OR AtendenteID IS NULL)" if legado else " AND NaoLidas = 0"))
    n = 0
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT ConversaID, AtendenteID FROM AtendimentoConversas WHERE {filtro}", ST_ATENDENDO, limite)
        for cid, atendente_id in [tuple(r) for r in cur.fetchall()]:
            # a última resposta de GENTE da loja não saiu (⚠️ não foi / 🕓 presa): o cliente nunca recebeu, fica
            # (as automáticas, 📅 agenda / campanha / 🕐 horário, não contam: não respondem o cliente)
            cur.execute("SELECT TOP 1 Status FROM AtendimentoMensagens WHERE ConversaID = ? AND De = ? "
                        "AND (PorNome IS NULL OR PorNome NOT IN (?, ?, 'Automática')) ORDER BY MensagemID DESC",
                        cid, DE_LOJA, *AUTOMATICAS_LOJA)
            ult = cur.fetchone()
            if ult and ult[0] in (M_FALHOU, M_ENVIANDO):
                continue
            if atendente_id is not None:            # com um atendente: o cliente pediu algo depois da última resposta dele
                cur.execute("SELECT MAX(MensagemID) FROM AtendimentoMensagens WHERE ConversaID = ? AND De = ? AND PorID IS NOT NULL",
                            cid, DE_LOJA)
                r = cur.fetchone()
                cur.execute("SELECT TOP 1 MensagemID FROM AtendimentoMensagens WHERE ConversaID = ? AND De = ? "
                            "AND (Status IS NULL OR Status <> ?) AND MensagemID > ?",
                            cid, DE_CLIENTE, M_AGRADECEU, (r[0] if r and r[0] else 0))
                if cur.fetchone():
                    continue                        # (a cópia do sistema que não foi reconhecida tirou o ⏱): fica

            # de novo na hora de mudar: se o cliente escreveu agorinha, ela já não passa no filtro
            cur.execute("UPDATE AtendimentoConversas SET Status = ?, NaoLidas = 0, AvisadoEm = NULL, EncerradaEm = ? "
                        f"WHERE ConversaID = ? AND {filtro}", ST_ENCERRADA, agora, cid, ST_ATENDENDO, limite)
            if cur.rowcount == 1:
                cur.execute("INSERT INTO AtendimentoMensagens (ConversaID, De, Tipo, Texto, CriadaEm) VALUES (?, ?, 'texto', ?, ?)",
                            cid, DE_SISTEMA, NOTA_PARADA, agora)
                n += 1
            conn.commit()                           # uma por vez: não segura a tabela
    finally:
        conn.close()
    if n:
        logger.info(f"[ATENDIMENTO] Limpeza: {n} conversa(s) parada(s) há mais de {HORAS_PARADA} h foram para Encerradas.")
    return n


def avisar_esperando(agora=None, enviar=None):
    """
    [AGENDADOR] De minuto em minuto: cliente esperando resposta há mais de X minutos vai num aviso só para o grupo da
    gestão (tipo 💬 Atendimento em 📣 Avisos). Cada espera avisa uma vez. Devolve quantos entraram no aviso.
    [LIMPEZA] Aproveita o minuto para, uma vez por dia, encerrar as conversas paradas (encerrar_paradas).
    """
    agora = agora or _agora()
    try:
        encerrar_paradas(agora)
    except Exception as e:
        logger.error(f"[ATENDIMENTO] A limpeza das conversas paradas não rodou: {e}")
    minutos = aviso_minutos()
    if not minutos:
        return 0
    h = horario()
    if h['ligado'] and not _no_horario(h, agora):     # [HORÁRIO] fechado: o aviso sai quando abrir
        return 0
    garantir_tabelas()
    conn = _conexao()
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT {_COLS_CONV}, AvisadoEm FROM AtendimentoConversas WHERE Status <> ? AND EsperandoDesde IS NOT NULL "
                    "AND EsperandoDesde <= ?", ST_ENCERRADA, agora - timedelta(minutes=minutos))
        linhas = [tuple(r) for r in cur.fetchall()]
        novos = [(_conv(r[:-1]), _dt(r[-1])) for r in linhas]
        novos = [c for c, avisado in novos if not avisado or avisado < c['esperando_desde']]
        for c in novos:
            cur.execute("UPDATE AtendimentoConversas SET AvisadoEm = ? WHERE ConversaID = ?", agora, c['id'])
        conn.commit()
    finally:
        conn.close()
    if not novos:
        return 0
    import clientes
    novos.sort(key=lambda c: c['esperando_desde'])
    texto = ("💬 <b>Cliente esperando resposta no WhatsApp</b>\n"
             + "\n".join(f"• {_esc(c['nome'] or _tel_txt(c['telefone']))} — há {_fmt_espera(_minutos(c['esperando_desde'], agora))} "
                         f"({_esc(c['atendente']) if c['status'] == ST_ATENDENDO and c['atendente'] else 'ninguém atendendo'})"
                         for c in novos[:15])
             + (f"\n… e mais {len(novos) - 15}." if len(novos) > 15 else '')
             + "\n<i>Abra a 💬 Central de Atendimento.</i>")
    try:
        if enviar:
            enviar(texto)
        else:
            import alertas_estoque
            if alertas_estoque.aviso_ligado('atendimento'):
                alertas_estoque.enviar(texto)
    except Exception as e:
        logger.error(f"[ATENDIMENTO] Aviso de cliente esperando não foi: {e}")
    logger.info(f"[ATENDIMENTO] Aviso: {len(novos)} cliente(s) esperando há mais de {minutos} min.")
    return len(novos)
