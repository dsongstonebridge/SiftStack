# Run by the Windows task "Deep prospect family re-check daily" (tools\register_dp_family_recheck_task.ps1).
# Living / not-verified owners whose Dial First and Dial Second numbers callers have all
# marked Wrong or Dead get close family scored, automatically (Jeff, 2026-12-21).
# Fires on logon, unlock, wake and every 15 minutes, never wakes the PC; the Python side
# runs once a day and is silent otherwise.
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$py = if ($env:SIFTSTACK_PYTHON) { $env:SIFTSTACK_PYTHON }
      else { "C:\Users\dsong\OneDrive\Desktop\SiftStack\.venv\Scripts\python.exe" }
$log = Join-Path $repo "logs\dp_family_recheck.log"
Set-Location (Join-Path $repo "src")
$env:PYTHONIOENCODING = "utf-8"
& $py "deep_prospect_run.py" recheck --scheduled *>> $log
exit $LASTEXITCODE
