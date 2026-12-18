; SPDX-License-Identifier: AGPL-3.0-or-later
; Instalador do Tabulador SUS para Windows (Inno Setup 6). Gerado pelo GitHub Actions (.github/workflows/instaladores.yml):
;   ISCC.exe /DVersao=0.2.0 /DOrigem=<pasta com python\ e programa\> /O<saída> tabsus.iss
; Instala só para o usuário (sem administrador) em %LOCALAPPDATA%\Programs\Tabulador SUS. Os dados ficam em
; %LOCALAPPDATA%\tabsus e não são apagados ao desinstalar.

#ifndef Versao
  #define Versao "0.0.0"
#endif
#ifndef Origem
  #define Origem "..\..\dist\app"
#endif

[Setup]
AppId={{6E4B7F2A-9C1D-4E8B-A5F3-2D7C0B9E1A64}
AppName=Tabulador SUS
AppVersion={#Versao}
AppPublisher=Tabulador SUS
AppComments=Tabulador de dados públicos do SUS (SIH, SIA, CNES e Atenção Primária)
DefaultDirName={localappdata}\Programs\Tabulador SUS
DefaultGroupName=Tabulador SUS
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputBaseFilename=tabulador-sus-{#Versao}-windows-x64
LicenseFile=..\..\LICENSE
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
UninstallDisplayName=Tabulador SUS
SetupIconFile=icone.ico
UninstallDisplayIcon={app}\icone.ico

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "atalho"; Description: "Criar atalho na área de trabalho"; Flags: unchecked
Name: "carga"; Description: "Atualizar os dados do DATASUS todo dia às 14h (Agendador de Tarefas)"

[Files]
Source: "icone.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Origem}\python\*"; DestDir: "{app}\python"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#Origem}\programa\*"; DestDir: "{app}\programa"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\Tabulador SUS"; Filename: "{app}\python\pythonw.exe"; Parameters: "-X utf8 -m tabsus app"; WorkingDir: "{app}\programa"; IconFilename: "{app}\icone.ico"
Name: "{group}\Tabulador SUS no navegador"; Filename: "{app}\python\pythonw.exe"; Parameters: "-X utf8 -m tabsus app --navegador"; WorkingDir: "{app}\programa"; IconFilename: "{app}\icone.ico"
Name: "{group}\Desinstalar o Tabulador SUS"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Tabulador SUS"; Filename: "{app}\python\pythonw.exe"; Parameters: "-X utf8 -m tabsus app"; WorkingDir: "{app}\programa"; IconFilename: "{app}\icone.ico"; Tasks: atalho

[Run]
Filename: "schtasks.exe"; Parameters: "/Create /F /SC DAILY /ST 14:00 /TN ""Tabulador SUS - carga diaria"" /TR ""\""{app}\python\pythonw.exe\"" -X utf8 -m tabsus automatico"""; Flags: runhidden; Tasks: carga
; versões antigas buscavam a Atenção Primária (SIAPS) ao entrar no Windows: a tarefa sai
Filename: "schtasks.exe"; Parameters: "/Delete /F /TN ""Tabulador SUS - Atencao Primaria"""; Flags: runhidden
Filename: "{app}\python\pythonw.exe"; Parameters: "-X utf8 -m tabsus app"; WorkingDir: "{app}\programa"; Description: "Abrir o Tabulador SUS"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "schtasks.exe"; Parameters: "/Delete /F /TN ""Tabulador SUS - carga diaria"""; Flags: runhidden; RunOnceId: "carga"
Filename: "schtasks.exe"; Parameters: "/Delete /F /TN ""Tabulador SUS - Atencao Primaria"""; Flags: runhidden; RunOnceId: "aps"
