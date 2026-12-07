"""Interface local do Leitor de eSocial para a FS12."""

from datetime import date, timedelta
from pathlib import Path
import os

import pandas as pd
import streamlit as st

from esocial import TAMANHO_LOTE, exibicao, importar
from fs12 import VALORES_EDITAVEIS, ZERO, consolidar, dinheiro, linhas_relatorio
from relatorio import (
    COL_CPP, COL_FGTS, COL_FOLHA, COL_MES, COL_ORIGEM, COL_PGDAS, COL_STATUS,
    brl, exportar_xlsx, registro_esocial, registro_preenchimento,
)


PASTA_PADRAO = Path.home() / 'Documents' / 'PROGRAMAS PYTHON' / 'FATOR R - FS12' / 'DOCUMENTOS'
MANUAL = ('https://www8.receita.fazenda.gov.br/simplesnacional/arquivos/manual/'
          'Manual_PGDAS-D_2018_v4.pdf#page=74')
FUSO_LOCAL = 'America/Sao_Paulo'


def ler_pasta(pasta):
    raiz = Path(pasta.strip().strip('"')).expanduser()
    if not pasta.strip() or not raiz.is_dir():
        raise ValueError('A pasta informada não existe ou não pode ser aberta.')
    avisos = []

    def arquivos():
        for diretorio, _, nomes in os.walk(raiz, onerror=lambda erro: avisos.append(
            f'Não foi possível ler a pasta {Path(erro.filename).name}.')):
            for nome in sorted(nomes):
                caminho = Path(diretorio) / nome
                if caminho.suffix.lower() not in {'.zip', '.xml'}:
                    continue
                try:
                    if caminho.stat().st_size > TAMANHO_LOTE:
                        avisos.append(f'Arquivo acima do limite de importação: {nome}.')
                        continue
                    yield nome, caminho.read_bytes()
                except OSError:
                    avisos.append(f'Não foi possível ler {nome}.')

    lote = importar(arquivos())
    lote.avisos.extend(avisos)
    return lote


def escolher_importacao():
    with st.sidebar:
        st.header('Importação')
        metodo = st.radio('Origem dos arquivos', ['Pasta local', 'Selecionar arquivos'])
        if metodo == 'Pasta local':
            pasta = st.text_input('Pasta com os eventos', value=str(PASTA_PADRAO),
                                  help='A busca inclui as subpastas.')
            if st.button('Ler pasta', width='stretch', type='primary'):
                try:
                    with st.spinner('Lendo os eventos da pasta…'):
                        st.session_state.lote = ler_pasta(pasta)
                except (OSError, ValueError) as erro:
                    st.session_state.pop('lote', None)
                    st.error(str(erro))
        else:
            arquivos = st.file_uploader('Arquivos do eSocial', type=['zip', 'xml'],
                                        accept_multiple_files=True)
            if st.button('Ler arquivos', disabled=not arquivos, width='stretch', type='primary'):
                with st.spinner('Lendo os arquivos selecionados…'):
                    st.session_state.lote = importar((arquivo.name, arquivo.getvalue())
                                                       for arquivo in arquivos)
        return st.session_state.get('lote')


def periodo_padrao():
    hoje = pd.Timestamp.now(tz=FUSO_LOCAL).date()
    anterior = hoje.replace(day=1) - timedelta(days=1)
    return min(max(anterior, date(2018, 1, 1)), date(2026, 12, 1)).replace(day=1)


def mascara_empresa(inscricao):
    if len(inscricao) == 8:
        return f'{inscricao[:2]}.{inscricao[2:5]}.{inscricao[5:]}'
    if len(inscricao) == 14:
        return f'{inscricao[:2]}.{inscricao[2:5]}.{inscricao[5:8]}/{inscricao[8:12]}-{inscricao[12:]}'
    return inscricao


def editar_valores(linhas, empresa, pa, abertura):
    periodos = [linha.dados.mes for linha in linhas if not abertura or linha.dados.mes >= abertura]
    colunas_edicao = ('Folha manual com 13º', COL_CPP, COL_FGTS)
    tabela = pd.DataFrame({COL_MES: [exibicao(periodo) for periodo in periodos]})
    for coluna in colunas_edicao:
        tabela[coluna] = pd.array([None] * len(periodos), dtype='Float64')
    with st.expander('Completar folha e encargos'):
        st.caption('Preencha a folha manual quando houver histórico de outro sistema ou ajuste conferido. '
                   'Para a CPP e o FGTS, use o mês do recolhimento. Digite 0 quando o valor zero estiver confirmado.')
        tabela = st.data_editor(
            tabela, key=f'valores_{empresa}_{pa}_{abertura}', hide_index=True, width='stretch',
            disabled=[COL_MES],
            column_config={coluna: st.column_config.NumberColumn(
                coluna, min_value=0, step=0.01, format='%.2f') for coluna in colunas_edicao},
        )
    edicoes, avisos = {}, []
    for periodo, (_, linha) in zip(periodos, tabela.iterrows()):
        edicoes[periodo] = {}
        for chave, coluna in zip(VALORES_EDITAVEIS, colunas_edicao):
            if pd.isna(linha[coluna]):
                continue
            numero = dinheiro(str(linha[coluna]))
            if numero is None or numero < ZERO:
                avisos.append(f'{exibicao(periodo)} — {coluna}: informe um valor com até duas casas decimais.')
            else:
                edicoes[periodo][chave] = numero
    return edicoes, avisos


def mostrar_relatorio(lote, empresa, pa, abertura):
    meses = consolidar(lote.eventos, empresa)
    linhas = linhas_relatorio(meses, pa, abertura)
    edicoes, erros_edicao = editar_valores(linhas, empresa, pa, abertura)
    linhas = linhas_relatorio(meses, pa, abertura, edicoes)
    avisos = lote.avisos + erros_edicao
    for aviso in erros_edicao:
        st.error(aviso)
    pendentes = sum(linha.total is None for linha in linhas)
    subtotal = sum((linha.total for linha in linhas if linha.total is not None), ZERO)
    rotulo = 'Folha do PA (FSPA)' if abertura == pa else 'Folha dos 12 meses (FS12)'
    faixa, situacao, total = st.columns([1.4, 1, 1.4])
    faixa.metric('Período do relatório', f'{exibicao(linhas[0].dados.mes)} a {exibicao(linhas[-1].dados.mes)}'
                 if len(linhas) > 1 else exibicao(pa))
    situacao.metric('Meses com pendências', f'{pendentes} de {len(linhas)}')
    total.metric(rotulo, brl(subtotal) if not pendentes and not avisos else 'Pendente')

    st.subheader('Preenchimento do PGDAS-D')
    st.caption('Campos em branco aguardam conferência. Use a coluna de valores a informar após revisar as pendências.')
    registros = [registro_preenchimento(linha) for linha in linhas]
    for registro in registros:
        for coluna in (COL_FOLHA, COL_CPP, COL_FGTS, COL_PGDAS):
            registro[coluna] = brl(registro[coluna])
    st.dataframe(pd.DataFrame(registros), hide_index=True, width='stretch',
                 column_order=[COL_MES, COL_PGDAS, COL_STATUS, COL_FOLHA, COL_CPP, COL_FGTS, COL_ORIGEM])
    if pendentes:
        st.caption(f'Subtotal dos meses completos · {brl(subtotal)}')
    st.download_button('Baixar relatório Excel', exportar_xlsx(empresa, pa, linhas, meses, avisos, abertura),
                       file_name=f'FS12_{empresa}_{pa}.xlsx',
                       mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    with st.expander('Cobertura e pendências dos XMLs'):
        st.caption('A aba inclui todos os meses localizados no lote. A base previdenciária e o FGTS apurado '
                   'são referências por competência para a conferência.')
        if meses:
            registros_cobertura = [registro_esocial(meses[periodo]) for periodo in sorted(meses)]
            for registro in registros_cobertura:
                for coluna in list(registro)[1:7]:
                    registro[coluna] = brl(registro[coluna])
            st.dataframe(registros_cobertura, hide_index=True, width='stretch')
        else:
            st.info('Nenhum evento mensal de folha encontrado para esta empresa.')
    st.caption(f'[Manual do PGDAS-D, seção 8.2]({MANUAL})')


def main():
    st.set_page_config(page_title='Leitor eSocial | FS12', page_icon='📋', layout='wide')
    st.title('Leitor eSocial · FS12')
    st.write('Folha de salários e encargos para o PGDAS-D')
    lote = escolher_importacao()
    if lote is None:
        st.info('Carregue uma pasta ou selecione os arquivos ZIP e XML baixados do eSocial.')
        return
    for aviso in lote.avisos:
        st.warning(aviso)
    empresas = sorted({ev.empresa for ev in lote.eventos if ev.ambiente in {'1', ''}})
    if not empresas:
        st.warning(f'{lote.xmls} XML(s) lido(s). Nenhum evento de produção compatível foi encontrado.')
        return

    st.caption(f'{lote.xmls} XMLs lidos · {len(empresas)} empresa(s) no lote')
    configuracao = st.columns([1, 1, 1])
    empresa = configuracao[0].selectbox('Inscrição da empresa no eSocial', empresas,
                                        format_func=mascara_empresa)
    data_pa = configuracao[1].date_input('Período de apuração (PA)', value=periodo_padrao(),
                                         min_value=date(2018, 1, 1), max_value=date(2026, 12, 31),
                                         format='DD/MM/YYYY', help='Use qualquer dia do mês do PA.')
    data_abertura = configuracao[2].date_input(
        'Data de abertura do CNPJ (opcional)', value=None, min_value=date(1900, 1, 1),
        max_value=date(2026, 12, 31), format='DD/MM/YYYY', key=f'abertura_{empresa}',
        help='Informe se a empresa foi aberta durante o período. Para troca de escritório, deixe o campo em branco.')
    if data_pa is None:
        st.info('Selecione o período de apuração.')
        return
    pa = data_pa.strftime('%Y-%m')
    abertura = data_abertura.strftime('%Y-%m') if data_abertura else ''
    if abertura and abertura > pa:
        st.error('A abertura do CNPJ precisa ser anterior ou no mesmo mês do PA.')
        return
    mostrar_relatorio(lote, empresa, pa, abertura)


if __name__ == '__main__':
    main()
