"""路線加權評分與候選路線產生；全部使用假的網路回應。"""
import random
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import MagicMock, patch

import httpx

from backend.coach.planner import plan_run
from backend.openStreet.services.dynamic import (
    MAX_CANDIDATES,
    PreviewRequest,
    RunRequest,
    Strategy,
    plan_pedestrian_route,
)
from backend.openStreet.services.routeProfile import (
    MISSING_TERRAIN_NOTE,
    ROUTE_WEIGHTS,
    candidate_score,
    explain,
    rank_candidates,
)

REQUEST = RunRequest(lat=24.1211, lon=120.6743, distance_km=3)


def legacy_score(candidate, target_km):
    """改寫前的公式，用來確認排序沒有改變。"""
    score = abs(candidate["distance_km"] / target_km - 1) * 100
    terrain, amenities = candidate.get("terrain"), candidate.get("facilities")
    if terrain:
        score += min(20, terrain["ascent_m"] / max(1, candidate["distance_km"]) * 0.2)
        score += min(12, (terrain["max_grade_pct"] or 0) * 0.7)
    else:
        score += 3
    if amenities:
        score -= 3 * bool(amenities["toilets"]) + 3 * bool(amenities["shops"])
    return score


def candidate(rng, target=5, terrain=True):
    return {
        "distance_km": round(target * rng.uniform(0.75, 1.25), 3),
        "terrain": {"ascent_m": round(rng.uniform(0, 900), 1),
                    "max_grade_pct": rng.choice([None, round(rng.uniform(0, 30), 1)])} if terrain else None,
        "facilities": rng.choice([None, {"toilets": rng.randint(0, 2), "shops": rng.randint(0, 3)}]),
    }


def route_response(distance, offset=0.0):
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = {"code": "Ok", "routes": [{"distance": distance, "geometry": {
        "type": "LineString",
        "coordinates": [[120.6743, 24.1211], [120.675 + offset, 24.122], [120.6743, 24.1211]]}}]}
    return response


class ScoringTests(TestCase):
    def test_weights_sum_to_one(self):
        for weights in ROUTE_WEIGHTS.values():
            self.assertAlmostEqual(sum(weights.values()), 1)

    def test_rewrite_keeps_legacy_order_when_terrain_is_complete(self):
        rng = random.Random(42)
        for _ in range(2000):
            batch = [candidate(rng) for _ in range(5)]
            old = sorted(range(5), key=lambda i: legacy_score(batch[i], 5))
            new = sorted(range(5), key=lambda i: candidate_score(batch[i], 5))
            self.assertEqual(old, new)

    def test_missing_terrain_is_not_preferred(self):
        gentle = {"distance_km": 5, "terrain": {"ascent_m": 100, "max_grade_pct": 6}, "facilities": None}
        flat = {"distance_km": 5, "terrain": {"ascent_m": 10, "max_grade_pct": 1}, "facilities": None}
        steep = {"distance_km": 5, "terrain": {"ascent_m": 200, "max_grade_pct": 10}, "facilities": None}
        unknown = {"distance_km": 5, "terrain": None, "facilities": None}
        self.assertLess(legacy_score(unknown, 5), legacy_score(gentle, 5))  # 原本的缺點
        ranked = rank_candidates([unknown, steep, gentle, flat], 5)
        self.assertIs(ranked[0], flat)
        self.assertEqual(unknown["score"]["note"], MISSING_TERRAIN_NOTE)
        self.assertEqual(unknown["score"]["criteria"]["ascent"]["normalized"], 0.2)  # 中位數 20 公尺／公里
        self.assertIsNone(unknown["score"]["criteria"]["ascent"]["raw"])

    def test_all_terrain_missing_uses_middle_value_and_notes_it(self):
        batch = [{"distance_km": d, "terrain": None, "facilities": None} for d in (5.5, 5.0)]
        ranked = rank_candidates(batch, 5)
        self.assertEqual(ranked[0]["distance_km"], 5.0)
        self.assertEqual(ranked[0]["score"]["criteria"]["grade"]["normalized"], 0.5)
        self.assertIn("海拔資料不足", explain(ranked))

    def test_preferences_can_change_winner(self):
        flat = {"distance_km": 5, "terrain": {"ascent_m": 20, "max_grade_pct": 2},
                "facilities": {"toilets": 0, "shops": 0}}
        supplied = {"distance_km": 5, "terrain": {"ascent_m": 100, "max_grade_pct": 6},
                    "facilities": {"toilets": 1, "shops": 1}}
        winners = {name: rank_candidates([flat, supplied], 5, name)[0] for name in ROUTE_WEIGHTS}
        self.assertIs(winners["easy"], flat)
        self.assertIs(winners["supply"], supplied)
        self.assertEqual(set(flat["score"]["criteria"]), set(ROUTE_WEIGHTS["balanced"]))
        self.assertIn("推薦", explain(rank_candidates([flat, supplied], 5, "easy")))


class CandidateGenerationTests(TestCase):
    def plan(self, responses, request=REQUEST, clock=None):
        client = MagicMock()
        client.post.side_effect = responses
        patches = [patch("backend.openStreet.services.dynamic.httpx.Client"),
                   patch("backend.openStreet.services.dynamic.sleep"),
                   patch("backend.openStreet.services.routeProfile.terrain", return_value=None),
                   patch("backend.openStreet.services.routeProfile.facilities", return_value=None)]
        if clock:
            patches.append(patch("backend.openStreet.services.dynamic.monotonic", side_effect=clock))
        mocks = [p.start() for p in patches]
        self.addCleanup(patch.stopall)
        mocks[0].return_value.__enter__.return_value = client
        return plan_pedestrian_route(request, Strategy(layout="circuit", laps=1)), client, mocks[1]

    def test_collects_at_most_five_with_one_second_gaps(self):
        responses = [route_response(3000 + i, i * 0.0001) for i in range(10)]
        result, client, sleep = self.plan(responses)
        self.assertEqual(1 + len(result["alternatives"]), MAX_CANDIDATES)
        self.assertEqual(client.post.call_count, MAX_CANDIDATES)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [1] * (MAX_CANDIDATES - 1))
        self.assertIn("recommendation", result)

    def test_time_budget_returns_existing_candidates(self):
        times = iter([0, 0, 10, 26])  # 期限基準、第 1 次、第 2 次、第 3 次（已逾時）
        result, client, _ = self.plan([route_response(3000), route_response(3010, 0.001)],
                                      clock=lambda: next(times))
        self.assertEqual(client.post.call_count, 2)
        self.assertEqual(len(result["alternatives"]), 1)

    def test_failure_after_a_candidate_does_not_fail_planning(self):
        responses = [route_response(3000), httpx.ReadTimeout("slow"), route_response(3010, 0.001)]
        responses += [httpx.ConnectError("down")] * 7
        result, client, _ = self.plan(responses)
        self.assertEqual(client.post.call_count, 10)
        self.assertEqual(len(result["alternatives"]), 1)


class PreferenceForwardingTests(IsolatedAsyncioTestCase):
    async def forwarded(self, **extra):
        bodies = {}
        route = {"geojson": {"type": "LineString", "coordinates": [[120.6, 24.1], [120.7, 24.2]]},
                 "distance_km": 3, "alternatives": []}

        async def fake(_api, path, body):
            bodies[path] = body
            return {"condition": "晴", "temperature_c": 20, "precipitation_mm": 0} if "weather" in path else dict(route)

        with patch("backend.coach.planner.call_outdoor", side_effect=fake), \
                patch.dict("os.environ", {"ROUTE_AGENT_MODEL": ""}):
            await plan_run(PreviewRequest(lat=24.1, lon=120.6, distance_km=3, **extra), None)
        return bodies["/api/v1/routes/plan"]

    async def test_preference_is_sent_only_when_chosen(self):
        self.assertNotIn("preference", await self.forwarded())
        self.assertEqual((await self.forwarded(preference="easy"))["preference"], "easy")
