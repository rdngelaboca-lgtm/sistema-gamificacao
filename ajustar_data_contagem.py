# -*- coding: utf-8 -*-
# ==============================================================================
# 📅 AJUSTAR A DATA DE UMA CONTAGEM DE ESTOQUE (com backup e volta) — 01/2027
# ==============================================================================
# Muda SÓ a data (ContagensEstoque.DataContagem) de UMA contagem. Não mexe nas quantidades, nos itens, no
# valor fechado (💰 Valor do estoque) nem nas outras contagens. O programa do PC e a Web não têm esse botão.
# Feito para a contagem 94 ("Consolidado 30/09/2026"), feita em 30/09/2026 e gravada com 09/10/2026 (a junção
# das contagens usa a data mais nova entre as que foram juntadas).
#
# Rodar no servidor, na pasta do projeto:
#   venv_gamificacao/bin/python ajustar_data_contagem.py 94
#       -> só MOSTRA a contagem 94 (data, nome, itens, valor fechado). Não muda nada.
#   venv_gamificacao/bin/python ajustar_data_contagem.py 94 30/09/2026 --era 09/10/2026
#       -> confere que a 94 está HOJE com 09/10/2026, grava o backup em backups_contagens/ e muda a data
#          para 30/09/2026 (o horário gravado, se houver, continua o mesmo). Com outra data, não muda nada.
#   venv_gamificacao/bin/python ajustar_data_contagem.py --voltar backups_contagens/contagem_94_....json
#       -> devolve a data exata que está no backup (só se a contagem ainda estiver com a data do ajuste).
#
# O 💰 Valor do estoque usa os custos ATÉ a data da contagem: aberto, passa a usar os custos até a data
# nova; FECHADO, o valor gravado continua o mesmo (para recalcular: 🔓 Reabrir e fechar de novo).
# ==============================================================================
import argparse
import json
import logging
import os
import sys
from datetime import date, datetime
from decimal import Decimal

import database

logger = logging.getLogger("ajustar_data_contagem")
PASTA_BACKUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backups_contagens")
PROGRAMA = "venv_gamificacao/bin/python ajustar_data_contagem.py"


class Recusa(Exception):
    """Algo não confere: nada foi alterado."""


def _ler_data(texto, nome):
    t = (texto or "").strip()
    for formato in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(t, formato).date()
        except ValueError:
            pass
    raise Recusa(f"{nome} inválida: '{texto}'. Use DD/MM/AAAA (ex.: 30/09/2026). Nada foi alterado.")


def _br(d):
    return d.strftime("%d/%m/%Y")


def _separar(valor):
    """O valor de DataContagem -> (dia, horário ou None, tipo). DATETIME vem como datetime e DATE como date
    (drivers antigos devolvem DATE como texto 'AAAA-MM-DD')."""
    if isinstance(valor, datetime):
        return valor.date(), valor.time(), "datetime"
    if isinstance(valor, date):
        return valor, None, "date"
    if isinstance(valor, str):
        t = valor.strip().replace("T", " ")
        try:
            if len(t) > 10:
                dt = datetime.fromisoformat(t[:26])
                return dt.date(), dt.time(), "datetime"
            return date.fromisoformat(t), None, "date"
        except ValueError:
            pass
    raise Recusa(f"A data gravada na contagem tem um formato inesperado ({valor!r}). Nada foi alterado.")


def _montar(dia, hora, tipo):
    """O valor a gravar: o mesmo tipo do que estava (DATETIME mantém o horário)."""
    return datetime.combine(dia, hora) if tipo == "datetime" else dia


def _conectar():
    conn = database.get_db_connection()
    if not conn:
        raise Recusa("Não consegui conectar no banco de dados (veja o log). Nada foi alterado.")
    return conn


def _cabecalho(cur, cid):
    cur.execute("SELECT ContagemID, DataContagem, FuncionarioID, NomeContagem FROM ContagensEstoque "
                "WHERE ContagemID = ?", cid)
    linha = cur.fetchone()
    if not linha:
        raise Recusa(f"Não existe contagem com o ID {cid}. Nada foi alterado.")
    return linha


def _itens(cur, cid):
    cur.execute("SELECT ProdutoID, QuantidadeContada, NomeAvulso, EANAvulso FROM ItensContagemEstoque "
                "WHERE ContagemID = ?", cid)
    itens = [(r[0], None if r[1] is None else str(r[1]), r[2], r[3]) for r in cur.fetchall()]
    return sorted(itens, key=repr)


def _soma(itens):
    return sum((Decimal(q) for _, q, _, _ in itens if q is not None), Decimal("0"))


def _todas(cur):
    cur.execute("SELECT ContagemID, DataContagem, NomeContagem FROM ContagensEstoque")
    return {int(r[0]): (str(r[1]), r[2]) for r in cur.fetchall()}


def _valor_fechado(cur, cid):
    cur.execute("SELECT COUNT(*) FROM sys.tables WHERE name = 'ValorEstoqueFechamento'")
    if not cur.fetchone()[0]:
        return None
    cur.execute("SELECT ValorTotal, DataFechamento FROM ValorEstoqueFechamento WHERE ContagemID = ?", cid)
    linha = cur.fetchone()
    return None if not linha else {"valor": str(linha[0]), "fechado_em": str(linha[1])}


def _mostrar(cid, nome, dia, itens, fechado):
    print(f"📦 Contagem {cid}: {nome}")
    print(f"   Data gravada: {_br(dia)}")
    print(f"   Itens: {len(itens)} (soma das quantidades: {_soma(itens)})")
    if fechado:
        print(f"   💰 Valor do estoque: FECHADO (R$ {fechado['valor']}, fechado em {fechado['fechado_em'][:16]})")
    else:
        print("   💰 Valor do estoque: aberto (calculado na hora)")


def _trocar(conn, cur, cid, valor_novo, dia_atual, dia_novo):
    """UPDATE só na data desta contagem, e só se ela ainda estiver no dia esperado. Confere antes do COMMIT."""
    cur.execute("UPDATE ContagensEstoque SET DataContagem = ? WHERE ContagemID = ? AND CONVERT(DATE, DataContagem) = ?",
                valor_novo, cid, dia_atual)
    if cur.rowcount not in (1, -1):
        conn.rollback()
        raise Recusa("O banco não confirmou a troca (a contagem mudou agora?). Nada foi alterado.")
    dia_gravado = _separar(_cabecalho(cur, cid)[1])[0]
    if dia_gravado != dia_novo:
        conn.rollback()
        raise Recusa("O banco não confirmou a troca. Nada foi alterado.")
    conn.commit()


def _conferir(cid, dia_esperado, itens_antes, todas_antes):
    """Lê de novo, numa conexão nova: a data nova, os mesmos itens e as outras contagens iguais."""
    conn = _conectar()
    try:
        cur = conn.cursor()
        dia = _separar(_cabecalho(cur, cid)[1])[0]
        itens = _itens(cur, cid)
        todas = _todas(cur)
    finally:
        conn.close()
    outras_antes = {k: v for k, v in todas_antes.items() if k != cid}
    outras = {k: v for k, v in todas.items() if k != cid}
    ok_data, ok_itens, ok_outras = dia == dia_esperado, itens == itens_antes, outras == outras_antes
    print(f"   {'✅' if ok_data else '❌'} data agora: {_br(dia)}")
    print(f"   {'✅' if ok_itens else '❌'} itens e quantidades iguais: {len(itens)} itens, soma {_soma(itens)}")
    print(f"   {'✅' if ok_outras else '❌'} as outras {len(outras)} contagens continuam iguais")
    return ok_data and ok_itens and ok_outras


def _gravar_backup(dados, cid):
    os.makedirs(PASTA_BACKUP, exist_ok=True)
    base = os.path.join(PASTA_BACKUP, f"contagem_{cid}_{datetime.now():%Y%m%d_%H%M%S}")
    caminho, n = base + ".json", 1
    while os.path.exists(caminho):
        n += 1
        caminho = f"{base}_{n}.json"
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    return caminho


def mostrar(cid):
    conn = _conectar()
    try:
        cur = conn.cursor()
        _, valor, _, nome = _cabecalho(cur, cid)
        _mostrar(cid, nome, _separar(valor)[0], _itens(cur, cid), _valor_fechado(cur, cid))
    finally:
        conn.close()
    print("(Só mostrei: nada foi alterado.)")
    return 0


def ajustar(cid, dia_novo, dia_era):
    conn = _conectar()
    try:
        cur = conn.cursor()
        _, valor, funcionario, nome = _cabecalho(cur, cid)
        dia, hora, tipo = _separar(valor)
        itens, fechado, todas = _itens(cur, cid), _valor_fechado(cur, cid), _todas(cur)
        _mostrar(cid, nome, dia, itens, fechado)
        if dia == dia_novo:
            print(f"✅ A contagem {cid} já está com {_br(dia_novo)}: nada a fazer.")
            return 0
        if dia != dia_era:
            raise Recusa(f"A contagem {cid} está com {_br(dia)}, e não com {_br(dia_era)} (o --era). "
                         "Confira o ID e as datas. Nada foi alterado.")
        original = _montar(dia, hora, tipo)
        arquivo = _gravar_backup({
            "o_que_e": "Backup da contagem de estoque antes de mudar a data (ajustar_data_contagem.py).",
            "feito_em": datetime.now().isoformat(timespec="seconds"),
            "contagem_id": cid, "nome": nome, "funcionario_id": funcionario,
            "data_original": {"tipo": tipo, "iso": original.isoformat()},
            "data_nova": dia_novo.isoformat(),
            "valor_fechado": fechado,
            "itens_colunas": ["ProdutoID", "QuantidadeContada", "NomeAvulso", "EANAvulso"],
            "itens": itens, "qtd_itens": len(itens), "soma_quantidades": str(_soma(itens)),
            "todas_as_contagens": {str(k): {"data": v[0], "nome": v[1]} for k, v in sorted(todas.items())},
        }, cid)
        print(f"💾 Backup gravado: {os.path.relpath(arquivo)}")
        _trocar(conn, cur, cid, _montar(dia_novo, hora, tipo), dia, dia_novo)
    finally:
        conn.close()
    logger.info(f"[AJUSTE MANUAL] contagem {cid} '{nome}': data {_br(dia)} -> {_br(dia_novo)} "
                f"(só a data; backup: {os.path.basename(arquivo)}).")
    print(f"📅 Data da contagem {cid} mudada: {_br(dia)} -> {_br(dia_novo)}")
    tudo_ok = _conferir(cid, dia_novo, itens, todas)
    if fechado:
        print(f"   ℹ️ O valor FECHADO (R$ {fechado['valor']}) continua o mesmo. Para recalcular com os custos até "
              f"{_br(dia_novo)}: Gestão › 📦 Estoque › 💰 Valor do estoque › 🔓 Reabrir e fechar de novo.")
    print(f"\nPara voltar à data antiga ({_br(dia)}):\n  {PROGRAMA} --voltar {os.path.relpath(arquivo)}")
    return 0 if tudo_ok else 1


def voltar(arquivo):
    try:
        with open(arquivo, encoding="utf-8") as f:
            dados = json.load(f)
        cid = int(dados["contagem_id"])
        tipo, iso = dados["data_original"]["tipo"], dados["data_original"]["iso"]
        original = datetime.fromisoformat(iso) if tipo == "datetime" else date.fromisoformat(iso)
        dia_original = original.date() if isinstance(original, datetime) else original
        dia_ajuste = date.fromisoformat(dados["data_nova"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Recusa(f"Não consegui ler o backup '{arquivo}' ({type(e).__name__}). Nada foi alterado.")
    conn = _conectar()
    try:
        cur = conn.cursor()
        _, valor, _, nome = _cabecalho(cur, cid)
        dia = _separar(valor)[0]
        itens, todas = _itens(cur, cid), _todas(cur)
        _mostrar(cid, nome, dia, itens, _valor_fechado(cur, cid))
        if dia == dia_original:
            print(f"✅ A contagem {cid} já está com a data antiga ({_br(dia_original)}): nada a fazer.")
            return 0
        if dia != dia_ajuste:
            raise Recusa(f"A contagem {cid} está com {_br(dia)}, e não com {_br(dia_ajuste)} (a data que o ajuste "
                         "gravou). Alguém mudou de novo? Nada foi alterado.")
        _trocar(conn, cur, cid, original, dia, dia_original)
    finally:
        conn.close()
    logger.info(f"[AJUSTE MANUAL] contagem {cid} '{nome}': data VOLTOU {_br(dia)} -> {_br(dia_original)} "
                f"(backup: {os.path.basename(arquivo)}).")
    print(f"↩️ Data da contagem {cid} voltou: {_br(dia)} -> {_br(dia_original)}")
    return 0 if _conferir(cid, dia_original, itens, todas) else 1


def main(argv=None):
    p = argparse.ArgumentParser(description="Muda só a data de uma contagem de estoque, com backup e volta.")
    p.add_argument("contagem_id", nargs="?", type=int, help="ID da contagem (ex.: 94)")
    p.add_argument("data_nova", nargs="?", help="data certa, DD/MM/AAAA (ex.: 30/09/2026)")
    p.add_argument("--era", help="a data que a contagem tem HOJE, DD/MM/AAAA (trava de segurança)")
    p.add_argument("--voltar", metavar="BACKUP.json", help="devolve a data que está no backup")
    a = p.parse_args(argv)
    try:
        if a.voltar:
            if a.contagem_id is not None or a.data_nova or a.era:
                raise Recusa("Com --voltar, passe só o arquivo do backup. Nada foi alterado.")
            return voltar(a.voltar)
        if a.contagem_id is None:
            p.print_help()
            return 1
        if not a.data_nova:
            return mostrar(a.contagem_id)
        if not a.era:
            raise Recusa("Falta o --era com a data que a contagem tem hoje (ex.: --era 09/10/2026). "
                         "Nada foi alterado.")
        return ajustar(a.contagem_id, _ler_data(a.data_nova, "Data nova"), _ler_data(a.era, "Data do --era"))
    except Recusa as e:
        print(f"⛔ {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
