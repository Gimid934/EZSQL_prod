import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend.app import LESSONS, create_app, create_tables, seed_lesson


@pytest.mark.parametrize('lesson', LESSONS, ids=lambda item: item['id'])
def test_exported_and_parameterized_queries_match_response(tmp_path, lesson):
    client = TestClient(create_app(tmp_path))
    project = client.post('/api/projects', json={'name': 'SQL export', 'template': lesson['projectTemplate']}).json()
    query = dict(lesson['referenceQuery'], limit=1)
    result = client.post(f"/api/projects/{project['id']}/query/execute", json=query).json()
    assert result['params'] == ([query['filter']['value']] if 'filter' in query else [])
    assert result['sql'].endswith('LIMIT 1')
    assert result['displaySql'].endswith('LIMIT 1')
    with sqlite3.connect(':memory:') as db:
        create_tables(db, lesson['schema'])
        seed_lesson(db, lesson)
        assert [list(row) for row in db.execute(result['displaySql'])] == result['rows']
        assert [list(row) for row in db.execute(result['sql'], result['params'])] == result['rows']


@pytest.mark.parametrize('value', ["O'Brien", 'Where? Here?', "x'; DROP TABLE students; --", 'line\nnext', 'Аня', 'a\x00b'])
def test_text_literals_round_trip_and_execution_is_parameterized(tmp_path, value):
    client = TestClient(create_app(tmp_path))
    project = client.post('/api/projects', json={'name': 'Text', 'template': 'university'}).json()
    path = tmp_path / (project['id'] + '.sqlite3')
    with sqlite3.connect(path) as db:
        db.execute('UPDATE students SET name=? WHERE id=1', (value,))
    query = dict(tableId='students', fields=[dict(tableId='students', columnId='name')],
                 filter=dict(field=dict(tableId='students', columnId='name'), op='=', value=value))
    response = client.post(f"/api/projects/{project['id']}/query/execute", json=query)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['params'] == [value]
    assert result['rows'] == [[value]]
    with sqlite3.connect(path) as db:
        assert db.execute(result['displaySql']).fetchall() == [(value,)]
        assert db.execute(result['sql'], result['params']).fetchall() == [(value,)]
        assert db.execute('SELECT COUNT(*) FROM students').fetchone()[0] == 3
