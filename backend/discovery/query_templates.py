from app.db.models import GovernmentBodyType, JurisdictionType

STATE_BODY_OVERRIDES: dict[str, list[GovernmentBodyType]] = {
    "MA": [GovernmentBodyType.select_board, GovernmentBodyType.town_council],
    "NH": [GovernmentBodyType.select_board, GovernmentBodyType.town_council],
    "VT": [GovernmentBodyType.select_board, GovernmentBodyType.town_council],
    "ME": [GovernmentBodyType.select_board, GovernmentBodyType.town_council],
    "CT": [GovernmentBodyType.town_council, GovernmentBodyType.select_board],
    "MO": [GovernmentBodyType.board_of_aldermen],
    "WI": [GovernmentBodyType.township_board, GovernmentBodyType.town_council],
    "MI": [GovernmentBodyType.township_board],
    "MN": [GovernmentBodyType.township_board],
    "VA": [GovernmentBodyType.board_of_supervisors],
    "CA": [GovernmentBodyType.board_of_supervisors],
    "MD": [GovernmentBodyType.county_council],
}

BODY_LABELS: dict[GovernmentBodyType, str] = {
    GovernmentBodyType.city_council: "city council",
    GovernmentBodyType.town_council: "town council",
    GovernmentBodyType.village_council: "village council",
    GovernmentBodyType.borough_council: "borough council",
    GovernmentBodyType.county_commission: "county commission",
    GovernmentBodyType.county_board_of_commissioners: "county board of commissioners",
    GovernmentBodyType.board_of_supervisors: "board of supervisors",
    GovernmentBodyType.county_council: "county council",
    GovernmentBodyType.township_board: "township board",
    GovernmentBodyType.select_board: "select board",
    GovernmentBodyType.board_of_aldermen: "board of aldermen",
    GovernmentBodyType.city_commission: "city commission",
}

JURISDICTION_DEFAULT_BODIES: dict[JurisdictionType, list[GovernmentBodyType]] = {
    JurisdictionType.city: [GovernmentBodyType.city_council, GovernmentBodyType.city_commission],
    JurisdictionType.town: [GovernmentBodyType.town_council, GovernmentBodyType.select_board],
    JurisdictionType.village: [GovernmentBodyType.village_council],
    JurisdictionType.borough: [GovernmentBodyType.borough_council],
    JurisdictionType.county: [
        GovernmentBodyType.county_commission,
        GovernmentBodyType.county_board_of_commissioners,
        GovernmentBodyType.board_of_supervisors,
        GovernmentBodyType.county_council,
    ],
    JurisdictionType.township: [GovernmentBodyType.township_board],
}


def get_body_types_for_jurisdiction(
    jurisdiction_type: JurisdictionType, state: str
) -> list[GovernmentBodyType]:
    bodies = list(JURISDICTION_DEFAULT_BODIES.get(jurisdiction_type, []))
    overrides = STATE_BODY_OVERRIDES.get(state.upper(), [])
    for body in overrides:
        if body not in bodies:
            bodies.insert(0, body)
    return bodies[:3]


def generate_queries(
    name: str,
    state: str,
    jurisdiction_type: JurisdictionType,
    official_website: str | None = None,
) -> list[str]:
    state_upper = state.upper()
    bodies = get_body_types_for_jurisdiction(jurisdiction_type, state_upper)
    queries: list[str] = []

    for body in bodies:
        label = BODY_LABELS[body]
        queries.append(f'"{name}" {state_upper} {label} meeting youtube channel')
        queries.append(f'site:youtube.com "{name}" {state_upper} {label} meeting')

    queries.append(f'"{name}" {state_upper} public meetings youtube')
    queries.append(f'"{name}" {state_upper} government meeting livestream youtube')

    if official_website:
        queries.append(f'site:youtube.com "{name}" {state_upper} official')

    # Deduplicate while preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for q in queries:
        if q not in seen:
            seen.add(q)
            unique.append(q)
    return unique[:2]
