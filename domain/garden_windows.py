"""为每个停靠检查最早开放时刻，保证完整驻足在关闭前结束。"""
import json
import math
from runtime.errors import BusinessError
from runtime.records import active, expect, pick, read, require, rows, terms


FIELDS = ('stop', 'opens', 'ends', 'day_code', 'reason', 'staffed')
TABLE = 'garden_windows'


def values_for(conn, body):
    values = {
        'stop': read(body, 'stop', 'code'),
        'opens': read(body, 'opens', 'int:0:1000000'),
        'ends': read(body, 'ends', 'int:1:1000000'),
        'day_code': read(body, 'day_code', 'code'),
        'reason': read(body, 'reason', 'text'),
        'staffed': read(body, 'staffed', 'flag'),
    }
    require(conn, 'sculptures', values['stop'], live=True)
    if values['opens']>=values['ends']:
        raise BusinessError('Visit window has no opening')
    return values


def current(conn, body, role):
    """Return the current record, including explicit withdrawal state."""
    return require(conn, TABLE, read(body, 'code', 'code'))


def revisions(conn, body, role):
    item = current(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM garden_windows_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO garden_windows_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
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
        'INSERT INTO garden_windows(code, stop, opens, ends, day_code, reason, staffed) VALUES (?, ?, ?, ?, ?, ?, ?)',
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
        'UPDATE garden_windows SET stop=?, opens=?, ends=?, day_code=?, reason=?, staffed=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in FIELDS), previous['code']),
    )
    return remember(conn, previous['code'], role, 'revised')


def withdraw(conn, body, role):
    expect(body, ('code', 'if_revision'))
    previous = checked_revision(conn, body)
    conn.execute(
        'UPDATE garden_windows SET withdrawn=1, revision=revision+1 WHERE code=?',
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
    matches = rows(conn, f'SELECT * FROM garden_windows WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit-1]['code'] if len(matches) > limit else None}


def values_for_filter(column, body):
    policies = {'stop': 'code', 'opens': 'int:0:1000000', 'ends': 'int:1:1000000', 'day_code': 'code', 'reason': 'text', 'staffed': 'flag'}
    return read(body, column, policies[column])


def evaluate(conn, body, role):
    stop = read(body,'stop','code')
    arrive = read(body,'arrive','int:0:1000000')
    dwell = read(body,'dwell','int:0:90')
    day = read(body,'day','code')
    ranges = rows(conn,"""SELECT * FROM garden_windows WHERE stop=? AND day_code=? AND withdrawn=0
         AND staffed=1 AND ends>? ORDER BY opens, ends, code""",(stop,day,arrive))
    ready = [(max(arrive,row['opens']),row) for row in ranges if max(arrive,row['opens'])+dwell<=row['ends']]
    if not ready:
        return {'status':'no_full_stop','depart':None}
    visit,row = ready[0]
    return {'status':'reserved_window','depart':visit+dwell,'arrive':visit,'wait':visit-arrive,
            'window':row['code'],'window_revision':row['revision']}
