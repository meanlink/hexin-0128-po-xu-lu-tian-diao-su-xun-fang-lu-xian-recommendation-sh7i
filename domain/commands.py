"""Operating permissions and route names for the service."""
from domain import sculptures, trail_segments, garden_windows, access_profiles, route_cards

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
}

# Mutable evidence, revocations and revisions must be checked on every request.
NO_REPLAY = frozenset(OPERATIONS)
