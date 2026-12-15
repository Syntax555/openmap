"""Caves underground in Lua 5.1 (Close.lua with Data/Caves.lua and Data/CaveMinimap.lua), and the
underground cities' own minimap (Ironforge's): python -P tools/offline-test/caves.py."""
from pathlib import Path
import unittest

from lupa.lua51 import LuaRuntime


ROOT = Path(__file__).resolve().parents[2] / "OpenMap"


class CaveTests(unittest.TestCase):
    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            wipe = function(t) for k in pairs(t) do t[k] = nil end return t end
            tContains = function(t, v) for _, x in pairs(t) do if x == v then return true end end return false end
            tremove = table.remove
            GetTime = function() return 0 end
            errors = {}
            geterrorhandler = function() return function(e) table.insert(errors, e) end end
            -- frames and textures that remember what was done to them
            local function Region(kind, parent)
                local r = { kind = kind, parent = parent, calls = {}, shown = true, alpha = 1, level = 1, children = {} }
                if parent then table.insert(parent.children, r) end
                return setmetatable(r, { __index = function(t, k)
                    return function(self, ...) self.calls[k] = { ... } end
                end })
            end
            local F = {}
            function F.Show(self) self.shown = true end
            function F.Hide(self) self.shown = false end
            function F.SetShown(self, v) self.shown = v and true or false end
            function F.SetAlpha(self, a) self.alpha = a end
            function F.GetAlpha(self) return self.alpha end
            function F.GetFrameLevel(self) return self.level end
            function F.SetFrameLevel(self, l) self.level = l end
            function F.CreateTexture(self, _, layer, _, sub) local t = Region("Texture", self) t.layer, t.sub = layer, sub return t end
            function F.CreateMaskTexture(self) return Region("MaskTexture", self) end
            local function New(kind, parent)
                local r = Region(kind, parent)
                for k, fn in pairs(F) do rawset(r, k, fn) end
                return r
            end
            function CreateFrame(kind, _, parent) return New(kind, parent) end

            -- the world: an even projection of yards (Stitch.lua's S.FromYards), 44700 yards across
            local O = 32 * 1600 / 3
            S = { viewHooks = {} }
            function S.Size() return 1.5, 1 end
            S.CaveMasks = "MapCave/"
            function S.FromYards(cont, x, y)
                local du = cont == 0 and 0.55 or 0.04
                return du + (8000 - y) / 44700, 0.1 + (6933 - x) / 29800
            end
            function S.ChainAt() return { 947, contMap } end
            function S.PlaceWorld(region, u0, v0, u1, v1) region.place = { u0, v0, u1, v1 } end
            function S.SetUnderground(t) underground = t end
            contMap = 1415
            setmetatable(S, { __index = function() return function() end end })

            mod = { defaults = {}, db = { underground = true } }
            ns = { MapStitch = S, Media = { path = "Interface\\\\AddOns\\\\OpenMap\\\\Media\\\\", tex = "Interface\\\\AddOns\\\\OpenMap\\\\Media\\\\Textures\\\\Forever\\\\" }, Client = "Forever",
                MapMinimapLOD = { [0] = {}, [1] = {} },
                L = setmetatable({}, { __index = function(_, k) return k end }) }
            function ns:GetModule() return mod end
        """)
        # Core.lua's own Safe.Finite (Close.lua's view guard: #260 #261)
        core = (ROOT / "Core.lua").read_text(encoding="utf-8")
        start = core.index("function Safe.Finite(")
        self.lua.execute("ns.Safe = { IsSecret = function() return false end }\nlocal Safe = ns.Safe\n"
                         + core[start:core.index("\nend\n", start) + 5])
        g = self.lua.globals()
        for rel in ("Data/Forever/Caves.lua", "Data/Forever/CaveMinimap.lua", "Data/Forever/CaveTerrain.lua",
                    "Data/Forever/Tiles.lua", "Map/Close.lua"):
            fn = self.lua.execute("return function(src, name, ns) local f = assert(loadstring(src, '@' .. name)) return f('OpenMap', ns) end")
            fn((ROOT / rel).read_text(encoding="utf-8"), rel, g.ns)
        self.lua.execute("""
            under = CreateFrame("Frame")
            S.closeLayers = { under = under, minimap = CreateFrame("Frame"), grain = CreateFrame("Frame") }
            -- a cave from the minimap's list: the first a few hundred yards across, and its middle
            function Pick(cont, least, most)
                for i, c in ipairs(ns.MapCaveMinimap) do
                    local w = math.max(c[4] - c[2], c[5] - c[3])
                    if c[1] == cont and w >= least and w <= most then return i, c end
                end
            end
            function Middle(c)
                contMap = c[1] == 0 and 1415 or 1414    -- (the view over its continent)
                return S.FromYards(c[1], (c[2] + c[4]) / 2, (c[3] + c[5]) / 2)
            end
            -- the view on a world point, `across` normalized wide (3:2), at zoom `steps`
            function Look(u, v, across, steps)
                S.SetView(u, v, across / 2, across / 3, steps, steps)
            end
            function Shown()
                local out = {}
                for _, f in ipairs(under.children) do
                    if f.kind == "Frame" and f.shown then table.insert(out, f) end
                end
                return out
            end
            -- the frame showing a picture file, if one is up
            function Up(fid)
                for _, f in ipairs(Shown()) do
                    for _, t in ipairs(f.children) do
                        if t.kind == "Texture" and t.calls.SetTexture and t.calls.SetTexture[1] == fid then return f end
                    end
                end
            end
        """)

    def test_minimap_cave_surfaces_as_it_fills_the_view(self):
        self.lua.execute("""
            local i, c = Pick(0, 150, 300)
            assert(i, 'a cave of a few hundred yards')
            local u, v = Middle(c)
            local u0, v0, u1, v1 = S.CaveRectAt(u, v)
            assert(u0 and u0 < u and u < u1 and v0 < v and v < v1, 'its box round its middle')
            local w = u1 - u0
            local p = c[6]
            Look(u, v, w * 20, 120)                -- a speck: not yet
            assert(not Up(p[1]), 'surfaced as a speck')
            Look(u, v, w * 1.2, 120)               -- it fills the view
            local shown = { Up(p[1]) }
            assert(shown[1], 'up')
            assert(shown[1].alpha > 0.95, 'all the way up: ' .. shown[1].alpha)
            assert(underground > 0.9, 'the surface dims round it')
            -- each picture: the game's file, clamped to nothing past it, turned as the data says,
            -- a square of its side round its centre
            local textures = 0
            for _, t in ipairs(shown[1].children) do
                if t.kind == "Texture" then textures = textures + 1 end
            end
            assert(textures == #c[6] / 7, 'every picture: ' .. textures)
            local t = shown[1].children[1]
            assert(t.calls.SetTexture[1] == p[1] and t.calls.SetTexture[2] == "CLAMPTOBLACKADDITIVE")
            assert(t.calls.SetRotation[1] == p[5])
            local tc = t.calls.SetTexCoord
            assert(tc[1] == 0 and tc[2] == p[6] and tc[3] == p[7] and tc[4] == 1)
            local cu, cv = S.FromYards(c[1], p[2], p[3])
            local pl = t.place
            assert(math.abs((pl[1] + pl[3]) / 2 - cu) < 1e-9 and math.abs((pl[2] + pl[4]) / 2 - cv) < 1e-9, 'centred')
            assert(math.abs((pl[3] - pl[1]) - p[4] / 44700) < 1e-9 and math.abs((pl[4] - pl[2]) - p[4] / 29800) < 1e-9, 'its side')
            -- lowest floor first: draw sublevels never fall
            local last = -9
            for _, tx in ipairs(shown[1].children) do
                if tx.kind == "Texture" then assert(tx.sub >= last and tx.sub <= 7) last = tx.sub end
            end
            Look(u, v, w * 20, 120)                -- back out: it sinks
            assert(not Up(p[1]))
        """)

    def test_a_cave_waits_for_the_zoom(self):
        self.lua.execute("""
            local _, c = Pick(1, 400, 900)
            local u, v = Middle(c)
            local u0, _, u1 = S.CaveRectAt(u, v)
            Look(u, v, (u1 - u0) * 1.2, 20)        -- it would fill the view, but the zoom's a zone's
            assert(not Up(c[6][1]))
            Look(u, v, (u1 - u0) * 1.2, 60)
            assert(Up(c[6][1]))
        """)

    def test_blizzards_cave_map_surfaces_too(self):
        self.lua.execute("""
            local c = ns.MapCaves[38]            -- Fargodeep Mine
            local u, v = S.FromYards(c[2], (c[3] + c[5]) / 2, (c[4] + c[6]) / 2)
            local u0, v0, u1, v1 = S.CaveRectAt(u, v)
            assert(u0, 'its box')
            Look(u, v, (u1 - u0) * 1.2, 120)
            -- (drawn from OpenMap's copy of the tile: Data/Forever/Tiles.lua; the game's is green on other languages' clients)
            assert(c[11][1] == ns.Media.tex .. "MapTile\\\\603267", c[11][1])
            assert(Up(c[11][1]))
        """)

    def test_sunnyglade_cave_surfaces(self):
        self.lua.execute("""
            local u, v = S.FromYards(0, -8103, -4154.6)
            local u0, _, u1 = S.CaveRectAt(u, v)
            assert(u0, 'Sunnyglade has a cave zoom target')
            Look(u, v, (u1 - u0) * 1.2, 120)
            assert(Up(8113461), 'Sunnyglade shows its in-game minimap')
        """)

    def test_deathknell_cave_follows_terrain_view(self):
        self.lua.execute("""
            local c = ns.MapCaves[466]           -- Night Web's Hollow, by Deathknell
            local terrain = ns.MapCaveTerrain and ns.MapCaveTerrain[466]
            assert(terrain and #terrain[6] > 0, 'Deathknell has its in-game minimap')
            local u, v = S.FromYards(c[2], (c[3] + c[5]) / 2, (c[4] + c[6]) / 2)
            local u0, _, u1 = S.CaveRectAt(u, v)
            local function View() Look(u, v, (u1 - u0) * 1.2, 120) end
            View()
            assert(Up(c[11][1]) and not Up(terrain[6][1]), 'painted map by default')
            mod.db.terrainView = true
            View()
            assert(Up(terrain[6][1]) and not Up(c[11][1]), 'minimap instead of painted map')
            assert(Up(terrain[6][1]).alpha > 0.99 and underground > 0.99, 'fully surfaced')
            mod.db.terrainView = false
            View()
            assert(Up(c[11][1]) and not Up(terrain[6][1]), 'painted map restored')
            mod.db.terrainView = true
            View()
            mod.db.underground = false
            View()
            assert(not Up(c[11][1]) and not Up(terrain[6][1]), 'both hidden with caves off')
        """)

    def test_terrain_cave_sinks_and_falls_back_without_minimap_data(self):
        self.lua.execute("""
            local c = ns.MapCaves[466]
            local terrain = ns.MapCaveTerrain and ns.MapCaveTerrain[466]
            assert(terrain and #terrain[6] > 0, 'Deathknell has its in-game minimap')
            local u, v = S.FromYards(c[2], (c[3] + c[5]) / 2, (c[4] + c[6]) / 2)
            local u0, _, u1 = S.CaveRectAt(u, v)
            mod.db.terrainView = true
            Look(u, v, (u1 - u0) * 1.2, 120)
            assert(Up(terrain[6][1]) and not Up(c[11][1]), 'terrain up')
            Look(u, v, (u1 - u0) * 20, 120)
            assert(not Up(terrain[6][1]) and not Up(c[11][1]), 'both sink when zoomed out')
            ns.MapCaveTerrain = nil              -- a client with painted cave maps only
            Look(u, v, (u1 - u0) * 1.2, 120)
            assert(Up(c[11][1]) and not Up(terrain[6][1]), 'painted fallback')
        """)

    def test_nothing_round_open_ground_and_the_option_off(self):
        self.lua.execute("""
            assert(S.CaveRectAt(0.02, 0.98) == nil, 'a cave out at sea')
            local _, c = Pick(0, 150, 300)
            local u, v = Middle(c)
            mod.db.underground = false
            assert(S.CaveRectAt(u, v) == nil, 'the zoom goes on with caves off')
            Look(u, v, 0.001, 120)
            assert(#Shown() == 0)
        """)

    def test_the_cave_at_an_entrance(self):
        self.lua.execute("""
            local i, c = Pick(1, 100, 900)
            local key, u0 = S.CaveAt(c[1], (c[2] + c[4]) / 2, (c[3] + c[5]) / 2)
            assert(u0, 'found')
            assert(key == -i or ns.MapCaves[key], 'a cave of either list')
        """)

    # the map opened on a world point at the zoom for the cave there (Nav.lua's SavedView, centred on you in
    # one): a view whose half extents at zoom 1 are HU, HV (the whole world fits it)
    OPEN = """
        HU, HV = 0.5, 0.5
        function OpenOn(u, v)
            local zoom = S.CaveZoomAt(u, v, HU, HV)
            if zoom then S.SetView(u, v, HU / zoom, HV / zoom, zoom, zoom) end
            return zoom
        end
    """

    def test_opened_in_a_cave_its_map_is_up(self):
        # (WoW Forever's map tables have no cave maps: the game puts you in the zone, whose fit left a
        # cave a speck)
        self.lua.execute(self.OPEN + """
            for _, size in ipairs({ { 30, 60 }, { 150, 300 }, { 400, 1100 } }) do
                local i, c = Pick(0, size[1], size[2])
                if not i then i, c = Pick(1, size[1], size[2]) end
                assert(i, 'a cave ' .. size[1] .. ' to ' .. size[2] .. ' yards across')
                local u, v = Middle(c)
                local zoom = OpenOn(u, v)
                assert(zoom and zoom >= 40, 'not before the zoom caves wait for: ' .. tostring(zoom))
                local up = Up(c[6][1])
                assert(up and up.alpha > 0.99, 'all the way up: ' .. tostring(up and up.alpha))
                assert(underground > 0.99, 'the surface dims round it')
                -- (anywhere in it: the same)
                local cu, cv = S.FromYards(c[1], c[2] + (c[4] - c[2]) * 0.1, c[3] + (c[5] - c[3]) * 0.9)
                assert(math.abs(S.CaveZoomAt(cu, cv, HU, HV) - zoom) < 1e-9, 'from its corner')
            end
        """)

    def test_opened_in_blizzards_cave_maps(self):
        self.lua.execute(self.OPEN + """
            local function In(c, x, y) return x >= c[3] and x <= c[5] and y >= c[4] and y <= c[6] end
            local function At(id, x, y)
                local c = ns.MapCaves[id]
                contMap = c[2] == 0 and 1415 or 1414
                return S.FromYards(c[2], x or (c[3] + c[5]) / 2, y or (c[4] + c[6]) / 2)
            end
            local c = ns.MapCaves[11]                -- Wailing Caverns
            local zoom = OpenOn(At(11))
            assert(zoom and Up(c[11][1]) and Up(c[11][1]).alpha > 0.99, "Wailing Caverns' map up")
            -- a floor that doesn't come up by itself (Ban'ethil Barrow Den's lower, 61, round its first, 60):
            -- in its box past the first's, the zoom where the first is up
            assert(In(ns.MapCaves[61], 9700, 1570) and not In(ns.MapCaves[60], 9700, 1570))
            local u, v = At(61, 9700, 1570)
            local fu, fv = At(60)
            assert(S.CaveZoomAt(u, v, HU, HV) == S.CaveZoomAt(fu, fv, HU, HV), 'its first floor')
            -- a cave wide enough to fill the view from further out (the Gaping Chasm): at the zoom caves wait for
            zoom = OpenOn(At(73))
            assert(zoom == 40 and Up(ns.MapCaves[73][11][1]).alpha > 0.99, 'the Gaping Chasm up: ' .. zoom)
            -- Blackrock Mountain: up from further out (it waits for no zoom), its deeper floors standing for it
            zoom = OpenOn(At(33))
            assert(zoom < 40 and Up(ns.MapCaves[33][11][1]).alpha > 0.99, 'Blackrock Mountain up: ' .. zoom)
            assert(In(ns.MapCaves[35], -7200, -1000) and not In(ns.MapCaves[33], -7200, -1000))
            u, v = At(35, -7200, -1000)
            assert(S.CaveZoomAt(u, v, HU, HV) == zoom, 'its way down to the Depths')
        """)

    def test_opened_in_a_cave_in_another_ones_box(self):
        # a cave of the minimap's in a Blizzard cave map's box (Dun Morogh's ice dens by the Grizzled Den):
        # the smaller box is where you are
        self.lua.execute(self.OPEN + """
            local m, c
            for _, mm in pairs(ns.MapCaves) do
                for _, cc in ipairs(ns.MapCaveMinimap) do
                    if cc[1] == mm[2] and cc[2] < mm[5] and cc[4] > mm[3] and cc[3] < mm[6] and cc[5] > mm[4] then m, c = mm, cc end
                end
            end
            assert(m, 'a cave in a cave map box')
            assert((c[4] - c[2]) * (c[5] - c[3]) < (m[5] - m[3]) * (m[6] - m[4]), 'the minimap one the smaller')
            contMap = c[1] == 0 and 1415 or 1414
            local u, v = S.FromYards(c[1], (math.max(c[2], m[3]) + math.min(c[4], m[5])) / 2,
                (math.max(c[3], m[4]) + math.min(c[5], m[6])) / 2)
            OpenOn(u, v)
            assert(Up(c[6][1]) and Up(c[6][1]).alpha > 0.99, 'the smaller up')
        """)

    def test_no_cave_no_zoom(self):
        self.lua.execute(self.OPEN + """
            assert(S.CaveZoomAt(0.02, 0.98, HU, HV) == nil, 'out at sea')
            local _, c = Pick(0, 150, 300)
            local u, v = Middle(c)
            assert(S.CaveZoomAt(u, v, HU, HV), 'in it')
            -- just past its box: the zoom over it goes on there (a margin round it, S.CaveRectAt), but you're
            -- not in it
            local pu, pv = S.FromYards(c[1], c[4] + (c[4] - c[2]) * 0.1, (c[3] + c[5]) / 2)
            assert(S.CaveRectAt(pu, pv) and S.CaveZoomAt(pu, pv, HU, HV) == nil, 'just past it')
            S.HiddenAt = function() return true end    -- (under land still unexplored, hidden: it stays down)
            assert(S.CaveZoomAt(u, v, HU, HV) == nil, 'hidden')
            S.HiddenAt = nil
            mod.db.underground = false
            assert(S.CaveZoomAt(u, v, HU, HV) == nil, 'caves off')
        """)

    def test_the_wait_in_another_clients_steps(self):
        # (retail's layers go by half the zoom, ns.ClientMaps.zoom: WorldMap.lua's S.SetView steps)
        self.lua.execute(self.OPEN + """
            local _, c = Pick(1, 400, 1100)
            local u, v = Middle(c)
            local zoom = S.CaveZoomAt(u, v, HU, HV)
            ns.ClientMaps = { zoom = 2 }
            local twice = S.CaveZoomAt(u, v, HU, HV)
            ns.ClientMaps = nil
            assert(twice >= 80 and twice >= zoom, zoom .. ', ' .. twice)
            S.SetView(u, v, HU / twice, HV / twice, twice, twice / 2)
            assert(Up(c[6][1]) and Up(c[6][1]).alpha > 0.99, 'up at its steps')
        """)

    # Ironforge's map (uiMap 1455): its box in yards (UiMapAssignment, build 1.60.1.70245), and places on
    # it by its art's pixels (1002 x 668): the Mystic Ward, the Forlorn Cavern, the Hall of Explorers, the
    # Gates, the Great Forge
    IRONFORGE = """
        CITY = { [1455] = { 0, -5096.85, -1504.22, -4569.24, -713.59 } }
        function S.Rect(mapID)
            local c = CITY[mapID]
            if not c then return end
            local u0, v0 = S.FromYards(c[1], c[4], c[5])
            local u1, v1 = S.FromYards(c[1], c[2], c[3])
            return math.min(u0, u1), math.max(u0, u1), math.min(v0, v1), math.max(v0, v1)
        end
        function OnIronforge(px, py)            -- (yards)
            local c = CITY[1455]
            return c[4] - py / 668 * (c[4] - c[2]), c[5] - px / 1002 * (c[5] - c[3])
        end
        PLACES = { { 260, 140 }, { 480, 90 }, { 700, 120 }, { 180, 545 }, { 500, 300 } }
        contMap = 1415
    """

    def test_mended_pictures_are_ours_and_there(self):
        """a picture mended where the game's own has a fault baked in (tools/map-caves/minimap.py's MEND:
        215101's white block, #114) is OpenMap's copy, under Media, and the file is there"""
        files = self.lua.eval("""(function()
            local out = {}
            for _, c in ipairs(ns.MapCaveMinimap) do
                local p = c[6]
                for j = 1, #p, 7 do if type(p[j]) == "string" then out[#out + 1] = p[j] end end
            end
            return out
        end)()""")
        files = list(files.values())
        self.assertGreater(len(files), 0, "a mended picture (MEND) in the data")
        prefix = "Interface\\AddOns\\OpenMap\\Media\\Textures\\Forever\\"
        for f in files:
            self.assertTrue(f.startswith(prefix), f)
            path = ROOT / "Media" / "Textures" / "Forever" / (f[len(prefix):].replace("\\", "/") + ".tga")
            self.assertTrue(path.exists(), "%s: %s isn't there" % (f, path))

    def test_ironforge_is_no_cave(self):
        # no cave map nor cave from the minimap at Ironforge's wards: nothing surfaces there, nothing
        # dims the city's own map round it
        self.lua.execute(self.IRONFORGE + """
            for _, p in ipairs(PLACES) do
                local x, y = OnIronforge(p[1], p[2])
                assert(S.CaveAt(0, x, y) == nil, 'a cave at ' .. p[1] .. ', ' .. p[2])
                local u, v = S.FromYards(0, x, y)
                assert(S.CaveRectAt(u, v) == nil, 'the zoom held for a cave at ' .. p[1] .. ', ' .. p[2])
                for _, across in ipairs({ 0.0005, 0.002, 0.008 }) do
                    Look(u, v, across, 120)
                    assert(#Shown() == 0, 'a cave up at ' .. p[1] .. ', ' .. p[2])
                    assert(underground == 0, 'the surface dimmed at ' .. p[1] .. ', ' .. p[2])
                end
            end
            -- and none anywhere in the city's box
            local c = CITY[1455]
            for i = 0, 10 do
                for j = 0, 10 do
                    local x, y = c[2] + (c[4] - c[2]) * i / 10, c[3] + (c[5] - c[3]) * j / 10
                    assert(S.CaveAt(0, x, y) == nil, 'a cave in Ironforge at ' .. x .. ', ' .. y)
                end
            end
        """)

    def test_ironforge_has_the_game_minimap_of_it(self):
        self.lua.execute(self.IRONFORGE + """
            local c = ns.MapCityMinimap and ns.MapCityMinimap[1455]
            assert(c and c[1] == 0, 'Ironforge in MapCityMinimap')
            local box, p = CITY[1455], c[6]
            assert(#p / 7 >= 50, 'its pictures: ' .. #p / 7)
            for i = 1, #p, 7 do                  -- (each in the city, give or take a picture's side)
                assert(p[i + 1] > box[2] - 64 and p[i + 1] < box[4] + 64 and p[i + 2] > box[3] - 64 and p[i + 2] < box[5] + 64,
                    'a picture off the city: ' .. p[i])
            end
            -- the city's own frame (Stitch.lua's), unfound or not
            city = CreateFrame("Frame")
            function S.UndergroundCity(mapID) if mapID == 1455 then return city, cityHidden, cityDark end end
            function S.CityCover() return 1 end    -- (the view on the city: the surface's minimap kept off)
            mod.db.minimap, mod.db.minimapMix, mod.db.minimapDeep, mod.db.minimapFrom = true, 0.45, 0.85, 20
            local function Pics()
                local out = {}
                for _, t in ipairs(city.children) do if t.kind == "Texture" then table.insert(out, t) end end
                return out
            end
            -- (shown: anchored where it lies; hidden: let go)
            local function Alpha(t)
                if not (t.calls.SetShown and t.calls.SetShown[1]) then return 0 end
                assert(t.place == placed[t], 'shown and not placed')
                return t.calls.SetAlpha[1]
            end
            placed = setmetatable({}, { __mode = "k" })
            function S.PlaceWorld(region, u0, v0, u1, v1) region.place = { u0, v0, u1, v1 } placed[region] = region.place end
            function S.UnplaceWorld(region) placed[region] = nil end
            local u, v = S.FromYards(0, OnIronforge(500, 300))
            Look(u, v, 0.05, 5)                  -- (from far out: no minimap yet, none made)
            assert(#Pics() == 0, 'made from far out')
            Look(u, v, 0.002, 60)                -- the deepest: the minimap's most over a city
            local pics = Pics()
            assert(#pics == #p / 7, 'every picture: ' .. #pics)
            assert(S.closeView.mix == 0, 'the surface minimap over it')
            for _, t in ipairs(pics) do
                assert(t.layer == "OVERLAY", 'over the city map: ' .. tostring(t.layer))
                assert(math.abs(Alpha(t) - 0.5) < 1e-9, 'as strong as over a city: ' .. Alpha(t))
                assert(t.calls.SetTexture[2] == "CLAMPTOBLACKADDITIVE")
            end
            local t = pics[1]
            assert(t.calls.SetTexture[1] == p[1] and t.calls.SetRotation[1] == p[5])
            local cu, cv = S.FromYards(0, p[2], p[3])
            assert(math.abs((t.place[1] + t.place[3]) / 2 - cu) < 1e-9 and math.abs((t.place[2] + t.place[4]) / 2 - cv) < 1e-9, 'centred')
            Look(u, v, 0.003, 25)                -- coming in: weaker
            assert(Alpha(t) > 0 and Alpha(t) < 0.5, 'coming in: ' .. Alpha(t))
            Look(u, v, 0.05, 5)                  -- back out: gone
            assert(Alpha(t) == 0 and placed[t] == nil, 'gone, and let go of its anchor')
            city:SetAlpha(0)                     -- the city's own map not in yet: none of it either
            Look(u, v, 0.002, 60)
            assert(Alpha(t) == 0)
            city:SetAlpha(1)
            local x, y = OnIronforge(500, 300)
            local fu, fv = S.FromYards(0, x + 3000, y)
            Look(fu, fv, 0.002, 60)              -- elsewhere: gone
            assert(Alpha(t) == 0)
            cityHidden = true                    -- an unfound city, unexplored areas hidden: gone with its map
            Look(u, v, 0.002, 60)
            assert(Alpha(t) == 0)
            cityHidden, cityDark = false, { 0.38, 0.39, 0.43, 0.25 }   -- ... darkened: darkened with it
            Look(u, v, 0.002, 60)
            assert(Alpha(t) == 0.5)
            local r, g, b = unpack(t.calls.SetVertexColor)
            assert(r < 0.5 and g < 0.5 and b < 0.5, 'darkened')
            cityDark = nil
            Look(u, v, 0.002, 60)
            assert(t.calls.SetVertexColor[1] > 0.9, 'and back')
            mod.db.minimap = false               -- the minimap's detail off: the city's too
            Look(u, v, 0.002, 60)
            assert(Alpha(t) == 0)
        """)

    def test_terrain_view_is_up_close_and_can_be_at_every_zoom(self):
        self.lua.execute("""
            mod.db.minimap, mod.db.minimapMix, mod.db.minimapDeep, mod.db.minimapFrom = true, 0.45, 0.85, 1
            mod.db.terrainView, mod.db.terrainAll = false, false
            local u, v = S.FromYards(0, 1000, 1000)
            Look(u, v, 1.0, 1)                    -- the whole world
            assert(math.abs(S.closeView.mix - 0.45) < 1e-9, 'the painted mix at 1x: ' .. S.closeView.mix)
            mod.db.terrainView = true             -- up close only
            Look(u, v, 1.0, 1)
            assert(math.abs(S.closeView.mix) < 1e-9, 'terrain view up close, not at 1x: ' .. S.closeView.mix)
            Look(u, v, 0.2, 8)
            assert(math.abs(S.closeView.mix) < 1e-9, 'terrain view up close, not at 8x: ' .. S.closeView.mix)
            Look(u, v, 0.02, 40)
            assert(math.abs(S.closeView.mix - 1) < 1e-9, 'terrain view up close: ' .. S.closeView.mix)
            mod.db.terrainAll = true              -- and from the whole-world view too
            Look(u, v, 1.0, 1)
            assert(math.abs(S.closeView.mix - 1) < 1e-9, 'terrain view at all zoom levels, at 1x: ' .. S.closeView.mix)
            Look(u, v, 0.2, 8)
            assert(math.abs(S.closeView.mix - 1) < 1e-9, 'terrain view at all zoom levels, at 8x: ' .. S.closeView.mix)
            -- (a client without the smaller copies has no terrain view: only the painted map)
            ns.MapMinimapLOD = nil
            Look(u, v, 1.0, 1)
            assert(math.abs(S.closeView.mix - 0.45) < 1e-9, 'no terrain view without smaller copies: ' .. S.closeView.mix)
        """)

    def minimap(self, case):
        self.lua.execute("""
            mod.db.minimap, mod.db.minimapMix, mod.db.minimapDeep = true, 0.45, 0.85
            mod.db.underground, mod.db.gapMinimap = false, true
            C_Timer = { After = function() end }
            local mini, gaps = S.closeLayers.minimap, CreateFrame("Frame")
            local files, keys = {}, {}
            ns.MapMinimap = { [0] = files }
            ns.MapMinimapLOD = nil
            ns.MapGaps = { minimap = { [1415] = keys } }
            local masks, placements, alphas = 0, 0, 0
            function S.GapMask() masks = masks + 1 return true end
            function S.GapLayer() return gaps end
            function S.SetAlphaSoft(tex, a) tex.alpha = a alphas = alphas + 1 end
            function S.Rect(id) if id == 1415 then return -1, 2, -1, 2 end end
            local size = 1600 / 3
            function S.ToYards(_, u, v) return (32 - v * 64) * size, (32 - u * 64) * size end
            function S.FromYards(_, x, y)
                placements = placements + 1
                return (32 - y / size) / 64, (32 - x / size) / 64
            end
            -- Inclusive tile indices. Put the edges halfway through their tiles.
            local function View(l, r, t, b, zoom)
                S.SetView((l+r+1)/128, (t+b+1)/128, (r-l)/128, (b-t)/128, zoom, zoom)
                assert(not S.closeFailed.minimap, S.closeFailed.minimap)
                assert(not S.closeFailed["minimap in the gaps"], S.closeFailed["minimap in the gaps"])
            end
        """ + case)

    def test_minimap_rows_cannot_wrap_to_the_next_column(self):
        self.minimap("""
            files[63], files[64] = 123, 456
            keys[1], keys[2] = 63, 64
            View(0, 0, 63, 64, 48)
            for _, layer in ipairs({ mini, gaps }) do
                assert(#layer.children == 1 and layer.children[1].calls.SetTexture[1] == 123)
            end
        """)

    def test_minimap_fades_use_the_whole_view_before_clipping(self):
        self.minimap("""
            files[0] = 123
            ns.MapMinimapLOD = { [0] = { { 4, { 0 } }, { 16, { 0 } } } }
            View(-5, 4, 0, 7, 48)  -- 80 tiles, only 40 over the grid: still the fine copy alone
            assert(#mini.children == 1 and mini.children[1].calls.SetTexture[1]:match("_4_0_0$"))
            assert(math.abs(mini.children[1].alpha - 0.85) < 1e-9)
        """)

    def test_minimap_skips_a_view_past_the_edge_and_unmapped_tiles(self):
        self.minimap("""
            files[0], keys[1] = 123, 0
            View(-3, -1, 0, 3, 48)
            assert(placements == 0, "a view outside the map must not snap to column zero")
            function S.FromYards() return nil end
            View(0, 3, 0, 3, 48)
            assert(S.closeView.tiles == 0 and S.closeView.gapTiles == 0)
        """)

    def test_oversized_minimap_view_stays_within_the_tile_grid(self):
        self.minimap("""
            ns.MapMinimapLOD = { [0] = { { 4, {} }, { 16, { 0, 3 * 64 + 3 } } } }
            files[0], files[4095] = 123, 456
            keys[1], keys[2] = 0, 4095
            -- A loop over the raw view would not even advance at this magnitude.
            debug.sethook(function() error("unbounded tile scan") end, "", 100000)
            View(-1e20, 1e20, -1e20, 1e20, 48)
            debug.sethook()
            assert(#mini.children == 2 and S.closeView.gapTiles == 2, "both corners of each layer")
        """)

    def test_gap_tiles_are_idle_when_disabled_and_reused_on_a_pan(self):
        self.minimap("""
            files[0], keys[1] = 123, 0
            mod.db.gapMinimap = false
            View(0, 3, 0, 3, 8)
            View(0, 15, 0, 15, 48)   -- visible minimap detail, gaps still off
            assert(masks == 0, "don't build a mask for a disabled layer")
            mod.db.gapMinimap = true
            View(0, 3, 0, 3, 4)
            assert(masks == 0, "still faded out")
            View(0, 3, 0, 3, 8)
            local tile = gaps.children[1]
            assert(tile and S.closeView.gapTiles == 1 and alphas == 1)
            local before = placements
            View(0, 4, 0, 3, 8)
            assert(placements == before and alphas == 1, "an unchanged tile needs no work")
            View(0, 4, 0, 3, 6)
            assert(alphas == 2 and math.abs(tile.alpha - 0.3) < 1e-9)
            mod.db.gapMinimap = false
            View(0, 4, 0, 3, 6)
            assert(S.closeView.gapTiles == 0 and tile.calls.Hide and tile.calls.ClearAllPoints)
            mod.db.gapMinimap = true
            View(0, 4, 0, 3, 6)
            assert(#gaps.children == 1 and alphas == 3, "a pooled tile gets its fade target again")
        """)

    def test_gap_tile_limit_stops_lookup_and_still_retires_old_tiles(self):
        self.minimap("""
            local reads = 0
            for i = 0, 4095 do keys[i + 1] = i end
            setmetatable(files, { __index = function(_, k) reads = reads + 1 return 10000 + k end })
            View(63, 63, 63, 63, 8)
            local old = gaps.children[1]
            reads = 0
            function S.Rect() return -1, 2, -1, 2 end
            ns.MapMinimap[1], ns.MapGaps.minimap[1414] = files, keys
            View(0, 63, 0, 63, 8)
            assert(S.closeView.gapTiles == 220 and reads == 220)
            assert(old.calls.Hide and old.calls.ClearAllPoints, "drop the old tile even at the limit")
            reads = 0
            View(0, 9, 0, 15, 8)   -- 160 candidates on each continent
            assert(S.closeView.gapTiles == 220 and reads == 220, "one limit across both continents")
        """)

    def test_wider_reopen_drops_outgoing_minimap_tiles_once(self):
        self._check_minimap_reopen(False)

    def test_wider_reopen_stops_waiting_for_outgoing_minimap_tiles(self):
        self._check_minimap_reopen(True)

    def _check_minimap_reopen(self, pending):
        self.lua.execute("""
            local pending = ...
            local now, retry = 10
            GetTime = function() return now end
            C_Timer = { After = function(_, f) retry = f end }
            local function RunRetry()
                local queued = assert(retry, 'expected a minimap retry')
                retry = nil
                queued()
            end
            mod.db.minimap, mod.db.minimapMix, mod.db.minimapDeep = true, 0.45, 0.85
            mod.db.underground = false
            ns.MapMinimap = { [0] = { [20 * 64 + 20] = 123 } }
            ns.MapMinimapLOD = { [0] = { { 8, { 2 * 64 + 2, 3 * 64 + 2 } } } }
            local size = 1600 / 3
            function S.Rect(mapID) if mapID == 1415 then return 0, 1, 0, 1 end end
            function S.ToYards(_, u, v) return (32 - v * 100) * size, (32 - u * 100) * size end
            function S.FromYards(_, x, y) return (32 - y / size) / 100, (32 - x / size) / 100 end
            function S.UnplaceWorld(t) t.place = nil end
            local layer = S.closeLayers.minimap
            local CreateTexture = layer.CreateTexture
            function layer:CreateTexture(...)
                local t = CreateTexture(self, ...)
                t.loaded = not pending
                function t:IsObjectLoaded() return self.loaded end
                function t:IsShown() return self.shown end
                t.Show, t.Hide = layer.Show, layer.Hide
                local methods = getmetatable(t).__index
                getmetatable(t).__index = function(region, key)
                    if key == 'omGone' or key == 'place' then return nil end
                    return methods(region, key)
                end
                return t
            end

            local function LookAt(u, halfExtent, zoom, reopening)
                S.SetView(u, 0.205, halfExtent, halfExtent, zoom, zoom, reopening)
            end

            LookAt(0.225, 0.03, 48)
            local native, kept, outgoing
            for _, t in ipairs(layer.children) do
                local file = t.calls.SetTexture[1]
                if file == 123 then native = t
                elseif file:match('_2_2$') then kept = t
                elseif file:match('_3_2$') then outgoing = t end
            end
            assert(native and native.place and kept and kept.place and outgoing and outgoing.place, 'native and two LOD tiles drawn')
            LookAt(0.225, 0.03, 48, true)
            assert(native.place and kept.place and outgoing.place, 'same zoom reuses the tiles')
            LookAt(0.14, 0.03, 48)
            assert(not S.closeFailed.minimap, S.closeFailed.minimap)
            assert(native.place and outgoing.place and retry, 'panning still holds native and LOD tiles')
            assert(not native.calls.ClearAllPoints and not outgoing.calls.ClearAllPoints, 'held tiles stay anchored')
            LookAt(0.225, 0.03, 48)
            RunRetry()

            local anchor = kept.place
            LookAt(0.17, 0.041, 32, true)
            assert(not native.place and not native:IsShown(), 'native tile dropped immediately')
            assert(not outgoing.place and not outgoing:IsShown(), 'outgoing LOD tile dropped immediately')
            assert(native.calls.ClearAllPoints and outgoing.calls.ClearAllPoints, 'pooled tiles released their anchors')
            assert(kept.place == anchor and kept:IsShown(), 'wanted LOD tile reused')
            if pending then
                RunRetry()
                assert(retry, 'the pending wanted tile still needs a retry')
                kept.loaded = true
                RunRetry()
            end
            assert(not retry, 'no follow-up needed solely to drop old tiles')

            LookAt(0.17, 0.12, 10)
            assert(kept.place == anchor and retry, 'ordinary zoom out still holds the outgoing tile')
            now = 10.1
            RunRetry()
            assert(kept.place == anchor, 'retry still holds the tile before 0.3 seconds')
            now = 10.31
            RunRetry()
            assert(not kept.place and not kept:IsShown() and not retry, 'ordinary hold expires')
        """, pending)

    def tearDown(self):
        errs = list(self.lua.globals().errors.values())
        failed = dict(self.lua.globals().S.closeFailed.items())
        self.assertNotIn("underground", failed, failed.get("underground"))
        self.assertNotIn("underground cities' minimap", failed, failed.get("underground cities' minimap"))
        self.assertFalse([e for e in errs if "underground" in str(e)], errs)



class MinimapHoldTests(unittest.TestCase):
    """The minimap's detail going out of a view is held while what comes in loads (Close.lua's Held): at least 0.3 s,
    up to 1.2 s while something new hasn't loaded; the parchment showed through at each hand-over while zooming"""

    def setUp(self):
        src = (ROOT / "Map" / "Close.lua").read_text(encoding="utf-8")
        block = src[src.index("local HOLD, HOLD_MOST = 0.3, 1.2"):src.index("S.MinimapHeld = Held")]
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute(block + "\n_G.Held = Held\n_G.Loaded = Loaded\n")
        self.src = src

    def test_held_then_let_go(self):
        self.lua.execute("t = {}")
        self.assertTrue(self.lua.eval("Held(t, 10, false)"))      # (gone from the view now: held)
        self.assertTrue(self.lua.eval("Held(t, 10.2, false)"))
        self.assertFalse(self.lua.eval("Held(t, 10.31, false)"))  # (past 0.3 s, nothing waiting: let go)

    def test_held_longer_while_something_new_loads(self):
        self.lua.execute("t = {}")
        self.lua.eval("Held(t, 10, true)")
        self.assertTrue(self.lua.eval("Held(t, 11, true)"))
        self.assertFalse(self.lua.eval("Held(t, 11.3, true)"))    # (never past 1.2 s)
        self.assertTrue(self.lua.eval("Loaded({})"))              # (a client without IsObjectLoaded: loaded)
        self.assertFalse(self.lua.eval("Loaded({ IsObjectLoaded = function() return false end })"))

    def test_used_for_both_the_tiles_and_the_copies(self):
        body = self.src[self.src.index("local function UpdateMinimap("):self.src.index("-- The minimap in the gaps")]
        self.assertEqual(body.count("Held(t, now, waiting)"), 2)
        self.assertIn("LookAgain()", body)
        self.assertIn("t.omGone = nil", body)                      # (wanted again: no longer going)


if __name__ == "__main__":
    unittest.main()
