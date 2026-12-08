"""Exportação da conferência da FS12 em Excel."""

from io import BytesIO

from xlsxwriter import Workbook

from esocial import exibicao
from fs12 import ZERO


COL_MES = 'Mês de referência'
COL_FOLHA = 'Folha e 13º'
COL_CPP = 'CPP paga'
COL_FGTS = 'FGTS pago'
COL_PGDAS = 'Folha a informar no PGDAS-D'
COL_STATUS = 'Situação'
COL_ORIGEM = 'Origem da folha'
COL_COMPETENCIA = 'Folha calculada por competência'
NOTA_COMPETENCIA = ('Comparativo por competência: soma da folha e do 13º dos demonstrativos '
                    'com recibo e rubricas verificáveis. Pode ser parcial se faltarem XMLs. '
                    'A coluna em branco indica ausência de base verificável.')


def brl(numero):
    if numero is None:
        return '—'
    return 'R$ ' + f'{numero:,.2f}'.translate(str.maketrans(',.', '.,'))


def registro_preenchimento(linha):
    return {
        COL_MES: exibicao(linha.dados.mes), COL_FOLHA: linha.folha,
        COL_CPP: linha.cpp, COL_FGTS: linha.fgts, COL_PGDAS: linha.total,
        COL_STATUS: linha.status, COL_ORIGEM: linha.origem_folha,
        COL_COMPETENCIA: linha.folha_competencia,
    }


def registro_esocial(mes):
    return {
        COL_MES: exibicao(mes.mes), 'Remuneração paga identificada': mes.remuneracao,
        'Pró-labore pago identificado': mes.pro_labore, '13º identificado': mes.decimo,
        'Folha identificada': mes.folha, 'Base previdenciária apurada': mes.base_previdenciaria,
        'FGTS apurado': mes.fgts_apurado, 'Pagamentos': mes.pagamentos,
        'Fechamento mensal': 'Sim' if mes.fechamento else 'Ausente',
        'Pendências nos XMLs': '; '.join(sorted(mes.questoes)),
    }


def escrever_tabela(planilha, registros, larguras, monetarias, formatos):
    colunas = list(registros[0])
    planilha.write_row(0, 0, colunas, formatos['cabecalho'])
    planilha.set_row(0, 32)
    for indice, (coluna, largura) in enumerate(zip(colunas, larguras)):
        formato = formatos['moeda'] if coluna in monetarias else None
        if coluna == 'Pendências nos XMLs':
            formato = formatos['texto']
        planilha.set_column(indice, indice, largura, formato)
    for numero, registro in enumerate(registros, start=1):
        planilha.write_row(numero, 0, [registro[coluna] for coluna in colunas])
        if registro.get('Pendências nos XMLs'):
            planilha.set_row(numero, 32)
    planilha.freeze_panes(1, 1)
    planilha.autofilter(0, 0, len(registros), len(colunas) - 1)


def exportar_xlsx(empresa, pa, linhas, meses, avisos=(), abertura=''):
    pendentes = sum(linha.total is None for linha in linhas)
    subtotal = sum((linha.total for linha in linhas if linha.total is not None), ZERO)
    rotulo = 'FSPA' if len(linhas) == 1 else 'FS12'
    total = None if pendentes or avisos else subtotal
    notas = [
        ('Inscrição eSocial', empresa),
        ('Período de apuração', exibicao(pa)),
        ('Mês de abertura', exibicao(abertura) if abertura else 'Não informado.'),
        ('Meses com pendências', pendentes),
        ('Folha de salários', 'Base bruta previdenciária vinculada ao mês do pagamento pelo S-1210. O 13º entra no mês de incidência.'),
        (COL_COMPETENCIA, NOTA_COMPETENCIA),
        ('CPP paga', 'Use a parcela patronal paga no DAS e/ou na DCTFWeb, conforme os comprovantes do mês.'),
        ('FGTS pago', 'Use os recolhimentos do mês, conforme as guias e os comprovantes. O FGTS apurado no S-5013 serve para conferência.'),
        ('Campos em branco', 'Indicam falta de cobertura ou de valores conferidos. O subtotal reúne os meses completos.'),
        ('Manual do PGDAS-D', 'https://www8.receita.fazenda.gov.br/simplesnacional/arquivos/manual/Manual_PGDAS-D_2018_v4.pdf#page=74'),
    ]
    notas.extend(('Aviso de conferência', aviso) for aviso in avisos)
    saida = BytesIO()
    opcoes = {'in_memory': True, 'strings_to_formulas': False, 'strings_to_urls': False}
    with Workbook(saida, opcoes) as livro:
        formatos = {
            'cabecalho': livro.add_format({'bold': True, 'bg_color': '#173A3A',
                                          'font_color': '#FFFFFF', 'text_wrap': True,
                                          'valign': 'vcenter'}),
            'moeda': livro.add_format({'num_format': '#,##0.00'}),
            'texto': livro.add_format({'text_wrap': True, 'valign': 'top'}),
            'total': livro.add_format({'num_format': '#,##0.00', 'bold': True}),
        }
        pgdas = livro.add_worksheet('PGDAS-D')
        pgdas.set_tab_color('#147D75')
        registros = [registro_preenchimento(linha) for linha in linhas]
        escrever_tabela(pgdas, registros, (21, 18, 16, 16, 28, 34, 24, 28),
                        {COL_FOLHA, COL_CPP, COL_FGTS, COL_PGDAS, COL_COMPETENCIA}, formatos)
        numero = len(linhas) + 1
        pgdas.write(numero, 0, rotulo, formatos['total'])
        pgdas.write(numero, 4, total, formatos['total'])
        pgdas.write(numero, 5, 'Conferido' if total is not None else 'Pendente')
        pgdas.write(numero + 1, 0, 'Subtotal conferido', formatos['total'])
        pgdas.write(numero + 1, 4, subtotal, formatos['total'])

        cobertura = livro.add_worksheet('Cobertura eSocial')
        registros = [registro_esocial(meses[periodo]) for periodo in sorted(meses)]
        if registros:
            escrever_tabela(cobertura, registros, (19, 24, 24, 18, 19, 24, 19, 14, 19, 85),
                            set(list(registros[0])[1:7]), formatos)
        else:
            cobertura.write(0, 0, 'Nenhum evento mensal de folha encontrado.')

        criterios = livro.add_worksheet('Critérios')
        criterios.set_column(0, 0, 27)
        criterios.set_column(1, 1, 100, formatos['texto'])
        for numero, nota in enumerate(notas):
            criterios.write_row(numero, 0, nota)
            criterios.set_row(numero, 30)
    return saida.getvalue()
