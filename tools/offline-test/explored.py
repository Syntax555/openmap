"""Unexplored land hidden up close in Lua 5.1 (Stitch.lua's Shade.Hide.Rects: the rectangles a zone
hides, its unexplored pieces less its explored ones), against every pixel of random piece sets; and
the places a painted gap shows that no zone map draws (Shade.Places, Data/GapPlaces.lua): found by the
zone maps' pieces under their middle, as a city is, and hidden or darkened until then:
python -P tools/offline-test/explored.py."""
from pathlib import Path
import random
import re
import unittest

from lupa.lua51 import LuaRuntime


ADDON = Path(__file__).resolve().parents[2] / "OpenMap"
STITCH = ADDON / "Map" / "Stitch.lua"


def chunk(name):
    """a function of Stitch.lua's, its source alone (the file needs the whole map to load)"""
    m = re.search(r"\nfunction %s\(.*?\nend\n" % re.escape(name), STITCH.read_text(encoding="utf-8"), re.S)
    assert m, name + " in Stitch.lua"
    return m.group(0)


class HiddenTests(unittest.TestCase):
    def setUp(self):
        # (the function alone, with the two tables it reads: Stitch.lua needs the whole map to load)
        m = re.search(r"\nfunction Shade\.Hide\.Rects\(mapID\)\n.*?\nend\n", STITCH.read_text(encoding="utf-8"), re.S)
        self.assertIsNotNone(m, "Shade.Hide.Rects in Stitch.lua")
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            pieces = {}
            Shade = { Hide = { rects = {} } }
            function strsplit(sep, s)
                local out = {}
                for part in (s .. sep):gmatch("(.-)" .. sep) do out[#out + 1] = part end
                return unpack(out)
            end
        """)
        self.lua.execute(m.group(0))

    def pieces(self, specs):
        self.lua.execute("pieces[1] = {} Shade.Hide.rects = {}")
        for (w, h, x, y), un in specs:
            self.lua.execute('pieces[1]["%d:%d:%d:%d"] = { unexplored = %s }' % (w, h, x, y, "true" if un else "false"))
        rects, count = self.lua.eval("Shade.Hide.Rects")(1)
        covered = set()
        for i in range(1, len(rects) + 1 if rects else 1):
            r = rects[i]
            covered |= {(x, y) for y in range(int(r[2]), int(r[4])) for x in range(int(r[1]), int(r[3]))}
        return covered, count

    def test_random_pieces_against_every_pixel(self):
        rng = random.Random(7)
        W, H = 120, 90
        for _ in range(200):
            specs = []
            for _ in range(rng.randint(1, 9)):
                w, h = rng.randint(5, 60), rng.randint(5, 50)
                specs.append(((w, h, rng.randint(0, W - w), rng.randint(0, H - h)), rng.random() < 0.5))
            covered, count = self.pieces(specs)
            def inside(un, x, y):
                return any(u == un and px < x < px + w and py < y < py + h for (w, h, px, py), u in specs)
            want = {(x, y) for y in range(H) for x in range(W) if inside(True, x + .5, y + .5) and not inside(False, x + .5, y + .5)}
            self.assertEqual(covered, want)
            self.assertEqual(count, sum(1 for _, un in specs if un))

    def test_all_explored_hides_nothing(self):
        covered, count = self.pieces([((40, 30, 0, 0), False), ((20, 20, 10, 10), False)])
        self.assertEqual((covered, count), (set(), 0))

    def test_worked_out_again_once_explored(self):
        self.pieces([((40, 30, 0, 0), True)])
        self.lua.execute('pieces[1]["40:30:0:0"].unexplored = false')
        rects, count = self.lua.eval("Shade.Hide.Rects")(1)
        self.assertEqual(count, 0)
        self.assertIsNone(rects)


class PlaceTests(unittest.TestCase):
    """Data/GapPlaces.lua as the game loads it, with Stitch.lua's Shade.Under, Shade.Found and
    Shade.Places (its covers stand-ins that remember being shown)"""

    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            W, H, NONE, root = 1002, 668, {}, {}
            pieces, cullBox = {}, nil
            places = {}                                  -- zoneID -> its placement (Place's left, top, sx, sy)
            function Place(zoneID) return places[zoneID] end
            Shade = { Hide = { mode = false } }
            whole = {}                                   -- zoneID -> true: not found at all (Shade.Unexplored "all")
            function Shade.Unexplored(zoneID) return whole[zoneID] and "all" or "some" end
            function strsplit(sep, s)
                local out = {}
                for part in (s .. sep):gmatch("(.-)" .. sep) do out[#out + 1] = part end
                return unpack(out)
            end
            ns = {}
        """)
        data =(ADDON / "Data" / "Forever" / "GapPlaces.lua").read_text(encoding="utf-8")
        self.lua.eval("function(src) local fn = assert(loadstring(src)); fn('OpenMap', ns) end")(data)
        for name in ("Shade.Under", "Shade.Found", "Shade.Places.Build", "Shade.Places.Refresh",
                     "Shade.Places.Show", "Shade.Places.At"):
            src = chunk(name)
            if name == "Shade.Places.Build":
                src = "Shade.Places = { list = false }\n" + src
            self.lua.execute(src)
        self.lua.execute("""
            function Shade.Places.Frame(e, how)          -- (a frame that remembers being shown)
                local f = { how = how, shown = false }
                function f.IsShown(self) return self.shown end
                function f.SetShown(self, v) self.shown = v and true or false end
                return f
            end
        """)
        self.places = list(self.lua.eval("ns.MapGapPlaces").values())

    def zone_under(self, place, unexplored, also=None):
        """a zone whose one piece's rectangle holds the place's middle (and `also`: one that doesn't)"""
        mid = place[4]
        self.lua.execute("places[1] = { left = 0, top = 0, sx = 1, sy = 1 } pieces[1] = {}")
        x, y = int(mid[1] * 1002), int(mid[2] * 668)
        self.lua.execute('pieces[1]["40:40:%d:%d"] = { unexplored = %s }' % (x - 20, y - 20, "true" if unexplored else "false"))
        if also is not None:
            self.lua.execute('pieces[1]["10:10:%d:%d"] = { unexplored = %s }' % (x + 30, y + 30, "true" if also else "false"))
        self.lua.execute("Shade.Places.list = false")

    def show(self, mode):
        self.lua.execute('Shade.Hide.mode = %s Shade.Places.Show()' % ("false" if not mode else '"%s"' % mode))
        e = self.lua.eval("Shade.Places.list[1]")
        return (bool(e.hide and e.hide.shown), bool(e.dim and e.dim.shown))

    def middle_hidden(self, place):
        mid = place[4]
        return bool(self.lua.eval("Shade.Places.At")(mid[1], mid[2]))

    def test_the_data(self):
        self.assertTrue(self.places, "Data/GapPlaces.lua lists a place")
        notice = (ADDON / "Media" / "Textures" / "Forever" / "NOTICE.md").read_text(encoding="utf-8")
        self.assertIn("MapGapPlace/", notice)
        for p in self.places:
            area, box, mid, cells = p[1], list(p[3].values()), list(p[4].values()), p[5]
            self.assertTrue(0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1, box)
            self.assertTrue(box[0] < mid[0] < box[2] and box[1] < mid[1] < box[3], (box, mid))
            self.assertRegex(cells, r"^[0-9a-f]{256}$")
            # its mask: a plain 32-bit TGA (no RLE), a power of two a side
            tga = (ADDON / "Media" / "Textures" / "Forever" / "MapGapPlace" / ("%d.tga" % area)).read_bytes()
            w, h = int.from_bytes(tga[12:14], "little"), int.from_bytes(tga[14:16], "little")
            self.assertEqual((tga[2], tga[16]), (2, 32), "uncompressed 32-bit")
            self.assertTrue(w & (w - 1) == 0 and h & (h - 1) == 0, (w, h))

    def test_hidden_until_a_piece_over_it_is_explored(self):
        for p in self.places:
            self.zone_under(p, unexplored=True, also=False)  # (an explored piece elsewhere doesn't find it)
            self.assertEqual(self.show("hide"), (True, False))
            self.assertTrue(self.middle_hidden(p))
            self.assertEqual(self.show("dim"), (False, True))
            self.assertEqual(self.show(False), (False, False))
            self.lua.execute('pieces[1]["40:40:%d:%d"].unexplored = false Shade.Places.Refresh()'
                             % (int(p[4][1] * 1002) - 20, int(p[4][2] * 668) - 20))
            self.assertEqual(self.show("hide"), (False, False))
            self.assertFalse(self.middle_hidden(p))
            self.assertEqual(self.show("dim"), (False, False))

    def test_no_pieces_under_it_is_found(self):
        for p in self.places:
            self.lua.execute("pieces = {} Shade.Places.list = false")
            self.assertEqual(self.show("hide"), (False, False))
            self.assertFalse(self.middle_hidden(p))

    def test_darkened_with_its_zone_when_that_isnt_found_at_all(self):
        for p in self.places:
            self.zone_under(p, unexplored=True)
            self.lua.execute("whole[1] = true")
            self.assertEqual(self.show("dim"), (False, False))   # (its zone's shade has it)
            self.assertEqual(self.show("hide"), (True, False))
            self.lua.execute("whole[1] = nil")

    def test_off_the_view(self):
        for p in self.places:
            self.zone_under(p, unexplored=True)
            box = list(p[3].values())
            self.lua.execute("cullBox = { %f, %f, %f, %f }" % (box[2] + 0.01, box[3] + 0.01, box[2] + 0.1, box[3] + 0.1))
            self.assertEqual(self.show("hide"), (False, False))
            self.lua.execute("cullBox = nil")

    def test_cells_against_the_box(self):
        for p in self.places:
            self.zone_under(p, unexplored=True)
            self.show("hide")
            box, cells = list(p[3].values()), p[5]
            At = self.lua.eval("Shade.Places.At")
            for j in range(16):
                for i in range(16):
                    u = box[0] + (i + 0.5) / 16 * (box[2] - box[0])
                    v = box[1] + (j + 0.5) / 16 * (box[3] - box[1])
                    self.assertEqual(bool(At(u, v)), int(cells[j * 16 + i], 16) >= 8, (i, j))
            self.assertFalse(At(box[0] - 0.01, box[1]))
            self.assertFalse(At(box[2] + 0.01, box[3]))


class FoundTests(unittest.TestCase):
    """Only places you've found (Stitch.lua's places.Found): an entrance in a city is found with the city,
    whose own map has no pieces to explore (Ragefire Chasm in Orgrimmar, #113); one in a zone, when the
    zone's land there is explored"""

    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            places, S = {}, {}
            cities = { { mapID = 85, piece = { unexplored = true } } }
            rects = { [85] = { 0.10, 0.20, 0.30, 0.40 }, [1411] = { 0.0, 1.0, 0.0, 1.0 } }
            S.Rect = function(id) local r = rects[id] if r then return r[1], r[2], r[3], r[4] end end
            S.ChainAt = function() return { 947, 12, 1411 } end
            explored = false
            CreateVector2D = function(x, y) return { x = x, y = y } end
            C_MapExplorationInfo = { GetExploredAreaIDsAtPosition = function() return explored and { 1 } or {} end }
        """)
        self.lua.execute(chunk("places.Found"))
        self.found = self.lua.eval("function(u, v) return places.Found(u, v) end")

    def test_in_a_city_found_with_the_city(self):
        self.assertFalse(self.found(0.15, 0.35), "the city not found yet")
        self.lua.execute("cities[1].piece.unexplored = false")
        self.assertTrue(self.found(0.15, 0.35), "found with the city, whatever its own map's pieces say")

    def test_in_a_zone_by_its_explored_land(self):
        self.assertFalse(self.found(0.6, 0.6))
        self.lua.execute("explored = true")
        self.assertTrue(self.found(0.6, 0.6))


class ServiceDiscoveryTests(unittest.TestCase):
    def session(self, client="Forever"):
        lua = LuaRuntime(unpack_returned_tuples=True)
        stub = ADDON.parent / "tools" / "offline-test" / "stub.lua"
        lua.execute(stub.read_text(encoding="utf-8"))
        ns = lua.table(Client=client)
        lua.execute((ADDON / "Core.lua").read_text(encoding="utf-8"), "OpenMap", ns)
        lua.execute("""
            local ns = ...
            local mod = ns:NewModule("worldmap")
            ns.MapStitch = {}
            local S = ns.MapStitch
            sets, discovered, queries = {}, {}, 0
            function S.IsBuilt() return true end
            local RECTS = { [1429] = { .1, .2, .3, .4 }, [1458] = { .12, .14, .32, .34 }, [1420] = { .1, .2, .3, .4 },
                [1455] = { .5, .52, .3, .32 }, [1426] = { .4, .6, .2, .4 } }
            function S.Rect(id) local r = RECTS[id] if r then return r[1], r[2], r[3], r[4] end end
            C_Map = C_Map or {}
            -- (Ironforge under Eastern Kingdoms, as the game's tables have every capital: under its continent)
            local INFO = { [1458] = { parentMapID = 1420, mapType = 3 }, [1455] = { parentMapID = 1415, mapType = 3 },
                [1420] = { parentMapID = 1415, mapType = 3 }, [1426] = { parentMapID = 1415, mapType = 3 },
                [1429] = { parentMapID = 1415, mapType = 3 }, [1415] = { parentMapID = 947, mapType = 2 } }
            function C_Map.GetMapInfo(id) return INFO[id] end
            function C_Map.GetMapChildrenInfo(id, kind)
                local out = {}
                for _, m in ipairs({ 1420, 1426, 1429, 1455, 1458 }) do
                    if INFO[m].parentMapID == id and INFO[m].mapType == kind then out[#out + 1] = { mapID = m } end
                end
                return out
            end
            rawset(Enum, "UIMapType", { Continent = 2, Zone = 3 })
            cityExplored, cityAsked, ironforgeExplored, continentAsked = false, nil, false, 0
            function S.PinSet(key)
                sets[key] = sets[key] or { pins = {}, on = true }
                return sets[key]
            end
            function S.GetPinSet(key) return sets[key] end
            function S.ClearPinSet(set) set.pins = {} end
            function S.SetPinSetOn(set, on) set.on = not not on end
            function S.AddPin(set, u, v, look, data)
                local pin = CreateFrame("Frame")
                pin.data, pin.look = data, look
                set.pins[#set.pins + 1] = pin
                return pin
            end

            function CreateVector2D(x, y) return { x = x, y = y } end
            C_MapExplorationInfo = { GetExploredAreaIDsAtPosition = function(id, p)
                -- (the underground Undercity's map answers nil: its zone, Tirisfal Glades, at the same place)
                if id == 1458 then return nil end
                if id == 1420 then cityAsked = { p.x, p.y } return cityExplored and { 1497 } or {} end
                -- (Ironforge's map answers an empty list: its zone, Dun Morogh, at the same place)
                if id == 1455 then return {} end
                if id == 1426 then return ironforgeExplored and math.abs(p.x - .55) < 1e-9 and math.abs(p.y - .55) < 1e-9 and { 1537 } or {} end
                if id == 1415 then continentAsked = continentAsked + 1 return { 1 } end
                assert(id == 1429, "must query the spawn's own map")
                queries = queries + 1
                if p.x == .8 then return nil end
                -- A revealed point .015 away doesn't prove the spawn is explored.
                if p.x == .415 or discovered[p.x] then return { 87 } end
                return {}
            end }
            function UnitFactionGroup() return "Alliance" end
            local npc = {
                { name = "Vendor", npcFlags = 1, friendlyToFaction = "A", spawns = { [12] = { { 40, 50 } } } },
                { name = "Unknown inn", npcFlags = 2, friendlyToFaction = "A", spawns = { [12] = { { 80, 50 } } } },
                { name = "Rare", rank = 4, spawns = { [12] = { { 60, 50 } } } },
                { name = "Undercity banker", npcFlags = 8, friendlyToFaction = "A", spawns = { [1497] = { { 50, 50 } } } },
                { name = "Ironforge banker", npcFlags = 8, friendlyToFaction = "A", spawns = { [1537] = { { 50, 50 } } } },
                { name = "Alchemist", subName = "Expert Alchemist", npcFlags = 4, friendlyToFaction = "A", spawns = { [12] = { { 20, 50 } } } },
                -- (Korean subnames, as Questie translates them: an alchemy trainer, and one of no profession)
                { name = "Korean alchemist", subName = "연금술 전문가", npcFlags = 4, friendlyToFaction = "A", spawns = { [12] = { { 22, 50 } } } },
                { name = "Korean other", subName = "기타 숙련가", npcFlags = 4, friendlyToFaction = "A", spawns = { [12] = { { 24, 50 } } } },
            }
            provider = {
                db = { NPCPointers = npc, npcFlags = { VENDOR = 1, INNKEEPER = 2, TRAINER = 4, BANKER = 8 },
                    QueryNPCSingle = function(id, field) return npc[id][field] end,
                    QueryObjectSingle = function() return { [12] = { { 30, 50 } } } end },
                zones = { GetUiMapIdByAreaId = function(_, id) if id == 12 then return 1429 elseif id == 1497 then return 1458 elseif id == 1537 then return 1455 end end },
                mailboxes = function() return { 1 } end,
            }
            map = CreateFrame("Frame")
            map:Hide()
            function Start()
                ns:InitDB()
                mod.db.foundOnly = true
                mod.db.townsfolk.vendor, mod.db.townsfolk.innkeeper = true, true
                mod.db.townsfolk.mailbox, mod.db.townsfolk.rare = true, true
                mod:SetupTownsfolk(map)
                mod.SetTownsfolkProvider(provider)
                map:Show()
                RunTimers(0)
            end
            function Filtering(on)
                mod.db.foundOnly = on
                mod:RefreshTownsfolk()
            end
            function Shown(kind) return sets["tf_" .. kind].pins[1]:IsShown() end
            function Kinds() return mod.TOWNSFOLK end
            function Mod() return mod end
            -- Questie itself, not a provider: its database, zones and Townsfolk module (its trainer lists by skill)
            function StartQuestie(folk)
                QuestieLoader = { ImportModule = function(_, name)
                    if name == "QuestieDB" then return provider.db elseif name == "ZoneDB" then return provider.zones
                    elseif name == "Townsfolk" then return folk end
                end }
                ns:InitDB()
                mod.db.foundOnly = false
                mod:SetupTownsfolk(map)
                mod.SetTownsfolkProvider(nil)
                map:Show()
                RunTimers(0)
            end
        """, ns)
        lua.execute((ADDON / "Map" / "Townsfolk.lua").read_text(encoding="utf-8"), "OpenMap", ns)
        return lua

    def test_exact_spawn_and_filter_toggle(self):
        self.session().execute("""
            discovered[.3] = true
            Start()
            assert(Shown("mailbox") and Shown("rare"))
            assert(not Shown("vendor") and not Shown("innkeeper"))
            Filtering(false)
            assert(Shown("vendor") and Shown("innkeeper"))
            Filtering(true)
            assert(not Shown("vendor") and not Shown("innkeeper"))
            assert(#ERRORS == 0, ERRORS[1])
        """)

    def test_a_pin_the_declutter_put_aside_is_left_to_it(self):
        # (#690: one found is shown by Declutter's pass if there's room, not here; one hidden here as not found
        # is no longer the pass's to bring back)
        self.session().execute("""
            discovered[.4] = true
            Start()
            local vendor, inn = sets.tf_vendor.pins[1], sets.tf_innkeeper.pins[1]
            vendor:Hide() vendor.serviceFound, vendor.omClut = nil, true
            inn.omClut = true
            Filtering(false) Filtering(true)
            assert(not vendor:IsShown() and vendor.omClut, "found, but left for the pass")
            assert(not inn:IsShown() and not inn.omClut, "not found: hidden here, not the pass's")
            assert(#ERRORS == 0, ERRORS[1])
        """)

    def test_newly_discovered_services_wait_for_placement(self):
        self.session().execute("""
            Start()
            local checks, pin = 0, sets.tf_vendor.pins[1]
            OpenMap.MapStitch.Declutter = function() checks = checks + 1 end
            Mod().db.declutter = "hide"
            discovered[.4] = true
            FireEvent("MAP_EXPLORATION_UPDATED")
            RunTimers(0)
            assert(checks == 1 and pin.omClut and not Shown("vendor"))
            FireEvent("ZONE_CHANGED")
            RunTimers(0)
            assert(checks == 1, "no new discoveries")
            Filtering(false)
            assert(checks == 2 and sets.tf_innkeeper.pins[1].omClut and not Shown("innkeeper"))
            Filtering(true)
            assert(not sets.tf_innkeeper.pins[1].omClut)
            Mod().db.declutter = "off"
            Filtering(false)
            assert(Shown("innkeeper"))
            assert(#ERRORS == 0, ERRORS[1])
        """)

    def test_only_the_changed_kind_needs_a_visibility_update(self):
        self.session().execute("""
            Start()
            local S, calls = OpenMap.MapStitch, 0
            local toggle = S.SetPinSetOn
            function S.SetPinSetOn(set, on) calls = calls + 1 toggle(set, on) end
            Mod():RefreshTownsfolk()
            assert(calls == 0)
            Mod().db.townsfolk.vendor = false
            Mod():RefreshTownsfolk()
            assert(calls == 1 and not sets.tf_vendor.on)
            Mod().db.townsfolk.vendor = true
            Mod():RefreshTownsfolk()
            assert(calls == 2 and sets.tf_vendor.on)
        """)

    def test_exploration_updates_existing_pins_and_defers_while_closed(self):
        self.session().execute("""
            Start()
            local pin = sets.tf_vendor.pins[1]
            discovered[.4] = true
            FireEvent("MAP_EXPLORATION_UPDATED")
            FireEvent("ZONE_CHANGED")
            RunTimers(0)
            assert(Shown("vendor") and sets.tf_vendor.pins[1] == pin)

            map:Hide()
            local before = queries
            discovered[.3] = true
            FireEvent("ZONE_CHANGED_NEW_AREA")
            RunTimers(0)
            assert(queries == before and not Shown("mailbox"))
            map:Show()
            RunTimers(0)
            assert(Shown("mailbox") and Shown("vendor"))
            assert(#ERRORS == 0, ERRORS[1])
        """)

    def test_trainers_use_the_classic_trainer_icons(self):
        # v0.8.16's per-profession, class and pet art jarred on the map: each kind keeps its own filter but
        # shows the trainer icon v0.8.15 had for it (pet trainers were among the profession trainers then)
        self.session().execute(r"""
            local class
            for _, k in ipairs(Kinds()) do if k.key == "classTrainer" then class = k.look end end
            assert(class.texture == "Interface\\Minimap\\Tracking\\Class" and class.size == 16, "class")
            assert(class.fallback == "Interface\\GossipFrame\\TrainerGossipIcon" and not class.atlas and not class.coords, "class")
            local n = 0
            for _, k in ipairs(Kinds()) do
                if k.prof or k.key == "profTrainer" or k.key == "petTrainer" then
                    n = n + 1
                    assert(k.look.texture == "Interface\\Minimap\\Tracking\\Profession", k.key)
                    assert(k.look.fallback == "Interface\\GossipFrame\\TrainerGossipIcon", k.key)
                    assert(k.look.size == 14 and not k.look.atlas and not k.look.coords, k.key)
                end
            end
            assert(n == 14, n)
        """)

    def test_modern_trainer_icons_an_option_off_by_default(self):
        # (Tom: "an option to swap to modern icons, and by default it's the books")
        self.session().execute(r"""
            Start()
            local mod = Mod()
            assert(mod.db.modernTrainers == false, "off by default")
            mod.db.townsfolk.prof_alchemy = true
            mod:RefreshTownsfolk() RunTimers(0)
            local vendor = sets.tf_vendor.pins[1]
            local pin = sets.tf_prof_alchemy.pins[1]
            assert(pin and pin.look.texture == "Interface\\Minimap\\Tracking\\Profession", "the classic book")
            mod.db.modernTrainers = true
            mod:RefreshTownsfolk() RunTimers(0)
            pin = sets.tf_prof_alchemy.pins[1]
            assert(#sets.tf_prof_alchemy.pins == 1, "made again, not added to")
            local alchemy
            for _, k in ipairs(Kinds()) do if k.key == "prof_alchemy" then alchemy = k.modern end end
            assert(pin.look == alchemy and alchemy.size == 20 and alchemy.texture ~= "Interface\\Minimap\\Tracking\\Profession", "alchemy's own icon")
            for _, k in ipairs(Kinds()) do
                local trainer = k.prof or k.key == "petTrainer" or k.key == "classTrainer"
                assert((k.modern ~= nil) == (trainer and true or false), k.key)
                assert(mod.TownsfolkLook(k) == (k.modern or k.look), k.key)
            end
            mod.db.modernTrainers = false
            mod:RefreshTownsfolk() RunTimers(0)
            assert(sets.tf_prof_alchemy.pins[1].look.texture == "Interface\\Minimap\\Tracking\\Profession", "back")
            assert(sets.tf_vendor.pins[1] == vendor, "the other townsfolk left as they were")
            assert(#ERRORS == 0, ERRORS[1])
        """)

    def test_profession_trainers_by_questies_lists_in_any_language(self):
        # (koKR: Questie's subnames are Korean, and every profession trainer was an "other" one, #661)
        self.session().execute(r"""
            StartQuestie({ townsfolk = {}, professionTrainers = { [171] = { 7 }, [164] = {} } })
            local mod = Mod()
            mod.db.townsfolk.prof_alchemy, mod.db.townsfolk.profTrainer = true, true
            mod:RefreshTownsfolk() RunTimers(0)
            local names = {}
            for _, key in ipairs({ "prof_alchemy", "profTrainer" }) do
                names[key] = {}
                for _, pin in ipairs(sets["tf_" .. key].pins) do names[key][pin.data.name] = true end
            end
            assert(names.prof_alchemy["Korean alchemist"] and names.prof_alchemy["Alchemist"], "listed by Questie, and by English words")
            assert(not names.profTrainer["Korean alchemist"], "not an other trainer")
            assert(names.profTrainer["Korean other"], "a trainer of no profession stays an other one")
            assert(#ERRORS == 0, ERRORS[1])
        """)

    def test_profession_trainers_by_the_professions_names_in_the_clients_language(self):
        # (no lists from Questie, a provider's database: the profession's name as the game gives it, after the
        # English words. From mMobiusStrip's #674)
        self.session().execute(r"""
            C_TradeSkillUI = { GetTradeSkillDisplayName = function(skill) return ({ [171] = "연금술", [164] = "대장기술" })[skill] end }
            Start()
            local mod = Mod()
            mod.db.townsfolk.prof_alchemy, mod.db.townsfolk.profTrainer = true, true
            mod:RefreshTownsfolk() RunTimers(0)
            local names = {}
            for _, key in ipairs({ "prof_alchemy", "profTrainer" }) do
                names[key] = {}
                for _, pin in ipairs(sets["tf_" .. key].pins) do names[key][pin.data.name] = true end
            end
            assert(names.prof_alchemy["Korean alchemist"] and names.prof_alchemy["Alchemist"], "by the game's name, and by English words")
            assert(names.profTrainer["Korean other"] and not names.profTrainer["Korean alchemist"])
            assert(not names.profTrainer["Vendor"], "a vendor isn't a trainer")
            assert(#ERRORS == 0, ERRORS[1])
        """)

    def test_a_city_with_no_exploration_of_its_own_asks_its_zone(self):
        # (Undercity: the game answers nil at every point of its map, and its trainers all stayed hidden)
        self.session().execute("""
            Start()
            Mod().db.townsfolk.banker = true
            Mod():RefreshTownsfolk() RunTimers(0)
            local pin
            for _, p in ipairs(sets.tf_banker.pins) do if p.serviceMap == 1458 then pin = p end end
            assert(pin and not pin:IsShown(), "the Ruins of Lordaeron over it not explored yet")
            assert(math.abs(cityAsked[1] - .3) < 1e-9 and math.abs(cityAsked[2] - .3) < 1e-9, "asked at the same place on its zone")
            cityExplored = true
            FireEvent("MAP_EXPLORATION_UPDATED")
            RunTimers(0)
            assert(pin:IsShown(), "found with its zone")
            assert(#ERRORS == 0, ERRORS[1])
        """)

    def test_a_city_answering_nothing_explored_asks_its_zone_and_a_zone_not_its_continent(self):
        # (Ironforge: the class trainer a player trains with stayed hidden, #655; Orgrimmar's, #682. The game's
        # tables put the capitals under their continent: its zones there are asked, Dun Morogh. A zone's own
        # unexplored spot isn't asked of Eastern Kingdoms, which has every zone the character has been to)
        self.session().execute("""
            Start()
            Mod().db.townsfolk.banker = true
            Mod():RefreshTownsfolk() RunTimers(0)
            local pin
            for _, p in ipairs(sets.tf_banker.pins) do if p.serviceMap == 1455 then pin = p end end
            assert(pin and not pin:IsShown(), "Ironforge not found yet")
            ironforgeExplored = true
            FireEvent("MAP_EXPLORATION_UPDATED")
            RunTimers(0)
            assert(pin:IsShown(), "found with Dun Morogh, at the same place")
            assert(not Shown("vendor") and continentAsked == 0, "a zone's unexplored spot stays unexplored")
            assert(#ERRORS == 0, ERRORS[1])
        """)

    def test_discovery_comes_from_the_current_character_and_is_forever_only(self):
        self.session().execute('discovered[.4] = true Start() assert(Shown("vendor"))')
        self.session().execute('Start() assert(not Shown("vendor"))')
        self.session("Retail").execute('Start() assert(Shown("vendor") and queries == 0)')


class AchievedTests(unittest.TestCase):
    """A piece the game doesn't list as explored is when this character has its place in the zone's Explore
    achievement (S.Achieved, Data/Forever/Reveal.lua's MapRevealCriteria): WoW Forever's newer art left
    Splintertree Post off Ashenvale's Night Run piece, so exploring it left the piece dark (#627 #629 #635)."""
    NIGHT_RUN = "256:256:597:258"           # Ashenvale's (art 2167), once Night Run and Splintertree Post

    def session(self):
        lua = LuaRuntime(unpack_returned_tuples=True)
        ns = lua.table()
        reveal = ADDON / "Data" / "Forever" / "Reveal.lua"
        lua.execute(reveal.read_text(encoding="utf-8"), "OpenMap", ns)
        lua.execute("""
            NS = ...
            ns = NS
            function strsplit(sep, s) local t = {} for p in s:gmatch("[^" .. sep .. "]+") do t[#t + 1] = p end return unpack(t) end
            S, pieces, explored, earned, crit, asked = {}, {}, {}, {}, {}, 0
            C_Map = { GetMapArtID = function(id) return id == 1440 and 2167 or nil end }
            C_MapExplorationInfo = { GetExploredMapTextures = function(id) return explored[id] or {} end }
            function GetAchievementInfo(id)
                asked = asked + 1
                local e = earned[id]
                return id, "Explore", 10, e ~= nil, 1, 1, 1, "", 0, 0, "", false, e == "mine"
            end
            function GetAchievementCriteriaInfoByID(ach, id) return "place", 43, crit[id] == true end
            cities = { Refresh = function() return false end }
            Shade = { Places = { Refresh = function() end } }
            lastGrade = nil
            S.exploredHooks = {}
            function S.RefreshFound() end
        """, ns)
        lua.execute(chunk("S.Achieved"))
        lua.execute(chunk("S.RefreshExplored"))
        return lua

    def test_the_data(self):
        lua = self.session()
        # (Night Run's piece is the achievement's Splintertree Post place; Fallen Sky Lake's, the Shining Strand's
        # and Lordamere Internment Camp's their own)
        self.assertEqual(list(lua.eval('NS.MapRevealCriteria[2167]["%s"]' % self.NIGHT_RUN).values()), [845, 1336])
        self.assertEqual(list(lua.eval('NS.MapRevealCriteria[2167]["256:242:547:426"]').values()), [845, 1335])
        self.assertEqual(list(lua.eval('NS.MapRevealCriteria[2158]["256:256:459:13"]').values()), [769, 1054])
        self.assertEqual(list(lua.eval('NS.MapRevealCriteria[2133]["454:221:0:447"]').values()), [760, 955])
        # (every one a piece the map draws)
        self.assertTrue(lua.eval('''(function()
            for art, list in pairs(NS.MapRevealCriteria) do
                for key in pairs(list) do if not (NS.MapReveal[art] and NS.MapReveal[art][key]) then return false end end
            end
            return true end)()'''))

    def test_the_achievements_place_explores_the_piece(self):
        lua = self.session()
        lua.execute('pieces[1440] = { ["%s"] = { key = "%s", unexplored = true } }' % (self.NIGHT_RUN, self.NIGHT_RUN))
        lua.execute('S.RefreshExplored()')
        self.assertTrue(lua.eval('pieces[1440]["%s"].unexplored' % self.NIGHT_RUN))
        lua.execute('crit[1336] = true  S.RefreshExplored()')          # (Splintertree Post explored)
        self.assertFalse(lua.eval('pieces[1440]["%s"].unexplored' % self.NIGHT_RUN))
        lua.execute('crit[1336] = nil  S.RefreshExplored()')
        self.assertTrue(lua.eval('pieces[1440]["%s"].unexplored' % self.NIGHT_RUN))
        # (the game's own list still counts, as before)
        lua.execute('explored[1440] = { { textureWidth = 256, textureHeight = 256, offsetX = 597, offsetY = 258 } }  S.RefreshExplored()')
        self.assertFalse(lua.eval('pieces[1440]["%s"].unexplored' % self.NIGHT_RUN))

    def test_earned_by_this_character_or_another(self):
        lua = self.session()
        lua.execute('pieces[1440] = { ["%s"] = { key = "%s", unexplored = true } }' % (self.NIGHT_RUN, self.NIGHT_RUN))
        lua.execute('earned[845] = "mine"  S.RefreshExplored()')
        self.assertFalse(lua.eval('pieces[1440]["%s"].unexplored' % self.NIGHT_RUN))
        # (another character's: the account's achievement, its criteria all done, says nothing of this map)
        lua.execute('earned[845], crit[1336] = "other", true  S.RefreshExplored()')
        self.assertTrue(lua.eval('pieces[1440]["%s"].unexplored' % self.NIGHT_RUN))

    def test_each_achievement_asked_once_a_pass_and_none_elsewhere(self):
        lua = self.session()
        lua.execute('''pieces[1440] = {}
            for key in pairs(NS.MapRevealCriteria[2167]) do pieces[1440][key] = { key = key, unexplored = true } end
            pieces[947] = { ["1:1:0:0"] = { key = "1:1:0:0", unexplored = true } }
            S.RefreshExplored()''')
        self.assertEqual(lua.eval('asked'), 1)
        self.assertTrue(lua.eval('pieces[947]["1:1:0:0"].unexplored'))
        lua.execute('GetAchievementInfo = function() error("no achievements here") end  pieces[1440]["%s"].unexplored = true  S.RefreshExplored()' % self.NIGHT_RUN)
        self.assertTrue(lua.eval('pieces[1440]["%s"].unexplored' % self.NIGHT_RUN))


class DimTilesTests(unittest.TestCase):
    """Darkened up close (Stitch.lua's Shade.Hide.Tiles): the shade drawn through each unexplored piece's
    own art (its alpha the shade's shape, soft-edged as at normal zoom: in rectangles it was hard-edged,
    #101, #129), only the unexplored pieces', each tile where Shade.Pieces draws it, its whole file the mask"""

    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            Shade = { Hide = {} }
            function Pow2(n) local p = 1 while p < n do p = p * 2 end return p end
            list = {
                { files = { 11, 12, 13, 14 }, x = 10, y = 20, w = 300, h = 200, piece = { unexplored = true } },
                { files = { 21 }, x = 400, y = 50, w = 100, h = 100, piece = { unexplored = false } },
            }
            function ForEachPiece(mapID, fn)
                for _, e in ipairs(list) do fn(e.files, e.x, e.y, e.w, e.h, 0, e.piece) end
            end
        """)
        self.lua.execute(chunk("Shade.Hide.Tiles"))
        self.tiles = self.lua.eval("""function()
            local p = { left = 1000, top = 2000, sx = 2, sy = 3, layer = { tileWidth = 256, tileHeight = 256 } }
            return Shade.Hide.Tiles(1421, p)
        end""")()

    def test_only_the_unexplored_pieces_tiles(self):
        files = sorted(t.file for t in self.tiles.values())
        self.assertEqual(files, [11, 12])        # (300 x 200: two tiles across, one down; 21 explored)

    def test_placed_as_the_pieces_copies_are(self):
        t = {t.file: t for t in self.tiles.values()}
        self.assertEqual((t[11].x, t[11].y, t[11].w, t[11].h), (1000 + 10 * 2, 2000 + 20 * 3, 256 * 2, 200 * 3))
        self.assertEqual((t[12].x, t[12].w), (1000 + (10 + 256) * 2, 44 * 2))
        # (its mask the whole file: the next power of two at the edge, not the part shown)
        self.assertEqual((t[12].fw, t[12].fh), (64 * 2, 256 * 3))
        self.assertEqual((t[11].fw, t[11].fh), (256 * 2, 256 * 3))


class HideShapesTests(unittest.TestCase):
    """Hidden up close (Stitch.lua's Shade.Hide.BuildIn, "hide"): the zone's blank art only through each
    unexplored piece's own shape, inside the hidden rectangles. A rectangle alone also covered the land
    around the shape, painted by the zone's art and shown zoomed out, so up close it got the painted map
    over the minimap's detail as if unexplored (#166, #156, #163, #247, #279, #370)"""

    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            Shade = { Hide = { mode = "hide" } }
            S = { FadeIn = function() end }
            NONE = {}
            gradeNow = { 0, 0 }
            ns = {}
            function Pow2(n) local p = 1 while p < n do p = p * 2 end return p end
            list = {
                { files = { 11, 12 }, x = 10, y = 20, w = 300, h = 200, piece = { unexplored = true } },
                { files = { 21 }, x = 600, y = 50, w = 100, h = 100, piece = { unexplored = false } },
            }
            function ForEachPiece(mapID, fn)
                for _, e in ipairs(list) do fn(e.files, e.x, e.y, e.w, e.h, 0, e.piece) end
            end
            function ZoneMask() return nil end
            W, H = 1024, 1024
            recs = { on = true }
            function PlaceRecord(rec) rec[1].anchored = true end
            function Record(r, x, y, w, h)
                r.at = { x, y, w, h }
                r.omRec = { r, x, y, w, h }
                function r:ClearAllPoints() self.anchored = false end
                recs[#recs + 1] = r.omRec
                PlaceRecord(r.omRec)
            end
            function Feather()
                local mask = { feather = true }
                Record(mask, 0, 0, W, H)
                return mask
            end
            made = {}
            frame = {}
            function frame:CreateMaskTexture()
                local m = { mask = true }
                function m:SetTexture(file) self.file = file end
                return m
            end
            function frame:CreateTexture()
                local t = { masks = {}, shown = true }
                function t:SetShown(on) self.shown = on end
                function t:SetTexture(file) self.file = file end
                function t:SetTexCoord(...) self.coord = { ... } end
                function t:AddMaskTexture(m) self.masks[#self.masks + 1] = m end
                function t:SetDesaturation() end
                function t:SetVertexColor() end
                made[#made + 1] = t
                return t
            end
        """)
        self.lua.execute(chunk("Shade.Hide.Shapes"))
        self.lua.execute(chunk("Shade.Hide.BuildIn"))
        self.lua.execute(chunk("Shade.Hide.Cull"))
        # (the zone's art in 256 px tiles, 4 across; hidden: one rectangle reaching well past the piece)
        self.lua.execute("""
            p = { left = 0, top = 0, sx = 1, sy = 1, layer = { tileWidth = 256, tileHeight = 256, layerWidth = 1024 } }
            files = { 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12 }
            Shade.Hide.BuildIn(frame, p, files, 1433, { { 0, 0, 512, 400 } }, 1, "hide")
        """)

    def made(self):
        return list(self.lua.eval("made").values())

    def test_only_inside_the_unexplored_pieces(self):
        # (the piece is 10..310 x 20..220: nothing drawn outside it, though the rectangle is 0..512 x 0..400)
        self.assertGreater(len(self.made()), 0)
        for t in self.made():
            x, y, w, h = t.at[1], t.at[2], t.at[3], t.at[4]
            self.assertTrue(x >= 10 and y >= 20 and x + w <= 310 and y + h <= 220, (x, y, w, h))

    def test_each_through_its_pieces_shape(self):
        for t in self.made():
            files = [m.file for m in t.masks.values() if m.file]
            self.assertEqual(len(files), 1)
            self.assertIn(files[0], (11, 12))

    def test_covers_the_whole_piece(self):
        self.assertEqual(sum(t.at[3] * t.at[4] for t in self.made()), 300 * 200)

    def test_only_nearby_fragments_and_their_masks_stay_anchored(self):
        left, sliver, right = sorted(self.made(), key=lambda tile: tile.at[1])
        self.lua.execute("cullBox = { 0, 0, 0.2, 0.5 }; Shade.Hide.Cull(recs, true)")
        self.assertTrue(left.shown and left.anchored and left.masks[2].anchored)
        self.assertFalse(sliver.shown or sliver.anchored)
        self.assertTrue(sliver.masks[2].anchored)
        self.assertFalse(right.shown or right.anchored or right.masks[2].anchored)
        self.lua.execute("cullBox = { 0.26, 0, 0.4, 0.5 }; Shade.Hide.Cull(recs, true)")
        self.assertFalse(left.shown or left.anchored or left.masks[2].anchored)
        self.assertTrue(right.shown and right.anchored and right.masks[2].anchored)
        self.assertTrue(right.masks[1].anchored)
        self.lua.execute("Shade.Hide.Cull(recs, false)")
        self.assertFalse(right.shown or right.anchored or right.masks[2].anchored or right.masks[1].anchored)



def tga_alpha(path):
    """a baked mask's alpha (a plain 32-bit TGA, bottom row first) as rows, top first, 0..1"""
    b = path.read_bytes()
    w, h = int.from_bytes(b[12:14], "little"), int.from_bytes(b[14:16], "little")
    assert (b[2], b[16]) == (2, 32), path
    px = b[18 + b[0]:]
    rows = [[px[(y * w + x) * 4 + 3] / 255 for x in range(w)] for y in range(h)]
    return rows if b[17] & 0x20 else rows[::-1]


class YieldedLandTests(unittest.TestCase):
    """WoW Forever's map of Riverglades paints its neighbours' edges, lettered with their names, and its
    territory (MapTerritory, where its unexplored pieces' hiding reaches up close, Stitch.lua's Shade.Hide)
    took them in, so it covered Redridge's explored land with Riverglades' blank art (#678): render.py's
    YIELD_LAND leaves that land to its own zone"""

    # the zones' rectangles on Azeroth's map (the game's UiMapAssignment, WoW Forever 1.60.1)
    RECTS = {
        2548: (0.771847, 0.880376, 0.549137, 0.657656),   # Riverglades
        1433: (0.767138, 0.815715, 0.619898, 0.668494),   # Redridge Mountains
        1428: (0.735484, 0.80103, 0.568086, 0.633603),    # Burning Steppes
        1418: (0.776043, 0.831706, 0.529769, 0.585427),   # Badlands
    }

    def territory(self, m):
        return tga_alpha(ADDON / "Media" / "Textures" / "Forever" / "MapTerritory" / ("%d.tga" % m))

    def test_riverglades_territory_stays_off_its_neighbours_land(self):
        rg, (l, r, t, b) = self.territory(2548), self.RECTS[2548]
        for m in (1433, 1428, 1418):
            other, (nl, nr, nt, nb) = self.territory(m), self.RECTS[m]
            theirs = both = 0
            for j in range(64):
                for i in range(64):
                    u, v = nl + (i + .5) / 64 * (nr - nl), nt + (j + .5) / 64 * (nb - nt)
                    if other[int(j / 64 * len(other))][int(i / 64 * len(other[0]))] <= 0.9: continue
                    theirs += 1
                    if l <= u < r and t <= v < b and rg[int((v - t) / (b - t) * len(rg))][int((u - l) / (r - l) * len(rg[0]))] > 0.9:
                        both += 1
            self.assertGreater(theirs, 500, m)
            self.assertLess(both / theirs, 0.02, m)     # (it was two fifths of Redridge's)

if __name__ == "__main__":
    unittest.main()
