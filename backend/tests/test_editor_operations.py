import copy
import sqlite3

from fastapi.testclient import TestClient

from backend.app import create_app


def col(name, kind='INTEGER', pk=False, ref=None):
    value = dict(id=name, name=name, type=kind, primaryKey=pk)
    if ref:
        value['references'] = dict(tableId=ref, columnId='id')
    return value


def test_project_names_rename_and_concurrent_save(tmp_path):
    client = TestClient(create_app(tmp_path))
    project = client.post('/api/projects', json={'name': '  Мой университет  ', 'template': 'university'}).json()
    assert project['name'] == 'Мой университет'
    url = '/api/projects/' + project['id']
    response = client.patch(url, json={'name': "  Проект O'Brien  ", 'revision': 1})
    assert response.status_code == 200, response.text
    renamed = response.json()
    assert renamed['name'] == "Проект O'Brien"
    assert renamed['revision'] == 2
    assert renamed['schema'] == project['schema']
    assert renamed['schemaSql'] == project['schemaSql']
    assert client.get('/api/projects').json() == [{'id': project['id'], 'name': renamed['name']}]
    assert TestClient(create_app(tmp_path)).get(url).json() == renamed
    for action in ('patch', 'put'):
        response = (client.patch(url, json={'name': 'stale', 'revision': 1}) if action == 'patch' else
                    client.put(url + '/schema', json={'schema': project['schema'], 'revision': 1}))
        assert response.status_code == 409
        assert response.json()['error']['code'] == 'REVISION_CONFLICT'
        assert client.get(url).json() == renamed
    for invalid in ('', ' \t\n ', 42, None):
        assert client.post('/api/projects', json={'name': invalid}).status_code == 422
        response = client.patch(url, json={'name': invalid, 'revision': 2})
        assert response.status_code == 422
        assert response.json()['error']['code'] == 'INVALID_INPUT'
    assert client.patch('/api/projects/missing', json={'name': 'Name', 'revision': 1}).status_code == 404
    with sqlite3.connect(tmp_path / (project['id'] + '.sqlite3')) as db:
        assert db.execute('SELECT COUNT(*) FROM students').fetchone()[0] == 3
    response = client.options(url, headers={'Origin': 'http://localhost:8765', 'Access-Control-Request-Method': 'PATCH'})
    assert response.status_code == 200


def test_remove_empty_fields_tables_and_change_remove_fk(tmp_path):
    client = TestClient(create_app(tmp_path))
    project = client.post('/api/projects', json={'name': 'Editable'}).json()
    url = '/api/projects/' + project['id']
    schema = {'tables': [
        dict(id='first', name='first', columns=[col('id', pk=True)]),
        dict(id='second', name='second', columns=[col('id', pk=True)]),
        dict(id='items', name='items', columns=[col('id', pk=True), col('parent', ref='first'), col('unused', 'TEXT')])
    ]}
    revision = 1

    def save(next_schema):
        nonlocal revision
        response = client.put(url + '/schema', json={'revision': revision, 'schema': next_schema})
        assert response.status_code == 200, response.text
        revision = response.json()['revision']
        return response.json()

    save(schema)
    schema['tables'][2]['columns'].pop()  # empty table: no lost values
    save(schema)
    with sqlite3.connect(tmp_path / (project['id'] + '.sqlite3')) as db:
        db.execute('INSERT INTO first VALUES (1)')
        db.execute('INSERT INTO second VALUES (1)')
        db.execute('INSERT INTO items VALUES (1, 1)')
    # A valid FK target with incompatible existing values must roll back too.
    bad_values = copy.deepcopy(schema)
    bad_values['tables'].append(dict(id='unmatched', name='unmatched', columns=[col('id', pk=True)]))
    bad_values['tables'][2]['columns'][1]['references']['tableId'] = 'unmatched'
    response = client.put(url + '/schema', json={'revision': revision, 'schema': bad_values})
    assert response.status_code == 422, response.text
    assert client.get(url).json()['revision'] == revision
    with sqlite3.connect(tmp_path / (project['id'] + '.sqlite3')) as db:
        assert db.execute('SELECT * FROM items').fetchall() == [(1, 1)]
    schema['tables'][2]['columns'][1]['references']['tableId'] = 'second'
    changed = save(schema)
    assert 'REFERENCES "second"' in changed['schemaSql']
    bad = copy.deepcopy(schema)
    bad['tables'][2]['columns'][1]['references']['tableId'] = 'missing'
    response = client.put(url + '/schema', json={'revision': revision, 'schema': bad})
    assert response.status_code == 422
    assert client.get(url).json() == changed
    del schema['tables'][2]['columns'][1]['references']  # removing relationship preserves column and values
    removed = save(schema)
    assert 'REFERENCES' not in removed['schemaSql']
    with sqlite3.connect(tmp_path / (project['id'] + '.sqlite3')) as db:
        assert db.execute('SELECT * FROM items').fetchall() == [(1, 1)]
    # A new empty table can be removed entirely without affecting populated tables.
    schema['tables'].append(dict(id='empty', name='empty', columns=[col('id', pk=True)]))
    save(schema)
    schema['tables'].pop()
    save(schema)


def test_difficulty_levels_and_existing_progress(tmp_path):
    with sqlite3.connect(tmp_path / 'progress.db') as db:
        db.execute('CREATE TABLE completed (id TEXT PRIMARY KEY)')
        db.execute('INSERT INTO completed VALUES (?)', ('budget-costs',))
    client = TestClient(create_app(tmp_path))
    catalog = client.get('/api/lessons').json()
    for level in ('easy', 'medium', 'hard'):
        assert sum(item.get('difficulty') == level for item in catalog) == 5
    assert 'difficulty' not in next(item for item in catalog if item['id'] == 'students-by-group')
    assert client.get('/api/progress').json()['completedExerciseIds'] == ['budget-costs']
