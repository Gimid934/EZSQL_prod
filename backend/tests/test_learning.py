import copy
import json
import sqlite3

from fastapi.testclient import TestClient
from backend.app import create_app


def example_query():
    with open('docs/api-contract.json', encoding='utf-8') as stream:
        return json.load(stream)['paths']['/api/projects/{id}/query/execute']['post']['requestBody']['content']['application/json']['example']


def setup(tmp_path):
    client = TestClient(create_app(tmp_path))
    project = client.post('/api/projects', json={'name': 'Университет', 'template': 'university'}).json()
    return client, project


def test_select_and_attempt_progress(tmp_path):
    client, project = setup(tmp_path)
    query = example_query()
    url = f"/api/projects/{project['id']}/query/execute"
    result = client.post(url, json=query)
    assert result.status_code == 200, result.text
    result = result.json()
    assert result['columns'] == ['name', 'title']
    assert result['rows'] == [['Анна', 'ИТ-1'], ['Мария', 'ИТ-2']]
    assert 'внешнему ключу' in result['explanation']
    assert 'WHERE "students"."age" >= ?' in result['sql']
    assert result['truncated'] is False
    query['limit'] = 1
    assert client.post(url, json=query).json()['truncated'] is True
    assert len(client.post(url, json=query).json()['rows']) == 1
    query['filter']['value'] = 99
    assert client.post(url, json=query).json()['rows'] == []
    query = example_query()
    query['sort']['direction'] = 'DESC'
    assert client.post(url, json=query).json()['rows'][0][0] == 'Мария'
    assert client.get('/api/progress').json() == {'completedExerciseIds': []}
    lesson = client.get('/api/lessons').json()[0]
    assert lesson['id'] == 'students-by-group'
    assert lesson['schema'] == project['schema']
    attempt = '/api/exercises/students-by-group/attempt'
    bad = example_query()
    bad.pop('filter')
    assert client.post(attempt, json=bad).json()['correct'] is False
    assert client.post(attempt, json=query).json()['correct'] is False
    assert client.get('/api/progress').json()['completedExerciseIds'] == []
    # Editing project data must not change the fixed exercise dataset.
    with sqlite3.connect(tmp_path / (project['id'] + '.sqlite3')) as db:
        db.execute('DELETE FROM students')
    query = example_query()
    query['limit'] = 1
    assert client.post(attempt, json=query).json()['correct'] is True
    assert client.post(attempt, json=query).json()['correct'] is True
    duplicate = example_query()
    duplicate['fields'].append(duplicate['fields'][0])
    assert client.post(attempt, json=duplicate).json()['correct'] is False
    restarted = TestClient(create_app(tmp_path))
    assert restarted.get('/api/progress').json()['completedExerciseIds'] == ['students-by-group']
    assert client.post('/api/exercises/missing/attempt', json=query).status_code == 404


def test_query_validation_and_injection(tmp_path):
    client, project = setup(tmp_path)
    url = f"/api/projects/{project['id']}/query/execute"
    variants = []
    for key, value in [('tableId', '__ezsql_project'), ('fields', []), ('limit', 101), ('limit', True)]:
        query = example_query()
        query[key] = value
        variants.append(query)
    query = example_query()
    query['fields'][0]['columnId'] = 'name; DROP TABLE students'
    variants.append(query)
    query = example_query()
    query['join']['left']['columnId'] = 'age'
    variants.append(query)
    query = example_query()
    query['filter']['op'] = '= 1; DELETE FROM students --'
    variants.append(query)
    query = example_query()
    query.pop('join')
    variants.append(query)
    query = example_query()
    query['filter']['value'] = True
    variants.append(query)
    for query in variants:
        response = client.post(url, json=query)
        assert response.status_code == 422, response.text
        assert response.json()['error']['code'] == 'INVALID_QUERY'
    query = {'tableId': 'students', 'fields': [{'tableId': 'students', 'columnId': 'name'}],
             'filter': {'field': {'tableId': 'students', 'columnId': 'name'}, 'op': '=', 'value': "' OR 1=1 --"}}
    assert client.post(url, json=query).json()['rows'] == []
    assert len(client.post(url, json=example_query()).json()['rows']) == 2
    assert client.post('/api/projects/missing/query/execute', json=example_query()).status_code == 404


def test_frontend_schema_and_cors(tmp_path):
    client, project = setup(tmp_path)
    schema = copy.deepcopy(project['schema'])
    schema['tables'].reverse()  # Frontend lists students before groups.
    schema['tables'].append({'id': 'courses', 'name': 'courses', 'columns': [
        {'id': 'id', 'name': 'id', 'type': 'INTEGER', 'primaryKey': True},
        {'id': 'title', 'name': 'title', 'type': 'TEXT', 'primaryKey': False},
        {'id': 'credits', 'name': 'credits', 'type': 'INTEGER', 'primaryKey': False},
        {'id': 'groups_id', 'name': 'groups_id', 'type': 'INTEGER', 'primaryKey': False,
         'references': {'tableId': 'groups', 'columnId': 'id'}}]})
    response = client.put(f"/api/projects/{project['id']}/schema", json={'revision': 1, 'schema': schema})
    assert response.status_code == 200, response.text
    assert response.json()['schema'] == schema
    for origin in ['null', 'http://localhost:5500', 'http://127.0.0.1:8080']:
        response = client.options('/api/projects', headers={'Origin': origin, 'Access-Control-Request-Method': 'POST', 'Access-Control-Request-Headers': 'content-type'})
        assert response.status_code == 200
        assert response.headers['access-control-allow-origin'] == origin
    response = client.options('/api/projects', headers={'Origin': 'https://example.com', 'Access-Control-Request-Method': 'POST'})
    assert response.status_code == 400
