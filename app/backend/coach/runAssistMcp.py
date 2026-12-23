"""Read-only MCP tool for current weather and facilities around a planned run."""
from __future__ import annotations

import math
from typing import Any

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from backend.openStreet.services.dynamic import Position, current_weather
from backend.openStreet.services.facilities import _bounds, _search
from backend.openStreet.services.routes import LookupProblem, segment_m

server = FastMCP('runningAssistant')


@server.tool()
def preview_running_facilities(
    lat: float = Field(ge=-85, le=85),
    lon: float = Field(ge=-180, le=180),
    distance_km: float = Field(ge=0.5, le=21.1),
) -> dict[str, Any]:
    """Get actual weather and public toilets/convenience stores within half the requested run distance.

    This finds potential destinations; it does not reserve a facility or guarantee access.
    """
    if not all(math.isfinite(value) for value in (lat, lon, distance_km)):
        raise ValueError('Coordinates and distance must be finite')
    radius = round(distance_km * 500)
    result: dict[str, Any] = {'distance_km': distance_km, 'radius_m': radius}
    try:
        result['weather'] = current_weather(Position(lat=lat, lon=lon))
    except LookupProblem:
        result['weather'] = None
        result['weather_error'] = '目前天氣暫時無法取得，請稍後再試。'

    # Providers receive rounded coordinates; include a margin so rounding does
    # not omit facilities near the requested boundary. Results use exact distance.
    provider_radius = radius + 150
    area = {'type': 'circle', 'lat': round(lat, 3), 'lon': round(lon, 3), 'radius': provider_radius}
    around = f'(around:{provider_radius},{lat:.3f},{lon:.3f})'
    local = radius <= 1000 and 24.1161 <= lat <= 24.1219 and 120.674 <= lon <= 120.676
    try:
        places, source = _search(area, around, _bounds([(lon, lat)], radius),
                                 lambda point: segment_m((lon, lat), point), radius,
                                 local_coverage=local)
        result.update(places=places, source=source,
                      counts={'total': len(places), 'toilets': sum(p['kind'] == 'wc' for p in places),
                              'shops': sum(p['kind'] == 'shop' for p in places)})
    except LookupProblem:
        result.update(places=None, facilities_error='附近設施暫時無法取得，請稍後再試。')
    return result


if __name__ == '__main__':
    server.run()
