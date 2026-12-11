"""Seed a new catalog and replay the local service in an isolated store."""
import json
from pathlib import Path

from domain.commands import OPERATIONS
from domain import sculptures, trail_segments, garden_windows, access_profiles, route_cards
from domain import slot_seed
from runtime.errors import BusinessError

DAY = Path(__file__).resolve().parents[1] / "fixtures" / "day.json"


def sample():
    return json.loads(DAY.read_text(encoding="utf-8"))


def seed(conn):
    catalog = sample()['catalog']
    existing = conn.execute("SELECT value FROM service_metadata WHERE name='demo_catalog'").fetchone()
    result = {name: len(records) for name, records in catalog.items()}
    if existing is not None:
        return result
    for body in catalog['sculptures']:
        sculptures.register(conn, body, "admin")
    for body in catalog['trail_segments']:
        trail_segments.register(conn, body, "admin")
    for body in catalog['garden_windows']:
        garden_windows.register(conn, body, "admin")
    for body in catalog['access_profiles']:
        access_profiles.register(conn, body, "admin")
    for body in catalog['route_cards']:
        route_cards.register(conn, body, "admin")
    slot_seed.seed_roster(conn)
    slot_seed.seed_handover_classes(conn)
    conn.execute("INSERT INTO service_metadata(name, value) VALUES ('demo_catalog', 'ready')")
    return result


def seed_slots(conn):
    """单独播种 365 天值班登记与交接当天的两个班，供近看场场景使用。

    自包含：若基础作品目录尚未播种，先补一次，保证近看场所依赖的作品（含驻足时长）存在。
    """
    if conn.execute("SELECT 1 FROM service_metadata WHERE name='demo_catalog'").fetchone() is None:
        seed(conn)
    roster = slot_seed.seed_roster(conn)
    classes = slot_seed.seed_handover_classes(conn)
    return {'roster': roster, 'classes': classes}


def demo(conn):
    transcript = []
    for label, command, role, body, expected in sample()['steps']:
        handler, roles = OPERATIONS[command]
        assert role in roles
        try:
            response = handler(conn, body, role)
        except BusinessError as error:
            response = error.payload()
        for field, value in expected.items():
            if response.get(field) != value:
                raise RuntimeError(f'{label}: {field} expected {value!r}, actual {response.get(field)!r}')
        transcript.append({'stage': label, 'command': command, 'request': body, 'result': response})
    return {'transcript': transcript}
