# Gera um executável portátil único (dist\Lionia.exe) caso queira levar para outro PC sem Python.
# No PC atual, o Lionia.exe na raiz já executa diretamente o código atualizado do projeto.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\pyinstaller.exe `
    --noconfirm `
    --onefile `
    --windowed `
    --name "Lionia" `
    --icon "assets\lionia.ico" `
    main.py

Write-Host "Executável portátil gerado em: $PSScriptRoot\dist\Lionia.exe" -ForegroundColor Green
