"""Read-only Windows diagnostics for KeyTrace. No keystrokes or typed text are collected."""
import json
import subprocess
from datetime import datetime, timedelta


def _powershell(script, timeout=15):
    try:
        p = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True, text=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        return p.stdout.strip(), p.stderr.strip()
    except Exception as exc:
        return "", str(exc)


def collect_diagnostics(recent_events=None):
    report = {
        "created": datetime.now().astimezone().isoformat(),
        "privacy": "No typed text, screenshots, or key contents are collected.",
        "devices": [], "system_events": [], "processes": [],
        "correlation": [], "limitations": [
            "Windows virtual-key polling cannot prove a physical key is stuck.",
            "A clean event log does not rule out USB, firmware, or hardware faults.",
            "Process inventory is informational; it does not prove a software conflict."
        ]
    }
    device_script = r"""
    Get-PnpDevice -PresentOnly | Where-Object {
      $_.Class -in @('Keyboard','HIDClass','USB')
    } | Select-Object -First 100 Class,FriendlyName,Status,InstanceId |
    ConvertTo-Json -Depth 3 -Compress
    """
    out, err = _powershell(device_script)
    try:
        if out:
            data = json.loads(out)
            report["devices"] = data if isinstance(data, list) else [data]
    except Exception:
        report["device_query_note"] = "Could not parse Plug and Play device inventory."
    if err:
        report["device_query_note"] = err[:1000]

    event_script = r"""
    $since=(Get-Date).AddMinutes(-15)
    $providers=@('Microsoft-Windows-Kernel-PnP','Microsoft-Windows-USB-USBHUB3',
      'Microsoft-Windows-DriverFrameworks-UserMode','Microsoft-Windows-HidClass')
    Get-WinEvent -FilterHashtable @{LogName='System';StartTime=$since} -ErrorAction SilentlyContinue |
      Where-Object { $providers -contains $_.ProviderName -or $_.ProviderName -match 'USB|HID|PnP' } |
      Select-Object -First 80 TimeCreated,Id,LevelDisplayName,ProviderName,Message |
      ConvertTo-Json -Depth 3 -Compress
    """
    out, err = _powershell(event_script, 20)
    try:
        if out:
            data = json.loads(out)
            report["system_events"] = data if isinstance(data, list) else [data]
    except Exception:
        report["event_query_note"] = "Could not parse Windows event log results."
    if err:
        report["event_query_note"] = err[:1000]

    proc_script = r"""
    Get-Process | Where-Object {
      $_.ProcessName -match 'powertoys|autohotkey|autohotkey64|interception|rewasd|logitech|razer|steelseries|corsair|ghub|synapse'
    } | Select-Object ProcessName,Id | ConvertTo-Json -Compress
    """
    out, err = _powershell(proc_script)
    try:
        if out:
            data = json.loads(out)
            report["processes"] = data if isinstance(data, list) else [data]
    except Exception:
        report["process_query_note"] = "Could not parse process inventory."
    if recent_events:
        report["keytrace_recent_events"] = recent_events[-200:]
        report["correlation"].append(
            "Recent KeyTrace key transitions are included for timestamp comparison with system events."
        )
    return report
