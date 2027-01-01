# ==============================================================================
# == gestao_administracao.py - [GESTÃO WEB] ⚙️ Administração do estoque
# ==============================================================================
# A aba "6. Administração / Reset" do programa do PC (gestao_estoque_main.py) no navegador: Gestão › 📦 Estoque ›
# ⚙️ Administração (só gestor, mesmo login do app de compras).
#
#   🗑️ Excluir notas fiscais: database.excluir_nota_fiscal_entrada (a mesma função do programa: apaga a nota e os
#      itens dela). O XML sai de 'importadas' e volta para a pasta das notas baixadas da SEFAZ (aparece de novo em
#      🧾 Notas, para lançar outra vez), como o programa faz (nfe_distribuicao.devolver_para_lista). A "nota" do
#      CUSTO MANUAL (fornecedor interno, reconhecido pelo CNPJ) avisa: o produto fica sem custo no Valor do Estoque.
#   🗑️ Excluir contagens: database.excluir_contagem_estoque (apaga os itens, o VALOR DO ESTOQUE FECHADO da contagem e
#      o que o App de Compras guardava dela). Sem conseguir conferir os valores fechados, nada é apagado.
#   💾 Backup do estoque em Excel: database.exportar_tabelas_estoque (o backup que o programa faz antes do ☢️ Apagar
#      tudo) + o 🏷️ Cadastro Franquia e as rotinas do app: as tabelas como estão no banco, uma aba por tabela, e uma
#      aba de resumo.
#
# Confirmação dupla: a tela pede o resumo (conferir) e mostra o que vai sair, com os avisos do programa; só depois de
# marcar "entendo" ela manda excluir, com a assinatura do resumo. Se algo mudou no meio (outra pessoa excluiu, a nota
# ganhou itens, a contagem ganhou o valor fechado...), nada é apagado e o resumo novo volta para a tela (409).
# ☢️ Apagar tudo e recomeçar o estoque NÃO existe na Web (de propósito): continua só no programa do PC.
# ==============================================================================
import hashlib
import json
import logging
import math
import os
import re
import threading
from datetime import date, datetime
from decimal import Decimal

import database
import gestao_contagens as GC
import gestao_estoque as GE
import planilha_xlsx
from gestao_estoque import ErroEstoque

logger = logging.getLogger(__name__)

MSG_BANCO = "Sem conexão com o banco de dados (ou ele não respondeu). Tente de novo em alguns segundos."
# o texto do programa do PC (excluir_contagens_selecionadas)
MSG_FECHADOS = ("Não foi possível conferir se as contagens têm o valor do estoque FECHADO. Por segurança, nada foi "
                "apagado. Tente de novo.")
MSG_MUDOU = ("A lista mudou desde que você abriu a confirmação (outra pessoa, o programa do PC ou o app mexeu nela). "
             "Nada foi apagado: confira de novo e confirme.")
MSG_BACKUP = ("Não consegui ler todas as tabelas do estoque para o backup (veja o log). Nenhum arquivo foi gerado: "
              "tente de novo em alguns segundos.")
MAX_DE_UMA_VEZ = 500
_TRAVA = threading.Lock()          # uma exclusão de cada vez no servidor (a 2ª espera a 1ª terminar)
# colunas que nunca vão para o backup baixado (hoje nenhuma tabela do estoque tem; é uma rede de segurança)
_COLUNA_SEGREDO = re.compile(r'senha|token|secret|password|pinhash|pinsalt', re.I)
_ID_TEXTO = re.compile(r'[0-9]{1,10}')


class ErroComDados(ErroEstoque):
    """Erro que leva junto o resumo novo (a tela redesenha a confirmação sem outra viagem ao servidor)."""
    def __init__(self, mensagem, status, dados):
        super().__init__(mensagem, status)
        self.dados = dados


# ------------------------------------------------------------------------------
# Ajudantes
# ------------------------------------------------------------------------------
def _quem(usuario):
    u = usuario or {}
    return f"{u.get('nome') or '?'} (ID {u.get('id')})"


def _ids(dados, singular, plural):
    """A lista de IDs marcados na tela: só números inteiros de verdade (1.5, true ou '7a' não viram outro ID)."""
    bruto = dados.get('ids') if isinstance(dados, dict) else None
    if not isinstance(bruto, list) or not bruto:
        raise ErroEstoque(f"Marque pelo menos uma {singular} na lista.")
    ids, vistos = [], set()
    for v in bruto:
        if isinstance(v, bool) or not (isinstance(v, int) or (isinstance(v, str) and _ID_TEXTO.fullmatch(v.strip()))):
            raise ErroEstoque(f"Identificação inválida para a {singular}. Atualize a lista.")
        n = int(v)
        if n <= 0 or n > 2147483647:
            raise ErroEstoque(f"Identificação inválida para a {singular}. Atualize a lista.")
        if n not in vistos:
            vistos.add(n)
            ids.append(n)
    if len(ids) > MAX_DE_UMA_VEZ:
        raise ErroEstoque(f"São {plural} demais de uma vez (no máximo {MAX_DE_UMA_VEZ}). Use a busca para marcar menos.")
    return ids


def _assinatura(partes):
    return hashlib.sha1(json.dumps(partes, sort_keys=True, default=str).encode('utf-8')).hexdigest()[:20]


def _conferir_assinatura(resumo, assinatura, plural):
    if not resumo['ids']:
        raise ErroComDados(f"Nenhuma das {plural} marcadas existe mais (já foram excluídas). Atualize a lista.",
                           409, resumo)
    if str(assinatura or '') != resumo['assinatura']:
        raise ErroComDados(MSG_MUDOU, 409, resumo)


def _data_br(v):
    d = GE._data(v)
    return d.strftime('%d/%m/%Y') if d else '?'


# ------------------------------------------------------------------------------
# 🧾 Notas fiscais
# ------------------------------------------------------------------------------
def _ler_notas():
    try:
        return database.listar_notas_fiscais_entrada_completa(levantar_erro=True) or []
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] administração: lista de notas: {e}", exc_info=True)
        raise ErroEstoque(MSG_BANCO, 503)


def _linha_nota(nf):
    """A linha do banco (a mesma da lista do programa):
    (NotaID, NumeroNF, NomeFantasia, DataEmissao, ValorTotalNF, QtdItens, ChaveAcesso, CNPJ, ItensPendentes)."""
    cnpj = nf[7] if len(nf) > 7 else None
    interna = database.e_fornecedor_interno(cnpj)          # [F-25] o custo manual, pelo CNPJ (nunca pelo nome)
    chave = GE._so_digitos(nf[6] if len(nf) > 6 else None)
    return {'id': int(nf[0]), 'nf': str(nf[1] if nf[1] is not None else ''), 'fornecedor': str(nf[2] or ''),
            'data': GE._iso(nf[3]), 'data_br': _data_br(nf[3]), 'valor': GE._reais(nf[4]), 'valor_n': GE._dec(nf[4]),
            'itens': int(nf[5] or 0), 'manual': interna, 'cnpj': GE._so_digitos(cnpj),
            'chave': chave if len(chave) == 44 and not interna else ''}


_CAMPOS_NOTA = ('id', 'nf', 'fornecedor', 'data', 'data_br', 'valor', 'itens', 'manual', 'cnpj')


def notas():
    """A lista da esquerda do programa (a mais nova primeiro)."""
    saida = []
    for nf in _ler_notas():
        try:
            l = _linha_nota(nf)
        except (TypeError, ValueError) as e:
            logger.warning(f"[ESTOQUE WEB] administração: nota com dados estranhos fora da lista ({e})")
            continue
        saida.append({k: l[k] for k in _CAMPOS_NOTA})
    return {'notas': saida}


def _resumo_notas(ids):
    """(resumo para a tela, {NotaID: chave do XML}) das notas marcadas, lidas do banco AGORA (não da lista da tela)."""
    por_id = {}
    for nf in _ler_notas():
        try:
            l = _linha_nota(nf)
        except (TypeError, ValueError):
            continue
        por_id[l['id']] = l
    linhas = [por_id[i] for i in ids if i in por_id]
    total = sum((l['valor_n'] for l in linhas), Decimal('0'))
    resumo = {
        'tipo': 'notas', 'ids': [l['id'] for l in linhas], 'faltando': [i for i in ids if i not in por_id],
        'linhas': [{k: l[k] for k in _CAMPOS_NOTA} for l in linhas],
        'manuais': sum(1 for l in linhas if l['manual']),
        'com_xml': sum(1 for l in linhas if l['chave'] and _tem_xml(l['chave'])),
        'total_valor': GE._reais(total), 'total_itens': sum(l['itens'] for l in linhas),
        # muda se outra pessoa excluiu uma delas, se a nota ganhou itens (nota incompleta completada) ou se o
        # fornecedor virou/deixou de ser o do custo manual
        'assinatura': _assinatura([[l['id'], l['itens'], l['manual']] for l in linhas]),
    }
    return resumo, {l['id']: l['chave'] for l in linhas if l['chave']}


def conferir_notas(dados):
    """1ª confirmação: o que vai ser apagado e os avisos (custo manual, XML que volta para a lista)."""
    return _resumo_notas(_ids(dados, 'nota', 'notas'))[0]


def _tem_xml(chave):
    """O XML da nota está guardado no servidor (na lista ou em 'importadas')? Só aí ele volta para a lista."""
    try:
        pasta = GE._pasta_xml_sefaz()
        return any(os.path.isfile(os.path.join(pasta, sub, f"{chave}.xml")) for sub in ('', 'importadas'))
    except Exception as e:
        logger.info(f"[ESTOQUE WEB] administração: não deu para olhar a pasta das notas: {e}")
        return False


def _devolver_sem_modulo(chave):
    """O devolver_para_lista do nfe_distribuicao.py (se ele não carregar): 'importadas' -> a pasta das notas."""
    pasta = GE._pasta_xml_sefaz()
    origem = os.path.join(pasta, 'importadas', f"{chave}.xml")
    destino = os.path.join(pasta, f"{chave}.xml")
    if os.path.exists(origem):
        os.replace(origem, destino)
    return os.path.exists(destino)


def _devolver_xml(chave, nota_id):
    """[F-05] O XML da nota excluída volta para "Notas baixadas da SEFAZ" (🧾 Notas): a nota pode ser lançada de
    novo. True se o XML está de volta na pasta. Falhar aqui não desfaz a exclusão (como no programa): vai para o log."""
    try:
        try:
            import nfe_distribuicao as nd
            devolver = nd.devolver_para_lista
        except Exception as e:
            logger.info(f"[ESTOQUE WEB] nfe_distribuicao indisponível ({e}); devolvendo o XML pela pasta configurada.")
            devolver = _devolver_sem_modulo
        return bool(devolver(chave))
    except Exception as e:
        logger.warning(f"[ESTOQUE WEB] nota {nota_id} excluída, mas o XML não voltou para a lista: {e}")
        return False


def _excluir_um(funcao, id_, nome):
    """A função do database.py para um id (True = excluiu). Se a conexão cai no meio, o rollback de lá também falha e o
    erro escapa: aqui isso vira uma falha (vai para o log) e as outras continuam."""
    try:
        return bool(funcao(id_))
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] administração: erro ao excluir {nome} {id_}: {e}")
        return False


# A trava e a assinatura valem para a Web (o servidor é um processo só); o programa do PC não passa por elas (e ele
# próprio exclui o que estava marcado, sem conferir de novo). Entre a conferência e a exclusão de cada item passam
# milissegundos (segundos numa lista de centenas).
def excluir_notas(dados, usuario):
    """2ª confirmação: exclui as notas do resumo conferido (uma por vez, como o programa)."""
    ids = _ids(dados, 'nota', 'notas')
    assinatura = dados.get('assinatura') if isinstance(dados, dict) else None
    excluidas, falhas, devolvidos, xml_falhou = [], [], 0, 0
    with _TRAVA:
        resumo, chaves = _resumo_notas(ids)
        _conferir_assinatura(resumo, assinatura, 'notas')
        numeros = {l['id']: l['nf'] for l in resumo['linhas']}
        try:
            for nid in resumo['ids']:
                if not _excluir_um(database.excluir_nota_fiscal_entrada, nid, 'a nota'):
                    falhas.append(nid)
                    continue
                excluidas.append(nid)
                chave = chaves.get(nid)
                if chave:
                    tinha = _tem_xml(chave)
                    if _devolver_xml(chave, nid):
                        devolvidos += 1
                    elif tinha:             # a confirmação prometeu que ele voltava
                        xml_falhou += 1
        finally:        # quem excluiu o quê vai para o log mesmo se algo inesperado parar no meio do caminho
            if excluidas:
                logger.info(f"[ESTOQUE WEB] {_quem(usuario)} excluiu {len(excluidas)} nota(s) fiscal(is) na Administração: "
                            + ", ".join(f"ID {i} (NF {numeros.get(i) or '?'})" for i in excluidas)
                            + f"; {devolvidos} XML(s) voltaram para a lista"
                            + (f" ({xml_falhou} não voltaram: veja o aviso logo acima)" if xml_falhou else "") + ".")
            if falhas:
                logger.error(f"[ESTOQUE WEB] administração: não consegui excluir as notas {falhas} (o motivo está logo acima).")
    if not excluidas:
        raise ErroEstoque("Não consegui excluir as notas (o banco não respondeu). Nada foi apagado. Tente de novo; "
                          "se continuar, veja o log.", 503)
    total = len(resumo['ids'])
    texto_xml = (f" {devolvidos} XML(s) voltaram para '🧾 Notas' (notas baixadas da SEFAZ) para lançar de novo."
                 if devolvidos else "")
    if xml_falhou:
        texto_xml += (f" ⚠️ {xml_falhou} XML(s) não voltaram para a lista (veja o log do servidor; a nota foi excluída "
                      f"mesmo assim).")
    return {'excluidas': excluidas, 'falhas': falhas, 'xml_devolvidos': devolvidos, 'xml_falhou': xml_falhou,
            'parcial': bool(falhas), 'mensagem': f"{len(excluidas)} de {total} nota(s) excluída(s) com sucesso.{texto_xml}"}


# ------------------------------------------------------------------------------
# 📝 Contagens
# ------------------------------------------------------------------------------
def contagens():
    """A lista da direita do programa (a mais nova primeiro), com os mesmos números da aba 📝 Contagens."""
    d = GC.listar()
    return {'contagens': d['contagens'], 'hoje': d['hoje']}


def _resumo_contagens(ids):
    try:
        todas = {int(c['id']): c for c in GC.listar()['contagens']}
    except ErroEstoque as e:
        if e.status == 503:         # o banco (ou os valores fechados) não respondeu: nada é apagado
            raise ErroEstoque(MSG_FECHADOS, 503)
        raise
    linhas = [todas[i] for i in ids if i in todas]
    fechadas = [{'id': c['id'], 'valor_txt': c['fechado']['valor_txt']} for c in linhas if c.get('fechado')]
    return {
        'tipo': 'contagens', 'ids': [c['id'] for c in linhas], 'faltando': [i for i in ids if i not in todas],
        'linhas': [{'id': c['id'], 'data': c['data'], 'data_br': _data_br(c['data']), 'nome': c['nome'],
                    'responsavel': c['responsavel'], 'itens': c['itens'], 'avulsos': c['avulsos'],
                    'fechado': c['fechado']['valor_txt'] if c.get('fechado') else None} for c in linhas],
        'fechadas': fechadas,
        # muda se outra pessoa excluiu uma delas, se ela ganhou itens ou o valor fechado
        'assinatura': _assinatura([[c['id'], c['itens'], c['avulsos'], c['fechado']['valor'] if c.get('fechado') else None]
                                   for c in linhas]),
    }


def conferir_contagens(dados):
    """1ª confirmação: o que vai ser apagado e o aviso do 🔒 valor do estoque fechado."""
    return _resumo_contagens(_ids(dados, 'contagem', 'contagens'))


def excluir_contagens(dados, usuario):
    """2ª confirmação: exclui as contagens do resumo conferido (uma por vez, como o programa)."""
    ids = _ids(dados, 'contagem', 'contagens')
    assinatura = dados.get('assinatura') if isinstance(dados, dict) else None
    excluidas, falhas = [], []
    with _TRAVA:
        resumo = _resumo_contagens(ids)
        _conferir_assinatura(resumo, assinatura, 'contagens')
        info = {c['id']: c for c in resumo['linhas']}
        try:
            for cid in resumo['ids']:
                (excluidas if _excluir_um(database.excluir_contagem_estoque, cid, 'a contagem') else falhas).append(cid)
        finally:        # quem excluiu o quê vai para o log mesmo se algo inesperado parar no meio do caminho
            if excluidas:
                logger.info(f"[ESTOQUE WEB] {_quem(usuario)} excluiu {len(excluidas)} contagem(ns) na Administração: "
                            + ", ".join(f"ID {i} ({info[i]['nome']} de {info[i]['data_br']}"
                                        + (f", valor fechado {info[i]['fechado']} apagado" if info[i]['fechado'] else "")
                                        + ")" for i in excluidas) + ".")
            if falhas:
                logger.error(f"[ESTOQUE WEB] administração: não consegui excluir as contagens {falhas} (o motivo está logo acima).")
    if not excluidas:
        raise ErroEstoque("Não consegui excluir as contagens (o banco não respondeu). Nada foi apagado. Tente de novo; "
                          "se continuar, veja o log.", 503)
    total = len(resumo['ids'])
    return {'excluidas': excluidas, 'falhas': falhas, 'parcial': bool(falhas),
            'mensagem': f"{len(excluidas)} de {total} contagem(ns) excluída(s) com sucesso."}


# ------------------------------------------------------------------------------
# 💾 Backup do estoque em Excel
# ------------------------------------------------------------------------------
def _valor_backup(v):
    """O valor do banco como ele é: números continuam números (sem arredondar), datas em AAAA-MM-DD HH:MM:SS, o resto
    em texto (EAN, CNPJ e número da nota continuam texto: o zero da frente não some). Vazio (NULL) = célula vazia."""
    if v is None:
        return None
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, (int, Decimal)):
        return v if not isinstance(v, Decimal) or v.is_finite() else str(v)
    if isinstance(v, float):
        return v if math.isfinite(v) else str(v)
    if isinstance(v, datetime):
        return v.strftime('%Y-%m-%d %H:%M:%S')
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray, memoryview)):
        return '0x' + bytes(v).hex()
    return str(v)


def _tabelas_extras():
    """{tabela: (colunas, linhas)} das tabelas que o backup do programa não leva (ele leva só o que o ☢️ Apagar tudo
    mexe), se existirem. Qualquer falha LEVANTA ERRO: um backup pela metade não é backup."""
    conn = database.get_db_connection()
    if not conn:
        raise Exception("Falha de conexão com o banco de dados.")
    try:
        cursor = conn.cursor()
        resultado = {}
        for tabela in TABELAS_EXTRAS:
            if not database._tabela_existe(cursor, tabela):
                continue
            cursor.execute(f"SELECT * FROM {tabela}")
            colunas = [d[0] for d in cursor.description]
            resultado[tabela] = (colunas, [tuple(r) for r in cursor.fetchall()])
        return resultado
    finally:
        conn.close()


# 🏷️ o Cadastro Franquia (preenchido à mão) e as rotinas do app (o nome e os dias: os itens já vão no do programa)
TABELAS_EXTRAS = ('CadastroFranquia', 'CompraRotinas')


def backup(usuario=None, agora=None):
    """(bytes do .xlsx, nome) com TODAS as tabelas do estoque, como estão no banco."""
    try:
        # com a trava das exclusões: o backup "antes de excluir" não pega uma exclusão no meio (a nota sem os itens)
        with _TRAVA:
            tabelas = dict(database.exportar_tabelas_estoque())
            for tabela, dados in _tabelas_extras().items():
                tabelas.setdefault(tabela, dados)
    except Exception as e:
        logger.error(f"[ESTOQUE WEB] backup do estoque pedido por {_quem(usuario)}: {e}", exc_info=True)
        raise ErroEstoque(MSG_BACKUP, 503)
    agora = agora or datetime.now()
    limite = planilha_xlsx.MAX_LINHAS
    abas, resumo, total_linhas = [], [], 0
    for tabela, (colunas, linhas) in tabelas.items():
        colunas = [str(c) for c in colunas]
        segredo = {i for i, c in enumerate(colunas) if _COLUNA_SEGREDO.search(c)}
        linhas = [[('(fora do backup)' if i in segredo and v is not None else _valor_backup(v)) for i, v in enumerate(l)]
                  for l in linhas]
        larguras = []
        for i, c in enumerate(colunas):
            maior = max([len(str(l[i])) for l in linhas[:300] if i < len(l) and l[i] is not None] or [0])
            larguras.append(max(8, min(50, max(len(c) + 2, maior + 1))))
        # 'int' = número sem formato (o valor inteiro, sem arredondar); texto numa coluna de número continua texto
        cols = [(c, 'int', larguras[i]) for i, c in enumerate(colunas)]
        partes = [linhas[k:k + limite] for k in range(0, len(linhas), limite)] or [[]]
        for parte in partes:               # tabela com mais de 100 mil linhas: continua nas abas "Tabela (2)", ...
            abas.append({'nome': tabela, 'colunas': cols, 'linhas': parte, 'quebras': True})   # o Enter continua Enter
        obs = []
        if len(partes) > 1:
            obs.append(f"dividida em {len(partes)} abas ({limite:,} linhas cada)".replace(',', '.'))
        if segredo:
            obs.append("coluna(s) " + ", ".join(colunas[i] for i in sorted(segredo)) + " fora do backup (senha/código)")
        resumo.append([tabela, len(linhas), '; '.join(obs)])
        total_linhas += len(linhas)
    resumo.append([f"Gerado em {agora:%d/%m/%Y %H:%M}", total_linhas,
                   "As tabelas do estoque como estão no banco: as do backup que o programa do PC faz antes do ☢️ Apagar "
                   "tudo, mais o 🏷️ Cadastro Franquia e as rotinas do app."])
    abas.insert(0, {'nome': 'Resumo', 'colunas': [('Tabela', 'texto', 34), ('Linhas', 'int', 10), ('Observação', 'texto', 70)],
                    'linhas': resumo, 'negrito': {len(resumo) - 1}})
    conteudo = planilha_xlsx.gerar(abas)
    logger.info(f"[ESTOQUE WEB] {_quem(usuario)} baixou o backup do estoque em Excel ({len(tabelas)} tabelas, "
                f"{total_linhas} linhas).")
    return conteudo, f"backup_estoque_{agora:%Y-%m-%d_%H%M%S}.xlsx"
