import sqlite3

from fastapi.testclient import TestClient

from backend.app import LESSONS, create_app, create_tables


def test_preview_matches_created_tables(tmp_path):
    client = TestClient(create_app(tmp_path))
    for lesson in LESSONS:
        response = client.post('/api/schema/sql', json={'schema': lesson['schema']})
        assert response.status_code == 200, response.text
        sql = response.json()['sql']
        project = client.post('/api/projects', json={'name': 'DDL', 'template': lesson['projectTemplate']}).json()
        assert project['schemaSql'] == sql
        assert client.get('/api/projects/' + project['id']).json()['schemaSql'] == sql
        assert '__ezsql_project' not in sql
        with sqlite3.connect(':memory:') as preview, sqlite3.connect(':memory:') as actual:
            preview.executescript(sql)
            create_tables(actual, lesson['schema'])
            for table in lesson['schema']['tables']:
                name = table['name']
                for pragma in ('table_info', 'foreign_key_list'):
                    assert preview.execute(f'PRAGMA {pragma}("{name}")').fetchall() == actual.execute(f'PRAGMA {pragma}("{name}")').fetchall()
    assert len(client.get('/api/projects').json()) == len(LESSONS)


def test_preview_empty_and_invalid_schema(tmp_path):
    client = TestClient(create_app(tmp_path))
    assert client.post('/api/schema/sql', json={'schema': {'tables': []}}).json() == {'sql': ''}
    invalid = {'tables': [{'id': 'bad', 'name': 'bad; DROP TABLE students', 'columns': []}]}
    for body in ({}, {'schema': invalid}):
        response = client.post('/api/schema/sql', json=body)
        assert response.status_code == 422
        assert response.json()['error']['code'] == 'INVALID_SCHEMA'


def test_preview_does_not_change_project_files_or_revision(tmp_path):
    client = TestClient(create_app(tmp_path))
    project = client.post('/api/projects', json={'name': 'Unchanged', 'template': 'university'}).json()
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir() if path.is_file()}
    response = client.post('/api/schema/sql', json={'schema': project['schema']})
    assert response.status_code == 200
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir() if path.is_file()} == before
    assert client.get('/api/projects/' + project['id']).json() == project
