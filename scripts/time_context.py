"""Read the UTC clock afresh and convert through real IANA timezone rules."""

from datetime import datetime, timezone
import json
import shutil
import subprocess
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


INTL_CONVERT = r"""
const [zone, instant] = process.argv.slice(1);
const date = new Date(instant);
const parts = new Intl.DateTimeFormat('en-CA', {
 timeZone: zone, year:'numeric',month:'2-digit',day:'2-digit',
 hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'
}).formatToParts(date);
const p = Object.fromEntries(parts.filter(x=>x.type!=='literal').map(x=>[x.type,x.value]));
const localAsUTC=Date.UTC(+p.year,+p.month-1,+p.day,+p.hour,+p.minute,+p.second);
const offset=Math.round((localAsUTC-Math.floor(date.getTime()/1000)*1000)/60000);
const sign=offset<0?'-':'+';
const abs=Math.abs(offset),pad=n=>String(n).padStart(2,'0');
process.stdout.write(JSON.stringify({
 local_iso:`${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}:${p.second}${sign}${pad(Math.floor(abs/60))}:${pad(abs%60)}`
}));
"""


def read_time(zone, instant=None):
    """An explicit instant is for a fresh host-clock snapshot or deterministic tests."""
    if not isinstance(zone, str) or not zone.strip():
        raise ValueError("User-local timezone required; use the current host timezone or ask the user")
    utc = datetime.now(timezone.utc) if instant is None else instant
    if not isinstance(utc, datetime) or utc.utcoffset() is None:
        raise ValueError("Clock instant must be timezone-aware")
    utc = utc.astimezone(timezone.utc)
    try:
        local = utc.astimezone(ZoneInfo(zone))
        provider = "python_zoneinfo"
    except ZoneInfoNotFoundError:
        node = shutil.which("node")
        if not node:
            raise ValueError("IANA timezone data unavailable: install tzdata or supply a host with Node.js Intl; do not reuse a fixed UTC offset") from None
        try:
            converted = subprocess.run([node, "-e", INTL_CONVERT, zone, utc.isoformat()],
                                       capture_output=True, text=True, check=True, timeout=10,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            local = datetime.fromisoformat(json.loads(converted.stdout)["local_iso"])
        except (OSError, subprocess.SubprocessError, ValueError, KeyError) as error:
            raise ValueError("Cannot resolve current user timezone; verify its IANA name") from error
        provider = "node_intl"
    return {"utc": utc.isoformat(timespec="seconds"), "local": local.isoformat(timespec="seconds"),
            "timezone": zone, "provider": provider,
            "clock_source": "system_utc_clock" if instant is None else "provided_clock_snapshot"}


def current_local_time(zone, instant=None):
    return datetime.fromisoformat(read_time(zone, instant)["local"])
