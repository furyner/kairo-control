"""One persistent async task, independent of the lifespan of an MCP call."""
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def write_state(folder, **fields):
    p = folder / 'state.json'
    temp = folder / 'state.json.tmp'
    temp.write_text(json.dumps(fields, ensure_ascii=False), encoding='utf-8')
    temp.replace(p)


def main():
    folder = Path(sys.argv[1]).resolve()
    spec = json.loads((folder / 'spec.json').read_text(encoding='utf-8'))
    write_state(folder, status='running', started=datetime.now(timezone.utc).isoformat())
    try:
        with (folder / 'stdout.log').open('wb') as out, (folder / 'stderr.log').open('wb') as err:
            p = subprocess.Popen(spec['argv'], cwd=spec['cwd'], stdout=out, stderr=err,
                                 stdin=subprocess.DEVNULL)
            write_state(folder, status='running', pid=p.pid,
                        started=datetime.now(timezone.utc).isoformat())
            result = p.wait()
        write_state(folder, status='completed', exit_code=result, pid=p.pid,
                    ended=datetime.now(timezone.utc).isoformat())
    except Exception as e:
        write_state(folder, status='error', error=str(e), ended=datetime.now(timezone.utc).isoformat())


if __name__ == '__main__':
    main()
