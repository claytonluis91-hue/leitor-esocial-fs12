"""Apura valores mensais a partir de pagamentos e rubricas do eSocial."""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from esocial import mes_data, mes_iso, selecionar, valor


ZERO = Decimal('0.00')
TIPOS_PAGAMENTO = {'1': 'S-1200', '2': 'S-2299', '3': 'S-2399'}
INCIDENCIAS = {'11', '12', '13', '14'}
DECIMO = {'12', '14'}
# Incidências especiais exigem avaliar a base patronal e, quando houver, o processo.
INCIDENCIAS_ESPECIAIS = {'15', '16', '21', '22', '91', '92', '93', '94', '95', '96', '97', '98'}
TIPOS_BASE_S5001 = {'11', '12', '13', '14', '15', '16', '17', '18'}
SEM_REMUNERACAO = {'741', '901', '902', '903', '904', '905', '906'}
PRO_LABORE = {'721', '722', '723'}
NOS_DE_RUBRICA = {'itensRemun', 'detVerbas'}
VALORES_EDITAVEIS = ('folha', 'cpp', 'fgts')


def dinheiro(valor_xml):
    try:
        numero = Decimal(valor_xml)
        if numero.is_finite() and numero == numero.quantize(ZERO):
            return numero.quantize(ZERO)
    except (InvalidOperation, TypeError, ValueError):
        pass
    return None


def meses_do_pa(pa, abertura=''):
    if not mes_iso(pa) or not '2018-01' <= pa <= '2026-12':
        raise ValueError('Selecione um PA entre 01/2018 e 12/2026.')
    if abertura and (not mes_iso(abertura) or abertura > pa):
        raise ValueError('Informe um mês de abertura do CNPJ até o período de apuração.')
    if abertura == pa:
        return [pa]
    ano, mes = map(int, pa.split('-'))
    indice = ano * 12 + mes - 1
    return [f'{i // 12:04d}-{i % 12 + 1:02d}' for i in range(indice - 12, indice)]


@dataclass
class Mes:
    mes: str
    remuneracao: Decimal = ZERO
    pro_labore: Decimal = ZERO
    decimo: Decimal = ZERO
    pagamentos: int = 0
    demonstrativos: int = 0
    fechamento: bool = False
    fgts_apurado: Decimal | None = None
    base_previdenciaria: Decimal | None = None
    questoes: set[str] = field(default_factory=set)
    folha_competencia: Decimal | None = None

    @property
    def folha(self):
        return self.remuneracao + self.pro_labore + self.decimo

    @property
    def tem_xml(self):
        return bool(self.pagamentos or self.demonstrativos or self.fechamento
                    or self.fgts_apurado is not None or self.base_previdenciaria is not None)

    @property
    def folha_verificavel(self):
        return self.fechamento and not self.questoes


@dataclass(frozen=True)
class Linha:
    dados: Mes
    folha: Decimal | None
    cpp: Decimal | None
    fgts: Decimal | None
    status: str
    origem_folha: str
    folha_competencia: Decimal | None = None

    @property
    def total(self):
        if None in (self.folha, self.cpp, self.fgts):
            return None
        return self.folha + self.cpp + self.fgts


def fechar_linha(dados, abertura, edicao):
    if abertura and dados.mes < abertura:
        if dados.tem_xml:
            return Linha(dados, None, None, None, 'Revise a abertura do CNPJ', '')
        return Linha(dados, ZERO, ZERO, ZERO, 'Anterior à abertura', 'Abertura do CNPJ',
                     folha_competencia=ZERO)
    folha = edicao.get('folha')
    origem = 'Informação manual' if folha is not None else ''
    if folha is None and dados.folha_verificavel:
        folha = dados.folha
        origem = 'eSocial'
    cpp, fgts = edicao.get('cpp'), edicao.get('fgts')
    status = 'Conferido'
    if folha is None:
        status = 'Revisar folha' if dados.tem_xml or dados.questoes else 'Sem cobertura de folha'
    elif None in (cpp, fgts):
        status = 'Faltam encargos pagos'
    return Linha(dados, folha, cpp, fgts, status, origem,
                 folha_competencia=dados.folha_competencia)


def chave_rubrica(no):
    return valor(no, 'ideTabRubr'), valor(no, 'codRubr')


def tabelas_rubricas(eventos):
    tabelas = defaultdict(list)
    for ev in sorted(eventos, key=lambda ev: ev.ordem):
        for operacao in ev.no.findall('infoRubrica/*'):
            chave = chave_rubrica(operacao.find('ideRubrica')) if operacao.find('ideRubrica') is not None else None
            inicio = valor(operacao, 'ideRubrica/iniValid')
            fim = valor(operacao, 'ideRubrica/fimValid')
            if not chave or not all(chave) or not inicio:
                continue
            dados = (valor(operacao, 'dadosRubrica/codIncCP'),
                     valor(operacao, 'dadosRubrica/tpRubr'))
            tabelas[chave].append((inicio, fim, operacao.tag, dados,
                                   valor(operacao, 'novaValidade/iniValid'),
                                   valor(operacao, 'novaValidade/fimValid')))
    return tabelas


def buscar_tabela(tabelas, chave, periodo):
    if len(periodo) == 4:
        periodo = f'{periodo}-12'
    vigencias = {}
    for inicio, fim, operacao, dados, novo_inicio, novo_fim in tabelas.get(chave, ()):
        if operacao in {'alteracao', 'exclusao'}:
            vigencias.pop(inicio, None)
        if operacao != 'exclusao':
            vigencias[novo_inicio or inicio] = (novo_fim if novo_inicio else fim, dados)
    candidatas = [(inicio, dados) for inicio, (fim, dados) in vigencias.items()
                  if inicio <= periodo and (not fim or periodo <= fim)]
    if len({dados for _, dados in candidatas}) == 1:
        return candidatas[0][1]
    return None


def itens_demonstrativo(no, periodo):
    for grupo in no:
        if grupo.tag == 'infoPerAnt':
            for periodo_anterior in grupo.iter('idePeriodo'):
                referencia = valor(periodo_anterior, 'perRef') or periodo
                yield from ((referencia, item) for item in periodo_anterior.iter()
                            if item.tag in NOS_DE_RUBRICA)
        else:
            yield from ((periodo, item) for item in grupo.iter() if item.tag in NOS_DE_RUBRICA)


def base_demonstrativo(ev, no, tabelas, rubricas):
    categoria = valor(no, 'codCateg') or valor(ev.no, 'ideTrabSemVinculo/codCateg')
    normal, decimo = ZERO, ZERO
    problemas = set()
    if categoria in SEM_REMUNERACAO:
        return normal, decimo, categoria, problemas
    if categoria == '107' or categoria == '108':
        problemas.add('Contrato verde e amarelo: confira a base previdenciária.')
    itens = list(itens_demonstrativo(no, ev.periodo))
    if not itens:
        problemas.add('Há demonstrativos sem rubricas de remuneração reconhecidas.')
    for periodo, item in itens:
        chave = chave_rubrica(item)
        opcoes = rubricas.get((periodo, *chave), set())
        if len(opcoes) > 1:
            problemas.add('Rubricas com incidências divergentes no recibo.')
            continue
        dados = next(iter(opcoes), None) or buscar_tabela(tabelas, chave, periodo)
        if dados is None:
            problemas.add('Rubricas sem cadastro: importe os recibos do download ou os eventos S-1010.')
            continue
        incidencia, tipo = dados
        if incidencia in INCIDENCIAS_ESPECIAIS:
            problemas.add('Rubricas com incidência previdenciária especial: confira a base patronal.')
        if incidencia not in INCIDENCIAS:
            continue
        montante = dinheiro(valor(item, 'vrRubr'))
        if montante is None or tipo not in {'1', '2', '3', '4'}:
            problemas.add('Há rubricas com valor ou tipo inválido.')
            continue
        if tipo in {'2', '4'}:
            montante = -montante
        if incidencia in DECIMO or len(ev.periodo) == 4:
            decimo += montante
        else:
            normal += montante
    return normal, decimo, categoria, problemas


def rubricas_recibo(ev):
    resultado = defaultdict(set)
    if ev.retorno is not None:
        for no in ev.retorno.findall('recibo/rubricas/rubrica'):
            if no.get('inCP') is not None and no.get('tpR'):
                resultado[no.get('prA'), no.get('idT'), no.get('cdR')].add(
                    (no.get('inCP').zfill(2), no.get('tpR')))
    return resultado


def conferir_demonstrativos(ev, dados, totalizador):
    if not dados:
        return dados
    normal = sum((base[0] for _, base in dados), ZERO)
    decimo = sum((base[1] for _, base in dados), ZERO)
    if totalizador is None:
        if any(base[0] < ZERO or base[1] < ZERO for _, base in dados):
            for _, base in dados:
                base[3].add('Base negativa em demonstrativo: confira com o S-5001.')
        return dados
    calculado = {'0': ZERO, '1': ZERO}
    for no in totalizador.no.iter('infoBaseCS'):
        indicador = valor(no, 'ind13')
        if indicador in calculado and valor(no, 'tpValor') in TIPOS_BASE_S5001:
            calculado[indicador] += dinheiro(valor(no, 'valor')) or ZERO
    # O S-5001 omite bases de valor zero. Confirma quando um demonstrativo
    # único tem descontos maiores que os proventos de uma das bases.
    if len(dados) == 1 and (max(normal, ZERO), max(decimo, ZERO)) == (
        calculado['0'], calculado['1']
    ):
        no, (_, _, categoria, problemas) = dados[0]
        return [(no, (calculado['0'], calculado['1'], categoria, problemas))]
    if (normal, decimo) != (calculado['0'], calculado['1']):
        for _, base in dados:
            base[3].add('O total das rubricas diverge da base previdenciária do S-5001.')
    return dados


def consolidar(eventos, empresa):
    eventos, conflitos = selecionar(eventos, empresa)
    meses = {}

    def mes(chave):
        if chave not in meses:
            meses[chave] = Mes(chave)
        return meses[chave]

    grupos = defaultdict(list)
    for ev in eventos:
        grupos[ev.codigo].append(ev)
    tabelas = tabelas_rubricas(grupos['S-1010'])
    demonstrativos = defaultdict(list)
    pagamentos = defaultdict(set)
    fechamentos = defaultdict(list)
    for ev in conflitos:
        if mes_iso(ev.mes):
            mes(ev.mes).questoes.add(f'Versões concorrentes de {ev.codigo}; confira os recibos vigentes.')
    for ev in grupos['S-1298'] + grupos['S-1299']:
        if mes_iso(ev.mes):
            fechamentos[ev.periodo].append(ev)

    ativos = {}
    for periodo, candidatos in fechamentos.items():
        atual = max(candidatos, key=lambda ev: (ev.ordem, ev.codigo == 'S-1298'))
        linha = mes(atual.mes)
        if atual.codigo == 'S-1298':
            linha.questoes.add('Período reaberto no eSocial; importe o fechamento vigente.')
            continue
        ativos[periodo] = atual
        if periodo == atual.mes:
            linha.fechamento = bool(atual.recibo)
            if valor(atual.no, 'infoFech/evtPgtos') == 'S' and not any(
                ev.periodo == periodo for ev in grupos['S-1210']
            ):
                linha.questoes.add('O fechamento informa pagamentos, mas faltam os eventos S-1210.')
            if valor(atual.no, 'infoFech/evtRemun') == 'S' and not any(
                ev.periodo == periodo for ev in grupos['S-1200']
            ):
                linha.questoes.add('O fechamento informa remuneração, mas faltam os eventos S-1200.')

    bases_por_recibo = defaultdict(list)
    for ev in grupos['S-5001']:
        if ev.recibo_base:
            bases_por_recibo[ev.recibo_base].append(ev)
    for codigo in ('S-1200', 'S-2299', 'S-2399'):
        for ev in grupos[codigo]:
            if not mes_iso(ev.mes):
                continue
            rubricas = rubricas_recibo(ev)
            dados_evento = [(dm, base_demonstrativo(ev, dm, tabelas, rubricas))
                            for dm in ev.no.iter('dmDev')]
            bases = bases_por_recibo[ev.recibo]
            totalizador = bases[0] if len(bases) == 1 else None
            for demonstrativo, dados in conferir_demonstrativos(ev, dados_evento, totalizador):
                chave = (ev.cpf, ev.codigo, ev.periodo, valor(demonstrativo, 'ideDmDev'))
                demonstrativos[chave].append((ev, *dados))
                mes(ev.mes).demonstrativos += 1

    for ev in grupos['S-1210']:
        for pagamento in ev.no.findall('ideBenef/infoPgto'):
            data = valor(pagamento, 'dtPgto')
            caixa = mes_data(data) or ev.mes
            if not mes_iso(caixa):
                continue
            linha = mes(caixa)
            linha.pagamentos += 1
            if not mes_data(data) or caixa != ev.periodo:
                linha.questoes.add('Data do pagamento incompatível com o período do S-1210.')
                continue
            tipo = valor(pagamento, 'tpPgto')
            if tipo in {'4', '5'}:
                continue
            chave = (ev.cpf, TIPOS_PAGAMENTO.get(tipo), valor(pagamento, 'perRef'),
                     valor(pagamento, 'ideDmDev'))
            pagamentos[chave].add(caixa)
            if not ev.recibo:
                linha.questoes.add('Há pagamentos S-1210 sem recibo de aceitação.')

    for chave, caixas in pagamentos.items():
        if len(caixas) > 1:
            for caixa in caixas:
                mes(caixa).questoes.add('Demonstrativo pago em meses diferentes: confira o rateio do bruto.')
            continue
        linha = mes(next(iter(caixas)))
        opcoes = demonstrativos.get(chave, [])
        if len(opcoes) != 1:
            linha.questoes.add('Há pagamentos sem demonstrativo de folha correspondente e único.')
            continue
        ev, normal, _, categoria, problemas = opcoes[0]
        linha.questoes.update(problemas)
        if not ev.recibo:
            linha.questoes.add('Há demonstrativos de folha sem recibo de aceitação.')
        if categoria in PRO_LABORE:
            linha.pro_labore += normal
        else:
            linha.remuneracao += normal

    for chave, opcoes in demonstrativos.items():
        for ev, normal, decimo, _, problemas in opcoes:
            linha = mes(ev.mes)
            linha.questoes.update(problemas)
            if len(opcoes) == 1 and ev.recibo and not problemas:
                linha.folha_competencia = (linha.folha_competencia or ZERO) + normal + decimo
            if decimo or len(ev.periodo) == 4:
                if not ev.recibo:
                    linha.questoes.add('Há demonstrativos de 13º sem recibo de aceitação.')
                if len(opcoes) == 1:
                    linha.decimo += decimo
                else:
                    linha.questoes.add('Há demonstrativos de 13º com identificação ambígua.')
            if normal and chave not in pagamentos:
                linha.questoes.add('Há demonstrativos sem S-1210 correspondente; confira a data de pagamento.')

    for ev in grupos['S-1270']:
        if mes_iso(ev.mes):
            mes(ev.mes).questoes.add('Há remuneração de avulsos no S-1270: confira os pagamentos informados.')

    for codigo in ('S-5011', 'S-5013'):
        for periodo in {ev.periodo for ev in grupos[codigo] if mes_iso(ev.mes)}:
            candidatos = [ev for ev in grupos[codigo] if ev.periodo == periodo]
            fechamento = ativos.get(periodo)
            if fechamento and fechamento.recibo:
                candidatos = [ev for ev in candidatos if ev.recibo_base == fechamento.recibo]
            if len(candidatos) != 1:
                continue
            ev = candidatos[0]
            linha = mes(ev.mes)
            if codigo == 'S-5013':
                apurado = sum((dinheiro(no.text) or ZERO for no in ev.no.iter('vrFGTS')), ZERO)
                linha.fgts_apurado = (linha.fgts_apurado or ZERO) + apurado
            else:
                campos = ['vrBcCp00', 'vrBcCp15', 'vrBcCp20', 'vrBcCp25']
                apurado = sum((dinheiro(valor(no, campo)) or ZERO
                               for grupo in ('basesCp', 'basesCp13', 'basesAvNPort')
                               for no in ev.no.iter(grupo) for campo in campos), ZERO)
                linha.base_previdenciaria = (linha.base_previdenciaria or ZERO) + apurado

    for periodo, linha in meses.items():
        if not linha.fechamento:
            linha.questoes.add('Fechamento mensal com recibo ausente.')
        if linha.fechamento and periodo.endswith('-12'):
            encerramento_anual = ativos.get(periodo[:4])
            if encerramento_anual is None or not encerramento_anual.recibo:
                linha.questoes.add('Confira o fechamento anual do 13º ou informe a folha revisada.')
            elif (valor(encerramento_anual.no, 'infoFech/evtRemun') == 'S'
                  and not any(ev.periodo == periodo[:4] for ev in grupos['S-1200'])):
                linha.questoes.add('O fechamento anual informa remuneração, mas faltam eventos do 13º.')
        if linha.folha < ZERO:
            linha.questoes.add('A folha resultou negativa; confira as rubricas e retificações.')
    return meses


def linhas_relatorio(meses, pa, abertura='', edicoes=None):
    edicoes = edicoes or {}
    return [fechar_linha(meses.get(periodo) or Mes(periodo), abertura, edicoes.get(periodo, {}))
            for periodo in meses_do_pa(pa, abertura)]
