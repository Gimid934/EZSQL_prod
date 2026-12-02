import copy
import json
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app


FIXTURE = Path(__file__).with_name('fixtures') / 'text_fk_schema.json'


def test_published_contract_matches_routes_and_error_shape(tmp_path):
    app = create_app(tmp_path)
    client = TestClient(app)
    document = client.get('/openapi.json').json()
    expected = json.loads(Path('docs/api-contract.json').read_text(encoding='utf-8'))
    assert document == expected
    normalize = lambda path: re.sub(r'\{[^}]+\}', '{}', path)
    actual = {(normalize(route.path), method.lower()) for route in app.routes
              if route.path.startswith('/api/') for method in route.methods}
    described = {(normalize(path), method) for path, methods in document['paths'].items()
                 for method in methods if method in ('get', 'post', 'put', 'patch')}
    assert actual == described
    assert document['paths']['/api/schema/sql']['post']['responses']['422']['content']['application/json']['schema'] == {'$ref': '#/components/schemas/Error'}
    for path in ('/api/schema/sql', '/api/projects'):
        response = client.post(path, json={})
        assert response.status_code == 422
        assert set(response.json()) == {'error'}
        assert set(response.json()['error']) == {'code', 'message'}
    project = client.post('/api/projects', json={'name': 'Types', 'template': None}).json()
    assert project['schema'] == {'tables': []}


@pytest.mark.parametrize('bad_kind', ['table-id', 'column-id', 'type', 'pk', 'reserved', 'duplicate'])
def test_text_fk_failures_preserve_data_and_revision(tmp_path, bad_kind):
    client = TestClient(create_app(tmp_path), raise_server_exceptions=False)
    project = client.post('/api/projects', json={'name': 'Text PK'}).json()
    url = '/api/projects/' + project['id']
    schema = json.loads(FIXTURE.read_text(encoding='utf-8'))
    response = client.put(url + '/schema', json={'revision': 1, 'schema': schema})
    assert response.status_code == 200, response.text
    saved = response.json()
    assert 'REFERENCES "departments"("code")' in saved['schemaSql']
    path = tmp_path / (project['id'] + '.sqlite3')
    with sqlite3.connect(path) as db:
        db.execute('INSERT INTO departments VALUES (?)', ('CS',))
        db.execute('INSERT INTO courses VALUES (?, ?)', (1, 'CS'))
    bad = copy.deepcopy(schema)
    link = bad['tables'][1]['columns'][1]
    if bad_kind == 'table-id':
        link['references']['tableId'] = 'departments'  # name is not the stable ID
    elif bad_kind == 'column-id':
        link['references']['columnId'] = 'code'
    elif bad_kind == 'type':
        link['type'] = 'INTEGER'
    elif bad_kind == 'pk':
        bad['tables'][0]['columns'][0]['primaryKey'] = False
    elif bad_kind == 'reserved':
        bad['tables'][0]['name'] = 'SQLite_internal'
    else:
        bad['tables'].append(copy.deepcopy(bad['tables'][0]))
    response = client.put(url + '/schema', json={'revision': 2, 'schema': bad})
    assert response.status_code == 422, response.text
    assert response.json()['error']['code'] == 'INVALID_SCHEMA'
    assert client.get(url).json() == saved
    response = client.put(url + '/schema', json={'revision': 1, 'schema': schema})
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'REVISION_CONFLICT'
    assert client.get(url).json() == saved
    # A valid retry with unchanged version succeeds after both kinds of rejection.
    response = client.put(url + '/schema', json={'revision': 2, 'schema': schema})
    assert response.status_code == 200
    assert response.json()['revision'] == 3
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT * FROM courses').fetchall() == [(1, 'CS')]
        assert db.execute('SELECT * FROM departments').fetchall() == [('CS',)]
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []
