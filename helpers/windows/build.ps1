$ErrorActionPreference = "Stop"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
dotnet publish "$dir\WinCuaHelper.csproj" -c Release -r win-x64 --self-contained false -p:PublishSingleFile=true -o "$dir"
Write-Host "Built $dir\WinCuaHelper.exe"
