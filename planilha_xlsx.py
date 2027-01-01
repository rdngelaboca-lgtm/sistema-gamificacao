"""Planilha do Excel (.xlsx) feita pelo próprio servidor, sem biblioteca de fora (o arquivo .xlsx é um .zip com XML dentro).

Usada pela Gestão › 📦 Estoque para baixar a folha de contagem e o valor do estoque (o programa do PC usa o pandas, que
o servidor não precisa ter).

    gerar([{'nome': 'Itens', 'colunas': [('Produto', 'texto', 40), ('Valor (R$)', 'reais', 14)],
            'linhas': [['Leite', Decimal('12.5')], ...], 'negrito': {indice_da_linha, ...}}])  ->  bytes

Tipos de coluna: 'texto', 'int', 'qtd' (até 3 casas), 'reais' (2 casas), 'custo' (4 casas). Vazio (None ou '') = célula
vazia. Um texto numa coluna de número vira texto (ex.: '__________' para escrever à mão). O Enter e o Tab de um texto
viram espaço (uma linha por célula), menos na aba com 'quebras': True (o backup do estoque).
"""
import io
import re
import unicodedata
import zipfile
from datetime import datetime
from decimal import Decimal, InvalidOperation
from xml.sax.saxutils import escape

# caracteres que o XML não aceita (o Excel diz "arquivo corrompido"): controles, U+FFFE/U+FFFF e pedaços de emoji soltos
_INVALIDOS = re.compile('[^\u0009\u000a\u000d\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]|[\u007f-\u009f]')
_ESTILO = {'titulo': 1, 'reais': 2, 'custo': 3, 'qtd': 4, 'int': 0, 'texto': 0,
           'n_texto': 5, 'n_reais': 6, 'n_custo': 7, 'n_qtd': 8, 'n_int': 5}
MAX_LINHAS = 100000


def _limpo(texto, quebras=False):
    t = str(texto)
    if quebras:             # (o backup do estoque) o texto como está no banco: o Enter continua Enter
        t = t.replace('\r\n', '\n').replace('\r', '\n')
    else:
        t = t.replace('\r\n', ' ').replace('\n', ' ').replace('\r', ' ').replace('\t', ' ')
    return _INVALIDOS.sub('', t)[:32000]          # o Excel aceita até 32.767 letras numa célula


def _coluna(n):
    """0 -> A, 25 -> Z, 26 -> AA."""
    letras = ''
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        letras = chr(65 + r) + letras
    return letras


def _numero(valor):
    """Texto do número para o XML (sem notação científica) ou None se não for número de verdade."""
    if isinstance(valor, bool):
        return None
    try:
        d = valor if isinstance(valor, Decimal) else Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not d.is_finite():
        return None
    texto = format(d.normalize(), 'f')
    return texto if texto not in ('-0', '') else '0'


def _celula(ref, valor, tipo, negrito, quebras=False):
    if valor is None or valor == '':
        return ''
    estilo = _ESTILO[('n_' if negrito else '') + tipo] if tipo != 'titulo' else _ESTILO['titulo']
    if tipo not in ('texto', 'titulo') and not isinstance(valor, str):
        num = _numero(valor)
        if num is None:                  # NaN, infinito ou coisa que não é número: célula vazia
            return ''
        s = f' s="{estilo}"' if estilo else ''
        return f'<c r="{ref}"{s}><v>{num}</v></c>'
    texto = _limpo(valor, quebras)
    if not texto:
        return ''
    estilo = _ESTILO['titulo'] if tipo == 'titulo' else (_ESTILO['n_texto'] if negrito else 0)
    s = f' s="{estilo}"' if estilo else ''
    espaco = ' xml:space="preserve"' if texto != texto.strip() else ''
    return f'<c r="{ref}"{s} t="inlineStr"><is><t{espaco}>{escape(texto)}</t></is></c>'


def _aba_xml(aba):
    colunas = aba['colunas']
    linhas = list(aba.get('linhas') or [])[:MAX_LINHAS]
    negrito = set(aba.get('negrito') or ())
    quebras = bool(aba.get('quebras'))
    cols = ''.join(f'<col min="{i + 1}" max="{i + 1}" width="{max(4, min(80, int(c[2] if len(c) > 2 else 14)))}" customWidth="1"/>'
                   for i, c in enumerate(colunas))
    partes = ['<row r="1">' + ''.join(_celula(f'{_coluna(i)}1', c[0], 'titulo', False) for i, c in enumerate(colunas)) + '</row>']
    for n, linha in enumerate(linhas):
        r = n + 2
        celulas = ''.join(_celula(f'{_coluna(i)}{r}', v, colunas[i][1] if i < len(colunas) else 'texto', n in negrito, quebras)
                          for i, v in enumerate(linha))
        partes.append(f'<row r="{r}">{celulas}</row>')
    painel = ('<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
              'state="frozen"/></sheetView></sheetViews>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'{painel}<sheetFormatPr defaultRowHeight="15"/><cols>{cols}</cols><sheetData>{"".join(partes)}</sheetData>'
            '<pageMargins left="0.5" right="0.5" top="0.6" bottom="0.6" header="0.3" footer="0.3"/></worksheet>')


_ESTILOS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<numFmts count="3"><numFmt numFmtId="164" formatCode="#,##0.00"/><numFmt numFmtId="165" formatCode="#,##0.0000"/>'
            '<numFmt numFmtId="166" formatCode="#,##0.###"/></numFmts>'
            '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
            '<fill><patternFill patternType="solid"><fgColor rgb="FFE8F1EE"/><bgColor indexed="64"/></patternFill></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="9">'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
            '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
            '<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
            '<xf numFmtId="166" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
            '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
            '<xf numFmtId="164" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyNumberFormat="1"/>'
            '<xf numFmtId="165" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyNumberFormat="1"/>'
            '<xf numFmtId="166" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyNumberFormat="1"/>'
            '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


def _nome_aba(nome, usados):
    n = re.sub(r'[\[\]:*?/\\]', ' ', _limpo(nome or 'Planilha')).strip().strip("'")[:31] or 'Planilha'
    base, k = n, 2
    while n.lower() in usados:
        sufixo = f' ({k})'
        n = base[:31 - len(sufixo)] + sufixo
        k += 1
    usados.add(n.lower())
    return n


def gerar(abas):
    """Lista de abas -> bytes do arquivo .xlsx."""
    if not abas:
        raise ValueError("planilha sem abas")
    usados = set()
    nomes = [_nome_aba(a.get('nome'), usados) for a in abas]
    agora = datetime.now().strftime('%Y-%m-%dT%H:%M:%SZ')
    tipos = ''.join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
                    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                    for i in range(len(abas)))
    arquivos = {
        '[Content_Types].xml': ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                                '<Default Extension="xml" ContentType="application/xml"/>'
                                '<Override PartName="/xl/workbook.xml" '
                                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                                '<Override PartName="/xl/styles.xml" '
                                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                                '<Override PartName="/docProps/core.xml" '
                                'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
                                f'{tipos}</Types>'),
        '_rels/.rels': ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                        'Target="xl/workbook.xml"/>'
                        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
                        'Target="docProps/core.xml"/></Relationships>'),
        'docProps/core.xml': ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                              '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                              'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
                              'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                              '<dc:creator>Sistema Gela Boca</dc:creator>'
                              f'<dcterms:created xsi:type="dcterms:W3CDTF">{agora}</dcterms:created></cp:coreProperties>'),
        'xl/workbook.xml': ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                            + ''.join(f'<sheet name="{escape(n, {chr(34): "&quot;"})}" sheetId="{i + 1}" r:id="rId{i + 1}"/>'
                                      for i, n in enumerate(nomes))
                            + '</sheets></workbook>'),
        'xl/_rels/workbook.xml.rels': ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                                       '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                       + ''.join(f'<Relationship Id="rId{i + 1}" '
                                                 'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                                                 f'Target="worksheets/sheet{i + 1}.xml"/>' for i in range(len(abas)))
                                       + f'<Relationship Id="rId{len(abas) + 1}" '
                                         'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
                                         'Target="styles.xml"/></Relationships>'),
        'xl/styles.xml': _ESTILOS,
    }
    for i, aba in enumerate(abas):
        arquivos[f'xl/worksheets/sheet{i + 1}.xml'] = _aba_xml(aba)
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, 'w', zipfile.ZIP_DEFLATED) as z:
        for nome, conteudo in arquivos.items():
            z.writestr(nome, conteudo.encode('utf-8'))
    return saida.getvalue()


def nome_arquivo(texto, extensao='.xlsx'):
    """Nome de arquivo seguro para baixar (sem / \\ : * ? " < > | e sem controles)."""
    t = _limpo(texto or 'planilha')
    t = re.sub(r'[\\/:*?"<>|]+', '-', t)
    t = re.sub(r'\s+', '_', t).strip('._-') or 'planilha'
    return t[:120] + extensao


def nome_ascii(nome):
    """O mesmo nome sem acentos (para o filename= do download, que só aceita letras simples)."""
    t = unicodedata.normalize('NFKD', str(nome or ''))
    t = ''.join(c for c in t if not unicodedata.combining(c)).encode('ascii', 'ignore').decode('ascii')
    t = re.sub(r'[^A-Za-z0-9._-]+', '_', t).strip('._') or 'planilha'
    return t if '.' in t else t + '.xlsx'
