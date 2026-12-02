import json
import logging
import os
import re
import sqlite3
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Literal

LESSONS = json.loads(Path(__file__).with_name('lessons.json').read_text(encoding='utf-8'))
LESSONS_BY_ID = {lesson['id']: lesson for lesson in LESSONS}
TEMPLATES = {lesson['projectTemplate']: lesson for lesson in LESSONS}
TemplateName = Literal[tuple(TEMPLATES)]


class Model(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False, extra='forbid')


class Reference(Model):
    tableId: str
    columnId: str


class Column(Model):
    id: str
    name: str = Field(pattern=r'^[A-Za-z_][A-Za-z0-9_]*$')
    type: Literal['INTEGER', 'REAL', 'TEXT']
    primaryKey: bool
    references: Reference | None = None


class Table(Model):
    id: str
    name: str = Field(pattern=r'^[A-Za-z_][A-Za-z0-9_]*$')
    columns: list[Column]


class Schema(Model):
    tables: list[Table]


class ProjectName(Model):
    name: str

    @field_validator('name')
    @classmethod
    def meaningful_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Project name must not be empty')
        return value


class CreateProject(ProjectName):
    template: TemplateName | None = None


class RenameProject(ProjectName):
    revision: int


class SaveSchema(Model):
    revision: int
    schema_: Schema = Field(alias='schema')
    confirmDataLoss: bool = False


class SchemaPreview(Model):
    schema_: Schema = Field(alias='schema')



class QueryField(Model):
    tableId: str
    columnId: str


class Join(Model):
    tableId: str
    left: QueryField
    right: QueryField


class Filter(Model):
    field: QueryField
    op: Literal['=', '!=', '<', '>', '<=', '>=']
    value: str | int | float

    @field_validator('value')
    @classmethod
    def sqlite_integer_range(cls, value):
        if isinstance(value, int) and not -(2 ** 63) <= value <= 2 ** 63 - 1:
            raise ValueError('Целое значение должно быть в диапазоне SQLite INTEGER: от -9223372036854775808 до 9223372036854775807.')
        return value


class Sort(Model):
    field: QueryField
    direction: Literal['ASC', 'DESC']


class Query(Model):
    tableId: str
    fields: list[QueryField] = Field(min_length=1)
    join: Join | None = None
    filter: Filter | None = None
    sort: Sort | None = None
    limit: int = Field(default=100, ge=1, le=100)


def column(name, kind, pk=False, references=None):
    result = dict(id=name, name=name, type=kind, primaryKey=pk)
    if references:
        result['references'] = references
    return result


UNIVERSITY = {'tables': [
    dict(id='groups', name='groups', columns=[column('id', 'INTEGER', True), column('title', 'TEXT')]),
    dict(id='students', name='students', columns=[column('id', 'INTEGER', True), column('name', 'TEXT'),
         column('age', 'INTEGER'), column('group_id', 'INTEGER', references=dict(tableId='groups', columnId='id'))])
]}


class APIError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


def invalid(message):
    raise APIError(422, 'INVALID_SCHEMA', message)


def validate_schema(schema):
    tables = schema['tables']
    if len({t['id'] for t in tables}) != len(tables) or len({t['name'].lower() for t in tables}) != len(tables):
        invalid('Таблицы должны иметь уникальные ID и имена.')
    by_id = {t['id']: t for t in tables}
    for table in tables:
        cols = table['columns']
        if not table['id'] or not cols:
            invalid('У таблицы должны быть ID и поля.')
        if table['name'].lower().startswith('sqlite_') or table['name'].lower() == '__ezsql_project':
            invalid('Это имя таблицы зарезервировано.')
        if len({c['id'] for c in cols}) != len(cols) or len({c['name'].lower() for c in cols}) != len(cols) or any(not c['id'] for c in cols):
            invalid('Поля должны иметь уникальные ID и имена.')
        if sum(c['primaryKey'] for c in cols) != 1:
            invalid('У таблицы должен быть один первичный ключ.')
        for col in cols:
            ref = col.get('references')
            if ref:
                target = next((c for c in by_id.get(ref['tableId'], {}).get('columns', []) if c['id'] == ref['columnId']), None)
                if target is None or not target['primaryKey'] or target['type'] != col['type']:
                    invalid('Внешний ключ должен ссылаться на существующий PK того же типа.')


def quote(name):
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name):
        invalid('Некорректное имя SQL.')
    return '"' + name + '"'


def schema_statements(schema):
    tables = {t['id']: t for t in schema['tables']}
    statements = []
    for table in schema['tables']:
        definitions = []
        for col in table['columns']:
            definition = quote(col['name']) + ' ' + col['type'] + (' PRIMARY KEY' if col['primaryKey'] else '')
            ref = col.get('references')
            if ref:
                target = tables[ref['tableId']]
                target_col = next(c for c in target['columns'] if c['id'] == ref['columnId'])
                definition += ' REFERENCES ' + quote(target['name']) + '(' + quote(target_col['name']) + ')'
            definitions.append(definition)
        statements.append('CREATE TABLE ' + quote(table['name']) + ' (\n  ' + ',\n  '.join(definitions) + '\n)')
    return statements


def create_tables(db, schema):
    for statement in schema_statements(schema):
        db.execute(statement)


def sqlite_column_limit(db):
    # Python 3.10 has no Connection.getlimit; read the build-time limit there.
    if hasattr(db, 'getlimit'):
        max_columns = db.getlimit(sqlite3.SQLITE_LIMIT_COLUMN)
    else:
        options = [row[0] for row in db.execute('PRAGMA compile_options')]
        max_columns = next((int(option.split('=')[1]) for option in options
                            if option.startswith('MAX_COLUMN=')), 2000)
    return max_columns


def validate_sqlite_limits(db, schema):
    max_columns = sqlite_column_limit(db)
    for table in schema['tables']:
        if len(table['columns']) > max_columns:
            invalid(f'В таблице допускается не более {max_columns} колонок (предел SQLite).')



def seed_university(db):
    db.executemany('INSERT INTO groups VALUES (?, ?)', [(1, 'ИТ-1'), (2, 'ИТ-2')])
    db.executemany('INSERT INTO students VALUES (?, ?, ?, ?)',
                   [(1, 'Анна', 20, 1), (2, 'Иван', 19, 1), (3, 'Мария', 21, 2)])


def seed_lesson(db, lesson):
    for table in lesson['schema']['tables']:
        names = ', '.join(quote(c['name']) for c in table['columns'])
        placeholders = ', '.join('?' for _ in table['columns'])
        db.executemany('INSERT INTO ' + quote(table['name']) + ' (' + names +
                       ') VALUES (' + placeholders + ')', lesson['data'][table['id']])


def sql_literal(value):
    """SQLite literal for exported SQL only. Execution always uses bound parameters."""
    if isinstance(value, str):
        # A NUL cannot occur in SQL source text; a UTF-8 blob cast preserves it.
        if '\x00' in value:
            return "CAST(X'" + value.encode('utf-8').hex() + "' AS TEXT)"
        return "'" + value.replace("'", "''") + "'"
    return repr(value)


def run_query(db, schema, query, unlimited=False):
    def fail(message):
        raise APIError(422, 'INVALID_QUERY', message)

    max_columns = sqlite_column_limit(db)
    if len(query.fields) > max_columns:
        fail(f'В результате допускается не более {max_columns} выбранных полей (предел SQLite).')

    tables = {t['id']: t for t in schema['tables']}
    active = {query.tableId}
    if query.tableId not in tables:
        fail('Выбранная таблица отсутствует в схеме.')
    if query.join:
        if query.join.tableId not in tables or query.join.tableId == query.tableId:
            fail('Выберите другую существующую таблицу для JOIN.')
        active.add(query.join.tableId)

    def resolve(field):
        if field.tableId not in active:
            fail('Поле должно принадлежать выбранной таблице или JOIN.')
        table = tables[field.tableId]
        col = next((c for c in table['columns'] if c['id'] == field.columnId), None)
        if col is None:
            fail('Выбранное поле отсутствует в схеме.')
        return table, col

    def expression(field):
        table, col = resolve(field)
        return quote(table['name']) + '.' + quote(col['name'])

    selected = [expression(f) for f in query.fields]
    sql = 'SELECT ' + ', '.join(selected) + ' FROM ' + quote(tables[query.tableId]['name'])
    explanation = ['Выбраны поля: ' + ', '.join(selected) + '.']
    if query.join:
        join = query.join
        _, left = resolve(join.left)
        _, right = resolve(join.right)
        if {join.left.tableId, join.right.tableId} != active:
            fail('JOIN должен связывать две выбранные таблицы.')
        forward = left.get('references') == dict(tableId=join.right.tableId, columnId=join.right.columnId)
        backward = right.get('references') == dict(tableId=join.left.tableId, columnId=join.left.columnId)
        if not (forward or backward):
            fail('JOIN должен использовать существующий внешний ключ.')
        sql += ' INNER JOIN ' + quote(tables[join.tableId]['name']) + ' ON ' + expression(join.left) + ' = ' + expression(join.right)
        explanation.append('Таблицы связаны по внешнему ключу; показаны только совпавшие строки.')
    params = []
    copy_sql = sql
    if query.filter:
        filt = query.filter
        _, col = resolve(filt.field)
        if col['type'] in ('INTEGER', 'REAL') and not isinstance(filt.value, (int, float)):
            fail('Для числового поля укажите число.')
        if col['type'] == 'TEXT' and not isinstance(filt.value, str):
            fail('Для текстового поля укажите строку.')
        clause = ' WHERE ' + expression(filt.field) + ' ' + filt.op + ' '
        sql += clause + '?'
        copy_sql += clause + sql_literal(filt.value)
        params.append(filt.value)
        explanation.append('Оставлены строки по условию ' + expression(filt.field) + ' ' + filt.op + ' ' + str(filt.value) + '.')
    if query.sort:
        clause = ' ORDER BY ' + expression(query.sort.field) + ' ' + query.sort.direction
        sql += clause
        copy_sql += clause
        explanation.append('Сортировка по ' + expression(query.sort.field) + (' по возрастанию.' if query.sort.direction == 'ASC' else ' по убыванию.'))
    display_sql = sql
    public_params = list(params)
    if not unlimited:
        sql += ' LIMIT ?'
        params.append(query.limit + 1)
        display_sql += ' LIMIT ' + str(query.limit)
        copy_sql += ' LIMIT ' + str(query.limit)
    cursor = db.execute(sql, params)
    rows = cursor.fetchall()
    truncated = not unlimited and len(rows) > query.limit
    if truncated:
        rows = rows[:query.limit]
    return dict(sql=display_sql, params=public_params, displaySql=copy_sql,
                explanation=' '.join(explanation),
                columns=[c[0] for c in cursor.description], rows=[list(r) for r in rows], truncated=truncated)


def create_app(data_dir=None):
    root = Path(data_dir or os.environ.get('EZSQL_DATA_DIR', Path(__file__).parent / 'data'))
    root.mkdir(parents=True, exist_ok=True)
    app = FastAPI(title='EZ SQL')
    app.add_middleware(CORSMiddleware, allow_origins=['null'],
                       allow_origin_regex=r'https?://(localhost|127\.0\.0\.1)(:[0-9]+)?',
                       allow_methods=['GET', 'POST', 'PUT', 'PATCH'], allow_headers=['Content-Type'])

    @app.exception_handler(APIError)
    async def api_error(request, exc):
        return JSONResponse(status_code=exc.status, content={'error': {'code': exc.code, 'message': exc.message}})

    @app.exception_handler(RequestValidationError)
    async def input_error(request: Request, exc):
        code = ('INVALID_SCHEMA' if request.url.path.endswith(('/schema', '/schema/sql')) else
                'INVALID_QUERY' if request.url.path.endswith(('/query/execute', '/attempt')) else 'INVALID_INPUT')
        message = 'Проверьте формат и обязательные поля запроса.'
        if any(error['type'] == 'extra_forbidden' for error in exc.errors()):
            message = 'Запрос содержит неизвестные поля. Проверьте названия полей по контракту API.'
        elif any(error.get('loc', ())[-1:] == ('value',) and error['type'] == 'value_error' for error in exc.errors()):
            message = 'Целое значение должно быть в диапазоне SQLite INTEGER: от -9223372036854775808 до 9223372036854775807.'
        return JSONResponse(status_code=422, content={'error': {'code': code, 'message': message}})

    def unavailable(project_id, exc):
        logging.getLogger('ezsql.projects').warning('Project %s unavailable (%s)', project_id, type(exc).__name__)
        return APIError(503, 'PROJECT_UNAVAILABLE', 'Файл проекта недоступен или повреждены его метаданные. Другие проекты доступны.')

    def connect(project_id):
        # Never interpret a client supplied ID as a filesystem path.
        if not re.fullmatch(r'[0-9a-f]{32}', project_id) or not (root / (project_id + '.sqlite3')).is_file():
            raise APIError(404, 'NOT_FOUND', 'Проект не найден.')
        db = None
        try:
            db = sqlite3.connect(root / (project_id + '.sqlite3'))
            db.execute('PRAGMA schema_version').fetchone()
            db.execute('PRAGMA foreign_keys = ON')
            return db
        except sqlite3.DatabaseError as exc:
            if db is not None:
                db.close()
            raise unavailable(project_id, exc) from exc

    def read(db):
        project_id = Path(db.execute('PRAGMA database_list').fetchone()[2]).stem
        try:
            rows = db.execute('SELECT payload FROM __ezsql_project').fetchmany(2)
            if len(rows) != 1:
                raise ValueError('Project must have exactly one metadata record')
            project = json.loads(rows[0][0])
            if (not isinstance(project, dict) or project.get('id') != project_id or
                    not isinstance(project.get('name'), str) or type(project.get('revision')) is not int or
                    project['revision'] < 1):
                raise ValueError('Invalid project metadata')
            Schema.model_validate(project['schema'])
            validate_schema(project['schema'])
            project['schemaSql'] = '\n\n'.join(s + ';' for s in schema_statements(project['schema']))
            return project
        except (sqlite3.DatabaseError, ValueError, TypeError, KeyError, APIError) as exc:
            raise unavailable(project_id, exc) from exc

    @app.post('/api/schema/sql')
    def preview_schema(body: SchemaPreview):
        schema = body.schema_.model_dump(exclude_none=True)
        validate_schema(schema)
        with sqlite3.connect(':memory:') as db:
            validate_sqlite_limits(db, schema)
        return {'sql': '\n\n'.join(statement + ';' for statement in schema_statements(schema))}

    @app.get('/api/projects')
    def list_projects():
        result = []
        for path in sorted(root.glob('*.sqlite3')):
            if not re.fullmatch(r'[0-9a-f]{32}', path.stem):
                continue
            db = None
            try:
                db = connect(path.stem)
                project = read(db)
                result.append({'id': project['id'], 'name': project['name']})
            except APIError as exc:
                if exc.code != 'PROJECT_UNAVAILABLE':
                    raise
            finally:
                if db is not None:
                    db.close()
        return result

    @app.post('/api/projects', status_code=201)
    def create(body: CreateProject):
        project_id = uuid4().hex
        lesson = TEMPLATES.get(body.template)
        schema = lesson['schema'] if lesson else {'tables': []}
        project = dict(id=project_id, name=body.name, revision=1, schema=schema)
        db = sqlite3.connect(root / (project_id + '.sqlite3'))
        try:
            db.execute('PRAGMA foreign_keys = ON')
            with db:
                db.execute('CREATE TABLE __ezsql_project (payload TEXT NOT NULL)')
                create_tables(db, schema)
                if lesson:
                    seed_lesson(db, lesson)
                db.execute('INSERT INTO __ezsql_project VALUES (?)', (json.dumps(project, ensure_ascii=False),))
        finally:
            db.close()
        return dict(project, schemaSql='\n\n'.join(s + ';' for s in schema_statements(schema)))

    @app.get('/api/projects/{project_id}')
    def get(project_id: str):
        db = connect(project_id)
        try:
            return read(db)
        finally:
            db.close()

    @app.patch('/api/projects/{project_id}')
    def rename(project_id: str, body: RenameProject):
        db = connect(project_id)
        try:
            db.execute('BEGIN IMMEDIATE')
            project = read(db)
            if project['revision'] != body.revision:
                raise APIError(409, 'REVISION_CONFLICT', 'Проект уже изменён. Откройте актуальную версию.')
            project.update(name=body.name, revision=project['revision'] + 1)
            db.execute('UPDATE __ezsql_project SET payload = ?', (json.dumps(project, ensure_ascii=False),))
            db.commit()
            return project
        finally:
            db.close()

    @app.put('/api/projects/{project_id}/schema')
    def save(project_id: str, body: SaveSchema):
        db = connect(project_id)
        try:
            # Disable enforcement only during transactional rebuild; check all FKs before commit.
            db.execute('PRAGMA foreign_keys = OFF')
            db.execute('BEGIN IMMEDIATE')
            project = read(db)
            if body.revision != project['revision']:
                raise APIError(409, 'REVISION_CONFLICT', 'Схема уже изменена. Откройте актуальную версию.')
            schema = body.schema_.model_dump(exclude_none=True)
            validate_schema(schema)
            validate_sqlite_limits(db, schema)
            # Rebuild inside one transaction; preserve values by stable table/column IDs.
            old_tables = {t['id']: t for t in project['schema']['tables']}
            new_tables = {t['id']: t for t in schema['tables']}
            rows = {}
            for tid, table in old_tables.items():
                rows[tid] = db.execute('SELECT * FROM ' + quote(table['name'])).fetchall()
                if rows[tid]:
                    new = new_tables.get(tid)
                    old_cols = {c['id']: c for c in table['columns']}
                    new_cols = {c['id']: c for c in new['columns']} if new else {}
                    # Consent applies only to deletion, not implicit conversion of values/keys.
                    if new and any((cid not in new_cols and c['primaryKey']) or
                                   (cid in new_cols and (c['type'] != new_cols[cid]['type'] or
                                                       c['primaryKey'] != new_cols[cid]['primaryKey']))
                                   for cid, c in old_cols.items()):
                        raise APIError(409, 'UNSAFE_SCHEMA_CHANGE', 'Нельзя менять тип или первичный ключ заполненной таблицы.')
                    loses_data = not new or any(cid not in new_cols for cid in old_cols)
                    if loses_data and not body.confirmDataLoss:
                        raise APIError(409, 'UNSAFE_SCHEMA_CHANGE', 'Изменение может привести к потере данных.')
            for table in old_tables.values():
                db.execute('DROP TABLE ' + quote(table['name']))
            create_tables(db, schema)
            for tid, new in new_tables.items():
                if not rows.get(tid):
                    continue
                old = old_tables[tid]
                positions = {c['id']: i for i, c in enumerate(old['columns'])}
                names = ', '.join(quote(c['name']) for c in new['columns'])
                placeholders = ', '.join('?' for _ in new['columns'])
                values = [tuple(row[positions[c['id']]] if c['id'] in positions else None for c in new['columns']) for row in rows[tid]]
                db.executemany('INSERT INTO ' + quote(new['name']) + ' (' + names + ') VALUES (' + placeholders + ')', values)
            if db.execute('PRAGMA foreign_key_check').fetchone():
                invalid('Связь не соответствует сохранённым данным.')
            project.update(schema=schema, revision=project['revision'] + 1)
            project['schemaSql'] = '\n\n'.join(s + ';' for s in schema_statements(schema))
            db.execute('UPDATE __ezsql_project SET payload = ?', (json.dumps(project, ensure_ascii=False),))
            db.commit()
            return project
        except sqlite3.IntegrityError:
            raise APIError(422, 'INVALID_SCHEMA', 'Схема нарушает ограничения сохранённых данных.')
        except sqlite3.OperationalError as exc:
            # Only schema capacity errors are input errors; do not hide disk/lock failures.
            if any(reason in str(exc).lower() for reason in (
                    'too many columns', 'too many sql variables', 'statement too long',
                    'string or blob too big', 'too many terms')):
                invalid('Схема превышает допустимый размер SQLite. Уменьшите число полей или размер схемы.')
            raise
        except sqlite3.DataError:
            invalid('Схема превышает допустимый размер SQLite. Уменьшите число полей или размер схемы.')
        finally:
            db.close()

    @app.post('/api/projects/{project_id}/query/execute')
    def execute(project_id: str, body: Query):
        db = connect(project_id)
        try:
            # Schema and rows must come from the same SQLite snapshot.
            db.execute('BEGIN')
            return run_query(db, read(db)['schema'], body)
        finally:
            db.close()

    @app.get('/api/lessons')
    def lessons():
        return [dict({key: lesson[key] for key in ('id', 'title', 'instructions', 'projectTemplate', 'schema')},
                     **({'difficulty': lesson['difficulty']} if lesson.get('difficulty') else {}),
                     schemaSql='\n\n'.join(s + ';' for s in schema_statements(lesson['schema'])))
                for lesson in LESSONS]

    def progress_db():
        db = sqlite3.connect(root / 'progress.db')
        db.execute('CREATE TABLE IF NOT EXISTS completed (id TEXT PRIMARY KEY)')
        return db

    @app.get('/api/progress')
    def progress():
        db = progress_db()
        try:
            return {'completedExerciseIds': [row[0] for row in db.execute('SELECT id FROM completed ORDER BY id')]}
        finally:
            db.close()

    @app.post('/api/exercises/{exercise_id}/attempt')
    def attempt(exercise_id: str, body: Query):
        lesson = LESSONS_BY_ID.get(exercise_id)
        if lesson is None:
            raise APIError(404, 'NOT_FOUND', 'Задание не найдено.')
        # Each attempt uses a new, fixed dataset independent of editable projects.
        db = sqlite3.connect(':memory:')
        try:
            create_tables(db, lesson['schema'])
            seed_lesson(db, lesson)
            actual = run_query(db, lesson['schema'], body, unlimited=True)
            correct = (actual['columns'] == lesson['expectedColumns'] and
                       actual['rows'] == lesson['expectedRows'])
        finally:
            db.close()
        if correct:
            db = progress_db()
            try:
                with db:
                    db.execute('INSERT OR IGNORE INTO completed VALUES (?)', (exercise_id,))
            finally:
                db.close()
            feedback = ('Верно. Запрос вернул студентов от 20 лет и их группы.'
                        if exercise_id == 'students-by-group' else 'Верно. Результат соответствует условию задания.')
        elif lesson['hint']:
            feedback = lesson['hint']
        elif body.filter is None:
            feedback = 'Добавьте условие по возрасту, чтобы исключить студентов младше 20 лет.'
        else:
            feedback = 'Проверьте выбранные поля, связь групп, условие возраста и сортировку по имени.'
        return {'correct': correct, 'feedback': feedback}

    def contract_openapi():
        # Serve the maintained contract, including real response/error bodies,
        # rather than FastAPI's untyped response and default validation error.
        if app.openapi_schema is None:
            path = Path(__file__).resolve().parent.parent / 'docs' / 'api-contract.json'
            app.openapi_schema = json.loads(path.read_text(encoding='utf-8'))
        return app.openapi_schema

    app.openapi = contract_openapi
    return app


app = create_app()
