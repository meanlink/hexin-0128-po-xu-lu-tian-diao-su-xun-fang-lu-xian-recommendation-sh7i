"""计算通行条件下的分段分钟数，不把台阶和过窄路面算进轮椅连通性。"""
import json
import math
from runtime.errors import BusinessError
from runtime.records import active, expect, pick, read, require, rows, terms


FIELDS = ('source', 'destination', 'meters', 'grade', 'surface', 'clear_width', 'direction')
TABLE = 'trail_segments'


def values_for(conn, body):
    values = {
        'source': read(body, 'source', 'code'),
        'destination': read(body, 'destination', 'code'),
        'meters': read(body, 'meters', 'int:1:10000'),
        'grade': read(body, 'grade', 'real:0:35'),
        'surface': read(body, 'surface', 'choice:paved:gravel:stairs'),
        'clear_width': read(body, 'clear_width', 'int:40:600'),
        'direction': read(body, 'direction', 'choice:one-way:both'),
    }
    require(conn, 'sculptures', values['source'], live=True)
    require(conn, 'sculptures', values['destination'], live=True)
    if values['source']==values['destination']:
        raise BusinessError('A path segment must connect distinct sculpture stops')
    return values


def current(conn, body, role):
    """Return the current record, including explicit withdrawal state."""
    return require(conn, TABLE, read(body, 'code', 'code'))


def revisions(conn, body, role):
    item = current(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM trail_segments_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO trail_segments_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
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
        'INSERT INTO trail_segments(code, source, destination, meters, grade, surface, clear_width, direction) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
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
        'UPDATE trail_segments SET source=?, destination=?, meters=?, grade=?, surface=?, clear_width=?, direction=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in FIELDS), previous['code']),
    )
    return remember(conn, previous['code'], role, 'revised')


def withdraw(conn, body, role):
    expect(body, ('code', 'if_revision'))
    previous = checked_revision(conn, body)
    conn.execute(
        'UPDATE trail_segments SET withdrawn=1, revision=revision+1 WHERE code=?',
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
    matches = rows(conn, f'SELECT * FROM trail_segments WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit-1]['code'] if len(matches) > limit else None}


def values_for_filter(column, body):
    policies = {'source': 'code', 'destination': 'code', 'meters': 'int:1:10000', 'grade': 'real:0:35', 'surface': 'choice:paved:gravel:stairs', 'clear_width': 'int:40:600', 'direction': 'choice:one-way:both'}
    return read(body, column, policies[column])


def evaluate(conn, body, role):
    edge = require(conn,TABLE,read(body,'code','code'))
    chair = read(body,'chair','flag')
    max_grade = read(body,'max_grade','real:0:35')
    width = read(body,'minimum_width','int:40:600')
    speed = read(body,'meters_per_minute','real:1:200')
    if edge['withdrawn'] or edge['clear_width']<width or edge['grade']>max_grade or (chair and edge['surface']=='stairs'):
        return {'status':'bypass','minutes':None}
    gravel = 1.45 if chair and edge['surface']=='gravel' else 1.0
    minutes = math.ceil(edge['meters']/speed*gravel*(1+edge['grade']/30))
    return {'status':'traversable','minutes':minutes,'edge_revision':edge['revision'],'source':edge['source'],
            'destination':edge['destination'],'direction':edge['direction']}
