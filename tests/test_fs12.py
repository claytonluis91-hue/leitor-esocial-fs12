from decimal import Decimal
import unittest

from esocial import importar
from fs12 import consolidar, linhas_relatorio


def xml_evento(tipo, indice, corpo, rubricas='', recibo=True):
    retorno = f'''<recibo><eSocial><retornoEvento><recibo>
        <nrRecibo>R{indice}</nrRecibo><rubricas>{rubricas}</rubricas>
    </recibo></retornoEvento></eSocial></recibo>''' if recibo else ''
    return f'''<eSocial><retornoProcessamentoDownload>
      <evento><eSocial xmlns="urn:teste"><{tipo} Id="ID{indice}">
        <ideEmpregador><nrInsc>12345678</nrInsc></ideEmpregador>{corpo}
      </{tipo}></eSocial></evento>{retorno}
    </retornoProcessamentoDownload></eSocial>'''.encode()


class FolhaTest(unittest.TestCase):
    def test_rescisao_separa_pagamento_e_competencia_do_decimo(self):
        rubricas = '''<rubrica prA="2025-10" idT="T" cdR="M" inCP="11" tpR="1"/>
            <rubrica prA="2025-10" idT="T" cdR="D" inCP="12" tpR="1"/>'''
        rescisao = xml_evento('evtDeslig', 1, '''
            <ideVinculo><cpfTrab>1</cpfTrab><matricula>M</matricula></ideVinculo>
            <infoDeslig><dtDeslig>2025-10-30</dtDeslig><verbasResc><dmDev>
              <ideDmDev>V</ideDmDev><infoPerApur><ideEstabLot>
                <detVerbas><codRubr>M</codRubr><ideTabRubr>T</ideTabRubr><vrRubr>300</vrRubr></detVerbas>
                <detVerbas><codRubr>D</codRubr><ideTabRubr>T</ideTabRubr><vrRubr>100</vrRubr></detVerbas>
              </ideEstabLot></infoPerApur>
            </dmDev></verbasResc></infoDeslig>''', rubricas)
        pagamento = xml_evento('evtPgtos', 2, '''
            <ideEvento><perApur>2025-11</perApur></ideEvento><ideBenef><cpfBenef>1</cpfBenef>
              <infoPgto><dtPgto>2025-11-03</dtPgto><tpPgto>2</tpPgto><perRef>2025-10</perRef>
                <ideDmDev>V</ideDmDev><vrLiq>340</vrLiq></infoPgto></ideBenef>''')
        lote = importar([(f'{i}.xml', xml) for i, xml in enumerate((rescisao, pagamento, rescisao))])
        meses = consolidar(lote.eventos, '12345678')
        self.assertEqual(meses['2025-10'].decimo, Decimal('100'))
        self.assertEqual(meses['2025-10'].remuneracao, Decimal('0'))
        self.assertEqual(meses['2025-11'].remuneracao, Decimal('300'))
        linhas = {linha.dados.mes: linha for linha in linhas_relatorio(meses, '2025-12')}
        self.assertEqual(linhas['2025-10'].folha_competencia, Decimal('400'))
        self.assertIsNone(linhas['2025-11'].folha_competencia)

    def test_relatorio_preserva_lacunas_e_aceita_zero_conferido(self):
        linhas = linhas_relatorio({}, '2026-11', '2026-09', {
            '2026-10': {'folha': Decimal('40'), 'cpp': Decimal('0'), 'fgts': Decimal('2')},
        })
        self.assertEqual(linhas[0].dados.mes, '2025-11')
        self.assertEqual(linhas[0].total, Decimal('0'))
        self.assertIsNone(linhas[-2].total)
        self.assertEqual(linhas[-1].total, Decimal('42'))


if __name__ == '__main__':
    unittest.main()
