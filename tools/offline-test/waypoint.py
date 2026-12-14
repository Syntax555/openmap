"""Blizzard's own waypoint on the stitched map (Nav.lua's mod.ZoneWaypoint) in Lua 5.1:
python -P tools/offline-test/waypoint.py.

With "Ctrl-click drops a pin" off, Ctrl-click is Blizzard's: it sets its waypoint on the map underneath, often
a continent's, at the cursor clamped to that map's rectangle, where the game can't route to it (#19: set, never
followed). It's put where the cursor is, on the zone there, and followed; a zone's own is left as it is.
"""
from pathlib import Path
import re
import unittest

from lupa.lua51 import LuaRuntime


NAV = (Path(__file__).resolve().parents[2] / "OpenMap" / "Map" / "Nav.lua").read_text(encoding="utf-8")


class ZoneWaypointTests(unittest.TestCase):
    def setUp(self):
        code = NAV[NAV.index("local zoning = false"):NAV.index("-- the zone under the cursor and the point on it")]
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute(r"""
            Enum = { UIMapType = { Continent = 2, Zone = 3 } }
            fight = false
            function InCombatLockdown() return fight end
            function Holding() return false end
            -- the waypoint as Blizzard set it: on the continent (1415), at its own clamped point
            wp = { 1415, 0.9, 0.5 }
            set, tracked = {}, false
            function BlizzardPin() if wp then return wp[1], wp[2], wp[3] end end
            C_Map = {
                GetMapInfo = function(id) return { mapType = id == 1415 and 2 or 3 } end,
                CanSetUserWaypointOnMap = function(id) return id ~= 1415 end,
                SetUserWaypoint = function(p) set[#set + 1] = p wp = { p.id, p.x, p.y } return true end,
            }
            C_SuperTrack = { SetSuperTrackedUserWaypoint = function(on) tracked = on end }
            UiMapPoint = { CreateFromCoordinates = function(id, x, y) return { id = id, x = x, y = y } end }
            S = { WORLD = 947, Rect = function() return 0, 1, 0, 1 end }
            function S.ChainAt(u, v) return { 947, 1415, u < 0.5 and 1429 or 1436 } end
            mouseOver = true
            sc = { IsMouseOver = function() return mouseOver end }
            map = { IsShown = function() return true end }
            mod = {}
            function mod.IsStitched() return true end
            function mod.CursorWorld() return 0.3, 0.4 end
            function mod.ToWorld(id, x, y) return x, y end
            function mod.FromWorld(id, u, v) return (u % 0.5) * 2, v end
        """ + code)


    def test_in_a_fight_left_as_the_game_set_it(self):
        # (set from OpenMap's code in a fight, the tracker's next redraw failed: #295)
        self.lua.execute("fight = true mod.ZoneWaypoint()")
        self.assertEqual(len(list(self.lua.eval("set").values())), 0)
    def test_put_on_the_zone_under_the_cursor_and_followed(self):
        self.lua.execute("mod.ZoneWaypoint()")
        p = self.lua.eval("set[1]")
        self.assertEqual((p.id, p.x, p.y), (1429, 0.6, 0.4))
        self.assertTrue(self.lua.eval("tracked"))

    def test_a_zones_own_left_as_it_is(self):
        self.lua.execute("wp = { 1429, 0.2, 0.3 } mod.ZoneWaypoint()")
        self.assertEqual(self.lua.eval("#set"), 0)

    def test_not_off_the_stitched_map(self):
        self.lua.execute("function mod.IsStitched() return false end mod.ZoneWaypoint()")
        self.assertEqual(self.lua.eval("#set"), 0)

    def test_cursor_off_the_map_its_own_point(self):
        # (another addon set it, the cursor elsewhere: the continent point's zone)
        self.lua.execute("mouseOver = false mod.ZoneWaypoint()")
        p = self.lua.eval("set[1]")
        self.assertEqual(p.id, 1436)

    def test_once(self):
        # (its own update, as it sets the zone's: nothing more)
        self.lua.execute("mod.ZoneWaypoint() mod.ZoneWaypoint()")
        self.assertEqual(self.lua.eval("#set"), 1)


class TomTomTests(unittest.TestCase):
    """A waypoint followed sets TomTom's too, unless "TomTom waypoint too" is off (#444)"""
    def setUp(self):
        clear = re.search(r"\nlocal tomtomPoint\nlocal function ClearTomTom\(\)\n.*?\nend\n", NAV, re.S)
        track = re.search(r"\nfunction mod\.TrackPoint\(mapID, x, y, title\)\n.*?\nend\n", NAV, re.S)
        toggle = re.search(r"\nfunction mod\.SetTomTomWaypoint\(on\).*?\nend\n", NAV, re.S)
        for m in (clear, track, toggle):
            self.assertIsNotNone(m, "Nav.lua's TomTom waypoint")
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute(r"""
            function InCombatLockdown() return false end
            C_Map = { GetMapInfo = function(id) return { name = "Elwynn Forest" } end }
            added, removed = {}, {}
            TomTom = {
                AddWaypoint = function(self, id, x, y, opts) added[#added + 1] = { id, x, y, opts.title } return "handle" .. #added end,
                RemoveWaypoint = function(self, h) removed[#removed + 1] = h end,
            }
            function RefreshWaypoint() end
            mod = { db = {}, char = {} }
        """ + clear.group(0) + track.group(0) + toggle.group(0))

    def test_on_by_default(self):
        self.lua.execute("mod.TrackPoint(1429, 0.4, 0.6, 'Goldshire')")
        self.assertEqual(self.lua.eval("#added"), 1)
        self.assertEqual(self.lua.eval("added[1][4]"), "Goldshire")

    def test_off_no_tomtom_waypoint(self):
        self.lua.execute("mod.db.tomtom = false mod.TrackPoint(1429, 0.4, 0.6)")
        self.assertEqual(self.lua.eval("#added"), 0)
        self.assertEqual(self.lua.eval("mod.char.pin[1]"), 1429)    # (OpenMap's own waypoint still set)

    def test_turned_off_clears_the_one_set(self):
        self.lua.execute("mod.TrackPoint(1429, 0.4, 0.6) mod.SetTomTomWaypoint(false)")
        self.assertEqual(self.lua.eval("removed[1]"), "handle1")
        self.assertFalse(self.lua.eval("mod.db.tomtom"))


class WaypointMetersTests(unittest.TestCase):
    """The game's waypoint arrow's distance in meters (Nav.lua): its text written again after Blizzard's update, from a
    secure hook, nothing else of Blizzard's written; off by default, a secret distance left alone, a client without the
    method or text: nothing"""

    def setUp(self):
        block = NAV[NAV.index("local YARD = 0.9144"):NAV.index("function mod:NavOptions")]
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            secret = false
            function issecretvalue(v) return secret and type(v) == "number" end
            Safe = {}
            function Safe.Value(v) if issecretvalue(v) then return nil end return v end
            function Safe.Call(fn, ...) local ok, v = pcall(fn, ...) if ok then return Safe.Value(v) end end
            function Safe.Finite(n) return type(n) == "number" and n == n and n ~= math.huge end
            L = setmetatable({}, { __index = function(_, k) return k end })
            mod = { db = {} }
            distance = 250
            C_Navigation = { GetDistance = function() return distance end }
            function hooksecurefunc(t, name, fn)
                local was = rawget(t, name)
                rawset(t, name, function(...) was(...) fn(...) end)
            end
            -- Blizzard's frame, locked: a write to it (not its text's own) errors
            text = { shown = true }
            function text:IsShown() return self.shown end
            function text:SetText(t) self.text = t end
            function text:GetText() return self.text end
            SuperTrackedFrame = { DistanceText = text }
            function SuperTrackedFrame:UpdateDistanceText() self.DistanceText:SetText(string.format("%d yds", distance)) end
            setmetatable(SuperTrackedFrame, { __newindex = function(_, k) error("wrote Blizzard's " .. tostring(k)) end })
            IN_GAME_NAVIGATION_RANGE = "%s yds"
        """)
        self.lua.execute(block)

    def update(self):
        self.lua.execute("SuperTrackedFrame:UpdateDistanceText()")
        return self.lua.eval("text.text")

    def test_off_by_default_blizzards_yards(self):
        self.assertTrue(self.lua.eval("mod.SetupWaypointMeters()"))
        self.assertEqual(self.update(), "250 yds")

    def test_meters_and_km(self):
        self.lua.execute("mod.SetupWaypointMeters() mod.db.waypointMeters = true")
        self.assertEqual(self.update(), "229 m")                 # (250 yards)
        self.lua.execute("distance = 2000")
        self.assertEqual(self.update(), "1.8 km")
        self.assertEqual(self.lua.eval("IN_GAME_NAVIGATION_RANGE"), "%s yds")   # (the game's text untouched)

    def test_left_alone_when_secret_hidden_or_none(self):
        self.lua.execute("mod.SetupWaypointMeters() mod.db.waypointMeters = true secret = true")
        self.assertEqual(self.update(), "250 yds")
        self.lua.execute("secret = false text.shown = false")
        self.assertEqual(self.update(), "250 yds")
        self.lua.execute("text.shown = true distance = 0")
        self.assertEqual(self.update(), "0 yds")

    def test_hooked_once_and_not_without_the_frame(self):
        self.lua.execute("mod.SetupWaypointMeters() mod.SetupWaypointMeters() mod.db.waypointMeters = true")
        self.assertEqual(self.update(), "229 m")
        lua = LuaRuntime(unpack_returned_tuples=True)
        lua.execute("L = {} mod = { db = {} } Safe = {}")
        lua.execute(NAV[NAV.index("local YARD = 0.9144"):NAV.index("function mod:NavOptions")])
        self.assertFalse(lua.eval("mod.SetupWaypointMeters()"))
        lua.execute("SuperTrackedFrame = {}")
        self.assertFalse(lua.eval("mod.SetupWaypointMeters()"))


REPO = Path(__file__).resolve().parents[2]
STITCH = (REPO / "OpenMap" / "Map" / "Stitch.lua").read_text(encoding="utf-8")


def Function(src, name):
    m = re.search(r"\nfunction " + re.escape(name) + r"\(.*?\n\nend\n|\nfunction " + re.escape(name) + r"\(.*?\nend\n", src, re.S)
    assert m, name
    return m.group(0)


class ShapeTests(unittest.TestCase):
    """Retail's waypoint on the Eastern Kingdoms (#673, #634). Azeroth's map (947) places the Eastern Kingdoms
    13.6% taller than wide in yards; OpenMap stretched their art to that, and its waypoint (drawn on the art)
    was off from Blizzard's canvas, scaled the same both ways, where HandyNotes' icons and the game's
    coordinates are: 20 px down Stormwind. Those lands are drawn their own shape (World.lua's shape), and
    the map under a point is asked of Blizzard's map where it has it. Stitch.lua's S.Rect, S.ShapeBox,
    S.ShapeRect and S.ChainAt with retail's World.lua and the game's rectangles (12.1.5's tables)"""

    # GetMapRectOnMap(id, 947) on 12.1.5 (tools/uimap.py), each map's art size, and its parent
    RAW = {
        12: ((-0.059548, 0.414547, 0.303180, 0.776291), (3840, 2560), 947, 2),     # Kalimdor
        13: ((0.674543, 1.073773, 0.281698, 0.735079), (3840, 2560), 947, 2),      # Eastern Kingdoms
        37: ((0.841578, 0.874878, 0.613664, 0.651492), (1002, 668), 13, 3),        # Elwynn Forest
        244: ((0.813607, 0.829944, 0.522884, 0.535124), (1002, 668), 13, 3),       # Tol Barad
        97: ((0.142395, 0.206002, 0.400311, 0.449683), (1002, 668), 12, 3),        # Azuremyst Isle
    }

    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        lua = self.lua
        raw = "RAW = {" + "".join("[%d] = { %s, w = %d, h = %d, parent = %d, kind = %d }," % (m, ", ".join(repr(v) for v in r), a[0], a[1], p, k)
                                  for m, (r, a, p, k) in self.RAW.items()) + "}"
        lua.execute(raw + r"""
            WORLD, tinsert = 947, table.insert
            Enum = { UIMapType = { Continent = 2, Zone = 3 } }
            function CreateVector2D(x, y) return { x = x, y = y } end
            ns = { Safe = { Finite = function(...) for i = 1, select("#", ...) do local n = select(i, ...)
                if type(n) ~= "number" or n ~= n or n == math.huge or n == -math.huge then return false end end return true end } }
            -- Blizzard's map: every rectangle as 947 has it
            local function rect(id) if id == WORLD then return 0, 1, 0, 1 end local r = RAW[id] return r[1], r[2], r[3], r[4] end
            C_Map = {}
            function C_Map.GetMapRectOnMap(id, host)
                local l, r, t, b = rect(id)
                local hl, hr, ht, hb = rect(host)
                return (l - hl) / (hr - hl), (r - hl) / (hr - hl), (t - ht) / (hb - ht), (b - ht) / (hb - ht)
            end
            function C_Map.GetMapInfoAtPosition(host, x, y)
                local hl, hr, ht, hb = rect(host)
                local u, v = hl + x * (hr - hl), ht + y * (hb - ht)
                local best, area
                for id, r in pairs(RAW) do
                    if r.parent == host and r[1] <= u and u <= r[2] and r[3] <= v and v <= r[4] then
                        local a = (r[2] - r[1]) * (r[4] - r[3])
                        if not best or a < area then best, area = id, a end
                    end
                end
                if best then return { mapID = best, mapType = RAW[best].kind } end
            end
            function C_Map.GetWorldPosFromMapPos() return nil end
            S, rects = {}, {}
        """)
        lua.execute(f"local _, ns = ...\n" + (REPO / "OpenMap" / "Data" / "Retail" / "World.lua").read_text(encoding="utf-8").split("local _, ns = ...", 1)[1],
                    "OpenMap", lua.eval("ns"))
        for name in ("S.Rect", "S.ShapeBox", "S.ShapeRect", "S.ChainAt", "S.ChainAtRaw"):
            lua.execute(Function(STITCH, name))
        self.W, self.H = 3840, 2560

    def rect(self, m):
        return self.lua.eval("function(m) return { S.Rect(m) } end")(m)

    def test_the_waypoint_where_blizzards_canvas_has_it(self):
        # (Blizzard's canvas: the map's art scaled by its width onto OpenMap's rectangle, WorldMap.lua's K)
        for m, (raw, (aw, ah), _, _) in self.RAW.items():
            l, r, t, b = (self.rect(m)[i] for i in (1, 2, 3, 4))
            for x, y in ((0.733, 0.1687), (0.5, 0.95)):
                drawn = (l * self.W + x * (r - l) * self.W, t * self.H + y * (b - t) * self.H)
                canvas = (l * self.W + x * (r - l) * self.W, t * self.H + y * ah * (r - l) * self.W / aw)
                # (within a thousandth of the map's height: a pixel at the foot of a map a thousand tall)
                self.assertLess(abs(drawn[1] - canvas[1]) / ((b - t) * self.H), 0.001, (m, x, y))
        # as it was: Elwynn's art 13.6% taller than Blizzard's canvas
        l, r, t, b = self.RAW[37][0]
        self.assertAlmostEqual((b - t) * self.H * 1002 / ((r - l) * self.W * 668), 1.1356, 3)

    def test_the_map_under_a_point_as_drawn(self):
        chain = self.lua.eval("function(u, v) local c = S.ChainAt(u, v) return c[#c], #c end")
        for m in (37, 244, 97, 13):
            l, r, t, b = (self.rect(m)[i] for i in (1, 2, 3, 4))
            for fx, fy in ((0.5, 0.5), (0.5, 0.1), (0.5, 0.9), (0.1, 0.5), (0.9, 0.5)):
                if m == 13 and (fx, fy) != (0.5, 0.1): continue      # (the continent: a point in no zone)
                self.assertEqual(chain(l + fx * (r - l), t + fy * (b - t))[0], m, (m, fx, fy))
        # Kalimdor, away from the draenei isles
        self.assertEqual(chain(0.3, 0.6)[0], 12)


class ShortestPathWaypointTests(unittest.TestCase):
    """Shortest Path Forever borrows the game's user waypoint for its active guide (#702):
    OpenMap skips mirroring that borrowed waypoint on the stitched map so SPF keeps its own
    gold destination pin instead of standing it down for OpenMap's generic Waypoint pin."""

    def setUp(self):
        start = NAV.index("local wpSet, RefreshWaypoint")
        end = NAV.index("-- the waypoint followed to a point on a map")
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute(r"""
            Enum = { UIMapType = { Continent = 2, Zone = 3 } }
            function InCombatLockdown() return false end
            function IsControlKeyDown() return false end
            function IsAltKeyDown() return false end
            function IsModifiedClick() return false end
            ns = { Client = "Forever", OutOfCombat = function(_, fn) fn() end }
            L = setmetatable({}, { __index = function(_, k) return k end })
            function Gold(s) return s end
            Safe = {
                Value = function(v) return v end,
                XY = function(p) return p.x, p.y end,
            }
            wp = { 1431, 0.5, 0.5 }
            tracked, stitched, pinned = true, true, false
            shown, hides, subscribes = nil, 0, 0
            spfActive, spfJourney, spfGuidance, spfVersion, spfCallback = true, nil, nil, 2, nil
            C_Map = {
                HasUserWaypoint = function() return wp ~= nil end,
                GetUserWaypoint = function() return wp and { uiMapID = wp[1], position = { x = wp[2], y = wp[3] } } end,
                GetMapInfo = function() return { mapType = 3, name = "Duskwood" } end,
            }
            C_SuperTrack = { IsSuperTrackingUserWaypoint = function() return tracked end }
            S = {
                WORLD = 947,
                Rect = function() return 0, 1, 0, 1 end,
                ClearPinSet = function() shown = nil end,
                AddPin = function(_, u, v, look) shown = { u = u, v = v, look = look } return { SetScript = function() end } end,
            }
            map = {
                IsShown = function() return true end,
                EnumeratePinsByTemplate = function()
                    local done = false
                    return function()
                        if done then return nil end
                        done = true
                        return { Hide = function() hides = hides + 1 end }
                    end
                end,
            }
            sc = {}
            mod = {
                db = {},
                char = {},
                IsStitched = function() return stitched end,
                PinAt = function() return pinned end,
                -- map 1453 (Stormwind) and 1429 (Elwynn) map the same world point differently
                ToWorld = function(id, x, y)
                    if id == 1453 then return 0.70 + x * 0.01, 0.60 + y * 0.01 end
                    if id == 1429 then return 0.68 + x * 0.05, 0.58 + y * 0.05 end
                    return x, y
                end,
            }
            ShortestPathForever = {
                API = {
                    version = 2,
                    Active = function() return spfActive end,
                    Journey = function() return spfJourney end,
                    Guidance = function() return spfGuidance end,
                    Subscribe = function(fn) subscribes = subscribes + 1 spfCallback = fn end,
                },
            }
        """)
        self.lua.execute(NAV[start:end] + "\n_G.RefreshWaypoint = RefreshWaypoint\nwpSet = {}\n")

    def test_hides_mirror_for_active_goal_waypoint(self):
        self.lua.execute("""
            spfJourney = { owner = nil, guided = true, goal = { map = 1431, x = 0.5, y = 0.5 } }
            RefreshWaypoint()
        """)
        self.assertIsNone(self.lua.eval("shown"))
        self.assertEqual(self.lua.eval("hides"), 1)
        self.assertEqual(self.lua.eval("subscribes"), 1)

    def test_hides_mirror_for_active_guidance_bend(self):
        self.lua.execute("""
            spfJourney = { owner = nil, guided = true, goal = { map = 1431, x = 0.8, y = 0.8 } }
            spfGuidance = { owner = nil, point = { map = 1431, x = 0.5, y = 0.5 } }
            RefreshWaypoint()
        """)
        self.assertIsNone(self.lua.eval("shown"))

    def test_matches_across_overlapping_city_and_zone_maps(self):
        # (1453 at 0.5,0.5 -> u=0.705, v=0.605; 1429 at 0.5,0.5 -> u=0.705, v=0.605)
        self.lua.execute("""
            wp = { 1429, 0.5, 0.5 }
            spfJourney = { owner = nil, guided = true, goal = { map = 1453, x = 0.5, y = 0.5 } }
            RefreshWaypoint()
        """)
        self.assertIsNone(self.lua.eval("shown"))

    def test_restores_pin_when_journey_ends(self):
        self.lua.execute("""
            spfJourney = { owner = nil, guided = true, goal = { map = 1431, x = 0.5, y = 0.5 } }
            RefreshWaypoint()
            assert(shown == nil)
            spfActive = false
            spfJourney = nil
            spfCallback({ ended = 1, active = false })
        """)
        self.assertIsNotNone(self.lua.eval("shown"))

    def test_keeps_untracked_or_unrelated_player_waypoint(self):
        self.lua.execute("""
            spfJourney = { owner = nil, guided = true, goal = { map = 1431, x = 0.5, y = 0.5 } }
            tracked = false
            RefreshWaypoint()
        """)
        self.assertIsNotNone(self.lua.eval("shown"))
        self.lua.execute("""
            tracked = true
            wp = { 1431, 0.2, 0.2 }
            RefreshWaypoint()
        """)
        self.assertIsNotNone(self.lua.eval("shown"))

    def test_keeps_pin_for_openmap_pin_owner_or_unstitched_view(self):
        self.lua.execute("""
            spfJourney = { owner = "OpenMap:Pin", guided = true, goal = { map = 1431, x = 0.5, y = 0.5 } }
            RefreshWaypoint()
        """)
        self.assertIsNotNone(self.lua.eval("shown"))
        self.lua.execute("""
            spfJourney = { owner = nil, guided = true, goal = { map = 1431, x = 0.5, y = 0.5 } }
            stitched = false
            RefreshWaypoint()
        """)
        self.assertIsNotNone(self.lua.eval("shown"))

    def test_ignores_future_api_version_and_subscribes_once(self):
        self.lua.execute("""
            spfJourney = { owner = nil, guided = true, goal = { map = 1431, x = 0.5, y = 0.5 } }
            RefreshWaypoint()
            RefreshWaypoint()
        """)
        self.assertEqual(self.lua.eval("subscribes"), 1)
        self.lua.execute("""
            ShortestPathForever.API.version = 3
            RefreshWaypoint()
        """)
        self.assertIsNotNone(self.lua.eval("shown"))


if __name__ == "__main__":
    unittest.main()
