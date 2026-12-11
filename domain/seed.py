"""Seed a new catalog and replay the local service in an isolated store."""
import json
from pathlib import Path

from domain.commands import OPERATIONS
from domain import sculptures, trail_segments, garden_windows, access_profiles, route_cards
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
    conn.execute("INSERT INTO service_metadata(name, value) VALUES ('demo_catalog', 'ready')")
    return result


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
