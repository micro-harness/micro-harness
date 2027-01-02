!include "MUI2.nsh"

Name "ZeroHarness"
OutFile "dist\ZeroHarnessSetup.exe"
InstallDir "$LOCALAPPDATA\Programs\ZeroHarness"
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define MUI_ICON "assets\icon.ico"
!define MUI_UNICON "assets\icon.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\ZeroHarness.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Launch ZeroHarness"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

Section "ZeroHarness Desktop" SecMain
  SetOutPath "$INSTDIR"
  File "target\release\ZeroHarness.exe"
  File "target\release\WebView2Loader.dll"
  SetOutPath "$INSTDIR\zeroharness-server"
  File /r "target\release\zeroharness-server\*"

  CreateDirectory "$SMPROGRAMS\ZeroHarness"
  CreateShortcut "$SMPROGRAMS\ZeroHarness\ZeroHarness.lnk" "$INSTDIR\ZeroHarness.exe" "" "$INSTDIR\ZeroHarness.exe" 0
  CreateShortcut "$DESKTOP\ZeroHarness.lnk" "$INSTDIR\ZeroHarness.exe" "" "$INSTDIR\ZeroHarness.exe" 0

  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ZeroHarness" "DisplayName" "ZeroHarness"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ZeroHarness" "Publisher" "ZeroHarness-AI (TrixSec)"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ZeroHarness" "DisplayVersion" "0.4.19"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ZeroHarness" "DisplayIcon" "$INSTDIR\ZeroHarness.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ZeroHarness" "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd

Section "Uninstall"
  Delete "$DESKTOP\ZeroHarness.lnk"
  RMDir /r "$SMPROGRAMS\ZeroHarness"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ZeroHarness"
SectionEnd
