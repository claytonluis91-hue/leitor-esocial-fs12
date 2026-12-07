"""Importação e seleção de eventos do eSocial para a conferência da FS12."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from io import BytesIO
from typing import Iterable
from xml.etree.ElementTree import Element, ParseError
from zipfile import BadZipFile, ZipFile
import re

from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException


EVENTOS = {
    'evtTabRubrica': 'S-1010', 'evtRemun': 'S-1200', 'evtPgtos': 'S-1210',
    'evtContratAvNP': 'S-1270', 'evtReabreEvPer': 'S-1298',
    'evtFechaEvPer': 'S-1299', 'evtDeslig': 'S-2299',
    'evtTSVTermino': 'S-2399', 'evtExclusao': 'S-3000',
    'evtBasesTrab': 'S-5001', 'evtCS': 'S-5011', 'evtFGTS': 'S-5013',
}
FONTES = {'S-1200', 'S-1210', 'S-2299', 'S-2399'}
TAMANHO_XML = 16 * 1024**2
TAMANHO_LOTE = 512 * 1024**2


def mes_iso(valor):
    if re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', valor or ''):
        return valor
    return ''


def mes_data(valor):
    try:
        return date.fromisoformat(valor).isoformat()[:7]
    except (TypeError, ValueError):
        return ''


def exibicao(mes):
    return f'{mes[5:]}/{mes[:4]}' if mes_iso(mes) else mes


def valor(no, caminho):
    return (no.findtext(caminho) or '').strip()


@dataclass(frozen=True)
class Evento:
    codigo: str
    empresa: str
    ambiente: str
    periodo: str
    cpf: str
    identificador: str
    recibo: str
    retorno: Element | None
    no: Element

    @property
    def mes(self):
        if re.fullmatch(r'\d{4}', self.periodo):
            return f'{self.periodo}-12'
        return self.periodo

    @property
    def original(self):
        return valor(self.no, 'ideEvento/nrRecibo')

    @property
    def recibo_base(self):
        return (valor(self.no, 'ideEvento/nrRecArqBase')
                or valor(self.no, 'infoCS/nrRecArqBase')
                or valor(self.no, 'infoFGTS/nrRecArqBase'))

    @property
    def ordem(self):
        recepcao = valor(self.retorno, 'recepcao/dhRecepcao') if self.retorno is not None else ''
        return recepcao or self.identificador[16:30]


@dataclass
class Importacao:
    eventos: list[Evento] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    xmls: int = 0


def eventos_xml(conteudo):
    raiz = fromstring(conteudo, forbid_dtd=True)
    pais = {}
    for no in raiz.iter():
        no.tag = no.tag.rsplit('}', 1)[-1]
        pais.update((filho, no) for filho in no)
    retornos = {no.get('Id'): no for no in raiz.iter('retornoEvento') if no.get('Id')}
    for no in raiz.iter():
        codigo = EVENTOS.get(no.tag)
        empresa = valor(no, 'ideEmpregador/nrInsc') if codigo else ''
        if not empresa:
            continue
        identificador = no.get('Id', '')
        retorno = retornos.get(identificador)
        conteiner = pais.get(no)
        while retorno is None and conteiner is not None:
            retorno = conteiner.find('recibo/eSocial/retornoEvento')
            if retorno is None:
                retorno = conteiner.find('retornoEvento')
            conteiner = pais.get(conteiner)
        recibo = valor(retorno, 'recibo/nrRecibo') if retorno is not None else ''
        situacao = valor(retorno, 'processamento/cdResposta') if retorno is not None else ''
        if situacao and situacao not in {'201', '202'}:
            continue
        periodo = valor(no, 'ideEvento/perApur')
        if codigo == 'S-2299':
            periodo = mes_data(valor(no, 'infoDeslig/dtDeslig'))
        elif codigo == 'S-2399':
            periodo = mes_data(valor(no, 'infoTSVTermino/dtTerm'))
        cpf = (valor(no, 'ideTrabalhador/cpfTrab') or valor(no, 'ideBenef/cpfBenef')
               or valor(no, 'ideVinculo/cpfTrab') or valor(no, 'ideTrabSemVinculo/cpfTrab'))
        ambiente = valor(no, 'ideEvento/tpAmb')
        if not ambiente and retorno is not None:
            ambiente = valor(retorno, 'recepcao/tpAmb')
        yield Evento(codigo, empresa, ambiente, periodo, cpf, identificador, recibo, retorno, no)


def importar(arquivos: Iterable[tuple[str, bytes]]) -> Importacao:
    lote = Importacao()
    total_lido = 0

    def ler_xml(dados, nome):
        lote.xmls += 1
        try:
            lote.eventos.extend(eventos_xml(dados))
        except (ParseError, DefusedXmlException, ValueError, LookupError):
            lote.avisos.append(f'XML inválido ou incompatível em {nome}.')

    for nome, dados in arquivos:
        if nome.lower().endswith('.xml'):
            if len(dados) > TAMANHO_XML or total_lido + len(dados) > TAMANHO_LOTE:
                lote.avisos.append(f'Limite de importação excedido em {nome}.')
                continue
            total_lido += len(dados)
            ler_xml(dados, nome)
            continue
        try:
            with ZipFile(BytesIO(dados)) as zip_xml:
                itens = [item for item in zip_xml.infolist()
                         if not item.is_dir() and item.filename.lower().endswith('.xml')]
                if not itens:
                    lote.avisos.append(f'Nenhum XML encontrado em {nome}.')
                for item in itens:
                    if item.file_size > TAMANHO_XML or total_lido + item.file_size > TAMANHO_LOTE:
                        lote.avisos.append(f'Limite de importação excedido em {nome}.')
                        break
                    with zip_xml.open(item) as xml:
                        conteudo = xml.read(TAMANHO_XML + 1)
                    total_lido += len(conteudo)
                    if len(conteudo) > TAMANHO_XML or total_lido > TAMANHO_LOTE:
                        lote.avisos.append(f'Limite de importação excedido em {nome}.')
                        break
                    ler_xml(conteudo, nome)
        except (BadZipFile, RuntimeError, OSError, NotImplementedError):
            lote.avisos.append(f'ZIP ilegível ou protegido em {nome}.')
    lote.avisos = list(dict.fromkeys(lote.avisos))
    return lote


def selecionar(eventos, empresa):
    aceitos = [ev for ev in eventos if ev.empresa == empresa and ev.ambiente in {'', '1'}]
    unicos = {}
    for ev in sorted(aceitos, key=lambda ev: bool(ev.recibo)):
        identidade = ev.identificador or ev.recibo
        if not identidade:
            identidade = str(id(ev.no))
        unicos[ev.codigo, identidade] = ev
    cancelados = {valor(ev.no, 'infoExclusao/nrRecEvt') for ev in unicos.values()
                  if ev.codigo == 'S-3000'}
    substituidos = {ev.original for ev in unicos.values() if ev.codigo in FONTES and ev.original}
    vigentes = [ev for ev in unicos.values()
                if not ev.recibo or ev.recibo not in cancelados | substituidos]

    # Uma chave de folha ou pagamento deve ter apenas uma versão vigente.
    grupos = defaultdict(list)
    outros = []
    for ev in vigentes:
        if ev.codigo not in FONTES:
            outros.append(ev)
            continue
        vinculo = (valor(ev.no, 'ideVinculo/matricula')
                   or valor(ev.no, 'ideTrabSemVinculo/matricula')
                   or valor(ev.no, 'ideTrabSemVinculo/codCateg'))
        referencia = vinculo if ev.codigo in {'S-2299', 'S-2399'} else ev.periodo
        grupos[ev.codigo, ev.cpf, referencia, valor(ev.no, 'ideEvento/indGuia')].append(ev)
    conflitos = []
    for grupo in grupos.values():
        if len(grupo) == 1:
            outros.extend(grupo)
        else:
            conflitos.extend(grupo)
    return outros, conflitos
