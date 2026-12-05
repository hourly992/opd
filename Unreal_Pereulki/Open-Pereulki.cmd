@echo off
setlocal
set "UE_ROOT=C:\Program Files\Epic Games\UE_5.8"
if defined PEREULKI_UE_ROOT set "UE_ROOT=%PEREULKI_UE_ROOT%"
set "UE_EDITOR=%UE_ROOT%\Engine\Binaries\Win64\UnrealEditor.exe"
if exist "%UE_EDITOR%" goto launch
echo Unreal Editor 5.8 was not found at "%UE_EDITOR%".
echo Set PEREULKI_UE_ROOT to your UE 5.8 installation folder.
pause
exit /b 1
:launch
start "" "%UE_EDITOR%" "%~dp0Pereulki.uproject"
