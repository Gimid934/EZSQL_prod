import copy
import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app


def setup(tmp_path):
    client = TestClient(create_app(tmp_path), raise_server_exceptions=False)
    project = client.post('/api/projects', json={'name': 'Deletion test', 'template': 'university'}).json()
    return client, project, '/api/projects/' + project['id']


def test_confirmation_is_required_per_request_and_preserves_surviving_values(tmp_path):
    client, project, url = setup(tmp_path)
    schema = copy.deepcopy(project['schema'])
    schema['tables'][1]['columns'].pop(1)  # populated students.name
    body = {'revision': 1, 'schema': schema}
    for confirmation in (None, False):
        request = dict(body)
        if confirmation is not None:
            request['confirmDataLoss'] = confirmation
        response = client.put(url + '/schema', json=request)
        assert response.status_code == 409
        assert response.json()['error']['code'] == 'UNSAFE_SCHEMA_CHANGE'
        assert client.get(url).json() == project
    response = client.put(url + '/schema', json=dict(body, confirmDataLoss=True))
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved['revision'] == 2
    assert 'confirmDataLoss' not in saved
    with sqlite3.connect(tmp_path / (project['id'] + '.sqlite3')) as db:
        assert db.execute('SELECT * FROM students ORDER BY id').fetchall() == [(1, 20, 1), (2, 19, 1), (3, 21, 2)]
        assert [c[1] for c in db.execute('PRAGMA table_info(students)')] == ['id', 'age', 'group_id']
    # Consent is never remembered for a later deletion.
    schema['tables'].pop(1)
    body = {'revision': 2, 'schema': schema}
    assert client.put(url + '/schema', json=body).status_code == 409
    assert client.get(url).json() == saved
    response = client.put(url + '/schema', json=dict(body, confirmDataLoss=True))
    assert response.status_code == 200
    assert response.json()['revision'] == 3
    restarted = TestClient(create_app(tmp_path))
    assert restarted.get(url).json() == response.json()
    with sqlite3.connect(tmp_path / (project['id'] + '.sqlite3')) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE name='students'").fetchall() == []
        assert db.execute('SELECT COUNT(*) FROM groups').fetchone()[0] == 2


def test_confirmation_does_not_override_revision_or_fk_and_rolls_back(tmp_path):
    client, project, url = setup(tmp_path)
    schema = copy.deepcopy(project['schema'])
    schema['tables'][1]['columns'].pop(1)
    response = client.put(url + '/schema', json={'revision': 0, 'schema': schema, 'confirmDataLoss': True})
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'REVISION_CONFLICT'
    # Syntactically valid FK with incompatible saved values fails after rebuild.
    schema['tables'].append({'id': 'empty', 'name': 'empty', 'columns': [
        {'id': 'id', 'name': 'id', 'type': 'INTEGER', 'primaryKey': True}]})
    schema['tables'][1]['columns'][-1]['references']['tableId'] = 'empty'
    response = client.put(url + '/schema', json={'revision': 1, 'schema': schema, 'confirmDataLoss': True})
    assert response.status_code == 422, response.text
    assert client.get(url).json() == project
    with sqlite3.connect(tmp_path / (project['id'] + '.sqlite3')) as db:
        assert db.execute('SELECT name FROM students ORDER BY id').fetchall() == [('Анна',), ('Иван',), ('Мария',)]
        assert db.execute("SELECT name FROM sqlite_master WHERE name='empty'").fetchall() == []


def test_delete_referenced_table_requires_explicit_fk_removal(tmp_path):
    client, project, url = setup(tmp_path)
    other = client.post('/api/projects', json={'name': 'Other', 'template': 'university'}).json()
    schema = copy.deepcopy(project['schema'])
    schema['tables'].pop(0)  # groups
    body = {'revision': 1, 'schema': schema, 'confirmDataLoss': True}
    assert client.put(url + '/schema', json=body).status_code == 422
    assert client.get(url).json() == project
    del schema['tables'][0]['columns'][-1]['references']
    response = client.put(url + '/schema', json=body)
    assert response.status_code == 200, response.text
    with sqlite3.connect(tmp_path / (project['id'] + '.sqlite3')) as db:
        assert db.execute('SELECT group_id FROM students ORDER BY id').fetchall() == [(1,), (1,), (2,)]
    assert client.get('/api/projects/' + other['id']).json() == other


@pytest.mark.parametrize('bad_value', ['true', 1, None])
def test_confirmation_requires_json_boolean(tmp_path, bad_value):
    client, project, url = setup(tmp_path)
    response = client.put(url + '/schema', json={'revision': 1, 'schema': {'tables': []}, 'confirmDataLoss': bad_value})
    assert response.status_code == 422
    assert client.get(url).json() == project


def test_confirmation_cannot_change_types_or_primary_keys(tmp_path):
    client, project, url = setup(tmp_path)
    for change in ('type', 'pk'):
        schema = copy.deepcopy(project['schema'])
        if change == 'type':
            schema['tables'][1]['columns'][1]['type'] = 'REAL'
        else:
            schema['tables'][1]['columns'][0]['primaryKey'] = False
            schema['tables'][1]['columns'][1]['primaryKey'] = True
        response = client.put(url + '/schema', json={'revision': 1, 'schema': schema, 'confirmDataLoss': True})
        assert response.status_code == 409, response.text
        assert response.json()['error']['code'] == 'UNSAFE_SCHEMA_CHANGE'
        assert client.get(url).json() == project
