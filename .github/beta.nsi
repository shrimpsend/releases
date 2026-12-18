Unicode true
RequestExecutionLevel user
Name "ShrimpSend Beta"
OutFile "${OUT}"
Icon "${ICON}"
InstallDir "$LOCALAPPDATA\Programs\ShrimpSend Beta"
SetCompressor /SOLID lzma
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles
Section
  SetOutPath "$INSTDIR"
  File /r "${BUNDLE}\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\ShrimpSend Beta.lnk" "$INSTDIR\虾传.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ShrimpSendBeta" "DisplayName" "ShrimpSend Beta"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ShrimpSendBeta" "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd
Section "Uninstall"
  Delete "$SMPROGRAMS\ShrimpSend Beta.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ShrimpSendBeta"
  Delete "$INSTDIR\虾传.exe"
  Delete "$INSTDIR\*.dll"
  RMDir /r "$INSTDIR\data"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
