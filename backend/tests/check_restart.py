"""Run with the backend venv Python from the repository root."""
import copy
import json
from contextlib import closing
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx


def main():
    with tempfile.TemporaryDirectory(prefix='ezsql-qa-') as directory:
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        env = dict(os.environ, EZSQL_DATA_DIR=directory)
        with httpx.Client(base_url=f'http://127.0.0.1:{port}', trust_env=False) as client:
            process = None

            def start():
                child = subprocess.Popen(
                    [sys.executable, '-m', 'uvicorn', 'backend.app:app',
                     '--host', '127.0.0.1', '--port', str(port)],
                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    for _ in range(100):
                        if child.poll() is not None:
                            raise RuntimeError('uvicorn exited before readiness')
                        try:
                            if client.get('/api/projects').status_code == 200:
                                return child
                        except httpx.TransportError:
                            pass
                        time.sleep(0.1)
                    raise RuntimeError('uvicorn readiness timeout')
                except BaseException:
                    child.terminate()
                    child.wait(timeout=10)
                    raise

            try:
                process = start()
                catalog = client.get('/api/lessons').json()
                assert len(catalog) == 16
                for lesson in catalog:
                    if lesson.get('difficulty') == 'medium':
                        assert 2 <= len(lesson['schema']['tables']) <= 3
                    elif lesson.get('difficulty') == 'hard':
                        assert 4 <= len(lesson['schema']['tables']) <= 5
                response = client.post('/api/projects', json={'name': 'QA University', 'template': 'university'})
                assert response.status_code == 201, response.text
                project = response.json()
                pid = project['id']
                schema = copy.deepcopy(project['schema'])
                schema['tables'][1]['columns'].append(dict(id='email', name='email', type='TEXT', primaryKey=False))
                response = client.put(f'/api/projects/{pid}/schema', json={'revision': 1, 'schema': schema})
                assert response.status_code == 200, response.text
                saved = response.json()
                assert saved['revision'] == 2
                contract = json.loads(Path('docs/api-contract.json').read_text(encoding='utf-8'))
                query = contract['paths']['/api/projects/{id}/query/execute']['post']['requestBody']['content']['application/json']['example']
                response = client.post(f'/api/projects/{pid}/query/execute', json=query)
                assert response.status_code == 200, response.text
                assert response.json()['rows'] == [['Анна', 'ИТ-1'], ['Мария', 'ИТ-2']]
                response = client.post('/api/exercises/students-by-group/attempt', json=query)
                assert response.status_code == 200 and response.json()['correct'], response.text
                process.terminate()
                process.wait(timeout=10)
                process = start()
                assert client.get(f'/api/projects/{pid}').json() == saved
                assert client.get('/api/projects').json() == [{'id': pid, 'name': 'QA University'}]
                assert client.get('/api/progress').json() == {'completedExerciseIds': ['students-by-group']}
                assert client.get('/api/lessons').json() == catalog
                with closing(sqlite3.connect(Path(directory) / f'{pid}.sqlite3')) as db:
                    assert db.execute('SELECT name, age, group_id, email FROM students ORDER BY id').fetchall() == [
                        ('Анна', 20, 1, None), ('Иван', 19, 1, None), ('Мария', 21, 2, None)]
                print('PASS: HTTP create/save/SELECT/attempt, process restart, persisted schema/revision/list/rows/progress')
            finally:
                if process is not None and process.poll() is None:
                    process.terminate()
                    process.wait(timeout=10)


if __name__ == '__main__':
    main()
