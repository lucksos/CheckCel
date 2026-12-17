# Novidades do CheckCel

## 0.5.0
- iPhone: data do 1º uso lida direto do chip da bateria (preenche o campo sozinho).
- Nova checagem: tempo de operação da bateria × tempo desde o 1º uso (detecta contador zerado).
- Nova checagem: reinicializações do chip da bateria (sinal de reprogramação) e falha permanente.
- Mostra também a capacidade nominal (o número que o 3uTools exibe) e a maior capacidade já registrada.
- Código de fabricação da bateria decodificado; mensagem mais clara quando o Buscar iPhone não é informado pelo cabo.

## 0.4.0
- Botão **Atualizações**: verifica, baixa e instala a versão nova sozinho (o programa fecha e abre de novo atualizado).
- Ao abrir, o programa confere se há versão nova e avisa no próprio botão.

## 0.3.0
- iPhone: análise da bateria com os dados brutos do chip.
- Saúde × ciclos pela referência da Apple (500 ciclos até o iPhone 14; 1.000 do iPhone 15 em diante).
- Comparação da saúde mostrada pelo iOS com a capacidade real medida.
- Alertas de capacidade acima da de fábrica e de contador de ciclos zerado.
- Campos opcionais "Saúde (Ajustes)" e "1º uso" (calcula ciclos por dia).
- Todos os dados da bateria vão para o log; painel da direita com rolagem.

## 0.2.0
- Aba iPhone: IMEIs, região, ativação, Buscar iPhone, gerenciamento por empresa (MDM), perfis e bateria.
- Android: IMEI × modelo (base TAC), IMEI 1 × IMEI 2, modem, data do último reset, apps com acessibilidade ou fora da loja, firmware estrangeiro e bateria.

## 0.1.0
- Primeira versão: varredura Android por ADB (financeiras, gerenciamento, Knox Guard, root, contas, IMEI) e atalhos para Celular Seguro e Anatel.
