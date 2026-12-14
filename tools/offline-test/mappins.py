"""Whose pin a Ctrl-click and Blizzard's map-pin button drop, and taking pins off (#520, #524, #505), in Lua 5.1:
python -P tools/offline-test/mappins.py.

Blizzard's waypoint provider takes a Ctrl-click and a click with its map-pin button on before OpenMap's canvas handler
(its priority 90, OpenMap's -1 since #472), setting the game's waypoint at the cursor on the map underneath, clamped
to its edge. After it (hooks on the map's mouse down and up, WorldMap.lua's pinBtn.Down/Up): OpenMap's pin where the
click is OpenMap's ("Ctrl-click drops a pin", the default), else the game's own put where the click was, on the zone
there (Nav.lua's mod.GameWaypointClicked): "Ctrl-click drops a pin" off, or "Use the game's own map pin" (gamePin).
A pin's own Ctrl-click (OpenMap's map pins, the waypoint's marker) takes it off, as the game's own pin's does.
"""
from pathlib import Path
import unittest

from lupa.lua51 import LuaRuntime


ROOT = Path(__file__).resolve().parents[2] / "OpenMap" / "Map"
CORE = (ROOT.parent / "Core.lua").read_text(encoding="utf-8")
WORLDMAP = (ROOT / "WorldMap.lua").read_text(encoding="utf-8")
NAV = (ROOT / "Nav.lua").read_text(encoding="utf-8")
PINS = (ROOT / "Pins.lua").read_text(encoding="utf-8")


def chunk(src, start, end):
    return src[src.index(start):src.index(end)]


class ClickTests(unittest.TestCase):
    """WorldMap.lua: the canvas click, the click on an icon, and the hook after Blizzard's provider"""

    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            ctrl, shift, alt, fight = false, false, false, false
            function IsControlKeyDown() return ctrl end
            function IsShiftKeyDown() return shift end
            function IsAltKeyDown() return alt end
            function InCombatLockdown() return fight end
            active, dropped, glided, gameSet = true, 0, 0, 0
            own = { on = false }
            clicked = {}
            mod = { db = {}, DropWaypoint = function() dropped = dropped + 1 end,
                CursorWorld = function() return 0.5, 0.5 end,
                OwnViewWaypoint = function() gameSet = gameSet + 1 return true end,
                GameWaypointNow = function() return wp end,
                GameWaypointClicked = function(before, game) clicked[#clicked + 1] = { before = before, game = game } return true end }
            wp = false
            cx, cy = 100, 100
            sc = { mouseButtonInfo = { LeftButton = { down = false } } }
            function sc:GetCursorPosition() return cx, cy end
            function sc:WouldCursorPositionBeClick() return true end
            function sc:OnMouseDown() end
            function sc:OnMouseUp() end
            WORLD = 947
            S = { ChainAt = function() return { WORLD, 1 } end, Rect = function() return 0, 1, 0, 1 end }
            function View() return 0, 0, 1 end
            function Stitchable() return true end
            function FitZoom() return 2 end
            function GlideTo() glided = glided + 1 end
            ns, tinsert = { Safe = { Value = function(v) return v end } }, table.insert
            map = { GetMapID = function() return 1415 end }
            function map:EnumeratePinsByTemplate() return function() end end
            MapCanvasMixin = { MouseAction = { Down = 1, Up = 2, Click = 3 } }
            -- Blizzard's map-pin button
            armed = false
            map.overlayFrames = { { ActiveTexture = { IsShown = function() return armed end },
                SetActive = function(_, on) armed = on and true or false end } }
        """)
        code = chunk(WORLDMAP, "-- Blizzard's map-pin button (#324)", "-- one part of the setup")
        self.lua.execute(code + """
            _G.OnCanvasClick, _G.OnPinMouseUp, _G.OnBlizzardPinAction, _G.pinBtn = OnCanvasClick, OnPinMouseUp, OnBlizzardPinAction, pinBtn
            _G.PressDown = PressDown
        """)

    def run_lua(self, code):
        self.lua.execute(code)

    # the canvas: OpenMap's handler sees a click only where Blizzard's provider passed it on
    def test_ctrl_click_is_openmaps_pin_by_default(self):
        self.run_lua("ctrl = true assert(OnCanvasClick(true, 'LeftButton') == true) assert(dropped == 1 and gameSet == 0)")

    def test_game_pin_ctrl_click_passed_on(self):
        # (Blizzard's provider didn't take it, the game's rule: other addons' then, not a zoom)
        self.run_lua("mod.db.gamePin = true ctrl = true "
                     "assert(OnCanvasClick(true, 'LeftButton') == false) assert(dropped == 0 and glided == 0)")

    def test_game_pin_button_click_passed_on(self):
        self.run_lua("mod.db.gamePin = true armed = true "
                     "assert(OnCanvasClick(true, 'LeftButton') == false) assert(dropped == 0 and armed == true)")

    def test_blizzard_button_is_openmaps_pin_by_default(self):
        self.run_lua("armed = true assert(OnCanvasClick(true, 'LeftButton') == true) assert(dropped == 1 and armed == false)")

    def test_menus_pin_button_still_openmaps_with_game_pin(self):
        self.run_lua("mod.db.gamePin = true mod.PinMode = function() return true end mod.SetPinMode = function() end "
                     "assert(OnCanvasClick(true, 'LeftButton') == true) assert(dropped == 1)")

    def test_game_pin_in_a_fight_set_from_the_own_view(self):
        self.run_lua("mod.db.gamePin = true ctrl = true own.on = true "
                     "assert(OnCanvasClick(true, 'LeftButton') == true) assert(gameSet == 1 and dropped == 0)")

    def test_game_pin_in_a_fight_not_against_the_games_rule(self):
        self.run_lua("""
            Enum = { GameRule = { WorldMapTrackingPinDisabled = 42 } }
            C_GameRules = { IsGameRuleActive = function(r) return r == 42 end }
            mod.db.ctrlClickPin = false ctrl = true own.on = true
            assert(OnCanvasClick(true, 'LeftButton') == true) assert(gameSet == 0 and dropped == 0 and glided == 0)
        """)

    def test_a_zone_linked_on_its_continents_map_opens_its_own(self):
        # (Voidstorm on Quel'Thalas' map, #688: the game links it there, and it has no place on the stitched map)
        self.run_lua("""
            Enum = { UIMapType = { Continent = 2, Zone = 3 } }
            ns.Safe.Finite = function(...) for _, x in ipairs({ ... }) do if x ~= x or x == math.huge then return false end end return true end
            ns.Safe.Call = function(fn, ...) return fn(...) end
            function InCombatLockdown() return fighting or false end
            function FromWorld(_, u, v) return u, v end
            C_Map = { GetMapInfoAtPosition = function(id, x, y)
                assert(id == 2537 and math.abs(x - .5) < 1e-9, "asked on the map the click is on")
                return linked and { mapID = 2405, mapType = 3 } or { mapID = 2537, mapType = 2 } end }
            S.ChainAt = function() return { WORLD, 13, 2537 } end
            S.Rect = function(id) if id ~= 2405 and id ~= 2413 then return 0, 1, 0, 1 end end
            opened = {} S.OpenMap = function(id) opened[#opened + 1] = id end
            FitZoom = function() return 0.5 end              -- (zoomed in on Quel'Thalas: nothing to glide into)
            assert(OnCanvasClick(true, 'LeftButton') == true) assert(#opened == 0 and glided == 0, "Quel'Thalas' own land")
            linked = true
            assert(OnCanvasClick(true, 'LeftButton') == true) assert(opened[1] == 2405 and glided == 0, "Voidstorm's map")
            fighting = true
            assert(OnCanvasClick(true, 'LeftButton') == true) assert(#opened == 1, "not in a fight")
            fighting = false
            -- (the chain itself ending on the link: its rectangle on the continent's map, and none on the world)
            C_Map.GetMapInfo = function(id) return { mapID = id, mapType = 3 } end
            S.ChainAt = function() return { WORLD, 13, 2537, 2413 } end
            assert(OnCanvasClick(true, 'LeftButton') == true) assert(opened[2] == 2413, "Harandar's map")
        """)

    # after Blizzard's provider: the hook on the map's mouse up
    def press(self, setup="", up=""):
        self.run_lua(setup + " pinBtn.Down(nil, 'LeftButton') PressDown(nil, 'LeftButton') " + up + " pinBtn.Up(nil, 'LeftButton')")

    def test_after_blizzard_ctrl_click_openmaps_pin(self):
        self.press("wp = { 1429, 0.1, 0.2 } ctrl = true", "wp = { 1415, 0.9, 0.5 }")
        self.assertEqual(self.lua.eval("#clicked"), 1)
        self.assertFalse(self.lua.eval("clicked[1].game"))
        self.assertEqual(self.lua.eval("clicked[1].before[1]"), 1429)   # (the waypoint as the press began)
        self.assertEqual(self.lua.eval("dropped"), 1)

    def test_after_blizzard_ctrl_click_game_pin(self):
        for setting in ("mod.db.gamePin = true", "mod.db.ctrlClickPin = false"):
            self.setUp()
            self.press(setting + " ctrl = true")
            self.assertTrue(self.lua.eval("clicked[1].game"), setting)
            self.assertEqual(self.lua.eval("dropped"), 0, setting)

    def test_after_blizzard_button_click(self):
        # (its button on as the press began: whose pin is the button's, Ctrl or not)
        self.press("armed = true", "armed = false")
        self.assertFalse(self.lua.eval("clicked[1].game"))
        self.assertEqual(self.lua.eval("dropped"), 1)
        self.setUp()
        self.press("mod.db.gamePin = true armed = true", "armed = false")
        self.assertTrue(self.lua.eval("clicked[1].game"))
        self.assertEqual(self.lua.eval("dropped"), 0)
        self.setUp()
        self.press("mod.db.ctrlClickPin = false armed = true ctrl = true", "armed = false")   # (Ctrl's setting isn't the button's)
        self.assertFalse(self.lua.eval("clicked[1].game"))

    def test_after_a_click_openmaps_handler_saw(self):
        # (Blizzard's provider passed it on, OpenMap's handler had it: nothing more)
        self.press("ctrl = true", "OnCanvasClick(true, 'LeftButton')")
        self.assertEqual(self.lua.eval("#clicked"), 0)
        self.assertEqual(self.lua.eval("dropped"), 1)

    def test_after_a_drag_a_fight_or_the_own_view_nothing(self):
        for setup, up in (("ctrl = true", "cx = 140"), ("ctrl = true", "fight = true"), ("ctrl = true own.on = true", "")):
            self.setUp()
            self.press(setup, up)
            self.assertEqual(self.lua.eval("#clicked"), 0, setup + " / " + up)

    def test_after_a_plain_click_only_anothers_waypoint_zoned(self):
        self.run_lua("zoned = 0 mod.ZoneWaypoint = function() zoned = zoned + 1 end")
        self.press()
        self.assertEqual(self.lua.eval("#clicked"), 0)
        self.assertEqual(self.lua.eval("zoned"), 1)

    # OpenMap's icons
    def icon(self, code, pin="{}"):
        self.run_lua("local pin = %s pin.OnClick = function() clicked[#clicked + 1] = 'icon' end OnPinMouseUp(pin, 'LeftButton') %s" % (pin, code))

    def test_ctrl_click_on_a_pin_is_its_own(self):
        # (#520: Ctrl-click on the waypoint's marker dropped OpenMap's pin on it, which a Ctrl-click didn't take off)
        self.run_lua("ctrl = true")
        self.icon("assert(dropped == 0 and gameSet == 0 and clicked[1] == 'icon')", "{ ctrlClick = true }")

    def test_ctrl_click_on_another_icon(self):
        self.run_lua("ctrl = true")
        self.icon("assert(dropped == 1 and #clicked == 0)")
        self.run_lua("mod.db.gamePin = true")
        self.icon("assert(gameSet == 1 and dropped == 1 and #clicked == 0)")
        self.run_lua("fight = true")
        self.icon("assert(gameSet == 2 and #clicked == 0)")

    def test_blizzard_icon_ctrl_click(self):
        self.run_lua("""
            ctrl = true
            local A = MapCanvasMixin.MouseAction
            assert(OnBlizzardPinAction(nil, A.Down, 'LeftButton') == true)
            assert(OnBlizzardPinAction(nil, A.Click, 'LeftButton') == true) assert(dropped == 1)
            mod.db.gamePin = true
            assert(OnBlizzardPinAction(nil, A.Click, 'LeftButton') == true) assert(gameSet == 1 and dropped == 1)
            assert(OnBlizzardPinAction(nil, A.Up, 'LeftButton') == false)
            ctrl = false
            assert(OnBlizzardPinAction(nil, A.Click, 'LeftButton') == false)
        """)

    def test_hooks_after_blizzards_and_nothing_written_to_its_button(self):
        import re
        self.assertIn('sc:HookScript("OnMouseDown", pinBtn.Down)', WORLDMAP)
        self.assertIn('sc:HookScript("OnMouseUp", pinBtn.Up)', WORLDMAP)
        # (still one canvas handler, after Blizzard's own: #472)
        self.assertEqual(re.findall(r'map:AddCanvasClickHandler\(OnCanvasClick, (-?\d+)\)', WORLDMAP), ["-1"])
        hook = WORLDMAP[WORLDMAP.index('hooksecurefunc(btn, "SetActive"'):]
        hook = hook[:hook.index("end)")]
        self.assertIn("pinBtn.GameButton()", hook)    # (the game's pin: OpenMap's pin mode left off)


class NavTests(unittest.TestCase):
    """Nav.lua: the game's waypoint put where the click was; the waypoint marker's clicks"""

    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute(r"""
            Enum = { UIMapType = { Continent = 2, Zone = 3 } }
            fight, ctrl, alt, chat = false, false, false, false
            function InCombatLockdown() return fight end
            function IsControlKeyDown() return ctrl end
            function IsAltKeyDown() return alt end
            function IsModifiedClick() return chat end
            ns, events = {}, {}
            function ns.RegisterEvent(_, event, fn) events[event] = fn end
            function ns.UnregisterEvent(_, event) events[event] = nil end
            function geterrorhandler() return error end
            function endFight() fight = false events.PLAYER_REGEN_ENABLED() end
            L = setmetatable({}, { __index = function(_, k) return k end })
            function Gold(s) return s end
            Safe = { XY = function(p) return p.x, p.y end }
            -- the game's waypoint (Blizzard set it at the cursor clamped to the zone underneath's edge)
            wp = { 1429, 1.0, 0.4 }
            sets, tracked, combatWrite = 0, true, false
            function writing() if fight then combatWrite = true end end
            C_Map = {
                HasUserWaypoint = function() return wp ~= nil end,
                GetUserWaypoint = function() return wp and { uiMapID = wp[1], position = { x = wp[2], y = wp[3] } } end,
                SetUserWaypoint = function(p) writing() sets = sets + 1 wp = { p.id, p.x, p.y } return true end,
                ClearUserWaypoint = function() writing() wp = nil end,
                GetMapInfo = function(id) return { mapType = id == 1415 and 2 or 3, name = "zone" } end,
                CanSetUserWaypointOnMap = function(id) return id ~= 947 end,
            }
            C_SuperTrack = { SetSuperTrackedUserWaypoint = function(on) writing() tracked = on end,
                IsSuperTrackingUserWaypoint = function() return tracked end }
            UiMapPoint = { CreateFromCoordinates = function(id, x, y) return { id = id, x = x, y = y } end }
            S = { WORLD = 947, Rect = function() return 0, 1, 0, 1 end,
                ClearPinSet = function() shown = nil end,
                AddPin = function(_, u, v, look) shown, pinX, pinY = look, u, v return { SetScript = function() end } end }
            -- the cursor over the zone beside it (1436, its left half's x 0.2)
            function S.ChainAt(u, v) return { 947, 1415, u < 0.5 and 1429 or 1436 } end
            host = 1429
            map = { IsShown = function() return true end, GetMapID = function() return host end }
            sc = { IsMouseOver = function() return true end, mouseButtonInfo = { LeftButton = { down = false } } }
            mod = { db = {}, char = {} }
            function mod.IsStitched() return true end
            function mod.CursorWorld() return 0.6, 0.4 end
            function mod.ToWorld(id, x, y) return x, y end
            function mod.FromWorld(id, u, v) return (u % 0.5) * 2, v end
        """)
        self.lua.execute(chunk(CORE, "local afterFight, afterFightOwner", "-- OpenMap's windows closed"))
        code = chunk(NAV, "local wpSet, RefreshWaypoint", "-- the pin button: the next click")
        self.lua.execute(code + "\n_G.PinClick = PinClick\n_G.RefreshWaypoint = RefreshWaypoint\nwpSet = {}\n")

    def tearDown(self):
        self.assertFalse(self.lua.eval("combatWrite"), "a game waypoint or tracking call ran in combat")

    def test_game_pin_put_where_the_click_was(self):
        # (#524: the click past the zone underneath's edge landed on the edge)
        self.lua.execute("before = { 1429, 0.5, 0.5 } tracked = false assert(mod.GameWaypointClicked(before, true))")
        self.assertEqual(tuple(self.lua.eval("wp").values()), (1436, 0.19999999999999996, 0.4))
        self.assertTrue(self.lua.eval("tracked"))

    def test_game_pin_already_there_only_followed(self):
        self.lua.execute("wp = { 1436, 0.19999999999999996, 0.4 } tracked = false assert(mod.GameWaypointClicked(false, true))")
        self.assertEqual(self.lua.eval("sets"), 0)
        self.assertTrue(self.lua.eval("tracked"))

    def test_blizzards_own_taken_off_left_off(self):
        self.lua.execute("wp = nil assert(not mod.GameWaypointClicked({ 1429, 0.5, 0.5 }, true))")
        self.assertIsNone(self.lua.eval("wp"))

    def test_unchanged_another_addons_click(self):
        self.lua.execute("assert(not mod.GameWaypointClicked({ 1429, 1.0, 0.4 }, true))")
        self.assertEqual(self.lua.eval("sets"), 0)
        self.lua.execute("assert(not mod.GameWaypointClicked({ 1429, 1.0, 0.4 }, false))")

    def test_unchanged_where_blizzard_cant_set_one_set_here(self):
        # (the whole world's map underneath: Blizzard's says it can't; the zone under the cursor can)
        self.lua.execute("host = 947 assert(mod.GameWaypointClicked({ 1429, 1.0, 0.4 }, true))")
        self.assertEqual(self.lua.eval("wp[1]"), 1436)
        self.lua.execute("assert(mod.GameWaypointClicked({ 1436, 0.19999999999999996, 0.4 }, false))")   # (OpenMap's pin: dropped)

    def test_openmaps_pin_game_waypoint_put_back(self):
        # (the new pin followed: it sets the waypoint itself, nothing put back)
        self.lua.execute("assert(mod.GameWaypointClicked({ 1429, 0.5, 0.5 }, false))")
        self.assertEqual(self.lua.eval("sets"), 0)
        self.lua.execute("mod.db.pinsFollowNew = false assert(mod.GameWaypointClicked({ 1429, 0.5, 0.5 }, false))")
        self.assertEqual(tuple(self.lua.eval("wp").values()), (1429, 0.5, 0.5))
        self.lua.execute("wp = { 1429, 1.0, 0.4 } assert(mod.GameWaypointClicked(false, false))")
        self.assertIsNone(self.lua.eval("wp"))

    def test_not_in_a_fight(self):
        self.lua.execute("fight = true assert(not mod.GameWaypointClicked({ 1429, 0.5, 0.5 }, true))")
        self.assertEqual(self.lua.eval("sets"), 0)

    def test_zone_waypoint_waits_for_the_click(self):
        self.lua.execute("wp = { 1415, 0.9, 0.5 } sc.mouseButtonInfo.LeftButton.down = true mod.ZoneWaypoint()")
        self.assertEqual(self.lua.eval("sets"), 0)
        self.lua.execute("sc.mouseButtonInfo.LeftButton.down = false mod.ZoneWaypoint()")
        self.assertEqual(self.lua.eval("sets"), 1)

    def test_own_view_waypoint_after_the_fight(self):
        self.lua.execute("fight = true assert(mod.OwnViewWaypoint() == true)")
        self.assertEqual(self.lua.eval("sets"), 0)
        self.lua.execute("endFight()")
        self.assertEqual(self.lua.eval("wp[1]"), 1436)

    def combat_click(self, options):
        # The combat view calls OnCanvasClick directly. Use the real pin list, with the note window stubbed out.
        self.lua.execute("""
            fight, ctrl, active, own = true, true, true, { on = true }
            function IsShiftKeyDown() return false end
            function mod.OwnViewOn() return own.on end
            function S.SetPinSetOn(_, on) assert(on) end
            function map:EnumeratePinsByTemplate() assert(not fight) return function() end end
            tinsert, strtrim, time = table.insert, function(s) return s end, function() return 0 end
            mod.db.pins = { nextId = 1, list = {} }
        """ + chunk(PINS, 'local PREFIX = "OpenMap"', '-- Sharing: addon messages') + """
            set = {}
            Edit = function(p) edited = p end
        """ + chunk(PINS, 'function mod.AddPin(', '-- The list') +
            chunk(WORLDMAP, "-- Blizzard's map-pin button (#324)", "-- one part of the setup") +
            options + "\nassert(OnCanvasClick(true, 'LeftButton'))")

    def test_combat_click_shows_the_new_point_before_the_game_can_take_it(self):
        self.combat_click("mod.db.gamePin = true tracked = false")
        self.assertEqual(self.lua.eval("mod.GameWaypointNow()[1]"), 1436)
        self.assertAlmostEqual(self.lua.eval("pinX"), 0.2)
        self.assertAlmostEqual(self.lua.eval("pinY"), 0.4)
        self.assertEqual(self.lua.eval("shown.atlas"), "Waypoint-MapPin-Tracked")
        self.assertEqual(self.lua.eval("wp[1]"), 1429)
        self.assertFalse(self.lua.eval("tracked"))
        self.lua.execute("endFight()")
        self.assertEqual(self.lua.eval("sets"), 1)
        self.assertTrue(self.lua.eval("tracked"))

    def test_following_an_openmap_pin_in_combat_replaces_the_old_game_waypoint(self):
        self.combat_click("mod.db.pinsFollowNew = true")
        self.assertTrue(self.lua.eval("#mod.db.pins.list == 1 and edited == mod.db.pins.list[1]"))
        self.assertEqual(self.lua.eval("shown.atlas"), "Waypoint-MapPin-Tracked")
        self.assertEqual(self.lua.eval("mod.WaypointPoint()")[:3], (1436, 0.2, 0.4))
        self.assertEqual(self.lua.eval("sets"), 0)
        self.lua.execute("endFight()")
        self.assertEqual(tuple(self.lua.eval("wp").values()), (1436, 0.2, 0.4))
        self.assertIsNone(self.lua.eval("mod.char.pin"))

    def test_unfollowed_openmap_pin_leaves_the_game_waypoint_alone(self):
        self.combat_click("mod.db.pinsFollowNew = false")
        self.assertTrue(self.lua.eval("#mod.db.pins.list == 1 and edited.map == 1436"))
        self.assertTrue(self.lua.eval("events.PLAYER_REGEN_ENABLED == nil and sets == 0 and wp[1] == 1429"))

    def test_last_choice_wins_across_pin_kinds(self):
        self.lua.execute("""
            fight = true
            assert(mod.OwnViewWaypoint())
            mod.TrackPoint(1429, 0.3, 0.6)
            assert(sets == 0)
            endFight()
        """)
        self.assertEqual(self.lua.eval("sets"), 1)
        self.assertEqual(tuple(self.lua.eval("wp").values()), (1429, 0.3, 0.6))

    def test_ctrl_click_removes_a_pending_pin_without_bringing_it_back(self):
        self.lua.execute("fight = true assert(mod.OwnViewWaypoint()) ctrl = true PinClick()")
        self.assertIsNone(self.lua.eval("shown"))
        self.assertEqual(self.lua.eval("wp[1]"), 1429)
        self.lua.execute("endFight()")
        self.assertIsNone(self.lua.eval("wp"))
        self.assertEqual(self.lua.eval("sets"), 0)

    def test_stop_following_the_preview_before_combat_ends(self):
        self.lua.execute("fight = true assert(mod.OwnViewWaypoint()) PinClick()")
        self.assertEqual(self.lua.eval("shown.atlas"), "Waypoint-MapPin-Untracked")
        self.lua.execute("endFight()")
        self.assertEqual(self.lua.eval("wp[1]"), 1436)
        self.assertFalse(self.lua.eval("tracked"))

    def test_another_addons_newer_waypoint_survives_a_pending_set_clear_or_toggle(self):
        self.lua.execute("""
            for _, action in ipairs({ "set", "clear", "toggle", "cancel" }) do
                fight, ctrl, tracked, wp = true, action == "clear", true, { 1429, 0.1, 0.2 }
                if action == "set" or action == "cancel" then assert(mod.OwnViewWaypoint()) else PinClick() end
                wp = { 1429, 0.7, 0.8 }
                mod.ZoneWaypoint()
                RefreshWaypoint()
                if action == "cancel" then ctrl = true PinClick() end
                endFight()
                assert(wp and wp[2] == 0.7 and tracked and sets == 0, action)
                assert(shown and pinX == 0.7 and pinY == 0.8, action)
            end
        """)

    def test_rejected_waypoint_does_not_start_tracking_the_old_one(self):
        self.lua.execute("""
            fight, tracked = true, false
            function C_Map.SetUserWaypoint() writing() return false end
            assert(mod.OwnViewWaypoint())
            endFight()
            assert(not mod.OwnViewWaypoint())
            assert(not tracked and pinX == wp[2] and pinY == wp[3])
        """)

    def test_deferred_continent_waypoint_ignores_the_cursor_at_combat_end(self):
        self.lua.execute("""
            fight = true
            function S.ChainAt(u) return u > 0.5 and { 947, 1415 } or { 947, 1415, 1429 } end
            assert(mod.OwnViewWaypoint())
            function mod.CursorWorld() return 0.15, 0.73 end
            local set = C_Map.SetUserWaypoint
            function C_Map.SetUserWaypoint(p)
                local ok = set(p)
                mod.ZoneWaypoint()  -- USER_WAYPOINT_UPDATED fires inside SetUserWaypoint
                return ok
            end
            endFight()
            assert(sets == 1 and wp[1] == 1415 and math.abs(wp[2] - 0.2) < 1e-8 and wp[3] == 0.4)
        """)

    # the controller view up (#477): OpenMap's writes held till the map closes, a newer choice dropping a held one
    def pad_view(self):
        self.lua.execute("""
            padOn, mapOpen, onHide = true, true, nil
            function mod.PadViewOn() return padOn end
            WorldMapFrame = { IsShown = function() return mapOpen end, HookScript = function(_, _, fn) onHide = fn end }
        """)

    def test_pad_view_game_pin_held_till_the_map_closes(self):
        self.pad_view()
        self.lua.execute("assert(mod.GameWaypointClicked({ 1429, 0.5, 0.5 }, true))")
        self.assertEqual(self.lua.eval("sets"), 0)
        self.assertEqual(self.lua.eval("mod.GameWaypointNow()[1]"), 1436)   # (shown as held)
        self.lua.execute("mapOpen = false onHide()")
        self.assertEqual((self.lua.eval("sets"), self.lua.eval("wp[1]")), (1, 1436))
        self.assertTrue(self.lua.eval("tracked"))

    def test_controller_map_first_opened_before_combat_ends(self):
        self.pad_view()
        self.lua.execute("""
            mapOpen, fight = false, true
            mod.TrackPoint(1436, 0.3, 0.4)
            mapOpen = true
            endFight()
            assert(sets == 0)
            mapOpen = false
            onHide()
            assert(sets == 1 and wp[1] == 1436)
        """)

    def test_pad_view_put_back_and_taken_off_held(self):
        self.pad_view()
        self.lua.execute("mod.db.pinsFollowNew = false assert(mod.GameWaypointClicked(false, false))")
        self.assertIsNone(self.lua.eval("mod.GameWaypointNow() or nil"))     # (held: taken off)
        self.assertIsNotNone(self.lua.eval("wp"))
        self.lua.execute("mapOpen = false onHide()")
        self.assertIsNone(self.lua.eval("wp"))

    def test_newer_choice_drops_the_held_one(self):
        self.pad_view()
        self.lua.execute("mod.HoldGameWaypoint(1429, 0.1, 0.1) padOn = false assert(mod.GameWaypointClicked({ 1429, 0.5, 0.5 }, true))")
        self.assertEqual(self.lua.eval("wp[1]"), 1436)
        self.lua.execute("sets = 0 onHide()")
        self.assertEqual(self.lua.eval("sets"), 0)         # (nothing held left to write over it)

    def test_pad_view_own_view_waypoint_held(self):
        self.pad_view()
        self.lua.execute("mod.HoldGameWaypoint(1429, 0.1, 0.1) assert(mod.OwnViewWaypoint())")
        self.assertEqual((self.lua.eval("sets"), self.lua.eval("mod.GameWaypointNow()[1]")), (0, 1436))

    # the waypoint's marker
    def test_marker_click_follows_or_stops_the_pin_staying(self):
        self.lua.execute("PinClick()")
        self.assertFalse(self.lua.eval("tracked"))
        self.assertIsNotNone(self.lua.eval("wp"))
        self.lua.execute("PinClick()")
        self.assertTrue(self.lua.eval("tracked"))

    def test_marker_click_in_a_fight_waits(self):
        self.lua.execute("fight = true PinClick()")
        self.assertTrue(self.lua.eval("tracked"))
        self.lua.execute("endFight()")
        self.assertFalse(self.lua.eval("tracked"))

    def test_marker_ctrl_or_alt_click_takes_it_off(self):
        self.lua.execute("ctrl = true PinClick()")
        self.assertIsNone(self.lua.eval("wp"))
        self.lua.execute("ctrl = false alt = true wp = { 1429, 0.5, 0.5 } PinClick()")
        self.assertIsNone(self.lua.eval("wp"))

    def test_our_own_waypoint_click_takes_it_off(self):
        # (no game waypoint: OpenMap's own, which has no following of its own)
        self.lua.execute("wp = nil mod.char.pin = { 1429, 0.5, 0.5 } PinClick()")
        self.assertIsNone(self.lua.eval("mod.char.pin"))

    def test_marker_looks_as_the_games(self):
        self.lua.execute("RefreshWaypoint()")
        self.assertEqual(self.lua.eval("shown.atlas"), "Waypoint-MapPin-Tracked")
        self.lua.execute("tracked = false RefreshWaypoint()")
        self.assertEqual(self.lua.eval("shown.atlas"), "Waypoint-MapPin-Untracked")


class PinTests(unittest.TestCase):
    def test_ctrl_click_deletes_an_openmap_pin(self):
        click = chunk(PINS, "local function PinClick(self)", "function mod.RefreshPins()")
        lua = LuaRuntime(unpack_returned_tuples=True)
        lua.execute("""
            ctrl, alt, dropped, edited = false, false, 0, 0
            function IsControlKeyDown() return ctrl end
            function IsAltKeyDown() return alt end
            function GameTooltip_Hide() end
            function Drop() dropped = dropped + 1 end
            function Chatting() return false end
            function Edit() edited = edited + 1 end
            mod = { RefreshPins = function() end }
        """ + click + "\n_G.PinClick = PinClick\n")
        lua.execute("PinClick({ data = {} }) ctrl = true PinClick({ data = {} }) ctrl = false alt = true PinClick({ data = {} })")
        self.assertEqual((lua.eval("edited"), lua.eval("dropped")), (1, 2))

    def test_option_and_default(self):
        self.assertIn("mod.defaults.gamePin = false", PINS)
        self.assertIn('opts.gamePin = { type = "toggle", name = L["Use the game\'s own map pin"]', PINS)


if __name__ == "__main__":
    unittest.main()
