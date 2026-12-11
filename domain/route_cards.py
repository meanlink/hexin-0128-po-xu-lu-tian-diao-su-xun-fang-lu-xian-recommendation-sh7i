"""根据实时封路、轮椅可达和停靠窗，用最早完成时间搜索个性化路线。"""
import json
import math
from runtime.errors import BusinessError
from runtime.records import active, expect, pick, read, require, rows, terms


FIELDS = ('origin', 'target', 'profile', 'day_code', 'starts', 'finish_by', 'approach')
TABLE = 'route_cards'


def values_for(conn, body):
    values = {
        'origin': read(body, 'origin', 'code'),
        'target': read(body, 'target', 'code'),
        'profile': read(body, 'profile', 'code'),
        'day_code': read(body, 'day_code', 'code'),
        'starts': read(body, 'starts', 'int:0:1000000'),
        'finish_by': read(body, 'finish_by', 'int:1:1000000'),
        'approach': read(body, 'approach', 'code'),
    }
    require(conn, 'sculptures', values['origin'], live=True)
    require(conn, 'sculptures', values['target'], live=True)
    require(conn, 'access_profiles', values['profile'], live=True)
    if values['finish_by'] < values['starts']:
        raise BusinessError('Visitor starts after the allotted visit end')
    return values


def current(conn, body, role):
    """Return the current record, including explicit withdrawal state."""
    return require(conn, TABLE, read(body, 'code', 'code'))


def revisions(conn, body, role):
    item = current(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM route_cards_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO route_cards_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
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
        'INSERT INTO route_cards(code, origin, target, profile, day_code, starts, finish_by, approach) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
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
        'UPDATE route_cards SET origin=?, target=?, profile=?, day_code=?, starts=?, finish_by=?, approach=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in FIELDS), previous['code']),
    )
    return remember(conn, previous['code'], role, 'revised')


def withdraw(conn, body, role):
    expect(body, ('code', 'if_revision'))
    previous = checked_revision(conn, body)
    conn.execute(
        'UPDATE route_cards SET withdrawn=1, revision=revision+1 WHERE code=?',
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
    matches = rows(conn, f'SELECT * FROM route_cards WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit-1]['code'] if len(matches) > limit else None}


def values_for_filter(column, body):
    policies = {'origin': 'code', 'target': 'code', 'profile': 'code', 'day_code': 'code', 'starts': 'int:0:1000000', 'finish_by': 'int:1:1000000', 'approach': 'code'}
    return read(body, column, policies[column])


from heapq import heappop, heappush


def evaluate(conn, body, role):
    from domain import access_profiles, garden_windows, sculptures
    card = require(conn,TABLE,read(body,'code','code'),live=True)
    profile = require(conn,'access_profiles',card['profile'],live=True)
    if require(conn,'sculptures',card['origin'])['withdrawn']:
        return {'status':'origin_closed','stops':[]}
    graph = {}
    for edge in active(conn,'trail_segments'):
        assessed = access_profiles.evaluate(conn,{'profile':profile['code'],'edge':edge['code']},role)
        if assessed['status']!='traversable':
            continue
        graph.setdefault(edge['source'],[]).append((edge['destination'],edge['code'],assessed))
        if edge['direction']=='both':
            graph.setdefault(edge['destination'],[]).append((edge['source'],edge['code'],assessed))
    origin = card['origin']
    queue = [(card['starts'], 0, (), origin, ())]
    visited = {}
    while queue:
        clock, dislikes, order, node, trace = heappop(queue)
        if node == card['target']:
            return {'status':'route_found','stops':list(order),'arrive_by':clock,
                    'stages':[dict(row) for row in trace],'profile_revision':profile['revision']}
        state = (node, clock, frozenset(order))
        if state in visited and dislikes>=visited[state]:
            continue
        visited[state] = dislikes
        for adjacent, edge, step in graph.get(node,[]):
            if adjacent==origin or adjacent in order:
                continue
            point = sculptures.evaluate(conn,{'code':adjacent,'chair':profile['chair']},role)
            if point['status']!='stop_allowed':
                continue
            window = garden_windows.evaluate(conn,{'stop':adjacent,'arrive':clock+step['minutes'],
                                   'dwell':point['dwell'],'day':card['day_code']},role)
            if window['status']!='reserved_window' or window['wait']>profile['max_wait'] or window['depart']>card['finish_by']:
                continue
            info = {'stop':adjacent,'edge':edge,'window':window['window'],'time':window['arrive'],
                    'stop_revision':point['stop_revision'],'window_revision':window['window_revision'],'edge_revision':step['edge_revision']}
            heappush(queue,(window['depart'], dislikes+(point['medium']!=profile['favorite']), order+(adjacent,), adjacent,
                            trace+(tuple(sorted(info.items())),)))
    return {'status':'staff_navigation','stops':[],'profile_revision':profile['revision']}
