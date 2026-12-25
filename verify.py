"""Read-only application checks under each operating-system account."""
import asyncio
import json
import os
from pathlib import Path
import pwd
import subprocess
import tomllib

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

base = Path('/srv/ai-office')
company = base / 'Компания'
user = pwd.getpwuid(os.getuid()).pw_name
os.chdir(company)
ops = base / 'operations-v1'
work = base/user.removeprefix('ai-')/'Работа'
assert len(list(work.glob('*/.git'))) == 13
assert len(list(company.glob('.agents/skills/*/SKILL.md'))) == 4
assert len(json.loads((company/'.codex/hooks.json').read_text())['hooks']) == 6
assert len(json.loads(subprocess.check_output([ops/'staff','catalog']))) == 76
assert json.loads(subprocess.check_output([ops/'staff','prepare','04-04']))['code'] == '04-04'
print(user, 'jobs', json.loads(subprocess.check_output([ops/'office','report']))['total'])
servers = tomllib.loads((company/'.codex/config.toml').read_text())['mcp_servers']
assert len(servers) == 7
hook = subprocess.check_output([base/"mcp-v1/venv/bin/python", "-I", base/"hooks-v1/memory41.py"],
    input=json.dumps({"hook_event_name":"SessionStart","cwd":str(company)}).encode(),timeout=30)
assert "hookSpecificOutput" in json.loads(hook), "SessionStart failed"
print(user, "SessionStart OK")


async def test():
    for name, cfg in servers.items():
        server = StdioServerParameters(command=cfg['command'], args=cfg['args'])
        async with stdio_client(server) as channels, ClientSession(*channels) as client:
            await client.initialize()
            tools = await client.list_tools()
            assert tools.tools
            print(name, len(tools.tools))
            if name == 'company_memory':
                result = await client.call_tool('memory', {'project':'ai-office', 'object_key':'passport'})
                assert not result.isError and 'passport' in str(result.content)
            if name in ('company_coordinator','company_training'):
                result = await client.call_tool('department_catalog', {})
                assert not result.isError and 'analysis' in str(result.content)


asyncio.run(test())
