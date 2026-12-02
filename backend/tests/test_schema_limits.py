import sqlite3

import pytest

from fastapi.testclient import TestClient

from backend.app import create_app
import backend.app as backend_app


def wide_schema(count):
    return {'tables': [{'id': 'wide', 'name': 'wide', 'columns': [
        dict(id=f'c{i}', name=f'c{i}', type='INTEGER', primaryKey=i == 0)
        for i in range(count)]}]}


def test_ts04_rejects_wide_schema_without_data_loss(tmp_path):
    client = TestClient(create_app(tmp_path), raise_server_exceptions=False)
    for template in (None, 'university'):
        body = {'name': 'QA schema limits'}
        if template:
            body['template'] = template
        project = client.post('/api/projects', json=body).json()
        url = f"/api/projects/{project['id']}"
        response = client.put(url + '/schema', json={'revision': 1, 'schema': wide_schema(2100)})
        assert response.status_code == 422, response.text
        assert response.headers['content-type'] == 'application/json'
        assert response.json()['error']['code'] == 'INVALID_SCHEMA'
        assert 'SQLite' in response.json()['error']['message']
        assert client.get(url).json() == project
        with sqlite3.connect(tmp_path / (project['id'] + '.sqlite3')) as db:
            assert db.execute("SELECT name FROM sqlite_master WHERE name='wide'").fetchall() == []
            if template:
                assert db.execute('SELECT COUNT(*) FROM students').fetchone()[0] == 3
                assert db.execute('SELECT COUNT(*) FROM groups').fetchone()[0] == 2
        # A failed save must not consume the revision or block the next save.
        assert client.put(url + '/schema', json={'revision': 1, 'schema': project['schema']}).status_code == 200


def test_sqlite_column_boundary(tmp_path):
    with sqlite3.connect(':memory:') as db:
        if hasattr(db, 'getlimit'):
            limit = db.getlimit(sqlite3.SQLITE_LIMIT_COLUMN)
        else:
            options = [row[0] for row in db.execute('PRAGMA compile_options')]
            limit = next((int(o.split('=')[1]) for o in options if o.startswith('MAX_COLUMN=')), 2000)
    client = TestClient(create_app(tmp_path), raise_server_exceptions=False)
    project = client.post('/api/projects', json={'name': 'Boundary'}).json()
    url = f"/api/projects/{project['id']}/schema"
    response = client.put(url, json={'revision': 1, 'schema': wide_schema(limit)})
    assert response.status_code == 200, response.text
    response = client.put(url, json={'revision': 2, 'schema': wide_schema(limit + 1)})
    assert response.status_code == 422, response.text


@pytest.mark.parametrize('error', [sqlite3.OperationalError('too many SQL variables'),
                                 sqlite3.DataError('string or blob too big')])
def test_capacity_failure_during_rebuild_rolls_back(tmp_path, monkeypatch, error):
    client = TestClient(create_app(tmp_path), raise_server_exceptions=False)
    project = client.post('/api/projects', json={'name': 'Rollback', 'template': 'university'}).json()

    def fail_rebuild(db, schema):
        raise error

    monkeypatch.setattr(backend_app, 'create_tables', fail_rebuild)
    url = f"/api/projects/{project['id']}"
    response = client.put(url + '/schema', json={'revision': 1, 'schema': project['schema']})
    assert response.status_code == 422, response.text
    assert response.json()['error']['code'] == 'INVALID_SCHEMA'
    assert client.get(url).json() == project
    with sqlite3.connect(tmp_path / (project['id'] + '.sqlite3')) as db:
        assert db.execute('SELECT COUNT(*) FROM students').fetchone()[0] == 3
