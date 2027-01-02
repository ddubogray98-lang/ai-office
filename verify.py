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
areas = ('Управление', 'Регламенты', 'Ядро', 'Инструменты', 'ИИ-агенты', 'Навыки',
         'База знаний', 'Исследования', 'Коммерция', 'Контроль качества',
         'Разработка', 'Внедрение и сопровождение', 'Аналитика и проектирование')
assert all((work/area/'.git').is_dir() for area in areas)
for skill in ('office-dialogs','office-director','office-documents','office-staff'):
    assert (company/'.agents/skills'/skill/'SKILL.md').is_file()
events = {'SessionStart','UserPromptSubmit','PreToolUse','PostToolUse','PreCompact','Stop'}
assert events <= json.loads((company/'.codex/hooks.json').read_text())['hooks'].keys()
version_file = base / '.office-version'
version = version_file.read_text().strip() if version_file.exists() else '1.0.0'
assert len(json.loads(subprocess.check_output([ops/'staff','catalog']))) == (77 if version == '2.1.0' else 76)
assert json.loads(subprocess.check_output([ops/'staff','prepare','04-04']))['code'] == '04-04'
if version == '2.1.0':
    assert json.loads(subprocess.check_output([ops/'staff','prepare','05-08']))['code'] == '05-08'
    assert os.access(ops/'office-flow', os.X_OK)
    assert (company/'.agents/skills/office-05-08/SKILL.md').is_file()
    subprocess.run(['psql', '-X', '-w', '-v', 'ON_ERROR_STOP=1', '-q',
                    '-h', '/run/ai-office-db', '-p', '55439', '-d', 'office_ops_v1',
                    '-c', 'SELECT 1 FROM flow12.runs, flow12.events, flow12.counts LIMIT 0'],
                   check=True, timeout=15, stdout=subprocess.DEVNULL)
if version in ('2.0.0', '2.1.0'):
    import runpy
    skills = company / '.agents/skills'
    practices = json.loads((ops/'practices.json').read_text())
    assert len(practices) == 64 and sum(map(len, practices.values())) == 417
    for name in ['office-rust', 'office-go', 'office-professional',
                 *('office-method-' + code for code in practices)]:
        assert (skills/name/'SKILL.md').stat().st_size > 100
    staff = runpy.run_path(str(ops/'staff.py'))
    count = 0
    for code in staff['cards']:
        for method in (None, *staff['methods']['library'].get(code, {})):
            result = staff['prepare'](code, method=method)
            assert result['packet']['competence']['code'] == code
            assert result['packet']['knowledge']['principle']
            count += 1
    assert count == (166 if version == '2.1.0' else 164), count
    print(user, 'verified profiles and operations', count)
print(user, 'jobs', json.loads(subprocess.check_output([ops/'office','report']))['total'])
servers = tomllib.loads((company/'.codex/config.toml').read_text())['mcp_servers']
required = ('company_memory','company_access','company_staff','company_coordinator',
            'company_training','company_dialogs','company_documents')
assert set(required) <= servers.keys()
hook = subprocess.check_output([base/"mcp-v1/venv/bin/python", "-I", base/"hooks-v1/memory41.py"],
    input=json.dumps({"hook_event_name":"SessionStart","cwd":str(company)}).encode(),timeout=30)
assert "hookSpecificOutput" in json.loads(hook), "SessionStart failed"
print(user, "SessionStart OK")


async def test():
    for name in required:
        cfg = servers[name]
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
