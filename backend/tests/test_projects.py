import copy
import sqlite3

from fastapi.testclient import TestClient
from backend.app import create_app


def test_projects_persistence_and_schema(tmp_path):
    client = TestClient(create_app(tmp_path))
    assert client.get('/api/projects').json() == []
    response = client.post('/api/projects', json={'name': 'Университет', 'template': 'university'})
    assert response.status_code == 201
    project = response.json()
    pid = project['id']
    assert client.get('/api/projects').json() == [{'id': pid, 'name': 'Университет'}]
    schema = copy.deepcopy(project['schema'])
    schema['tables'][1]['columns'].append(dict(id='email', name='email', type='TEXT', primaryKey=False))
    response = client.put(f'/api/projects/{pid}/schema', json={'revision': 1, 'schema': schema})
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved['revision'] == 2
    restarted = TestClient(create_app(tmp_path))
    assert restarted.get(f'/api/projects/{pid}').json() == saved
    with sqlite3.connect(tmp_path / f'{pid}.sqlite3') as db:
        assert db.execute('SELECT name, age, group_id, email FROM students ORDER BY id').fetchall() == [('Анна', 20, 1, None), ('Иван', 19, 1, None), ('Мария', 21, 2, None)]
    assert client.put(f'/api/projects/{pid}/schema', json={'revision': 1, 'schema': schema}).status_code == 409
    invalid = copy.deepcopy(schema)
    invalid['tables'][1]['columns'][3]['references']['columnId'] = 'missing'
    response = client.put(f'/api/projects/{pid}/schema', json={'revision': 2, 'schema': invalid})
    assert response.status_code == 422
    assert response.json()['error']['code'] == 'INVALID_SCHEMA'
    unsafe = copy.deepcopy(schema)
    unsafe['tables'][1]['columns'].pop(1)
    response = client.put(f'/api/projects/{pid}/schema', json={'revision': 2, 'schema': unsafe})
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'UNSAFE_SCHEMA_CHANGE'
    assert restarted.get(f'/api/projects/{pid}').json() == saved


def test_empty_and_errors(tmp_path):
    client = TestClient(create_app(tmp_path))
    project = client.post('/api/projects', json={'name': 'Empty'}).json()
    assert project['schema'] == {'tables': []}
    schema = {'tables': [dict(id='items', name='items', columns=[dict(id='id', name='id', type='INTEGER', primaryKey=True)])]}
    assert client.put(f"/api/projects/{project['id']}/schema", json={'revision': 1, 'schema': schema}).status_code == 200
    for payload in ({}, {'name': 7}, {'name': 'X', 'template': 'unknown'}):
        response = client.post('/api/projects', json=payload)
        assert response.status_code == 422
        assert response.json()['error']['code'] == 'INVALID_INPUT'
    assert client.get('/api/projects/missing').status_code == 404
    assert client.put('/api/projects/missing/schema', json={'revision': 1, 'schema': schema}).status_code == 404
    for modify in ('duplicate', 'identifier', 'type', 'pk'):
        bad = copy.deepcopy(schema)
        if modify == 'duplicate':
            bad['tables'].append(copy.deepcopy(bad['tables'][0]))
        elif modify == 'identifier':
            bad['tables'][0]['name'] = 'x; DROP TABLE students'
        elif modify == 'type':
            bad['tables'][0]['columns'][0]['type'] = 'BLOB'
        else:
            bad['tables'][0]['columns'][0]['primaryKey'] = False
        assert client.put(f"/api/projects/{project['id']}/schema", json={'revision': 2, 'schema': bad}).status_code == 422
