"""Keep-warm in Lua 5.1: the files an opening round a zone reads first (Stitch.lua's S.WarmFiles: the
zone's own art, then the baked tiles half a zone past each side, nearest first, without repeats, at the
most `most`; a cave's map is its zone's),
and the files held as the map closes (Extras.lua's WarmCollect: shown textures, a texture still fading
in at alpha 0 among them): python -P tools/offline-test/warm.py."""
from pathlib import Path
import re
import unittest

from lupa.lua51 import LuaRuntime


ADDON = Path(__file__).resolve().parents[2] / "OpenMap"
STITCH = ADDON / "Map" / "Stitch.lua"
EXTRAS = ADDON / "Map" / "Extras.lua"


def chunk(path, pattern, name):
    """a function's source alone (the files need the whole map to load)"""
    m = re.search(pattern, path.read_text(encoding="utf-8"), re.S)
    assert m, name + " in " + path.name
    return m.group(0)


class WarmFilesTests(unittest.TestCase):
    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        # a world of 10 x 10 baked tiles (each 0.1 of the world a side) and one zone in the middle
        self.lua.execute("""
            NONE = {}
            S = { built = true }
            rects = { [1] = { 0.4, 0.6, 0.4, 0.6 } }
            function S.Rect(mapID) local r = rects[mapID] if r then return r[1], r[2], r[3], r[4] end end
            Baked = { frame = {}, use = true, path = "Tiles\\\\", tiles = {} }
            for i = 0, 9 do
                for j = 0, 9 do
                    Baked.tiles[#Baked.tiles + 1] = { name = i .. "_" .. j,
                        u0 = i / 10, v0 = j / 10, u1 = (i + 1) / 10, v1 = (j + 1) / 10 }
                end
            end
            local function Tex(file, lazy)
                return { omFile = lazy and file or nil, GetTexture = function() return (not lazy) and file or nil end }
            end
            -- map 5: a cave in zone 1; map 6: a map of its own (no parent)
            local parents = { [5] = 1 }
            C_Map = { GetMapInfo = function(id) return { parentMapID = parents[id] or 0 } end }
            zoneTex = { [1] = { { Tex("Zone\\\\a", true) }, { Tex("Zone\\\\b", false) }, { Tex("Zone\\\\a", false) } } }
        """)
        self.lua.execute(chunk(STITCH, r"\nfunction S\.WarmFiles\(mapID, most\)\n.*?\nend\n", "S.WarmFiles"))

    def files(self, mapID=1, most=400):
        t = self.lua.eval("S.WarmFiles")(mapID, most)
        return [t[i] for i in range(1, len(t) + 1)]

    def test_the_zone_then_baked_tiles_half_a_zone_round_it_nearest_first(self):
        files = self.files()
        self.assertEqual(files[:2], ["Zone\\a", "Zone\\b"])   # (lazy or set, once each)
        # the zone is 0.4..0.6: half a zone past each side is 0.3..0.7, tiles 3..6 each way
        want = {"Tiles\\%d_%d" % (i, j) for i in range(3, 7) for j in range(3, 7)}
        self.assertEqual(set(files[2:]), want)
        self.assertEqual(len(files), 2 + len(want))
        # the four round the zone's centre first, the corners of the box last
        self.assertEqual(set(files[2:6]), {"Tiles\\4_4", "Tiles\\4_5", "Tiles\\5_4", "Tiles\\5_5"})
        self.assertEqual(set(files[-4:]), {"Tiles\\3_3", "Tiles\\3_6", "Tiles\\6_3", "Tiles\\6_6"})

    def test_a_cave_warms_its_zone(self):
        self.assertEqual(self.files(mapID=5), self.files(mapID=1))

    def test_the_zone_first_when_the_box_is_bigger_than_most(self):
        self.assertEqual(self.files(most=3)[:2], ["Zone\\a", "Zone\\b"])

    def test_at_the_most(self):
        self.assertEqual(len(self.files(most=5)), 5)

    def test_missing_tiles_left_out(self):
        self.lua.execute("for _, t in ipairs(Baked.tiles) do if t.name == '4_4' then t.missing = true end end")
        self.assertNotIn("Tiles\\4_4", self.files())

    def test_baked_tiles_not_drawn_none_of_them(self):
        self.lua.execute("Baked.use = false")
        self.assertEqual(self.files(), ["Zone\\a", "Zone\\b"])

    def test_a_tile_a_language_shares_with_english_from_its_folder(self):
        self.lua.execute("for _, t in ipairs(Baked.tiles) do if t.name == '4_4' then t.dir = 'English/' end end")
        files = self.files()
        self.assertIn("English/4_4", files)
        self.assertNotIn("Tiles\\4_4", files)
        self.assertIn("Tiles\\4_5", files)

    def test_nothing_before_the_build_or_without_a_rectangle(self):
        self.assertEqual(self.files(mapID=2), [])
        self.assertEqual(self.files(mapID=6), [])
        self.assertEqual(self.files(mapID=None), [])
        self.lua.execute("S.built = false")
        self.assertEqual(self.files(), [])


class WarmReleaseTimerTests(unittest.TestCase):
    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            pending, visible = {}, true
            map = { IsShown = function() return visible end }
            local function Frame()
                return { shown = false,
                    Show = function(self) self.shown = true end,
                    Hide = function(self) self.shown = false end }
            end
            warmRelease, warmFrame = Frame(), Frame()
            warmN, warmTex = 0, {}
            Around = { feed = Frame(), tex = {}, n = 0 }
            mod = { db = { keepWarm = true }, WarmAround = function() end }
            ns = { Print = function() end }
            C_Timer = { After = function(delay, cb)
                assert(delay == 1) pending[#pending + 1] = cb
            end }
        """)
        source = chunk(EXTRAS, r"\nlocal function Warm(?:LetGo|Stop)\(\).*?\nfunction mod:ToggleWarm\(\).*?\nend\n",
                       "WarmLetGo, WarmStop and ToggleWarm")
        self.lua.execute(source.replace("local function WarmLetGo", "function WarmLetGo", 1)
                         .replace("local function WarmStop", "function WarmStop", 1))

    def test_rapid_reopen_waits_for_the_current_opening(self):
        self.lua.execute("WarmLetGo() visible = false WarmStop() visible = true WarmLetGo()")
        self.assertEqual(self.lua.eval("#pending"), 2)
        self.lua.execute("pending[1]()")
        self.assertFalse(self.lua.eval("warmRelease.shown"))
        self.lua.execute("pending[2]()")
        self.assertTrue(self.lua.eval("warmRelease.shown"))

    def test_disabling_warm_invalidates_pending_release(self):
        self.lua.execute("WarmLetGo() mod:ToggleWarm() pending[1]()")
        self.assertFalse(self.lua.eval("mod.db.keepWarm"))
        self.assertFalse(self.lua.eval("warmRelease.shown"))
        self.lua.execute("WarmLetGo()")
        self.assertEqual(self.lua.eval("#pending"), 1)

    def test_disabling_before_first_feed_tick_discards_queued_zone(self):
        self.lua.execute("""
            warmFrame, visible, zone = nil, false, 1
            function InCombatLockdown() return false end
            C_Map = { GetBestMapForUnit = function() return zone end }
            ns.Safe = { Value = function(value) return value end }
            ns.MapStitch = { IsBuilt = function() return true end,
                WarmFiles = function(id) return { "zone" .. id } end }
        """)
        self.lua.execute(chunk(EXTRAS, r"\nfunction mod\.WarmAround\(\).*?\nend\n", "WarmAround"))
        self.lua.execute("mod.WarmAround()")
        self.assertTrue(self.lua.eval('Around.feed.shown and Around.files[1] == "zone1"'))
        self.lua.execute("mod:ToggleWarm()")
        self.assertFalse(self.lua.eval("Around.feed.shown"))
        self.assertTrue(self.lua.eval("Around.files == nil and Around.mapID == nil"))
        self.lua.execute("zone = 2 mod:ToggleWarm()")
        self.assertTrue(self.lua.eval('Around.feed.shown and Around.files[1] == "zone2" and Around.at == 1'))

    def test_reenabling_warm_does_not_revive_old_release(self):
        self.lua.execute("WarmLetGo() mod:ToggleWarm() mod:ToggleWarm() pending[1]()")
        self.assertTrue(self.lua.eval("mod.db.keepWarm"))
        self.assertFalse(self.lua.eval("warmRelease.shown"))
        self.lua.execute("WarmLetGo() pending[2]()")
        self.assertTrue(self.lua.eval("warmRelease.shown"))

    def test_normal_opening_still_releases_then_stops_on_close(self):
        self.lua.execute("WarmLetGo()")
        self.assertEqual(self.lua.eval("#pending"), 1)
        self.assertFalse(self.lua.eval("warmRelease.shown"))
        self.lua.execute("pending[1]()")
        self.assertTrue(self.lua.eval("warmRelease.shown"))
        self.lua.execute("visible = false WarmStop()")
        self.assertFalse(self.lua.eval("warmRelease.shown"))

    def test_closing_without_reopening_does_not_restart_release(self):
        self.lua.execute("WarmLetGo() visible = false WarmStop() pending[1]()")
        self.assertFalse(self.lua.eval("warmRelease.shown"))


class BakedBuildTests(unittest.TestCase):
    """Baked.Build: a language's tiles from its own set, but those it shares with English (ns.MapZoneArt.shared)
    from the English one (paths with / here: the game's are \\)"""
    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            NONE, TEX, W, H = {}, "Tex/", 1002, 668
            ns = { MapZoneArt = { px = 16, size = 512, step = 510, tiles = { 1 * 256 + 2, 3 * 256 + 4 } } }
            root, coreRoot = {}, { GetFrameLevel = function() return 3 end }
            function CreateFrame() return { SetAllPoints = function() end, SetFrameLevel = function() end,
                Hide = function() end } end
            S = { NewFrame = function() return CreateFrame() end }   -- (Stitch's frames come through S.NewFrame)
            Baked = { tiles = {}, path = "Tex/MapZones/deDE/", shared = { 3 * 256 + 4 } }
        """)
        source = chunk(STITCH, r"\nfunction Baked\.Build\(\)\n.*?\nend\n", "Baked.Build")
        self.lua.execute(source.replace('"MapZones\\\\"', '"MapZones/"'))
        self.lua.execute("Baked.Build()")

    def dirs(self):
        t = self.lua.eval("Baked.tiles")
        return {t[i].name: t[i].dir for i in range(1, len(t) + 1)}

    def test_own_and_shared(self):
        self.assertEqual(self.dirs(), {"1_2": "Tex/MapZones/deDE/", "3_4": "Tex/MapZones/"})

    def test_english_all_its_own(self):
        self.lua.execute("Baked.tiles, Baked.path, Baked.shared = {}, 'Tex/MapZones/', nil Baked.Build()")
        self.assertEqual(set(self.dirs().values()), {"Tex/MapZones/"})


class WarmCollectTests(unittest.TestCase):
    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            WARM_MOST = 1200
            function Region(file, shown, alpha, step)
                return { file = file, shown = shown, alpha = alpha, omStep = step,
                    IsObjectType = function(self, kind) return kind == "Texture" end,
                    IsShown = function(self) return self.shown end,
                    GetAlpha = function(self) return self.alpha end,
                    GetTexture = function(self) return self.file end }
            end
            function Frame(regions, children, shown, alpha)
                return { IsShown = function() return shown ~= false end, GetAlpha = function() return alpha or 1 end,
                    GetRegions = function() return unpack(regions) end,
                    GetNumRegions = function() return #regions end,
                    GetChildren = function() return unpack(children or {}) end,
                    GetNumChildren = function() return #(children or {}) end }
            end
            function Many(n)
                local list = {}
                for i = 1, n do list[i] = Region(nil, false, 0) end
                list[1] = Region("anchors' frame", true, 1)
                return list
            end
            root = Frame({ Region("shown", true, 1), Region("fading", true, 0, 0.25), Region("faded out", true, 0),
                Region("hidden", false, 1), Region("shown", true, 1) },
                { Frame({ Region("in a muted layer", true, 1) }, nil, true, 0), Frame({ Region("child", true, 1) }) })
        """)
        source = chunk(EXTRAS, r"\nlocal WARM_REGIONS.*?\nlocal function WarmCollect\(f, files, seen\)\n.*?\nend\n", "WarmCollect")
        self.lua.execute(source.replace("local function WarmCollect", "function WarmCollect", 1))

    def test_a_frame_with_thousands_of_regions_skipped_not_a_stack_overflow(self):
        # (the places to explore's anchors, thousands on the art's frame: { f:GetRegions() } overflowed the
        # stack as the map closed, #414)
        files = self.lua.eval("""(function()
            local f = {}
            WarmCollect(Frame(Many(20000), { Frame({ Region("child", true, 1) }) }), f, {})
            return f end)()""")
        self.assertEqual([files[i] for i in range(1, len(files) + 1)], ["child"])

    def test_shown_and_fading_held_once(self):
        files = self.lua.eval("(function() local f = {} WarmCollect(root, f, {}) return f end)()")
        self.assertEqual([files[i] for i in range(1, len(files) + 1)], ["shown", "fading", "child"])


if __name__ == "__main__":
    unittest.main()
