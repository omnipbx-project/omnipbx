param(
    [string]$RuntimeDir = (Resolve-Path "$PSScriptRoot\..\deploy\runtime").Path
)
$AgentPath = (Resolve-Path "$PSScriptRoot\omnipbx_host_agent.py").Path
$PythonExe = (Get-Command python).Source
$Action = New-ScheduledTaskAction -Execute $PythonExe -Argument "`"$AgentPath`" --runtime-dir `"$RuntimeDir`" --interval 5"
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName "OmniPBXHostAgent" -Action $Action -Trigger $Trigger -Principal $Principal -Force
Start-ScheduledTask -TaskName "OmniPBXHostAgent"
Write-Host "OmniPBXHostAgent installed and started."
