# Leitor eSocial · FS12

Aplicativo local em Streamlit para conferir a folha de salários, com encargos, e preparar os valores mensais para o PGDAS-D. Abrange os PAs de 2018 a 2026. A Receita Federal passou a exigir a FS12 de todas as atividades nos PAs 11/2026 e 12/2026. [Comunicado do Simples Nacional](https://www8.receita.fazenda.gov.br/SimplesNacional/noticias/noticiacompleta.aspx?id=92A6104D-CBDE-490C-9AA0-AEBCCA3D3310)

## Como abrir

No Windows, execute `Abrir FS12.cmd`. Se for a primeira instalação, abra o PowerShell nesta pasta e instale as dependências antes de executar o arquivo.

```powershell
python -m pip install -r requirements.txt
```

O aplicativo abre no navegador e lê os arquivos localmente. Os XMLs e os valores digitados ficam em memória durante a sessão. Salve o Excel para guardar o resultado.

## Como apurar

1. Selecione os arquivos XML ou ZIP na barra lateral e clique em **Ler arquivos**. Traga o lote com recibos do eSocial e inclua as competências que originaram pagamentos feitos no início do intervalo.
2. Selecione a empresa e o PA. Para declarar **11/2026**, o relatório cobre **11/2025 a 10/2026**. Para **12/2026**, cobre **12/2025 a 11/2026**. Informe a abertura do CNPJ quando for o caso. Uma troca de escritório ou de sistema requer recuperar o histórico dos meses anteriores. No PA de abertura, a folha relevante é a do próprio mês.
3. Revise a **Cobertura e pendências dos XMLs**. Em **Completar folha e encargos**, preencha a folha manual já revisada onde houver pendências ou histórico do sistema anterior. Informe a **CPP paga** no DAS e/ou DCTFWeb e o **FGTS pago**, agrupados pelo mês dos comprovantes. Digite `0` quando confirmar que o componente teve valor zero no mês.
4. Baixe o Excel. A aba **PGDAS-D** mostra uma linha por mês e o respectivo valor para transcrição. A aba **Cobertura eSocial** mostra também os meses encontrados fora do intervalo do PA. A soma FS12 fica em branco enquanto houver pendências.

Use **Reiniciar** na barra lateral para limpar os arquivos selecionados e os dados da apuração atual.

## Critérios de leitura

- O pagamento S-1210 fornece a data. A base bruta vem dos demonstrativos de S-1200, S-2299 e S-2399, conforme a incidência previdenciária das rubricas informada no recibo ou na tabela S-1010. A folha reúne remuneração, pró-labore e o 13º. O 13º anual entra em dezembro e o incidente na rescisão entra na competência da rescisão. [Manual do PGDAS-D, seção 8.2](https://www8.receita.fazenda.gov.br/simplesnacional/arquivos/manual/Manual_PGDAS-D_2018_v4.pdf#page=74)
- O leitor identifica duplicatas, encadeia retificações pelos recibos e aplica exclusões S-3000. Um mês sem fechamento verificável, com pagamentos sem demonstrativo, com versões concorrentes ou com incidência especial fica para conferência. Casos como pagamento do mesmo demonstrativo em meses diferentes e remuneração de avulsos fora dos demonstrativos suportados podem ser completados pelo campo de folha manual. [Leiautes técnicos do eSocial](https://www.gov.br/esocial/pt-br/documentacao-tecnica)
- Os totalizadores S-5011 e S-5013 ajudam na conferência por competência. Use os comprovantes para informar os encargos efetivamente recolhidos. [Perguntas e Respostas do Simples Nacional](https://www8.receita.fazenda.gov.br/SimplesNacional/Arquivos/manual/perguntaosn.pdf#page=59)
