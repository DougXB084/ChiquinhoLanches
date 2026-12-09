"""Exportação do relatório para Excel (.xlsm)."""

import zipfile
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

TIPO_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
TIPO_XLSM = "application/vnd.ms-excel.sheet.macroEnabled.main+xml"
MIME_XLSM = "application/vnd.ms-excel.sheet.macroEnabled.12"

FORMATO_REAL = '"R$" #,##0.00'
CABECALHO_FUNDO = PatternFill("solid", fgColor="B91C1C")
CABECALHO_FONTE = Font(bold=True, color="FFFFFF")


def _cabecalho(planilha, linha, titulos):
    for coluna, titulo in enumerate(titulos, start=1):
        celula = planilha.cell(row=linha, column=coluna, value=titulo)
        celula.font = CABECALHO_FONTE
        celula.fill = CABECALHO_FUNDO
        celula.alignment = Alignment(horizontal="center")


def _larguras(planilha, larguras):
    for coluna, largura in enumerate(larguras, start=1):
        planilha.column_dimensions[get_column_letter(coluna)].width = largura


def gerar_xlsm(relatorio):
    """Devolve os bytes de uma pasta de trabalho .xlsm com o relatório.

    O arquivo não contém macros: o formato .xlsm é obtido marcando a pasta de
    trabalho como "habilitada para macros", o que o Excel aceita normalmente.
    """
    pasta = Workbook()

    # --- Resumo
    resumo = pasta.active
    resumo.title = "Resumo"
    resumo["A1"] = "Relatório de vendas — Chiquinho Lanches"
    resumo["A1"].font = Font(bold=True, size=14)
    linhas = [
        ("Período", f"{relatorio.inicio:%d/%m/%Y} a {relatorio.fim:%d/%m/%Y}", None),
        ("Ganhos totais", relatorio.ganhos_totais, FORMATO_REAL),
        ("Média de ganhos por dia", relatorio.media_por_dia, FORMATO_REAL),
        ("Dias considerados na média", relatorio.dias_periodo, None),
        (
            "Item mais pedido",
            relatorio.nome_item_mais_pedido or "Nenhum pedido entregue no período",
            None,
        ),
        ("Unidades do item mais pedido", relatorio.quantidade_item_mais_pedido, None),
        ("Pedidos entregues", relatorio.pedidos_entregues, None),
        ("Pedidos cancelados", relatorio.pedidos_cancelados, None),
        ("Pedidos em andamento", relatorio.pedidos_em_andamento, None),
        ("Dias com vendas", relatorio.dias_com_vendas, None),
    ]
    for posicao, (rotulo, valor, formato) in enumerate(linhas, start=3):
        resumo.cell(row=posicao, column=1, value=rotulo).font = Font(bold=True)
        celula = resumo.cell(row=posicao, column=2, value=valor)
        celula.alignment = Alignment(horizontal="left")
        if formato:
            celula.number_format = formato
    resumo.cell(
        row=len(linhas) + 4,
        column=1,
        value="Ganhos = soma dos pedidos entregues. Cancelados e em andamento não entram.",
    ).font = Font(italic=True, color="64748B")
    _larguras(resumo, [34, 42])

    # --- Por dia
    por_dia = pasta.create_sheet("Por dia")
    _cabecalho(por_dia, 1, ["Data", "Pedidos entregues", "Ganhos"])
    for numero, linha in enumerate(relatorio.por_dia, start=2):
        por_dia.cell(row=numero, column=1, value=linha["dia"]).number_format = "DD/MM/YYYY"
        por_dia.cell(row=numero, column=2, value=linha["pedidos"])
        por_dia.cell(row=numero, column=3, value=linha["ganhos"]).number_format = FORMATO_REAL
    _larguras(por_dia, [14, 20, 16])

    # --- Itens
    itens = pasta.create_sheet("Itens mais pedidos")
    _cabecalho(itens, 1, ["Posição", "Item", "Quantidade", "Valor total", "Situação no cardápio"])
    for numero, item in enumerate(relatorio.ranking, start=2):
        itens.cell(row=numero, column=1, value=numero - 1)
        itens.cell(row=numero, column=2, value=item.nome)
        itens.cell(row=numero, column=3, value=item.quantidade)
        itens.cell(row=numero, column=4, value=item.valor).number_format = FORMATO_REAL
        itens.cell(
            row=numero, column=5, value="No cardápio" if item.no_cardapio else "Fora do cardápio"
        )
    _larguras(itens, [10, 32, 14, 16, 22])

    bruto = BytesIO()
    pasta.save(bruto)
    return _marcar_como_xlsm(bruto.getvalue())


def _marcar_como_xlsm(conteudo_xlsx):
    """Troca o tipo do documento principal para o de pasta com macros."""
    saida = BytesIO()
    with zipfile.ZipFile(BytesIO(conteudo_xlsx)) as origem, zipfile.ZipFile(
        saida, "w", zipfile.ZIP_DEFLATED
    ) as destino:
        for item in origem.infolist():
            dados = origem.read(item.filename)
            if item.filename == "[Content_Types].xml":
                dados = dados.replace(TIPO_XLSX.encode(), TIPO_XLSM.encode())
            destino.writestr(item, dados)
    return saida.getvalue()
