@echo off
cd /d "%~dp0"
title Instalar o Jarvis

if not exist ".venv312\Scripts\python.exe" (
    echo Criando o ambiente do Python 3.12...
    py -3.12 -m venv .venv312
    if errorlevel 1 (
        echo.
        echo Nao encontrei o Python 3.12. Instale com:
        echo     winget install --id Python.Python.3.12 -e
        pause
        exit /b 1
    )
)

echo Instalando os componentes. Pode demorar na primeira vez...
".venv312\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
    echo.
    echo A instalacao falhou. Verifique a internet e tente de novo.
    pause
    exit /b 1
)

".venv312\Scripts\python.exe" instalar.py
pause
