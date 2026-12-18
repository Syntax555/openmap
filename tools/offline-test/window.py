"""Map window, resize grips and quest-log layout in Lua 5.1; run with python -P tools/offline-test/window.py."""
from pathlib import Path
import unittest

from lupa.lua51 import LuaRuntime


ROOT = Path(__file__).resolve().parents[2] / "OpenMap"


# the stubbed client and window: Window.lua loaded on it, mod:SetupWindow not run yet
PRELUDE = '''
        local function noop() end
        events = {}
        ns = {
            L = setmetatable({}, { __index = function(_, k) return k end }),
            RegisterEvent = function(_, event, fn) events[event] = fn end,
            GetModule = function() return mod end,
            Safe = { Value = function(v) return v end, Finite = function(v) return v end },
        }
        inCombat = false
        function InCombatLockdown() return inCombat end
        function hooksecurefunc(t, k, fn)
            local orig = t[k]
            t[k] = function(...)
                local r = { orig(...) }
                fn(...)
                return unpack(r)
            end
        end
        cursorX, cursorY = 500, 300
        function GetCursorPosition() return cursorX, cursorY end
        function IsMouseButtonDown() return true end
        C_Timer = { After = function(_, fn) fn() end }
        UIParent = { GetWidth = function() return 1920 end, GetHeight = function() return 1080 end, GetEffectiveScale = function() return 1 end }

        local function makeFrame()
            local f = { scripts = {}, width = 100, height = 100, scale = 1, shown = true }
            function f:SetSize(w, h) self.width = w; self.height = h end
            function f:SetWidth(w) self.width = w end
            function f:SetHeight(h) self.height = h end
            function f:SetMovable() end
            function f:GetWidth() return self.width end
            function f:GetSize() return self.width, self.height end
            function f:GetHeight() return self.height end
            function f:GetEffectiveScale() return 1 end
            function f:GetScale() return self.scale end
            function f:SetScale(s) self.scale = s end
            function f:IsShown() return self.shown end
            function f:SetShown(v) self.shown = v and true or false end
            function f:Show() self.shown = true end
            function f:Hide() self.shown = false end
            function f:SetFrameLevel(v) self.level = v end
            function f:GetFrameLevel() return self.level or 1 end
            function f:SetFrameStrata(v) self.strata = v end
            function f:GetFrameStrata() return self.strata or "MEDIUM" end
            function f:SetPoint(...)
                self.point = { ... }
                local c = rawget(self, "calls")
                if c then table.insert(c, "SetPoint") end
            end
            function f:ClearAllPoints() self.point = {} end
            function f:GetPoint() return unpack(self.point or { "TOPLEFT", UIParent, "TOPLEFT", 100, -100 }) end
            function f:GetNumPoints() return self:GetPoint() and 1 or 0 end
            function f:GetLeft() return 100 end
            function f:GetRight() return self.right or 800 end
            function f:GetTop() return 800 end
            function f:GetBottom() return 300 end
            function f:SetClampedToScreen() end
            function f:SetHitRectInsets(...) self.hit = { ... } end
            function f:SetAlpha() end
            function f:SetNormalTexture() end
            function f:SetHighlightTexture() end
            function f:SetPushedTexture() end
            function f:GetNormalTexture() return { SetTexCoord = noop, SetVertexColor = noop, SetAllPoints = noop, SetBlendMode = noop, SetAlpha = noop } end
            function f:GetHighlightTexture() return { SetTexCoord = noop, SetVertexColor = noop, SetAllPoints = noop, SetBlendMode = noop, SetAlpha = noop } end
            function f:GetPushedTexture() return { SetTexCoord = noop, SetVertexColor = noop, SetAllPoints = noop, SetBlendMode = noop, SetAlpha = noop } end
            function f:SetText() end
            function f:SetNormalFontObject() end
            function f:SetClampRectInsets() local c = rawget(self, "calls"); if c then table.insert(c, "Clamp") end end
            function f:EnableMouse() end
            function f:RegisterForDrag() end
            function f:SetScript(k, v) self.scripts[k] = v end
            function f:HookScript(k, v)
                local prev = self.scripts[k]
                self.scripts[k] = function(...)
                    if prev then prev(...) end
                    v(...)
                end
            end
            function f:CreateTexture()
                return {
                    SetAllPoints = noop, SetSize = noop, SetPoint = noop,
                    SetTexture = noop, SetTexCoord = noop, SetAlpha = noop,
                }
            end
            return f
        end

        created = {}
        function CreateFrame()
            local f = makeFrame()
            table.insert(created, f)
            return f
        end
        function RightGrip()
            for _, f in ipairs(created) do
                if f.scripts.OnMouseDown and f.scripts.OnMouseUp then return f end
            end
        end

        testLog = makeFrame()
        testLog.width = 300
        testMap = makeFrame()
        testMap.calls = {}
        testMap.width, testMap.height = 700, 500
        testMap.questLogWidth = 300
        testMap.QuestLog = testLog
        testMap.ScrollContainer = {
            OnCanvasSizeChanged = function() table.insert(testMap.calls, "Refit") end,
            GetFrameLevel = function() return 1 end,
        }
        function SetUpQuestToggle()
            testCanvas = makeFrame()
            testToggle = makeFrame()
            testToggle.OpenButton, testToggle.CloseButton = makeFrame(), makeFrame()
            testToggle.OpenButton:SetFrameLevel(9200)
            testToggle.CloseButton:SetFrameLevel(9201)
            testMap.SidePanelToggle = testToggle
            testMap.overlayFrames = { testToggle }
            function testMap:GetCanvasContainer() return testCanvas end
            function testMap:RefreshOverlayFrames() end
        end
        function testMap:IsMaximized() return false end
        function testMap:UpdateSpacerFrameAnchoring() table.insert(self.calls, "Spacer") end

        mod = {
            defaults = {},
            db = { windowSize = { 900, 620 }, windowScale = 1 },
            ChatOverMap = noop,
            EndResize = noop,
            KeepPadCursor = function(fn, self) return fn(self) end,
            Skipped = function() return false end,
        }
        ns.WorldMap = mod
'''


def load_window():
    lua = LuaRuntime(unpack_returned_tuples=True)
    lua.execute(PRELUDE)
    source = (ROOT / 'Map/Window.lua').read_text(encoding='utf-8')
    lua.execute(source, 'OpenMap', lua.globals().ns)
    return lua


class WindowTests(unittest.TestCase):
    def test_spacer_anchoring_and_clamp_order(self):
        lua = load_window()
        apply_calls, log_calls, combat_calls, drag_calls, closed_width, open_width, saved_width = lua.execute('''
        mod.db.widenForLog = true                   -- (the option: the window widened by the log's width)
        mod:SetupWindow(testMap)
        testMap.calls = {}
        testMap.scripts.OnShow(testMap)
        local applyCalls = table.concat(testMap.calls, ",")

        -- Blizzard widens the window for the quest log before it shows it; Apply puts the map's own
        -- width back, then the log's width is added beside the map once the log is shown
        testLog:Hide()
        testMap.width, testMap.height = 900, 620
        testMap:SetWidth(702 + 300)                 -- (Blizzard's SetQuestLogPanelShown)
        local closedWidth = testMap.width
        testLog:Show()
        testLog.scripts.OnShow(testLog)             -- (the next frame's refit)
        local openWidth = testMap.width

        testMap.calls = {}
        testLog.scripts.OnShow(testLog)
        local logCalls = table.concat(testMap.calls, ",")

        testMap.calls = {}
        inCombat = true
        testLog.scripts.OnShow(testLog)
        local combatCalls = table.concat(testMap.calls, ",")
        inCombat = false

        local grip = RightGrip()
        testMap.calls = {}
        cursorX, cursorY = 500, 300
        grip.scripts.OnMouseDown(grip)
        cursorX, cursorY = 620, 220
        grip.scripts.OnUpdate(grip)
        grip.scripts.OnMouseUp(grip)
        local dragCalls = table.concat(testMap.calls, ",")

        -- (a drag with the log open saves the map's own width, the log's taken off)
        return applyCalls, logCalls, combatCalls, dragCalls, closedWidth, openWidth, mod.db.windowSize[1]
        ''')
        self.assertIn("Spacer,Refit", apply_calls)
        self.assertEqual("Spacer,Refit", log_calls)
        self.assertEqual("", combat_calls)
        self.assertIn("Clamp,SetPoint", drag_calls)
        self.assertTrue(drag_calls.endswith("Spacer,Refit"))
        self.assertEqual(900, closed_width)               # (the saved size, the log closed)
        self.assertEqual(1200, open_width)                # (the saved map's width, the log's 300 beside it)
        self.assertEqual(1020, saved_width)               # (the drag's total 1320 less the log's 300)

        lua.execute("mod.db.widenForLog = false")

        # after /openmap reset (no place, size or scale saved), and in a battleground too: the corner still sizes
        # the window (test14's guard there made it inert; Report AFK's source was the Escape list, #472)
        for where in ("", 'function IsInInstance() return true, "pvp" end'):
            calls = lua.execute('''
            %s
            mod.db.window, mod.db.windowSize, mod.db.windowScale = false, false, 1
            local grip = RightGrip()
            testMap.calls = {}
            cursorX, cursorY = 500, 300
            grip.scripts.OnMouseDown(grip)
            cursorX, cursorY = 640, 200
            grip.scripts.OnUpdate(grip)
            grip.scripts.OnMouseUp(grip)
            IsInInstance = nil
            return table.concat(testMap.calls, ","), mod.db.windowSize and mod.db.windowSize[1] or 0
            ''' % where)
            self.assertIn("SetPoint", calls[0], where)
            self.assertGreater(calls[1], 0, where)                 # (the new size kept)

        # in a battleground or arena: Blizzard's window, laid out by Blizzard. Opening it, its quest log, a size or place
        # saved, the full-screen width: nothing from here (each left the map's scale or anchors OpenMap's, and Report AFK
        # from a group dot was blocked, #472). Outside, the saved size is put back again
        bg = lua.execute('''
        function IsInInstance() return true, "pvp" end
        mod.db.window, mod.db.windowSize, mod.db.fullWidth = { "TOPLEFT", "TOPLEFT", 40, -40 }, { 900, 620 }, true
        testMap.width, testMap.height = 700, 500
        testMap.calls = {}
        testMap.scripts.OnShow(testMap)
        testLog.scripts.OnShow(testLog)
        local windowed = table.concat(testMap.calls, ",")
        testMap.IsMaximized = function() return true end
        testMap.calls = {}
        testMap.scripts.OnShow(testMap)
        local maximized = table.concat(testMap.calls, ",") .. ":" .. testMap.width
        testMap.IsMaximized = function() return false end
        IsInInstance = nil
        testMap.calls = {}
        testMap.scripts.OnShow(testMap)
        return windowed, maximized, table.concat(testMap.calls, ","), testMap.width
        ''')
        self.assertEqual(bg[0], "")
        self.assertEqual(bg[1], ":700")
        self.assertIn("Spacer,Refit", bg[2])
        self.assertEqual(bg[3], 900)                          # (the size set, the log taking its room from the map)

    def test_no_canvas_layout_inside_blizzards_own_sizing(self):
        # (Blizzard's quest log widening the window, SetQuestLogPanelShown's SetWidth: the size put back at once,
        # the canvas laid out a frame later. Laid out inside it, it could be at no width, and its zoom reset to
        # a scale of 0: "Scale must be > 0" 37 times, with OpenMap's taint, #647)
        lua = load_window()
        inside, after, size = lua.execute('''
        queued = {}
        C_Timer = { After = function(_, fn) table.insert(queued, fn) end }
        mod:SetupWindow(testMap)
        testMap.scripts.OnShow(testMap)
        for _, fn in ipairs(queued) do fn() end
        queued = {}
        testLog:Show()
        testMap.calls = {}
        testMap:SetWidth(702 + 300)                 -- (Blizzard's SetQuestLogPanelShown, the log shown)
        testMap:SetWidth(702 + 300)                 -- (again in the same frame: one layout still)
        local inside = table.concat(testMap.calls, ",")
        local size = testMap.width
        testMap.calls = {}
        local run = queued
        queued = {}
        for _, fn in ipairs(run) do fn() end
        return inside, table.concat(testMap.calls, ","), size
        ''')
        self.assertNotIn("Spacer", inside)
        self.assertNotIn("Refit", inside)
        self.assertEqual(900, size)                           # (the size set put back at once, the log open)
        self.assertEqual("Spacer,Refit", after)

    def test_right_grip_and_quest_toggle_share_the_corner(self):
        for move_any in (False, True):
            with self.subTest(move_any=move_any):
                lua = load_window()
                layout = lua.execute('''
                local moveAny = ...
                function IsAddOnLoaded(name) return name == "MoveAny" and moveAny end
                SetUpQuestToggle()
                testLog.shown = false
                mod:SetupWindow(testMap)
                local point, relative, relativePoint, x, y = testToggle:GetPoint(1)
                local grip = RightGrip()
                return point, relative == testCanvas, relativePoint, x, y,
                    grip:GetWidth(), grip:GetHeight(), table.concat(grip.hit, ","),
                    grip:GetFrameLevel() > testToggle.CloseButton:GetFrameLevel()
                ''', move_any)
                self.assertEqual(layout, ("BOTTOMRIGHT", True, "BOTTOMRIGHT", -2, 1, 20, 20, "4,-10,4,-10", True))

                # When the log widens the window past the canvas, the grip can cover more of its corner.
                far = lua.execute('''
                testCanvas.right = 700
                testLog.shown = true
                testMap:UpdateSpacerFrameAnchoring()
                local grip = RightGrip()
                return grip:GetWidth(), grip:GetHeight(), table.concat(grip.hit, ","), grip:GetFrameStrata()
                ''')
                self.assertEqual(far, (30, 30, "-10,-10,-10,-10", "HIGH"))

    def test_corner_layout_skips_pvp_and_waits_for_combat_to_end(self):
        lua = load_window()
        lua.execute('''
        SetUpQuestToggle()
        testCanvas.right = 700
        mod:SetupWindow(testMap)
        testCanvas.right = 800
        ''')
        for instance in ("pvp", "arena"):
            with self.subTest(instance=instance):
                layout = lua.execute('''
                local instance = ...
                function IsInInstance() return true, instance end
                testToggle:SetPoint("TOPLEFT", UIParent, "TOPLEFT", 0, 0)
                testMap:RefreshOverlayFrames()
                local grip = RightGrip()
                return (testToggle:GetPoint(1)), grip:GetWidth(), table.concat(grip.hit, ",")
                ''', instance)
                self.assertEqual(layout, ("TOPLEFT", 30, "-10,-10,-10,-10"))

        layout = lua.execute('''
        IsInInstance = nil
        inCombat = true
        testMap:RefreshOverlayFrames()
        local grip = RightGrip()
        local combatPoint, combatWidth = testToggle:GetPoint(1), grip:GetWidth()
        inCombat = false
        events.PLAYER_REGEN_ENABLED()
        local point, relative, relativePoint, x, y = testToggle:GetPoint(1)
        return combatPoint, combatWidth, point, relative == testCanvas, relativePoint, x, y,
            grip:GetWidth(), table.concat(grip.hit, ",")
        ''')
        self.assertEqual(layout, ("TOPLEFT", 30, "BOTTOMRIGHT", True, "BOTTOMRIGHT", -2, 1, 20, "4,-10,4,-10"))



    def test_not_clamped_until_moved_or_sized(self):
        # (the clamp is OpenMap's change to Blizzard's window: made at login, every opening read OpenMap's taint on its
        # anchor and Report AFK from a group dot was blocked in battlegrounds, #472. test19's log: with a place or size
        # saved it was still clamped at login, and blocked. Only once you move or size it, never in a battleground)
        src = (ROOT / 'Map/Window.lua').read_text(encoding='utf-8')
        setup = src[src.index("function mod:SetupWindow("):]
        self.assertNotIn("\t\tmap:SetClampedToScreen(true)\n", setup)
        self.assertNotIn("then ClampOn() end", setup)
        self.assertEqual(src.count("ClampOn()"), 2 + 1)      # (the grip's, the title bar's; and its own definition's name)
        on = src[src.index("local function ClampOn()"):]
        self.assertIn("InPvP()", on[:on.index("\nend")])


class MoverTests(unittest.TestCase):
    def test_move_any_and_blizzmove_own_the_window(self):
        # (BlizzMove, like Move Any, places and scales the window: OpenMap stands aside for either, #452,
        # BlizzMove only where it has the map window)
        src = (ROOT / 'Map/Window.lua').read_text(encoding='utf-8')
        part = src[src.index("local function MoveAnyOn()"):]
        part = part[:part.index("\nend\n") + 5]
        lua = LuaRuntime(unpack_returned_tuples=True)
        lua.execute('on = {} C_AddOns = { IsAddOnLoaded = function(name) return on[name] or false end }\n'
                    + part.replace("local function MoveAnyOn", "function MoveAnyOn", 1))
        self.assertFalse(lua.eval('MoveAnyOn()'))
        lua.execute('on = { MoveAny = true }')
        self.assertTrue(lua.eval('MoveAnyOn()'))
        lua.execute('on = { BlizzMove = true }')
        self.assertFalse(lua.eval('MoveAnyOn()'))      # (no API to ask: OpenMap's own drag stays)
        # (BlizzMove's API: stood aside for only while it has the map window, so the window always has a drag)
        lua.execute('frames, disabled = { WorldMapFrame = "WorldMapFrame" }, false\n'
                    'BlizzMoveAPI = { GetRegisteredFrames = function(self, addOn) assert(self == BlizzMoveAPI and addOn == nil) return frames end,\n'
                    '  IsFrameDisabled = function(self, addOn, name) assert(self == BlizzMoveAPI and name == "WorldMapFrame") return disabled end }')
        self.assertTrue(lua.eval('MoveAnyOn()'))
        lua.execute('disabled = true')
        self.assertFalse(lua.eval('MoveAnyOn()'))      # (turned off in its options)
        lua.execute('disabled, frames = false, { CharacterFrame = "CharacterFrame" }')
        self.assertFalse(lua.eval('MoveAnyOn()'))      # (not in its list for this build)
        lua.execute('BlizzMoveAPI.GetRegisteredFrames = function() error("boom") end')
        self.assertFalse(lua.eval('MoveAnyOn()'))
        lua.execute('on = { BlizzMove = true, MoveAny = true }')
        self.assertTrue(lua.eval('MoveAnyOn()'))


class BisectTests(unittest.TestCase):
    def test_left_out_only_in_the_version_it_was_set_in(self):
        # (/openmap bisect, for the test builds: a new version starts with everything on, the parts a test left out
        # forgotten, so nobody plays on with half of OpenMap off)
        src = (ROOT / 'Map/WorldMap.lua').read_text(encoding='utf-8')
        part = src[src.index("mod.BISECT = "):src.index("local function Timed(")]
        lua = LuaRuntime(unpack_returned_tuples=True)
        lua.execute('printed = {} ns = { version = "v1", Print = function(_, m) printed[#printed + 1] = m end } mod = { db = {} }')
        lua.execute(part)
        lua.execute('mod:Bisect("Window Battlegrounds")')
        self.assertTrue(lua.eval('mod.Skipped("Window")'))
        self.assertFalse(lua.eval('mod.Skipped("Nav")'))
        lua.execute('ns.version = "v2"')
        self.assertFalse(lua.eval('mod.Skipped("Window")'))
        self.assertIsNone(lua.eval('mod.db.bisect'))
        lua.execute('mod:Bisect("Nav")')
        self.assertTrue(lua.eval('mod.Skipped("Nav")'))
        self.assertFalse(lua.eval('mod.Skipped("Battlegrounds")'))
        lua.execute('mod:Bisect("none")')
        self.assertIsNone(lua.eval('mod.db.bisect'))
        self.assertIsNone(lua.eval('mod.db.bisectVersion'))

    def test_held_window_is_left_to_its_holder(self):
        lua = load_window()
        held_scale, grip_width, released_scale, held_flag, released_flag = lua.execute('''
        UIParent.GetEffectiveScale = function() return 1 end
        mod.db.window = { "TOPLEFT", "TOPLEFT", 100, -100 }
        mod:SetupWindow(testMap)
        mod.HoldWindow("Dock", true)
        local heldFlag = mod.WindowHeld()
        -- another addon docks it: OpenMap leaves its scale alone
        testMap:SetScale(0.5)
        local heldScale = testMap:GetScale()
        -- the corner grips don't size a held window
        local grip
        for _, f in ipairs(created) do
            if f.scripts.OnMouseDown and f.scripts.OnMouseUp then grip = f break end
        end
        local w = testMap:GetWidth()
        cursorX, cursorY = 500, 300
        grip.scripts.OnMouseDown(grip)
        cursorX, cursorY = 620, 220
        grip.scripts.OnUpdate(grip)
        grip.scripts.OnMouseUp(grip)
        local gripWidth = testMap:GetWidth() - w
        -- let go: back to the saved scale
        mod.HoldWindow("Dock", false)
        return heldScale, gripWidth, testMap:GetScale(), heldFlag, mod.WindowHeld()
        ''')
        self.assertEqual(0.5, held_scale)
        self.assertEqual(0, grip_width)
        self.assertEqual(1, released_scale)
        self.assertTrue(held_flag)
        self.assertFalse(released_flag)

    def test_locked_window_hides_title_bar_and_grips(self):
        # (an addon of the player's centres the map, and a stray drag of the title bar moved it, #554)
        lua = load_window()
        shown_off, shown_on, shown_after, shown_reopened = lua.execute('''
        mod.db.lockWindow = false
        mod:SetupWindow(testMap)
        local opts = {}
        mod:WindowOptions(opts, function(info) return mod.db[info[#info]] end,
            function(info, v) mod.db[info[#info]] = v end, function() return false end)
        local movers = {}
        for _, f in ipairs(created) do
            if (f.scripts.OnDragStart) or (f.scripts.OnMouseDown and f.scripts.OnMouseUp) then movers[#movers + 1] = f end
        end
        local function Shown()
            local n = 0
            for _, f in ipairs(movers) do if f:IsShown() then n = n + 1 end end
            return n
        end
        local off = Shown()
        opts.lockWindow.set({ "lockWindow" }, true)
        local on = Shown()
        -- reopened locked: they stay hidden
        testMap.scripts.OnShow(testMap)
        local reopened = Shown()
        opts.lockWindow.set({ "lockWindow" }, false)
        return off, on, Shown(), reopened
        ''')
        self.assertEqual(3, shown_off)        # (the title bar and both corners' grips)
        self.assertEqual(0, shown_on)
        self.assertEqual(0, shown_reopened)
        self.assertEqual(3, shown_after)


class QuestLogWidthTests(unittest.TestCase):
    def test_the_window_keeps_your_size_with_the_quest_log(self):
        # (a player's report: from v0.8.16 the window shrank as the quest log closed and grew as it opened.
        # By default it keeps the size set, as up to v0.8.15, the map laid out beside the log in it)
        lua = load_window()
        closed, open_, calls, again, saved = lua.execute('''
        mod:SetupWindow(testMap)
        testMap.scripts.OnShow(testMap)
        testLog:Hide()
        testMap.width, testMap.height = 900, 620
        testMap:SetWidth(702 + 300)                 -- (Blizzard's SetQuestLogPanelShown)
        local closed = testMap.width
        testLog:Show()
        testMap.calls = {}
        testLog.scripts.OnShow(testLog)
        local open = testMap.width
        local calls = table.concat(testMap.calls, ",")
        testLog:Hide()
        testMap:SetWidth(600)                       -- (Blizzard's narrowing as it closes)
        local again = testMap.width
        testLog:Show()
        local grip = RightGrip()
        cursorX, cursorY = 500, 300
        grip.scripts.OnMouseDown(grip)
        cursorX, cursorY = 620, 220
        grip.scripts.OnUpdate(grip)
        grip.scripts.OnMouseUp(grip)
        return closed, open, calls, again, mod.db.windowSize[1]
        ''')
        self.assertEqual(900, closed)
        self.assertEqual(900, open_)                     # (not 1200: the log takes its room from the map)
        self.assertIn("Spacer,Refit", calls)            # (the map laid out beside the log, #327)
        self.assertEqual(900, again)
        self.assertEqual(1020, saved)                    # (the whole window's width, the log open)


class ZoomLevelTests(unittest.TestCase):
    """WorldMap.lua's zoom levels (OnCreateZoomLevels, after Blizzard's CreateZoomLevels), read from its source"""

    def setUp(self):
        import re
        src = (ROOT / "Map" / "WorldMap.lua").read_text(encoding="utf-8")
        fit = re.search(r"\nlocal function FitPx\(\).*?\nlocal function ScaleFor\(.*?\n", src, re.S)
        levels = re.search(r"\nlocal opening = \{\}\n.*?\nlocal function OnCreateZoomLevels\(self\)\n.*?\nend\n", src, re.S)
        assert fit and levels
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            ns = { Safe = { Finite = function(...)
                for i = 1, select("#", ...) do
                    local n = select(i, ...)
                    if type(n) ~= "number" or n ~= n or n == math.huge or n == -math.huge then return false end
                end
                return true
            end } }
            S = { Size = function() return 1000, 600 end, Rect = function() return 0.4, 0.6, 0.4, 0.6 end,
                ArtSize = function() return 1000 end, IsBuilt = function() return true end }
            function ExtrasBuilt() return true end
            function Attach() end
            function InCombatLockdown() return false end
            active, CITY_ZOOM, ZOOM_STEP = true, 4, 1.5
            sizeRetry, sizeTries, sizeGen, SIZE_TRIES = false, 0, nil, 10
            -- (the next frame's timers, run by Frame())
            timers = {}
            C_Timer = { After = function(_, fn) timers[#timers + 1] = fn end }
            function Frame() local due = timers timers = {} for _, fn in ipairs(due) do fn() end return #due end
            map = { shown = true }
            function map:IsShown() return self.shown end
            function KeepPadCursor(fn, ...) return fn(...) end
            mod = { db = { maxZoom = 2 }, instanceMapGeneration = 1 }
            sc = { width = 0, height = 0, mapID = 1428 }
            function sc:GetWidth() return self.width end
            function sc:GetHeight() return self.height end
            function sc:OnCanvasSizeChanged() ZoomLevels(self) end
            -- (Blizzard's own: a 0 px view's scale of 0 made 1)
            sc.zoomLevels, sc.baseScale = { { scale = 1, layerIndex = 1 } }, 0
        """ + fit.group(0) + levels.group(0) + "\nZoomLevels = OnCreateZoomLevels\n")

    def open_map(self, locked=True, client="Forever"):
        # #82: run the real post-hooks in the order of the game's OnShow. The stub can check
        # which fields the reset sees, but only the game can say whether they carry taint.
        import re
        src = (ROOT / "Map" / "WorldMap.lua").read_text(encoding="utf-8")
        hooks = re.search(r'\n\tmod\.SetupMapOpen\(ourReset\).*?(?=\n\tsc:HookScript)', src, re.S).group(0)
        show = re.search(r'\n\tdp\.OnShow = function\(\).*?\n\tend\n', src, re.S).group(0)
        self.lua.globals().locked, self.lua.globals().ns.Client = locked, client
        self.lua.execute("""
            function wipe(t) for k in pairs(t) do t[k] = nil end end
            function ns.Safe.Call(fn) if fn then return fn() end end
            C_ChatInfo = { InChatMessagingLockdown = function() return locked end }
            function InCombatLockdown() return fight end
            sc.width, sc.height, sc.mapID = 900, 600, 947
            map.shown, dp, trace = false, {}, ""
            function map:HookScript(name, fn) self[name] = fn end
            function hooksecurefunc(t, name, fn) t[name] = fn end
            function sc:GetCanvasScale() return 1 end
            function Extents() return function() trace = trace .. "p" return -1, 2, -1, 2 end end
            function ourReset() trace = trace .. "r" end
            function mod.FollowOnShow() trace = trace .. "f" end
            function AfterOpening() end
            function shown() end
        """ + hooks + show + """
            function Open()
                map.shown = true
                ZoomLevels(sc)
                sc:CalculateScrollExtents()
                sc:ResetZoom()
                dp.OnShow()
                sc:CalculateScrollExtents()
                sc:ResetZoom()
            end
            Open()
        """)

    def test_chat_lockdown_leaves_the_games_zoom_and_limits_until_after_show(self):
        self.open_map()
        self.assertEqual(self.lua.execute("return #sc.zoomLevels, sc.baseScale, sc.scrollXExtentsMin, trace"),
                         (1, 0, None, ""))
        self.lua.execute("map:OnShow()")
        self.assertEqual(self.lua.execute("return sc.baseScale > 0, #sc.zoomLevels > 1, sc.scrollXExtentsMin, trace"),
                         (True, True, -1, "prf"))
        self.assertEqual(self.lua.execute('sc:ResetZoom() return trace'), "prfr")
        self.assertEqual(self.lua.execute('map:OnHide() Open() return trace'), "prfr")

    def test_no_deferred_reset_outside_lockdown_or_on_retail(self):
        for locked, client in ((False, "Forever"), (True, "Retail")):
            with self.subTest(locked=locked, client=client):
                self.open_map(locked, client)
                self.assertEqual(self.lua.execute("return #sc.zoomLevels > 1, trace"), (True, "prfpr"))
                self.lua.execute("if map.OnShow then map:OnShow() end")
                self.assertEqual(self.lua.eval("trace"), "prfpr")

    def test_pending_levels_are_discarded_on_hide_or_a_different_host(self):
        self.open_map()
        self.assertEqual(self.lua.execute("sc.mapID = 1428 map:OnShow() return #sc.zoomLevels"), 1)
        self.lua.execute('map:OnHide() trace = "" Open() map:OnHide() map:OnShow()')
        self.assertEqual(self.lua.execute("return #sc.zoomLevels, trace"), (1, ""))

    def test_combat_starting_before_the_post_hook_keeps_the_games_view(self):
        self.open_map()
        self.assertEqual(self.lua.execute("fight = true map:OnShow() return #sc.zoomLevels, trace, afterCombat, resetDue"),
                         (1, "", True, True))

    def test_a_hidden_resize_does_not_replay_an_extra_reset_after_lockdown(self):
        self.open_map()
        self.lua.execute("""
            map:OnHide()
            map.shown = false
            ZoomLevels(sc)
            sc:CalculateScrollExtents()
            sc:ResetZoom()
            locked = false
            Open()
            map:OnShow()
        """)
        self.assertEqual(self.lua.eval("trace"), "prfpr")

    def test_a_view_of_no_size_leaves_blizzards_levels(self):
        # (#698: Blizzard's OnShow sets the map while the view is 0 px across; levels of scale 0 had its
        # ResetZoom's SetScale(0) stop the opening, "Scale must be > 0" on almost every opening. By Mortivius)
        first = self.lua.execute("ZoomLevels(sc) return sc.zoomLevels[1].scale")
        self.assertEqual(1, first)
        scales, base = self.lua.execute("""
            sc.width, sc.height = 900, 600
            ZoomLevels(sc)
            local out = {}
            for i, l in ipairs(sc.zoomLevels) do out[i] = l.scale end
            return table.concat(out, ","), sc.baseScale
        """)
        self.assertGreater(len(scales.split(",")), 1)
        self.assertTrue(all(float(x) > 0 for x in scales.split(",")), scales)
        self.assertGreater(base, 0)

    def test_the_levels_come_once_the_view_has_a_size(self):
        # (#738: nothing of Blizzard's laid the view out again as the window got its size, so its levels
        # stood and the wheel was held in their range. Ours a frame on)
        n = self.lua.execute("ZoomLevels(sc) ZoomLevels(sc) return #timers")
        self.assertEqual(1, n)                        # (one pass asked for, not one a call)
        self.lua.execute("sc.width, sc.height = 900, 600")
        self.lua.execute("Frame()")
        count, first = self.lua.execute("return #sc.zoomLevels, sc.zoomLevels[1].scale")
        self.assertGreater(count, 1)
        self.assertGreater(first, 0)
        self.assertEqual(0, self.lua.execute("return Frame()"))

    def test_a_view_that_never_gets_a_size_stops_asking(self):
        runs = self.lua.execute("ZoomLevels(sc) local n = 0 while Frame() > 0 do n = n + 1 end return n")
        self.assertEqual(10, runs)
        self.assertEqual(1, self.lua.execute("return sc.zoomLevels[1].scale"))
        # (the next opening has its own)
        self.assertEqual(1, self.lua.execute("mod.instanceMapGeneration = 2 ZoomLevels(sc) return #timers"))

    def test_no_pass_for_a_closed_map(self):
        self.lua.execute("ZoomLevels(sc) map.shown = false sc.width, sc.height = 900, 600 Frame()")
        self.assertEqual(1, self.lua.execute("return #sc.zoomLevels"))


if __name__ == "__main__":
    unittest.main()
