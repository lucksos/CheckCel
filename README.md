# CheckCel

Programa para Windows que ajuda a verificar a procedência de um celular usado antes da compra:
sinais de aparelho roubado, financiado, gerenciado por empresa ou adulterado.

- **Android** (via ADB): travas de financeira (PayJoy, Knox Guard…), gerenciamento remoto, root e
  bootloader, IMEI × modelo, contas que travam após o reset, apps suspeitos, bateria.
- **iPhone** (via pymobiledevice3): IMEIs, ativação, Buscar iPhone, gerenciamento por empresa (MDM),
  perfis, análise da bateria (saúde × ciclos).
- Atalhos para as consultas oficiais: Celular Seguro (BNCR), Anatel/Celular Legal e cobertura da Apple.

Nenhuma verificação garante 100% a procedência; use junto com a nota fiscal e as consultas oficiais.

## Baixar

Baixe o `CheckCel.exe` na página [Releases](../../releases/latest). Depois, use o botão
**Atualizações** dentro do programa.

## Requisitos

- Android: depuração USB ativada no celular (o programa baixa o adb do Google sozinho).
- iPhone: app "Dispositivos Apple" (Microsoft Store) ou iTunes instalado no PC.

## Créditos

Base TAC: [MoazEb/tac-database](https://github.com/MoazEb/tac-database) (MIT, ver `LICENSE-tacdb.txt`).
