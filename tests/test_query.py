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

import copy
import json
import os
import tempfile
import unittest

from helpers import fixture_doc
import query
from lib import history
from lib.session import SessionStore
from lib.store import Store


class TestStatus(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self._tmp.name, "eero.db")
        self.sessions = SessionStore(os.path.join(self._tmp.name, "s"))
        self.pidfile = os.path.join(self._tmp.name, "eero.pid")

    def tearDown(self):
        self._tmp.cleanup()

    def status(self):
        return query.status(self.db, self.sessions, self.pidfile)

    def test_never_started(self):
        st = self.status()
        self.assertEqual((st["status"], st["running"], st["session"]), ("stopped", False, {"signed_in": False}))

    def test_running_asked_before_dropping_root(self):
        """Only root can read the pid file: after the drop, the answer from before it counts."""
        with open(self.pidfile, "w") as f:
            f.write(str(os.getpid()))
        self.addCleanup(setattr, query, "ALIVE", None)
        query.ALIVE = False
        self.assertFalse(self.status()["running"])
        query.ALIVE = True
        os.unlink(self.pidfile)
        self.assertTrue(self.status()["running"])

    def test_running_and_ok(self):
        with Store(self.db) as s:
            s.set_state(status="ok", last_ok=100, network={"url": "/2.2/networks/1", "name": "Example"})
            s.put("units", [], 100)
        self.sessions.save("tok-secret", now=50)
        with open(self.pidfile, "w") as f:
            f.write(str(os.getpid()))
        st = self.status()
        self.assertEqual((st["status"], st["network"], st["last_ok"], st["fetched"]), ("ok", "Example", 100, {"units": 100}))
        self.assertEqual(st["session"], {"signed_in": True, "since": 50})
        self.assertNotIn("tok-secret", repr(st))

    def test_stale_ok_when_not_running(self):
        with Store(self.db) as s:
            s.set_state(status="ok")
        with open(self.pidfile, "w") as f:
            f.write("999999")
        self.assertEqual(self.status()["status"], "stopped")



class TestTabs(unittest.TestCase):
    def test_units(self):
        rows = query.units(fixture_doc("eeros")["data"])
        self.assertEqual([r["name"] for r in rows], ["Hallway", "Garage", "Patio"])
        hall, garage, patio = rows
        self.assertEqual((hall["backhaul"], hall["primary"], hall["online"]), ("Wired", True, True))
        self.assertEqual(garage["backhaul"], "Wired (PoE)")
        self.assertEqual(patio["backhaul"], "Wireless via Hallway (5 GHz)")
        self.assertEqual((patio["mesh"], patio["clients"], patio["uptime"]), (4, 1, 259200))
        self.assertEqual(hall["clients"], 2)                                       # Wi-Fi clients only
        self.assertEqual(hall["id"], "2000001")

    def test_offline_unit(self):
        docs = fixture_doc("eeros")["data"]
        docs[1]["state"] = "OFFLINE"
        self.assertFalse(query.units(docs)[1]["online"])

    def test_clients_connected_and_all(self):
        docs = fixture_doc("devices")["data"]
        now = query.clients(docs)
        self.assertNotIn("02:00:00:00:03:04", [r["mac"] for r in now])            # the tablet is away
        self.assertEqual(len(query.clients(docs, include_all=True)), 4)             # not the wired printer
        laptop = next(r for r in now if r["mac"] == "02:00:00:00:03:01")
        self.assertEqual((laptop["name"], laptop["unit"], laptop["band"], laptop["signal"], laptop["quality"]),
                         ("Work laptop", "Hallway", "5 GHz · ch 36", -52, 5))
        self.assertEqual(next(r for r in now if r["mac"] == "02:00:00:00:03:02")["band"], "2.4 GHz · ch 6")
        self.assertEqual([query._channel(f) for f in (2412, 2484, 5745, 5935, 5955, 5975, 5940, 1234, None)],
                         [1, 14, 149, 2, 1, 5, None, None, None])
        self.assertNotIn("02:00:00:00:03:03", [r["mac"] for r in now])            # wired: left out
        self.assertTrue(laptop["named"])
        self.assertTrue(next(r for r in now if r["mac"] == "02:00:00:00:03:02")["private_mac"])
        self.assertFalse(laptop["paused"])
        docs[0]["paused"] = True
        self.assertTrue(query.clients(docs)[0]["paused"])

    def test_client_address(self):
        docs = fixture_doc("devices")["data"]
        laptop = docs[0]
        self.assertEqual(query.clients(docs)[0]["ip"], "192.0.2.101")
        # eero lost the IPv4 and gives the link-local address: left out, the GUI asks the router
        laptop.update(ip="fe80:0:0:0:0:ff:fe00:301", ips=["fe80:0:0:0:0:ff:fe00:301"], ipv4=None)
        self.assertEqual(query.clients(docs)[0]["ip"], "")
        laptop.update(ip=None, ips=[], ipv4=None)
        self.assertEqual(query.clients(docs)[0]["ip"], "")
        laptop.update(ip="FE80::1", ips=["FE80::1", "2001:db8::301"], ipv4=None)          # a routable IPv6 will do
        self.assertEqual(query.clients(docs)[0]["ip"], "2001:db8::301")
        laptop.update(ip="2001:db8::301", ips=["2001:db8::301", "192.0.2.101"], ipv4="192.0.2.101")
        self.assertEqual(query.clients(docs)[0]["ip"], "192.0.2.101")                   # IPv4 first

    def test_name_that_is_only_the_vendor(self):
        docs = fixture_doc("devices")["data"]
        fan = docs[1]
        fan.update(nickname=None, hostname=None, display_name="Example Wi-Fi Module Co.", manufacturer="Example Wi-Fi Module Co.")
        rows = {r["mac"]: r for r in query.clients(docs)}
        self.assertTrue(rows[fan["mac"]]["vendor_name"])
        self.assertFalse(rows["02:00:00:00:03:01"]["vendor_name"])     # nicknamed
        self.assertFalse(rows["02:00:00:00:03:05"]["vendor_name"])     # has a host name
        receiver = docs[4]
        receiver.update(hostname="020000000305", display_name="020000000305")   # calls itself by its MAC
        self.assertTrue({r["mac"]: r for r in query.clients(docs)}[receiver["mac"]]["vendor_name"])
        docs[0].update(nickname=None, hostname="Mac", display_name="Mac")       # Apple's placeholder
        self.assertTrue({r["mac"]: r for r in query.clients(docs)}[docs[0]["mac"]]["vendor_name"])

    def test_binary_host_name(self):
        """A device that sends raw bytes as its DHCP host name: eero's name is junk, so it counts as no name."""
        docs = fixture_doc("devices")["data"]
        junk = " &\t0�\x01\x10\x03"
        docs[1].update(nickname=None, hostname=junk, display_name=junk, manufacturer="Example Appliance Co.")
        row = {r["mac"]: r for r in query.clients(docs)}[docs[1]["mac"]]
        self.assertEqual(row["name"], "Example Appliance Co.")
        self.assertTrue(row["vendor_name"])
        self.assertEqual(history.client_name(docs[1]), "Example Appliance Co.")

    def test_names_passed_through_raw(self):
        """Escaping is the page's job (every text column has an escaping formatter); the data stays exact."""
        rows = query.clients(fixture_doc("devices")["data"])
        self.assertIn('tv "den" <b>', [r["name"] for r in rows])

    def test_network(self):
        groups = query.network(fixture_doc("network")["data"], fixture_doc("thread")["data"], fixture_doc("speedtest")["data"],
                               fixture_doc("eeros")["data"])
        flat = {label: value for g in groups for label, value in g["rows"]}
        self.assertTrue(flat["Mode"].startswith("Bridge"))
        self.assertEqual((flat["Guest network"], flat["Wi-Fi name"], flat["Guests connected now"]), ("On", "Example Guest", "0"))
        self.assertEqual(flat["Thread"], "Off")
        self.assertEqual(flat["Primary unit"], "Hallway")
        self.assertEqual(flat["Preferred update hour"], "03:00")
        self.assertEqual(flat["Download"], "940.5 Mbps")
        self.assertNotIn("SECRET", json.dumps(groups))
        self.assertEqual(query.network(None), [])

    def test_network_update(self):
        net, eeros = fixture_doc("network")["data"], fixture_doc("eeros")["data"]
        updates = {g["title"]: g for g in query.network(net, units=eeros)}["Updates"]
        self.assertNotIn("update", updates)
        self.assertEqual(dict(updates["rows"])["Running"], "v7.17.2-139")
        self.assertEqual(dict(updates["rows"])["Update available"], "No")
        self.assertRegex(dict(updates["rows"])["Last updated"], r"^20(25-12-31|26-01-0[12]) \d\d:00$")    # local time
        self.assertEqual(query._local_time("soon"), "soon")
        eeros[0]["os_version"] = "v7.17.1-5"
        net["updates"].update(has_update=True, can_update_now=True, update_required=True, update_to_firmware="v9.9.9-1")
        updates = {g["title"]: g for g in query.network(net, units=eeros)}["Updates"]
        self.assertTrue(updates["update"]["install"])
        self.assertEqual(updates["rows"][updates["update"]["row"]][0], "Update available")
        self.assertEqual(updates["update"]["notes"], [])                             # none fetched
        self.assertEqual(dict(updates["rows"])["Running"], "v7.17.2-139 on 2 units, v7.17.1-5 on 1 unit")
        self.assertEqual(dict(updates["rows"])["Update available"], "v9.9.9-1 (required)")
        asked = {g["title"]: g for g in query.network(net, units=eeros, update_requested=1000, now=1060)}["Updates"]
        self.assertFalse(asked["update"]["install"])                                 # asked a minute ago
        later = query.network(net, units=eeros, update_requested=1000, now=1000 + 3600)
        self.assertTrue({g["title"]: g for g in later}["Updates"]["update"]["install"])
        net["updates"]["can_update_now"] = False
        self.assertFalse({g["title"]: g for g in query.network(net, units=eeros)}["Updates"]["update"]["install"])

    def test_release_notes(self):
        doc = fixture_doc("release_notes")
        notes = {"url": "x", "notes": [{"version": e["os_version"], "title": e["title"], "date": e["release_date"][:10],
                                        "features": e["features"]} for e in doc["history"] if isinstance(e, dict) and "os_version" in e]}
        got = query.release_notes(notes, ["v7.17.2-139", "v7.17.1-5"], "v9.9.9-1")
        self.assertEqual([n["title"] for n in got], ["eeroOS 9.9.9", "eeroOS 9.9.8", "eeroOS 7.17.2"])  # newer than the oldest
        self.assertEqual(got[0]["features"], ["Example fix <b>one</b>"])                                 # no boilerplate
        self.assertEqual(got[0]["date"], "2030-01-20")
        only = query.release_notes(notes, ["v9.9.8-1"], "v9.9.9-1")
        self.assertEqual([n["title"] for n in only], ["eeroOS 9.9.9"])
        self.assertEqual([n["title"] for n in query.release_notes(notes, [], "v9.9.9")], ["eeroOS 9.9.9"])
        self.assertEqual(query.release_notes(notes, [], "Yes"), [])
        same = copy.deepcopy(notes)
        same["notes"][1]["features"] = ["Example fix <b>one</b>"]                   # the same as 9.9.9's: shown once
        self.assertEqual([n["title"] for n in query.release_notes(same, ["v7.17.2"], "v9.9.9")], ["eeroOS 9.9.9"])
        self.assertEqual(query.release_notes(None, [], "v9.9.9"), [])
        self.assertEqual(query.release_notes({"notes": ["junk", {"version": None}]}, [], "v9.9.9"), [])
        net, eeros = fixture_doc("network")["data"], fixture_doc("eeros")["data"]
        net["updates"].update(has_update=True, update_to_firmware="v9.9.9-1")
        updates = {g["title"]: g for g in query.network(net, units=eeros, notes=notes)}["Updates"]
        self.assertEqual([n["title"] for n in updates["update"]["notes"]], ["eeroOS 9.9.9", "eeroOS 9.9.8"])

    def test_network_guest_without_name(self):
        net = fixture_doc("network")["data"]
        net["guest_network"].pop("name")
        groups = {g["title"]: g for g in query.network(net)}
        self.assertEqual(dict(groups["Guest network"]["rows"]), {"Guest network": "On", "Guests connected now": "0"})
        self.assertEqual(groups["Guest network"]["guest"]["name"], "")

    def test_network_guests(self):
        """The guest network's group: its state for the page, and the Wi-Fi clients on it now."""
        net, devices = fixture_doc("network")["data"], fixture_doc("devices")["data"]
        wifi = [d for d in devices if d.get("wireless") and d.get("connected")]
        wifi[0]["is_guest"] = True
        group = {g["title"]: g for g in query.network(net, cdocs=devices)}["Guest network"]
        self.assertEqual(dict(group["rows"])["Guests connected now"], "1")
        self.assertEqual(group["guest"]["enabled"], True)
        self.assertEqual([c["mac"] for c in group["guest"]["guests"]], [wifi[0]["mac"].lower()])
        self.assertNotIn("SECRET", json.dumps(group))
        self.assertEqual([r["guest"] for r in query.clients(devices) if r["mac"] == wifi[0]["mac"].lower()], [True])
        net["guest_network"]["enabled"] = False
        group = {g["title"]: g for g in query.network(net, cdocs=devices)}["Guest network"]
        self.assertEqual((dict(group["rows"])["Guest network"], group["guest"]["enabled"]), ("Off", False))
        del net["guest_network"]
        self.assertNotIn("Guest network", [g["title"] for g in query.network(net)])



def ev(ts, event, frm, to, mac="02:00:00:00:03:02"):
    return {"ts": ts, "mac": mac, "name": "phone-1", "event": event, "from_unit": frm, "to_unit": to,
            "band_from": "5", "band_to": "5"}


class TestHistory(unittest.TestCase):
    def test_time_on_units(self):
        events = [ev(1100, "roamed", "Garage", "Hallway"), ev(1400, "disconnected", "Hallway", None),
                  ev(1500, "connected", None, "Patio")]
        self.assertEqual(query.time_on_units(events, 1000, 1600, "Garage"),
                         [("Hallway", 300), ("Garage", 100), (None, 100), ("Patio", 100)])

    def test_where_at(self):
        events = [ev(1100, "roamed", "Garage", "Hallway"), ev(1400, "disconnected", "Hallway", None)]
        self.assertEqual(query.where_at(events, 1000, "Patio"), "Garage")         # what the first move left
        self.assertEqual(query.where_at(events, 1200, "Patio"), "Hallway")        # after the roam
        self.assertIsNone(query.where_at(events, 1500, "Patio"))                  # after it left
        self.assertEqual(query.where_at([], 1000, "Patio"), "Patio")              # never moved
        self.assertIsNone(query.where_at([ev(1100, "connected", None, "Hallway")], 1000, "Patio"))

    def test_moves_not_crowded_out(self):
        """Joins and leaves don't push a roam out of Recent moves (it filters before it limits)."""
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "eero.db")
            with Store(db) as s:
                s.add_client_events([(1000, "02:00:00:00:03:02", "p", "roamed", "Hallway", "Garage", "5", "5")]
                                    + [(2000 + i, "02:00:00:00:03:01", "l", "connected" if i % 2 else "disconnected",
                                        None, "Hallway", None, "5") for i in range(50)])
            self.assertEqual([m["event"] for m in query.moves(24, db_path=db, now=5000, limit=10)], ["roamed"])

    def test_moves_follow_unit_ids(self):
        """Moves are keyed on unit ids: a renamed unit keeps its moves under its new name, and two units with the
        same name don't share them."""
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "eero.db")
            units = fixture_doc("eeros")["data"]
            units[1]["location"] = "Shop"                       # Garage renamed after the moves were recorded
            units[2]["location"] = "Hallway"                    # and Patio now has the same name as Hallway
            with Store(db) as s:
                s.put("units", units, 5000)
                s.put("clients", fixture_doc("devices")["data"], 5000)
                s.set_state(history_since=1000)
                s.add_client_events([
                    (2000, "02:00:00:00:03:02", "p", "roamed", "Hallway", "Garage", "5", "2.4", "2000001", "2000002"),
                    (3000, "02:00:00:00:03:05", "r", "roamed", "Garage", "Patio", "5", "5", "2000002", "2000003"),
                    (3500, "02:00:00:00:03:05", "r", "band", "Patio", "Patio", "5", "2.4")])     # no ids
            shop = query.unit("2000002", db_path=db, now=5000)
            self.assertEqual([(m["from_unit"], m["to_unit"]) for m in shop["moves"]],
                             [("Shop", "Hallway"), ("Hallway", "Shop")])
            self.assertEqual([m["mac"] for m in query.unit("2000001", db_path=db, now=5000)["moves"]],
                             ["02:00:00:00:03:02"])                         # not Patio's moves, though named alike
            self.assertEqual([m["mac"] for m in query.unit("2000003", db_path=db, now=5000)["moves"]],
                             ["02:00:00:00:03:05"])                         # a row without ids matches no unit
            page = query.client("02:00:00:00:03:02", 24, db_path=db, now=5000)
            self.assertEqual([t["unit"] for t in page["time"]], ["Shop", "Hallway"])
            self.assertEqual(query.moves(24, db_path=db, now=5000)[-1]["to_unit"], "Shop")
            # each move carries its client as the Clients tab shows it now, not the name recorded ("p", "r")
            current = {c["mac"]: c["name"] for c in query.clients(fixture_doc("devices")["data"], include_all=True)}
            for m in shop["moves"] + query.moves(24, db_path=db, now=5000):
                self.assertEqual(m["name"], current[m["mac"]])
                self.assertIn("type", m)

    def test_rows_without_unit_ids_use_the_name(self):
        """Rows migrated from 1.0 may have no unit id: the recorded unit name stands in, not 'not connected'."""
        self.assertEqual(query._to({"to_id": None, "to_unit": "Garage"}), "Garage")
        self.assertEqual(query._from({"from_id": None, "from_unit": "Patio"}), "Patio")
        self.assertEqual(query._to({"to_id": "2000001", "to_unit": "Garage"}), "2000001")

    def test_client_and_moves(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "eero.db")
            with Store(db) as s:
                s.put("clients", fixture_doc("devices")["data"], 5000)
                s.set_state(history_since=1000)
                s.add_client_events([(2000, "02:00:00:00:03:02", "phone-1", "roamed", "Hallway", "Garage", "5", "2.4",
                                      "2000001", "2000002"),
                                     (3000, "02:00:00:00:03:01", "laptop-1", "band", "Hallway", "Hallway", "5", "2.4",
                                      "2000001", "2000001"),
                                     (4000, "02:00:00:00:03:01", "laptop-1", "disconnected", "Hallway", None, "2.4", None,
                                      "2000001", None)])
            page = query.client("02:00:00:00:03:02", 24, db_path=db, now=5000)
            self.assertEqual(page["client"]["name"], "phone-1")
            self.assertEqual(page["since"], 1000)                                  # not before history began
            self.assertEqual([(t["unit"], t["seconds"]) for t in page["time"]], [("Garage", 3000), ("Hallway", 1000)])
            self.assertEqual(sum(t["share"] for t in page["time"]), 100.0)
            self.assertEqual([e["event"] for e in page["events"]], ["roamed"])
            self.assertEqual(query.client("nope", 24, db_path=db), {"error": "invalid MAC address"})
            self.assertEqual([(m["mac"], m["event"]) for m in query.moves(24, db_path=db, now=5000)],
                             [("02:00:00:00:03:01", "band"), ("02:00:00:00:03:02", "roamed")])

    def test_unit_page(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "eero.db")
            with Store(db) as s:
                s.put("units", fixture_doc("eeros")["data"], 5000)
                s.put("clients", fixture_doc("devices")["data"], 5000)
                s.set_state(history_since=1000)
                s.add_unit_events([(1500, "/2.2/eeros/2000002", "Garage", "offline"),
                                   (1600, "/2.2/eeros/2000002", "Garage", "online"),
                                   (1700, "/2.2/eeros/2000001", "Hallway", "offline")])
                s.add_client_events([(2000, "02:00:00:00:03:02", "phone-1", "roamed", "Hallway", "Garage", "5", "2.4",
                                      "2000001", "2000002"),
                                     (3000, "02:00:00:00:03:01", "laptop-1", "band", "Hallway", "Hallway", "5", "2.4",
                                      "2000001", "2000001")])
            page = query.unit("2000002", db_path=db, now=5000)
            u = page["unit"]
            self.assertEqual((u["name"], u["serial"], u["power"]), ("Garage", "GGC0000000002", "PoE"))
            self.assertEqual([r["band"] for r in page["radios"]], ["2.4 GHz", "5 GHz (low)", "5 GHz (high)"])
            self.assertEqual((page["radios"][0]["channel"], page["radios"][0]["width"]), (6, 20))
            port = page["ports"][0]
            self.assertEqual((port["port"], port["link"], port["speed"], port["uplink"]), ("1", True, "1 Gbps", True))
            # the eero on the other end by its address, a switch port, a named device; not the unit itself
            self.assertEqual(port["neighbours"], ["Hallway eero", "example-kvm", "port TE4"])
            self.assertEqual([c["mac"] for c in page["clients"]], ["02:00:00:00:03:02"])
            self.assertEqual([e["event"] for e in page["events"]], ["online", "offline"])        # newest first
            self.assertEqual([m["mac"] for m in page["moves"]], ["02:00:00:00:03:02"])
            later = query.unit("2000002", db_path=db, now=5000 + 2 * 86400, keep_hours=720)
            self.assertEqual((len(later["events"]), later["moves"]), (2, []))          # moves: the last day only
            self.assertEqual(query.unit("2000003", db_path=db, now=5000)["ports"][0]["speed"], "")  # no link
            self.assertEqual(query.unit("2000001", db_path=db, now=5000)["unit"]["power"], "Power adapter")
            self.assertIn("error", query.unit("9999999", db_path=db, now=5000))
            self.assertIn("error", query.unit("../x", db_path=db, now=5000))

    def test_widget(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "eero.db")
            with Store(db) as s:
                s.put("units", fixture_doc("eeros")["data"], 5000)
                s.put("clients", fixture_doc("devices")["data"], 5000)
            w = query.widget(db_path=db, sessions=SessionStore(os.path.join(d, "s")), pidfile=os.path.join(d, "pid"))
            self.assertEqual((w["units"], w["online"], w["clients"], w["status"]), (3, 3, 3, "stopped"))

    def test_speed(self):
        self.assertEqual([query._speed(s) for s in ("P1000", "P2500", "P100", "P0", None, "x")],
                         ["1 Gbps", "2.5 Gbps", "100 Mbps", "", "", ""])

    def test_no_history_yet(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "eero.db")
            with Store(db) as s:
                s.put("clients", fixture_doc("devices")["data"], 5000)
            page = query.client("02:00:00:00:03:02", 24, db_path=db, now=5000)
            self.assertEqual((page["time"], page["events"], page["since"]), ([], [], None))

    def test_hours_arg(self):
        self.assertEqual(query.hours_arg("168"), 168)
        self.assertEqual(query.hours_arg("99999"), query.max_hours())
        self.assertEqual(query.hours_arg("x"), 24)


if __name__ == "__main__":
    unittest.main()
