"""按作品允许的停靠方式估算驻足时间。"""
import json
import math
from runtime.errors import BusinessError
from runtime.records import active, expect, pick, read, require, rows, terms


FIELDS = ('title', 'medium', 'allows_wheelchairs', 'dwell', 'plaza', 'night_lit')
TABLE = 'sculptures'


def values_for(conn, body):
    values = {
        'title': read(body, 'title', 'text'),
        'medium': read(body, 'medium', 'choice:steel:stone:wood'),
        'allows_wheelchairs': read(body, 'allows_wheelchairs', 'flag'),
        'dwell': read(body, 'dwell', 'int:0:90'),
        'plaza': read(body, 'plaza', 'code'),
        'night_lit': read(body, 'night_lit', 'flag'),
    }

    return values


def current(conn, body, role):
    """Return the current record, including explicit withdrawal state."""
    return require(conn, TABLE, read(body, 'code', 'code'))


def revisions(conn, body, role):
    item = current(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM sculptures_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO sculptures_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
        (code, item['revision'], role, action, snapshot),
    )
    return item


def register(conn, body, role):
    code = read(body, 'code', 'code')
    expect(body, ('code', *FIELDS))
    if pick(conn, TABLE, code):
        raise BusinessError('Existing code has its own revision history', code='duplicate_code')
    values = values_for(conn, body)
    conn.execute(
        'INSERT INTO sculptures(code, title, medium, allows_wheelchairs, dwell, plaza, night_lit) VALUES (?, ?, ?, ?, ?, ?, ?)',
        (code, *(values[name] for name in FIELDS)),
    )
    return remember(conn, code, role, 'registered')


def checked_revision(conn, body):
    code = read(body, 'code', 'code')
    previous = require(conn, TABLE, code, live=True)
    expected = read(body, 'if_revision', 'int:1:1000000000')
    if expected != previous['revision']:
        raise BusinessError('Revision moved, refresh before changing this record', code='stale_revision')
    return previous


def revise(conn, body, role):
    expect(body, ('code', 'if_revision', *FIELDS))
    previous = checked_revision(conn, body)
    values = values_for(conn, {**previous, **body})
    if all(previous[name] == values[name] for name in FIELDS):
        return previous
    conn.execute(
        'UPDATE sculptures SET title=?, medium=?, allows_wheelchairs=?, dwell=?, plaza=?, night_lit=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in FIELDS), previous['code']),
    )
    return remember(conn, previous['code'], role, 'revised')


def withdraw(conn, body, role):
    expect(body, ('code', 'if_revision'))
    previous = checked_revision(conn, body)
    conn.execute(
        'UPDATE sculptures SET withdrawn=1, revision=revision+1 WHERE code=?',
        (previous['code'],),
    )
    return remember(conn, previous['code'], role, 'withdrawn')


def browse(conn, body, role):
    limit = read(body, 'limit', 'int:1:100', default=30)
    cursor = read(body, 'after', 'code', default=None)
    where = ['withdrawn=0']
    values = []
    if cursor is not None:
        where.append('code > ?')
        values.append(cursor)
    for column in FIELDS:
        if column in body:
            where.append(column + '=?')
            values.append(values_for_filter(column, body))
    expect(body, ('limit', 'after', *FIELDS))
    where_sql = ' AND '.join(where)
    matches = rows(conn, f'SELECT * FROM sculptures WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit-1]['code'] if len(matches) > limit else None}


def values_for_filter(column, body):
    policies = {'title': 'text', 'medium': 'choice:steel:stone:wood', 'allows_wheelchairs': 'flag', 'dwell': 'int:0:90', 'plaza': 'code', 'night_lit': 'flag'}
    return read(body, column, policies[column])


def evaluate(conn, body, role):
    point = require(conn,TABLE,read(body,'code','code'))
    chair = read(body,'chair','flag',default=1)
    dark = read(body,'dark','flag',default=0)
    if point['withdrawn'] or (chair and not point['allows_wheelchairs']) or (dark and not point['night_lit']):
        return {'status':'observe_from_distance','dwell':0}
    return {'status':'stop_allowed','dwell':point['dwell'],'title':point['title'],'stop_revision':point['revision'],
            'medium':point['medium']}
