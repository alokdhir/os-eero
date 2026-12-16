# Copyright (C) 2026 Alok K. Dhir
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
# 1. Redistributions of source code must retain the above copyright notice,
#    this list of conditions and the following disclaimer.
#
# 2. Redistributions in binary form must reproduce the above copyright
#    notice, this list of conditions and the following disclaimer in the
#    documentation and/or other materials provided with the distribution.
#
# THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
# INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
# AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
# AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
# OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
# POSSIBILITY OF SUCH DAMAGE.

import json
import os
import tempfile
import unittest

from helpers import fixture_doc
import units
from lib import client as api
from lib.session import SessionStore
from lib.store import Store


class FakeClient:
    def __init__(self, fail=None, fail_on=None):
        self.fail = fail
        self.fail_on = fail_on
        self.token = None
        self.calls = []
        self.answer = None

    def set_location(self, unit, name):
        self.calls.append((unit, name, self.token))
        if self.fail:
            raise self.fail
        return {"location": name}

    def reboot(self, path):
        self.calls.append(("reboot", path, self.token))
        if self.fail:
            raise self.fail
        return None

    def install_update(self, path):
        self.calls.append(("update", path, self.token))
        if self.fail:
            raise self.fail
        return None

    def set_guest(self, guest, enabled=None, name=None):
        self.calls.append(("guest", guest, enabled, name, self.token))
        if self.fail and (self.fail_on is None or self.fail_on == ("enabled" if enabled is not None else "name")):
            raise self.fail
        return {}

    def set_guest_password(self, guest, password):
        self.calls.append(("guestpw", guest, password, self.token))
        if self.fail and self.fail_on in (None, "password"):
            raise self.fail
        return {}

    def guest_password(self, guest):
        self.calls.append(("showpw", guest, self.token))
        if self.fail:
            raise self.fail
        return "SECRET-guest-password"

    def set_paused(self, device, paused):
        self.calls.append(("pause", device, paused, self.token))
        if self.fail:
            raise self.fail
        return {"paused": paused} if self.answer is None else self.answer


class TestRename(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.sessions = SessionStore(os.path.join(self._tmp.name, "s"))
        self.sessions.save("tok-1")
        self.store = Store(os.path.join(self._tmp.name, "eero.db"))
        self.store.put("units", fixture_doc("eeros")["data"], 1000)
        self.logged = []

    def tearDown(self):
        self.store.close()
        self._tmp.cleanup()

    def rename(self, uid, name, client=None):
        return units.rename(client or FakeClient(), self.sessions, self.store, uid, name, "admin", self.logged.append)

    def reboot(self, target, client=None):
        return units.reboot(client or FakeClient(), self.sessions, self.store, target, "admin", self.logged.append)

    def test_rename_updates_the_cache(self):
        c = FakeClient()
        self.assertEqual(self.rename("2000001", "  Front   hall ", c), {"result": "ok", "name": "Front hall"})
        self.assertEqual(c.calls, [("/2.2/eeros/2000001", "Front hall", "tok-1")])
        fetched, docs = self.store.get("units")
        self.assertEqual((fetched, docs[0]["location"]), (1000, "Front hall"))
        self.assertEqual(docs[2]["wireless_upstream_node"]["name"], "Front hall")    # Patio hangs off it
        self.assertEqual(self.logged, ['unit "Hallway" renamed to "Front hall" by admin'])

    def test_rename_patches_the_newest_list(self):
        c = FakeClient()
        newer = fixture_doc("eeros")["data"]
        newer[1]["state"] = "OFFLINE"

        def set_location(unit, name):       # eerod saves a newer list while eero answers
            self.store.put("units", newer, 2000)
            return {"location": name}
        c.set_location = set_location
        self.rename("2000001", "Den", c)
        fetched, docs = self.store.get("units")
        self.assertEqual((fetched, docs[0]["location"], docs[1]["state"]), (2000, "Den", "OFFLINE"))

    def test_refused_before_calling_eero(self):
        c = FakeClient()
        for uid, name in (("2000001", ""), ("2000001", "x" * 41), ("2000001", "a\x01b"), ("../x", "Den"),
                          ("9999999", "Den")):
            self.assertEqual(self.rename(uid, name, c)["result"], "failed", (uid, name))
        self.assertEqual(c.calls, [])
        self.sessions.clear()
        self.assertIn("Sign in", self.rename("2000001", "Den", c)["message"])
        self.assertEqual(c.calls, [])

    def test_eero_errors_leave_the_cache(self):
        for e, says in ((api.RateLimited("rate"), "limiting"), (api.TransportError("net"), "reach eero"),
                        (api.SessionInvalid("gone"), "Sign in"), (api.LoginFailed("error.bad"), "error.bad")):
            r = self.rename("2000001", "Den", FakeClient(e))
            self.assertEqual(r["result"], "failed")
            self.assertIn(says, r["message"])
        self.assertEqual(self.store.get("units")[1][0]["location"], "Hallway")
        self.assertTrue(all("failed" in line for line in self.logged))

    def test_reboot_a_unit(self):
        c = FakeClient()
        self.assertEqual(self.reboot("2000002", c), {"result": "ok"})
        self.assertEqual(c.calls, [("reboot", "/2.2/eeros/2000002/reboot", "tok-1")])
        self.assertEqual(self.logged, ['reboot of unit "Garage" requested by admin'])

    def test_reboot_the_network(self):
        c = FakeClient()
        self.assertIn("No eero network", self.reboot("all", c)["message"])          # not fetched yet
        self.store.set_state(network={"url": "/2.2/networks/1000001", "name": "Example"})
        self.assertEqual(self.reboot("all", c), {"result": "ok"})
        self.assertEqual(c.calls, [("reboot", "/2.2/networks/1000001/reboot", "tok-1")])
        self.assertEqual(self.logged, ['reboot of every unit in "Example" requested by admin'])

    def test_reboot_refused(self):
        c = FakeClient()
        for target in ("../x", "9999999", ""):
            self.assertEqual(self.reboot(target, c)["result"], "failed", target)
        self.sessions.clear()
        self.assertIn("Sign in", self.reboot("2000002", c)["message"])
        self.assertEqual(c.calls, [])
        self.sessions.save("tok-2")
        r = self.reboot("2000002", FakeClient(api.LoginFailed("error.eero.offline")))
        self.assertIn("refused the reboot (error.eero.offline)", r["message"])


    def waiting(self, **updates):
        net = fixture_doc("network")["data"]
        net["updates"].update({"has_update": True, "can_update_now": True, "update_to_firmware": "v9.9.9-1"}, **updates)
        self.store.put("network", net, 1000)

    def update(self, client=None):
        return units.update(client or FakeClient(), self.sessions, self.store, "admin", self.logged.append)

    def test_update(self):
        c = FakeClient()
        self.assertIn("No eero network", self.update(c)["message"])
        self.waiting()
        self.assertEqual(self.update(c), {"result": "ok"})
        self.assertEqual(c.calls, [("update", "/2.2/networks/1000001/updates", "tok-1")])
        self.assertEqual(self.logged, ['update to v9.9.9-1 on every unit in "Example" requested by admin'])
        self.assertIn("installing it", self.update(c)["message"])                  # asked already: not twice
        self.assertEqual(len(c.calls), 1)

    def test_update_refused(self):
        c = FakeClient()
        for updates, says in (({"has_update": False}, "No update"), ({"can_update_now": False}, "can't be installed"),
                              ({"update_status": "in_progress"}, "already in progress")):
            self.waiting(**updates)
            self.assertIn(says, self.update(c)["message"])
        self.waiting()
        self.sessions.clear()
        self.assertIn("Sign in", self.update(c)["message"])
        self.assertEqual(c.calls, [])
        self.sessions.save("tok-2")
        r = self.update(FakeClient(api.LoginFailed("error.bad")))
        self.assertIn("refused the update (error.bad)", r["message"])
        self.assertIsNone(self.store.state().get("update_requested"))              # a failed request can be tried again


class TestPause(unittest.TestCase):
    MAC = "02:00:00:00:03:01"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.sessions = SessionStore(os.path.join(self._tmp.name, "s"))
        self.sessions.save("tok-1")
        self.store = Store(os.path.join(self._tmp.name, "eero.db"))
        self.store.put("clients", fixture_doc("devices")["data"], 1000)
        self.logged = []

    def tearDown(self):
        self.store.close()
        self._tmp.cleanup()

    def pause(self, mac, on, client=None):
        return units.pause(client or FakeClient(), self.sessions, self.store, mac, on, "admin", self.logged.append)

    def cached(self):
        return next(d for d in self.store.get("clients")[1] if d["mac"] == self.MAC)["paused"]

    def test_pause_and_resume(self):
        c = FakeClient()
        self.assertEqual(self.pause(self.MAC.upper(), "on", c), {"result": "ok", "paused": True})
        self.assertEqual(c.calls, [("pause", "/2.2/networks/1000001/devices/020000000301", True, "tok-1")])
        self.assertTrue(self.cached())
        self.assertEqual(self.pause(self.MAC, "off", c), {"result": "ok", "paused": False})
        self.assertFalse(self.cached())
        self.assertEqual(len(self.logged), 2)
        self.assertTrue(self.logged[0].endswith("(%s) paused by admin" % self.MAC), self.logged[0])

    def test_refused_before_calling_eero(self):
        c = FakeClient()
        for mac, on in (("02:00:00:00:09:99", "on"), ("not-a-mac", "on"), (self.MAC, "maybe")):
            self.assertEqual(self.pause(mac, on, c)["result"], "failed", (mac, on))
        self.sessions.clear()
        self.assertIn("Sign in", self.pause(self.MAC, "on", c)["message"])
        self.assertEqual(c.calls, [])

    def test_eero_keeps_nothing(self):
        c = FakeClient()
        c.answer = {"paused": False}            # what the 2.2 API does: 200, unchanged
        r = self.pause(self.MAC, "on", c)
        self.assertIn("did not pause", r["message"])
        self.assertFalse(self.cached())

    def test_eero_errors_leave_the_cache(self):
        r = self.pause(self.MAC, "on", FakeClient(api.NotAvailable("not available", 404)))
        self.assertIn("does not know this client", r["message"])
        self.assertFalse(self.cached())


class TestGuest(unittest.TestCase):
    G = "/2.2/networks/1000001/guestnetwork"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.sessions = SessionStore(os.path.join(self._tmp.name, "s"))
        self.sessions.save("tok-1")
        self.store = Store(os.path.join(self._tmp.name, "eero.db"))
        # as eerod caches it: passwords stripped. Guest network on, "Example Guest"
        self.store.put("network", api.strip_secrets(fixture_doc("network")["data"]), 1000)
        self.logged = []

    def tearDown(self):
        self.store.close()
        self._tmp.cleanup()

    def guest(self, on, name, password="", client=None):
        return units.guest(client or FakeClient(), self.sessions, self.store, on, name, password, "admin", self.logged.append)

    def cached(self):
        g = self.store.get("network")[1]["guest_network"]
        return g["enabled"], g["name"]

    def test_nothing_changed_no_call(self):
        c = FakeClient()
        self.assertEqual(self.guest("on", " Example Guest ", "", c), {"result": "ok", "changed": False})
        self.assertEqual((c.calls, self.logged), ([], []))

    def test_turn_on_goes_last(self):
        net = fixture_doc("network")["data"]
        net["guest_network"]["enabled"] = False
        self.store.put("network", net, 1000)
        c = FakeClient()
        self.assertEqual(self.guest("on", "Our Guest", "12345678", c), {"result": "ok", "changed": True})
        self.assertEqual([x[0] for x in c.calls], ["guest", "guestpw", "guest"])
        self.assertEqual(c.calls[0], ("guest", self.G, None, "Our Guest", "tok-1"))
        self.assertEqual(c.calls[2], ("guest", self.G, True, None, "tok-1"))
        self.assertEqual(self.cached(), (True, "Our Guest"))
        self.assertEqual(self.logged, ['guest network "Example Guest" renamed "Our Guest", password changed, turned on by admin'])
        self.assertNotIn("12345678", self.logged[0])

    def test_turn_off_goes_first(self):
        c = FakeClient()
        self.guest("off", "Our Guest", "", c)
        self.assertEqual([(x[0], x[2]) for x in c.calls], [("guest", False), ("guest", None)])
        self.assertEqual(self.cached(), (False, "Our Guest"))

    def test_refused_before_calling_eero(self):
        c = FakeClient()
        for on, name, pw in (("maybe", "x", ""), ("on", "", ""), ("on", "x" * 33, ""), ("on", "é" * 17, ""),
                             ("on", "a\x01b", ""), ("on", "Ok", "short"), ("on", "Ok", "x" * 64), ("on", "Ok", "pässword1")):
            self.assertEqual(self.guest(on, name, pw, c)["result"], "failed", (on, name, pw))
        self.sessions.clear()
        self.assertIn("Sign in", self.guest("off", "Example Guest", "", c)["message"])
        self.assertEqual(c.calls, [])
        self.store.put("network", {"url": "/2.2/networks/1000001"}, 1000)       # no guest network known
        self.assertIn("No eero network", self.guest("on", "Ok", "", c)["message"])

    def test_partial_failure_says_what_was_done(self):
        c = FakeClient(api.LoginFailed("error.bad"), fail_on="password")
        r = self.guest("on", "Our Guest", "12345678", c)
        self.assertEqual(r["result"], "failed")
        self.assertIn("Done: renamed \"Our Guest\". Then: eero refused the change (error.bad).", r["message"])
        self.assertEqual(self.cached(), (True, "Our Guest"))                    # the rename stands
        self.assertEqual(self.logged, ['guest network "Example Guest" by admin: password changed failed: error.bad'])

    def test_show_password(self):
        c = FakeClient()
        self.assertEqual(units.guest_password(c, self.sessions, self.store, "admin", self.logged.append),
                         {"result": "ok", "password": "SECRET-guest-password", "name": "Example Guest"})
        self.assertEqual(c.calls, [("showpw", self.G, "tok-1")])
        self.assertEqual(self.logged, ['guest network "Example Guest" password shown to admin'])
        self.assertNotIn("SECRET", json.dumps(self.store.get("network")[1]))      # never cached
        r = units.guest_password(FakeClient(api.RateLimited("rate")), self.sessions, self.store, "admin", self.logged.append)
        self.assertIn("limiting", r["message"])


if __name__ == "__main__":
    unittest.main()
