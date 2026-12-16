import json
import os
from unittest import TestCase
from unittest.mock import MagicMock, patch

from backend.app.services.dynamic import (
    RunRequest,
    Strategy,
    choose_strategy,
    plan_pedestrian_route,
)
from backend.app.services.routes import LookupProblem

REQUEST = RunRequest(lat=24.1211, lon=120.6743, distance_km=3)


class DynamicTests(TestCase):
    def test_model_tool_call_and_cost_limit(self):
        response = MagicMock()
        response.json.return_value = {"choices": [{"message": {"tool_calls": [
            {"function": {"name": "plan_pedestrian_route",
                          "arguments": json.dumps({"layout": "return", "laps": 2})}}]}}]}
        with patch.dict(os.environ, ROUTE_AGENT_MODEL="gpt-6-luna"), patch(
            "backend.app.services.dynamic.httpx.post", return_value=response
        ) as post:
            strategy, label = choose_strategy(REQUEST, {"temperature_c": 32})
            self.assertEqual(strategy, Strategy(layout="return", laps=2))
            self.assertEqual(label, "模型教練")
            self.assertEqual(post.call_args.kwargs["json"]["max_completion_tokens"], 400)
            self.assertEqual(post.call_args.kwargs["json"]["reasoning_effort"], "none")
            response.json.return_value = {}
            with self.assertRaises(LookupProblem):
                choose_strategy(REQUEST, {})

    def test_router_geometry_distance_and_snap(self):
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {"code": "Ok", "routes": [{"distance": 3020,
            "geometry": {"type": "LineString", "coordinates": [
                [120.6743, 24.1211], [120.675, 24.122], [120.6743, 24.1211]]}}]}
        client = MagicMock()
        client.post.return_value = response
        with patch("backend.app.services.dynamic.httpx.Client") as factory, patch(
            "backend.app.services.dynamic.sleep"
        ):
            factory.return_value.__enter__.return_value = client
            result = plan_pedestrian_route(REQUEST, Strategy(layout="circuit", laps=1))
            self.assertEqual(result["distance_km"], 3.02)
            self.assertEqual(result["snap_m"], 0)
            self.assertEqual(client.post.call_args.kwargs["json"]["costing"], "pedestrian")
            response.json.return_value["routes"][0]["geometry"]["coordinates"][0] = [121, 25]
            with self.assertRaises(LookupProblem):
                plan_pedestrian_route(REQUEST, Strategy(layout="circuit", laps=1))
