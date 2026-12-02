import copy
import sqlite3

from fastapi.testclient import TestClient

import backend.app as backend_app


def test_scaled_schema_sizes_and_api_visibility(tmp_path):
    client = TestClient(backend_app.create_app(tmp_path))
    catalog = {item['id']: item for item in client.get('/api/lessons').json()}
    for lesson in backend_app.LESSONS:
        level = lesson.get('difficulty')
        if level not in ('medium', 'hard'):
            continue
        tables = len(lesson['schema']['tables'])
        rows = sum(len(values) for values in lesson['data'].values())
        assert 2 <= tables <= 3 if level == 'medium' else 4 <= tables <= 5
        assert 14 <= rows <= 19 if level == 'medium' else 40 <= rows <= 43
        assert catalog[lesson['id']]['schema'] == lesson['schema']
        assert 'data' not in catalog[lesson['id']]
        assert 'referenceQuery' not in catalog[lesson['id']]


def test_catalog_update_preserves_older_project_and_progress(tmp_path, monkeypatch):
    # Simulate a project created before the additional medium-level tables existed.
    current = backend_app.LESSONS_BY_ID['travel-direct']
    old = copy.deepcopy(current)
    old['schema']['tables'] = [t for t in old['schema']['tables'] if t['id'] == 'trips']
    old['data'] = {'trips': old['data']['trips']}
    client = TestClient(backend_app.create_app(tmp_path))
    with monkeypatch.context() as prior_catalog:
        prior_catalog.setitem(backend_app.TEMPLATES, 'travel-direct', old)
        project = client.post('/api/projects', json={'name': 'Existing project', 'template': 'travel-direct'}).json()
    project_file = tmp_path / (project['id'] + '.sqlite3')
    before = project_file.read_bytes()
    with sqlite3.connect(tmp_path / 'progress.db') as db:
        db.execute('CREATE TABLE completed (id TEXT PRIMARY KEY)')
        db.execute('INSERT INTO completed VALUES (?)', ('travel-direct',))
    restarted = TestClient(backend_app.create_app(tmp_path))
    lesson = next(item for item in restarted.get('/api/lessons').json() if item['id'] == 'travel-direct')
    assert len(lesson['schema']['tables']) > len(project['schema']['tables'])
    assert restarted.get('/api/projects/' + project['id']).json() == project
    assert project_file.read_bytes() == before
    assert restarted.get('/api/progress').json()['completedExerciseIds'] == ['travel-direct']
    new_project = restarted.post('/api/projects', json={'name': 'New project', 'template': 'travel-direct'}).json()
    assert new_project['schema'] == current['schema']
    assert project_file.read_bytes() == before
