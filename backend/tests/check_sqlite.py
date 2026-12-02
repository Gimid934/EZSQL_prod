import ast
import re
import sqlite3
from pathlib import Path

source = ast.parse(Path('backend/app.py').read_text(encoding='utf-8-sig'))
selected = [n for n in source.body if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in {'column', 'APIError', 'invalid', 'validate_schema', 'quote', 'schema_statements', 'create_tables'} or isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'UNIVERSITY' for t in n.targets)]
ns = {'re': re}
exec(compile(ast.Module(body=selected, type_ignores=[]), '<sqlite-check>', 'exec'), ns)
schema = ns['UNIVERSITY']
ns['validate_schema'](schema)
with sqlite3.connect(':memory:') as db:
    db.execute('PRAGMA foreign_keys=ON')
    ns['create_tables'](db, schema)
    db.execute('INSERT INTO groups VALUES (?, ?)', (1, 'ИТ-1'))
    db.execute('INSERT INTO students VALUES (?, ?, ?, ?)', (1, 'Анна', 20, 1))
    assert db.execute('PRAGMA foreign_key_check').fetchall() == []
    try:
        db.execute('INSERT INTO students VALUES (?, ?, ?, ?)', (2, 'Иван', 19, 99))
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError('FK not enforced')
print('PASS: template validation, SQLite DDL, parameterized insert, FK enforcement')
