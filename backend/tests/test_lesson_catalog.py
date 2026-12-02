import copy
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import LESSONS, create_app, create_tables, seed_lesson


@pytest.mark.parametrize('lesson', LESSONS, ids=lambda lesson: lesson['id'])
def test_catalog_exercise_lifecycle(tmp_path, lesson):
    client = TestClient(create_app(tmp_path))
    public = next(item for item in client.get('/api/lessons').json() if item['id'] == lesson['id'])
    assert set(public) == {'id', 'title', 'instructions', 'projectTemplate', 'schema', 'schemaSql'} | ({'difficulty'} if lesson.get('difficulty') else set())
    assert public['schema'] == lesson['schema']
    response = client.post('/api/projects', json={'name': lesson['title'], 'template': public['projectTemplate']})
    assert response.status_code == 201, response.text
    project = response.json()
    assert project['schema'] == public['schema']
    query = copy.deepcopy(lesson['referenceQuery'])
    response = client.post(f"/api/projects/{project['id']}/query/execute", json=query)
    assert response.status_code == 200, response.text
    assert response.json()['columns'] == lesson['expectedColumns']
    assert response.json()['rows'] == lesson['expectedRows']
    with sqlite3.connect(':memory:') as db:
        db.execute('PRAGMA foreign_keys=ON')
        create_tables(db, lesson['schema'])
        seed_lesson(db, lesson)
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []
        if 'referenceSql' in lesson:
            assert [list(row) for row in db.execute(lesson['referenceSql'])] == lesson['expectedRows']
    wrong = copy.deepcopy(query)
    if 'filter' in wrong:
        wrong.pop('filter')
    elif 'join' in wrong:
        wrong['fields'] = wrong['fields'][:1]
    else:
        wrong['sort']['direction'] = 'DESC' if wrong['sort']['direction'] == 'ASC' else 'ASC'
    url = f"/api/exercises/{lesson['id']}/attempt"
    response = client.post(url, json=wrong)
    assert response.status_code == 200
    assert response.json()['correct'] is False
    assert response.json()['feedback']
    assert client.get('/api/progress').json()['completedExerciseIds'] == []
    # Attempts must be independent of any editable project data, and ignore output limits.
    with sqlite3.connect(tmp_path / (project['id'] + '.sqlite3')) as db:
        for table in lesson['schema']['tables'][::-1]:
            db.execute('DELETE FROM "' + table['name'] + '"')
    query['limit'] = 1
    assert client.post(url, json=query).json()['correct'] is True
    assert client.post(url, json=query).json()['correct'] is True
    restarted = TestClient(create_app(tmp_path))
    assert restarted.get('/api/progress').json()['completedExerciseIds'] == [lesson['id']]
    assert restarted.post(url, json=wrong).json()['correct'] is False
    assert restarted.get('/api/progress').json()['completedExerciseIds'] == [lesson['id']]


def test_catalog_contract_and_progress_ids(tmp_path):
    assert len(LESSONS) == 16
    assert len({lesson['id'] for lesson in LESSONS}) == 16
    contract = json.loads(Path('docs/api-contract.json').read_text(encoding='utf-8'))
    values = contract['components']['schemas']['Lesson']['properties']['projectTemplate']['enum']
    client = TestClient(create_app(tmp_path))
    assert set(values) == {lesson['projectTemplate'] for lesson in LESSONS}
    for lesson in LESSONS:
        response = client.post(f"/api/exercises/{lesson['id']}/attempt", json=lesson['referenceQuery'])
        assert response.json()['correct'] is True
    assert client.get('/api/progress').json()['completedExerciseIds'] == sorted(l['id'] for l in LESSONS)
