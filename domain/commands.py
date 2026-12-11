"""Operating permissions and route names for the service."""
from domain import sculptures, trail_segments, garden_windows, access_profiles, route_cards
from domain import viewing_slots

ALL = ('admin', 'operator', 'viewer')
TEAM = ('admin', 'operator')
ADMIN = ('admin',)

OPERATIONS = {
    'register-sculpture-stop': (sculptures.register, TEAM),
    'revise-sculpture-stop': (sculptures.revise, TEAM),
    'withdraw-sculpture-stop': (sculptures.withdraw, ADMIN),
    'browse-sculpture-stop': (sculptures.browse, ALL),
    'revisions-sculpture-stop': (sculptures.revisions, TEAM),
    'get-sculpture-stop': (sculptures.current, ALL),
    'sculpture-dwell': (sculptures.evaluate, ALL),
    'register-trail-segment': (trail_segments.register, TEAM),
    'revise-trail-segment': (trail_segments.revise, TEAM),
    'withdraw-trail-segment': (trail_segments.withdraw, ADMIN),
    'browse-trail-segment': (trail_segments.browse, ALL),
    'revisions-trail-segment': (trail_segments.revisions, TEAM),
    'get-trail-segment': (trail_segments.current, ALL),
    'accessible-segment': (trail_segments.evaluate, ALL),
    'register-visit-window': (garden_windows.register, TEAM),
    'revise-visit-window': (garden_windows.revise, TEAM),
    'withdraw-visit-window': (garden_windows.withdraw, ADMIN),
    'browse-visit-window': (garden_windows.browse, ALL),
    'revisions-visit-window': (garden_windows.revisions, TEAM),
    'get-visit-window': (garden_windows.current, ALL),
    'next-open-stop': (garden_windows.evaluate, ALL),
    'register-access-profile': (access_profiles.register, TEAM),
    'revise-access-profile': (access_profiles.revise, TEAM),
    'withdraw-access-profile': (access_profiles.withdraw, ADMIN),
    'browse-access-profile': (access_profiles.browse, ALL),
    'revisions-access-profile': (access_profiles.revisions, TEAM),
    'get-access-profile': (access_profiles.current, ALL),
    'preview-profile-edge': (access_profiles.evaluate, ALL),
    'register-visit-card': (route_cards.register, TEAM),
    'revise-visit-card': (route_cards.revise, TEAM),
    'withdraw-visit-card': (route_cards.withdraw, ADMIN),
    'browse-visit-card': (route_cards.browse, ALL),
    'revisions-visit-card': (route_cards.revisions, TEAM),
    'get-visit-card': (route_cards.current, ALL),
    'recommend-sculpture-route': (route_cards.evaluate, ALL),
    # 河光铸片近看场：值班登记、停靠查询、约场定场/候补、交班空岗失效。
    'register-slot-class': (viewing_slots.register_class, TEAM),
    'get-slot-class': (viewing_slots.get_class, ALL),
    'browse-slot-class': (viewing_slots.browse_classes, ALL),
    'book-viewing-slot': (viewing_slots.book_viewing, TEAM),
    'query-viewing-booking': (viewing_slots.query_booking, ALL),
    'verify-viewing-confirmation': (viewing_slots.verify_confirmation, ALL),
    'earliest-viewing-slot': (viewing_slots.query_earliest, ALL),
    'register-roster-day': (viewing_slots.register_roster_day, TEAM),
    'record-handover-gap': (viewing_slots.record_handover, TEAM),
}

# Mutable evidence, revocations and revisions must be checked on every request.
NO_REPLAY = frozenset(OPERATIONS)

# 只读命令：走复用的只读连接（BEGIN DEFERRED），不持写锁，满足毫秒级查询 SLA。
READ_PREFIXES = ('get-', 'browse-', 'revisions-', 'query-', 'verify-', 'earliest-')
READ_COMMANDS = frozenset(
    name for name in OPERATIONS
    if name.startswith(READ_PREFIXES)
    # 名为查询但会改变状态的命令不得放入只读集合。
    and not name.startswith(('register-', 'revise-', 'withdraw-', 'record-', 'book-'))
)


def is_read_only(command):
    return command in READ_COMMANDS
