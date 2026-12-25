$ErrorActionPreference = "Stop"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
# Stop any running WinCuaHelper so Windows does not lock the exe during publish
Stop-Process -Name WinCuaHelper -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 300
dotnet publish "$dir\WinCuaHelper.csproj" -c Release -r win-x64 --self-contained false -p:PublishSingleFile=true -o "$dir"
Write-Host "Built $dir\WinCuaHelper.exe"
