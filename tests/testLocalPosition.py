"""Windows location is opt-in, loopback-only and requires an explicit origin."""

import os
import time
from unittest import TestCase
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from backend.openStreet.services import windowsLocation as location


class DeviceLocation(TestCase):
    def test_loopback_only(self):
        def check(ip="127.0.0.1", host="localhost:8001", bind="127.0.0.1", headers=()):
            return location.available(Request({
                "type":"http", "client":(ip,3211), "server":(bind,8001),
                "headers":[(b"host",host.encode()),*headers],
            }))

        with patch.object(location.sys,"platform","win32"), patch.dict(os.environ,PACE_WINDOWS_LOCATION="1"):
            self.assertTrue(check())
            self.assertFalse(check(ip="192.0.2.1"))
            self.assertFalse(check(bind="0.0.0.0"))
            self.assertFalse(check(host="example.com:8001"))
            self.assertFalse(check(headers=[(b"x-forwarded-for",b"127.0.0.1")]))
            os.environ["PACE_WINDOWS_LOCATION"]="0"
            self.assertFalse(check())

    def test_explicit_action_required(self):
        app = FastAPI()
        app.include_router(location.router)
        headers = {"origin":"http://testserver","sec-fetch-site":"same-origin",
                   "x-pace-location":"once"}
        url = "/api/device/location"
        with TestClient(app) as client, patch.object(location,"available",return_value=True), patch.object(location,"read_device") as read:
            self.assertEqual(client.get(url).json(),{"windows":True})
            for key in headers:
                self.assertEqual(client.post(url,headers={**headers,key:""}).status_code,403)
            read.assert_not_awaited()
            read.return_value=location.Fix(latitude=24,longitude=120,accuracy=198,
                                          timestamp=int(time.time()*1000))
            self.assertEqual(client.post(url,headers=headers).json()["accuracy"],198)
            read.return_value.timestamp=0
            self.assertEqual(client.post(url,headers=headers).status_code,503)
            read.side_effect=TimeoutError()
            self.assertEqual(client.post(url,headers=headers).status_code,503)
