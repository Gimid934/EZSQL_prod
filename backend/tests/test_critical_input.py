import copy
import logging
import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app, sqlite_column_limit


def query():
    return {'tableId': 'students', 'fields': [{'tableId': 'students', 'columnId': 'id'}]}


def client_project(tmp_path):
    client = TestClient(create_app(tmp_path), raise_server_exceptions=False)
    project = client.post('/api/projects', json={'name': 'Inputs', 'template': 'university'}).json()
    return client, project


@pytest.mark.parametrize('location', ['root', 'typo', 'field', 'join', 'join-field', 'filter', 'filter-field', 'sort'])
def test_unknown_query_fields_fail_on_execute_and_attempt(tmp_path, location):
    client, project = client_project(tmp_path)
    body = query()
    if location == 'root':
        body['filters'] = [{'age': 100}]
    elif location == 'typo':
        body['fliter'] = {'value': 100}
    elif location == 'field':
        body['fields'][0]['unknown'] = 'ignored?'
    elif location.startswith('join'):
        body['join'] = {'tableId': 'groups', 'left': {'tableId': 'students', 'columnId': 'group_id'},
                        'right': {'tableId': 'groups', 'columnId': 'id'}}
        (body['join']['left'] if location == 'join-field' else body['join'])['unknown'] = True
    elif location.startswith('filter'):
        body['filter'] = {'field': {'tableId': 'students', 'columnId': 'age'}, 'op': '>', 'value': 100}
        (body['filter']['field'] if location == 'filter-field' else body['filter'])['unknown'] = True
    else:
        body['sort'] = {'field': {'tableId': 'students', 'columnId': 'age'}, 'direction': 'ASC', 'unknown': True}
    for url in (f"/api/projects/{project['id']}/query/execute", '/api/exercises/students-by-group/attempt'):
        response = client.post(url, json=body)
        assert response.status_code == 422, response.text
        assert response.json()['error']['code'] == 'INVALID_QUERY'
    valid = query()
    valid['filter'] = {'field': {'tableId': 'students', 'columnId': 'age'}, 'op': '>', 'value': 100}
    assert client.post(f"/api/projects/{project['id']}/query/execute", json=valid).json()['rows'] == []


@pytest.mark.parametrize('number', [10 ** 100, -(10 ** 100), 2 ** 63, -(2 ** 63) - 1])
def test_large_integers_fail_without_blocking_next_query(tmp_path, number):
    client, project = client_project(tmp_path)
    body = query()
    body['filter'] = {'field': {'tableId': 'students', 'columnId': 'age'}, 'op': '>=', 'value': number}
    for url in (f"/api/projects/{project['id']}/query/execute", '/api/exercises/students-by-group/attempt'):
        response = client.post(url, json=body)
        assert response.status_code == 422, response.text
        assert response.json()['error']['code'] == 'INVALID_QUERY'
    assert client.post(f"/api/projects/{project['id']}/query/execute", json=query()).status_code == 200


def test_integer_boundaries_remain_exact_and_column_limit_is_enforced(tmp_path):
    client, project = client_project(tmp_path)
    url = f"/api/projects/{project['id']}/query/execute"
    for value in (-(2 ** 63), 2 ** 63 - 1, 9007199254740993):
        body = query()
        body['filter'] = {'field': {'tableId': 'students', 'columnId': 'age'}, 'op': '>=', 'value': value}
        response = client.post(url, json=body)
        assert response.status_code == 200, response.text
        assert response.json()['params'] == [value]
        assert str(value) in response.json()['displaySql']
    with sqlite3.connect(':memory:') as db:
        limit = sqlite_column_limit(db)
    body = query()
    body['fields'] *= limit
    assert client.post(url, json=body).status_code == 200
    body['fields'].append(body['fields'][0])
    for endpoint in (url, '/api/exercises/students-by-group/attempt'):
        response = client.post(endpoint, json=body)
        assert response.status_code == 422
        assert response.json()['error']['code'] == 'INVALID_QUERY'
        assert str(limit) in response.json()['error']['message']
    assert client.post(url, json=query()).status_code == 200


def test_other_input_objects_reject_unknown_fields(tmp_path):
    client, project = client_project(tmp_path)
    assert client.post('/api/projects', json={'name': 'Name', 'unknown': True}).status_code == 422
    response = client.patch('/api/projects/' + project['id'], json={'revision': 1, 'name': 'Name', 'unknown': True})
    assert response.status_code == 422
    schema = copy.deepcopy(project['schema'])
    schema['tables'][0]['columns'][0]['unknown'] = True
    response = client.post('/api/schema/sql', json={'schema': schema})
    assert response.status_code == 422
    assert response.json()['error']['code'] == 'INVALID_SCHEMA'
    response = client.put('/api/projects/' + project['id'] + '/schema', json={'revision': 1, 'schema': project['schema'], 'force': True})
    assert response.status_code == 422
    assert client.get('/api/projects/' + project['id']).json() == project


def test_foreign_and_corrupt_project_files_are_isolated(tmp_path, caplog):
    client, project = client_project(tmp_path)
    foreign = tmp_path / 'notes.sqlite3'
    foreign.write_bytes(b'Not a project')
    bad_id = 'a' * 32
    bad = tmp_path / (bad_id + '.sqlite3')
    bad.write_bytes(b'Not a SQLite database')
    meta_id = 'b' * 32
    metadata = tmp_path / (meta_id + '.sqlite3')
    with sqlite3.connect(metadata) as db:
        db.execute('CREATE TABLE __ezsql_project (payload TEXT)')
        db.execute('INSERT INTO __ezsql_project VALUES (?)', ('{"schema": {}}',))
    before = {path.name: path.read_bytes() for path in (foreign, bad, metadata)}
    with caplog.at_level(logging.WARNING, logger='ezsql.projects'):
        response = client.get('/api/projects')
    assert response.status_code == 200
    assert response.json() == [{'id': project['id'], 'name': project['name']}]
    assert bad_id in caplog.text and meta_id in caplog.text
    for project_id in (bad_id, meta_id):
        response = client.get('/api/projects/' + project_id)
        assert response.status_code == 503
        assert response.json()['error']['code'] == 'PROJECT_UNAVAILABLE'
    assert client.get('/api/projects/notes').status_code == 404
    assert client.get('/api/projects/' + project['id']).status_code == 200
    assert {path.name: path.read_bytes() for path in (foreign, bad, metadata)} == before


@pytest.mark.parametrize('metadata', ['malformed', 'missing', 'duplicate', 'mismatched-id'])
def test_corrupt_metadata_is_not_opened_as_success(tmp_path, metadata):
    client, project = client_project(tmp_path)
    damaged_id = 'c' * 32
    path = tmp_path / (damaged_id + '.sqlite3')
    import json
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE __ezsql_project (payload TEXT)')
        payload = copy.deepcopy(project)
        if metadata != 'mismatched-id':
            payload['id'] = damaged_id
        if metadata != 'missing':
            db.execute('INSERT INTO __ezsql_project VALUES (?)', ('broken {' if metadata == 'malformed' else json.dumps(payload),))
        if metadata == 'duplicate':
            db.execute('INSERT INTO __ezsql_project VALUES (?)', (json.dumps(payload),))
    before = path.read_bytes()
    assert client.get('/api/projects').json() == [{'id': project['id'], 'name': project['name']}]
    response = client.get('/api/projects/' + damaged_id)
    assert response.status_code == 503
    assert response.json()['error']['code'] == 'PROJECT_UNAVAILABLE'
    assert path.read_bytes() == before
