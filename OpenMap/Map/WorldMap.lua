--------------------------------------------------------------------------------
-- OpenMap: Blizzard's world map (quest log, controls, Questie) with every
-- zone stitched into one canvas (ns.MapStitch). More map helpers are in
-- Extras.lua, Flights.lua, Townsfolk.lua, Panel.lua, Paint.lua and Gamepad.lua.
--
-- On the world, continent and zone maps:
--   * the stitched art is a layer just above Blizzard's map art, under its pins
--   * zoom runs from the whole world down to street level, anchored at the cursor
--   * panning runs past the map's edge into its neighbours
--   * once the view settles, the map underneath quietly becomes the zone (or
--     continent) you're looking at, so quest areas, coordinates and the zone
--     name always match what's on screen
--   * left-click zooms into the place under the cursor, right-click out a level
-- Other maps (dungeons, battlegrounds) behave as Blizzard made them (a battleground's zooms, with
-- its minimap's detail: Battlegrounds.lua).
--------------------------------------------------------------------------------

local _, ns = ...
local S = ns.MapStitch
local WORLD = S.WORLD

local mod = ns:NewModule("worldmap", {
	defaults = {
		enabled = true,
		autoSwitch = true,      -- the map underneath follows what you're looking at
		followPlayer = false,   -- Follow mode, the player's to turn on (Find me's right-click, /openmap follow): the view follows you
		hoverHighlight = false, -- Blizzard's glow on the zone under the cursor (on the stitched map)
		icons = true,           -- dungeon and raid entrances
		boats = true,           -- boat docks and routes
		zeppelins = true,       -- zeppelin towers (Horde's) and routes
		flight = true,
		hideWorldPinsInInstances = false,
		playerArrow = true,     -- your own arrow on the world map (off: find your way old-school; the party still shows)
		playerArrowScale = 1,   -- your own arrow at this times its own size (ARROW_SCALE)
		playerArrowOnTop = false, -- your arrow (OpenMap's own) a strata over the map's view, above every map icon
		iconsFrom = 0,          -- the places' icons from this zoom (ICONS_FROM; 1: the whole world); 0: each from its own (Auto)
		iconScale = 1,          -- OpenMap's icons at this times their own size (ICON_SCALE)
		brightness = 1,         -- brightness of the whole stitched map; icons keep their own colour
		darkening = 1,          -- how dark darkened unexplored areas are (0..1 of the full shade)
		darkenColor = false,    -- their shade's colour, { r, g, b } (false: the game-like dark one)
		routes = false,         -- boat and zeppelin routes
		foundOnly = false,      -- dungeons, docks and towers only once explored there; flight masters once learned
		colorMatch = 1,         -- how far zone borders move to the shared palette
		desaturate = 0.1,
		unexplored = "show",    -- areas not explored yet: "show", "dim" or "hide"
		gapFills = true,        -- the gaps between zones painted by hand (art/drawn/gaps)
		maxZoom = 48 * (ns.ClientMaps and ns.ClientMaps.zoom or 1),   -- x the whole-world view (MAX_ZOOM: what it can
		                        --  be set to; a world of smaller zones goes as much further: Data\<client>\Client.lua)
		chart = false,          -- Santiago Reyes's sea chart round the world (Chart.lua)
		padMap = false,         -- OpenMap's map with the Gamepad UI on too (Gamepad.lua binds B and full screen; a test)
		padView = false,        -- with the Gamepad UI on, OpenMap's map over Blizzard's on a frame of its own (PadView.lua; a test)
	},
})

-- (dungeons, boats and zeppelins were one switch, `icons`: an old save's choice carried to each)
function mod.Migrate(db)
	if db.boats == nil and db.icons ~= nil then db.boats, db.zeppelins = db.icons, db.icons end
	-- (friends and guild were one switch too, `friends`, and its menu row's id: the friends row keeps
	-- that id, and a save's single choice carries to the guild's switch too)
	if db.guild == nil then db.guild = db.friends end
	-- ("Fade icons while zooming" off from v0.8.6, once for every save: the defaults were written into each
	-- save, so one never touched has it on all the same; turned on again after this, it stays on)
	if not db.zoomHidePinsOff then db.zoomHidePins, db.zoomHidePinsOff = false, true end
	-- (Soften and paper grain off from v0.8.10, once for every save: its blur rests while the map moves, so the
	-- map went soft each time it stopped, which players took for the map going blurry; turned on again, it stays)
	if not db.softenOff then db.soften, db.softenOff = false, true end
	-- (the dungeon's map's tab beside the quest log isn't kept from v0.8.10: always your quests first)
	db.dungeonDockTab = nil
end

local ICONS_FROM = { 0, 20, 0.5 }   -- iconsFrom's least (0: Auto), most, step (zoom: times the whole-world view)
mod.ICONS_FROM = ICONS_FROM
local ICON_SCALE = { 0.6, 2, 0.05 } -- iconScale's least, most, step
mod.ICON_SCALE = ICON_SCALE
local ARROW_SCALE = { 0.6, 2.5, 0.05 } -- playerArrowScale's least, most, step
mod.ARROW_SCALE = ARROW_SCALE

local ZOOM_STEP = 1.25          -- each wheel notch
local MAX_ZOOM = { 16, 192, 8 } -- the deepest zoom's setting: least, most, step (the minimap's own detail runs out
                                --  near 48; past it the painted map and the minimap are only enlarged)
mod.MAX_ZOOM = MAX_ZOOM
local ENTER, LEAVE = 0.9, 0.7   -- switch into a map at this share of its fit zoom; leave it below that
local ART_RANGE = 80            -- frame levels the stitched art needs
local PLAYER_ABOVE = 8500       -- the player's arrow: this many levels over the view, over every icon (Questie's,
                                --  lifted over the art, and other addons' at fixed levels), under a dungeon's map (+8800)

local map, sc
local active = false            -- the current map is stitched
local switching = false         -- we're changing the map ourselves
local userMoved = false         -- the view moved since Blizzard last showed a map (only then do we follow it)
local wheelMode, scalingMode    -- Blizzard's, to put back on other maps
local levelCount                -- how many zoom levels are ours (other addons add steps past them: trimmed)

--------------------------------------------------------------------------------
-- Geometry: "zoom" 1 = the whole world fits the view
--------------------------------------------------------------------------------

local function Stitchable(mapID)
	if not mapID then return false end
	if mapID == WORLD then return true end
	local info = C_Map.GetMapInfo(mapID)
	if not info then return false end
	if info.mapType ~= Enum.UIMapType.Continent and info.mapType ~= Enum.UIMapType.Zone then return false end
	return S.Rect(mapID) ~= nil and S.ArtSize(mapID) ~= nil and S.Stitched(mapID, true)   -- (a client's own list: Stitch.lua)
end

-- view px per world unit when the whole world fits
local function FitPx()
	local W, H = S.Size()
	return math.min(sc:GetWidth() / W, sc:GetHeight() / H)
end

-- the least zoom: the whole world fits the view (1), or with the sea chart, the chart does (further out)
local function LeastZoom()
	return S.Chart and S.Chart.on and S.Chart.LeastZoom(sc:GetWidth(), sc:GetHeight(), FitPx()) or 1
end

-- host canvas units per world unit
local function K(mapID)
	local W = S.Size()
	local l, r = S.Rect(mapID)
	return S.ArtSize(mapID) / ((r - l) * W)
end

local function ZoomFor(mapID, scale) return scale * K(mapID) / FitPx() end

-- the zoom the layers fade by (Stitch.lua's S.SetZoom, Close.lua's S.SetView): by how much of the
-- world is in view, its area, not how far it is from fitting it. A view the world map's shape (3:2)
-- is the same; a tall one (or a very wide one) fits the world across its narrow side and shows much
-- more of it the other way, so at the same zoom the zones would come in while it still shows a
-- continent's worth of map. On a world of smaller zones (retail's twelve continents) by as much less
-- (ns.ClientMaps.zoom), so each layer comes in on a zone the size it does on WoW Forever's
local function DetailK()
	local W, H = S.Size()
	local w, h = sc:GetWidth(), sc:GetHeight()
	local k = ns.ClientMaps and ns.ClientMaps.zoom or 1
	if not W or w <= 0 or h <= 0 then return 1 / k end
	return math.min(w / W, h / H) / math.sqrt(w * h / (W * H)) / k
end
local function ScaleFor(mapID, zoom) return zoom * FitPx() / K(mapID) end

-- the zoom at which `mapID` just fits the view
local function FitZoom(mapID)
	local W, H = S.Size()
	local l, r, t, b = S.Rect(mapID)
	local z = math.min(sc:GetWidth() / ((r - l) * W), sc:GetHeight() / ((b - t) * H)) / FitPx()
	return ns.Safe.Finite(z) and z > 0 and z or 1                 -- (the map 0 px across yet: 0 / 0)
end

-- world point (normalized) <-> the current map's normalized point
local function ToWorld(mapID, x, y)
	local l, r, t, b = S.Rect(mapID)
	return l + x * (r - l), t + y * (b - t)
end
local function FromWorld(mapID, u, v)
	local l, r, t, b = S.Rect(mapID)
	return (u - l) / (r - l), (v - t) / (b - t)
end

-- the view: world centre (normalized) and zoom
-- the own view in a fight (OwnView.lua): { on, scale, x, y (the host map's, as Blizzard's scroll), u, v, zoom }
local own = { on = false }
mod.own = own
local function CanvasScale() return own.on and own.scale or sc:GetCanvasScale() end
local function View()
	local mapID = map:GetMapID()
	local x, y
	if own.on then x, y = own.x, own.y
	else x, y = sc:GetCurrentScrollX() or 0.5, sc:GetCurrentScrollY() or 0.5 end
	if not ns.Safe.Finite(x, y) then x, y = 0.5, 0.5 end          -- (a scroll left NaN: the map's middle, #261)
	local u, v = ToWorld(mapID, x, y)
	local zoom = ZoomFor(mapID, CanvasScale())
	if not ns.Safe.Finite(zoom) or zoom <= 0 then zoom = 1 end    -- (the map 0 px across yet)
	return u, v, zoom
end

-- puts the view at once (Blizzard's InstantPanAndZoom drifts the pan toward the old one)
local openStart, Part             -- (timing an opening: below)

-- the Lua garbage each part makes (KB, added up), for the debug overlay (Debug.lua): counted
-- only while it's on. (A collection during a part makes it read low, never high)
local garbage = {}
mod.garbage = garbage
local function Before() return mod.db.debugOverlay and collectgarbage("count") or nil end
local function After(name, before)
	if not before then return end
	local d = collectgarbage("count") - before
	if d > 0 then garbage[name] = (garbage[name] or 0) + d end
end
local BLOB_PINS = { "QuestBlobPinTemplate", "ScenarioBlobPinTemplate", "BonusObjectiveBlobPinTemplate" }
-- /openmap bench (Bench.lua): each part's time, added up while it runs (S.bench, ms)
local function Clock() return S.bench and debugprofilestop and debugprofilestop() end
local function Clocked(name, t0)
	if t0 and S.bench then S.bench[name] = (S.bench[name] or 0) + debugprofilestop() - t0 end
end

-- In combat the canvas holds a protected pin (the group members'), so a scale or scroll set on it from
-- OpenMap's code can be refused. The view is then laid out at what the canvas kept: the art, every
-- addon's icons and the zoom levels picked from it all agree (with the scale it was told and not the
-- one it has, the art was laid out for one and drawn at the other: stretched, half missing). The view
-- asked for waits, and is put up as combat ends (mod.FlushWaitingView)
local waitingView                 -- { mapID, scale, x, y }: a view the canvas refused in combat
local resetDue = false           -- Blizzard reset its view in a fight: OpenMap's put up as it ends (mod.ResetDue)
local afterCombat = false         -- something of Blizzard's map left as it was in a fight: put right as it ends
local afterFight                  -- the view a fight ended on: { u, v, zoom, at = GetTime() } (mod.CombatOver)
local AFTER_FIGHT = 2             -- seconds after it that the game's resets keep it (its map laid out again then)
local viewOwner = {}              -- (its event handler's key)
-- Blizzard's own scale changes (its reset as the map opens, to the whole world) are laid out a frame later,
-- unless OpenMap's view follows first (SetView, from the reset's hook): each layout of the icon sets hid
-- and showed them all again, and the opening did it twice (#293: "scale changed" 328 ms to 0)
local viewSetting, scaleWaiting = false, false
local ApplyZoom                   -- (below)
local function Kept(want, have) return have and math.abs(have - want) > math.max(1e-3, math.abs(want) * 1e-3) end
local function SetView(scale, x, y)
	-- (never a view that isn't one: NaN or a zero scale, from a size of 0 while the map is laid out, stuck
	-- the map on a blank view, every later view worked out from it NaN too: #260 #261 #263)
	if not ns.Safe.Finite(scale, x, y) or scale <= 0 then return end
	-- (in combat nothing of Blizzard's map is written from here: a field OpenMap sets is read by the game's own
	-- code as the map opens, and that taints it, so the quest log's protected calls were blocked and the
	-- objective tracker stopped updating: #345 #347 #368. The view waits for combat's end, FlushWaitingView)
	if InCombatLockdown() then
		waitingView = { mapID = map:GetMapID(), scale = scale, x = x, y = y }
		-- (the own view up, OwnView.lua: the view is OpenMap's own frames', moved there; Blizzard's untouched.
		-- Not up yet, the map opened in the fight before it was stitched: up now, at the canvas's view)
		if not own.on and mod.OwnViewStart then mod.OwnViewStart() end
		if own.on then
			own.scale, own.x, own.y = scale, x, y
			own.u, own.v = ToWorld(map:GetMapID(), x, y)
			own.zoom = ZoomFor(map:GetMapID(), scale)
			if mod.OwnViewPlace then mod.OwnViewPlace() end
			if ApplyZoom then ApplyZoom() end
		end
		return
	end
	local wantScale, wantX, wantY = scale, x, y
	sc.currentScale, sc.targetScale, sc.zoomTarget = scale, scale, scale
	sc.Child:SetScale(scale)
	local refused = false
	sc:CalculateScrollExtents()
	x = Clamp(x, sc.scrollXExtentsMin, sc.scrollXExtentsMax)
	y = Clamp(y, sc.scrollYExtentsMin, sc.scrollYExtentsMax)
	sc.targetScrollX, sc.targetScrollY, sc.currentScrollX, sc.currentScrollY = x, y, x, y
	sc:SetNormalizedHorizontalScroll(x)
	sc:SetNormalizedVerticalScroll(y)
	waitingView = refused and { mapID = map:GetMapID(), scale = wantScale, x = wantX, y = wantY } or nil
	local start = openStart and debugprofilestop and debugprofilestop()
	local g, t0 = Before(), Clock()
	viewSetting = true
	map:OnCanvasScaleChanged()
	viewSetting, scaleWaiting = false, false
	After("pins (all addons)", g)
	Clocked("every addon's pins rescaled", t0)
	if start then Part("icons rescaled (all addons)", debugprofilestop() - start) end
	-- Blizzard's quest areas (blobs) redraw for a new scale in their own next OnUpdate, which can
	-- come before this in the next frame: a frame behind all through a zoom. Redrawn now, each one's
	-- place on screen worked out first (GetRect: the game otherwise works it out only when it next lays
	-- the frames out, and an area drawn from the last step's place trailed the zoom and sprang back)
	g, t0 = Before(), Clock()
	sc.Child:GetRect()
	for _, template in ipairs(BLOB_PINS) do
		for pin in map:EnumeratePinsByTemplate(template) do
			if pin:IsShown() and pin.Refresh then
				pin:GetRect()
				pin:Refresh()
			end
		end
	end
	if mod.UsualQuestAreaMoved then mod.UsualQuestAreaMoved() end   -- (OpenMap's icons' area: PadView.lua)
	After("quest areas", g)
	Clocked("quest areas", t0)
	sc:MarkAreaTriggersDirty()
	sc:MarkViewRectDirty()
end

-- the view centred on a world point (normalized) at `zoom`, at once
local function ShowWorld(u, v, zoom)
	local mapID = map:GetMapID()
	local x, y = FromWorld(mapID, u, v)
	SetView(ScaleFor(mapID, zoom), x, y)
end

--------------------------------------------------------------------------------
-- Zoom animation. Ours, not Blizzard's: Blizzard eases zoom and pan separately
-- (the point under the cursor zigzags) and won't pan while zooming out. Each
-- frame we work out the view exactly, so the point under the cursor stays put,
-- and a drag mid-zoom just carries that point with the cursor.
--   anchor: wheel zoom about a world point held at a view offset
--   glide:  click zoom from one view to another, as one zoom about a fixed point
--------------------------------------------------------------------------------

local ZOOM_RATE = 14            -- the wheel zoom's approach, per second (in log zoom)
local GLIDE_TIME = 0.4
local anim                      -- the running animation, or nil

-- the gamepad's cursor on the map (Blizzard's SoftCursor, in gamepad mode), in screen px as
-- GetCursorPosition: while it's what's in use. That's from when it shows or moves until the
-- mouse moves over the map (as Blizzard's own map labels judge it); nil otherwise
local padX, padY                -- the mouse when the pad's cursor showed or last moved
local padTilt = 0               -- the zoom stick's tilt as last read (PadStickTilt), -1 to 1
local function PadFocus()
	local soft = _G.SoftCursor
	if not (soft and soft:IsShown() and InputUtil and InputUtil.IsGamepadUIEnabled and InputUtil.IsGamepadUIEnabled()) then
		return false
	end
	-- (Blizzard keeps its cursor up while the pad is on the quest log, to come back to: it's the map's
	-- only while the map has the pad, as Blizzard's own IsCanvasGamepadFocus judges it)
	return not (map and map.IsCanvasGamepadFocus) or map:IsCanvasGamepadFocus() and true or false
end
local function PadCursor()
	if not PadFocus() then padX = nil return end
	local soft = _G.SoftCursor
	local mx, my = GetCursorPosition()
	if not padX or soft:IsMoving() or (sc.gamepadZoom or 0) ~= 0 or padTilt ~= 0 then
		padX, padY = mx, my
	elseif (mx ~= padX or my ~= padY) and sc:IsMouseOver() then
		return
	end
	local l, b, w, h = soft:GetRect()
	if not l then return end
	local es = soft:GetEffectiveScale()
	return (l + w / 2) * es, (b + h / 2) * es
end

-- Blizzard puts the gamepad's cursor back in the middle of the map whenever the canvas changes
-- (its scroll container's OnCanvasSizeChanged: RefreshBounds, ResetPosition). OpenMap changes the
-- map underneath as you look round (and lays the canvas out again), so the cursor is put back where
-- it was, as the cursor places itself (SoftCursorMixin:OnUpdate), within its new bounds
local function KeepPadCursor(fn, ...)
	local soft = _G.SoftCursor
	local x, y
	if soft and soft:IsShown() then x, y = soft:GetCenter() end
	local a, b = fn(...)
	if x and soft:IsShown() then
		if soft.bounds and soft.bounds.ClampPointInBounds then x, y = soft.bounds:ClampPointInBounds(x, y) end
		soft:ClearAllPoints()
		soft:SetPoint("CENTER", UIParent, "BOTTOMLEFT", x, y)
	end
	return a, b
end
mod.KeepPadCursor = KeepPadCursor

-- in combat in the gamepad's UI: a map change of OpenMap's then would have Blizzard set the map's
-- gamepad bindings again (its footer, OnMapChanged) from OpenMap's code, which the game blocks in
-- combat, leaving the pad's buttons wrong. Such changes wait (Dungeons.lua)
function mod.PadCombat()
	return InCombatLockdown() and InputUtil and InputUtil.IsGamepadUIEnabled and InputUtil.IsGamepadUIEnabled() or false
end

-- the game's Gamepad UI is on (its controller mode)
local function PadUI()
	return InputUtil and InputUtil.IsGamepadUIEnabled and InputUtil.IsGamepadUIEnabled() and true or false
end
mod.PadUI = PadUI

-- the cursor in view px from the view's centre (y down)
local function CursorOffset()
	local x, y = PadCursor()
	if not x then x, y = GetCursorPosition() end
	local es = sc:GetEffectiveScale()
	return x / es - (sc:GetLeft() + sc:GetWidth() / 2), (sc:GetTop() - sc:GetHeight() / 2) - y / es
end

-- world units (normalized) per view px at `zoom`
local function PerPx(zoom)
	local W, H = S.Size()
	local px = FitPx() * zoom
	return 1 / (W * px), 1 / (H * px)
end

-- the deepest zoom at (u, v): further in a city, whose map is small (its own map, and outdoors
-- the minimap, carry the detail there)
local CITY_ZOOM = 1.5
-- and over a cave or a dungeon's entrance area (Close.lua), on in till its map fills this much of the
-- view: past the deepest zoom, which leaves most caves a speck (their map is drawn finer than the
-- land's), though in step with it (a low setting stays lower) and no deeper than a city's goes at the
-- deepest setting
local CAVE_FILL = 0.9
local CAVE_DEEPER = 6
local CAVE_ZOOM_MOST = MAX_ZOOM[2] * CITY_ZOOM
local function MaxZoomAt(u, v)
	local most = mod.db.maxZoom * ((u and S.InCity and S.InCity(u, v)) and CITY_ZOOM or 1)
	if u and S.CaveRectAt then
		local u0, v0, u1, v1 = S.CaveRectAt(u, v)
		if u0 then
			local W, H = S.Size()
			local fit = math.min(sc:GetWidth() / ((u1 - u0) * W), sc:GetHeight() / ((v1 - v0) * H)) / FitPx()
			most = math.max(most, math.min(CAVE_ZOOM_MOST, mod.db.maxZoom * CAVE_DEEPER, fit * CAVE_FILL))
		end
	end
	return most
end

-- Follow mode: while the view is on you (the map opened on you, or Find me), it stays centred on you as
-- you move and as you zoom. A drag, a click that zooms the map, a glide somewhere else (a quest, a pin,
-- the search) or another map put up stops it; Find me starts it again. Off altogether with a right-click
-- on Find me, or /openmap follow (mod.db.followPlayer).
-- The zoom it was following you at as it stopped (or as the map closed) is kept (mod.db.followZoom), and
-- the map always opens following you at it, straight there (Nav.lua's SavedView, FollowOnShow), however
-- it was left.
local following = false
local followOpenUntil = 0       -- (frames left; 0: not opening, or the user has moved the map since)
-- (the rest in one table: this file's main chunk is near Lua 5.1's 200 locals)
local follow = {
	held = false,               -- the button pressed on the map while following: it waits (a drag or a click that zooms stops it; any other click lets it go on)
	ON_OPEN = 0.15,             -- the map opens following you when you're this near its middle (a share of the half view)
	OPEN_FRAMES = 30,           -- frames drawn after the map opens that Follow mode goes on once the view is on you (frames,
	                            --  not seconds: the first opening builds the map, one frame of a second or more)
	EASE = 18,                  -- the ease's approach, per second (FollowStep)
	closedOn = nil,             -- the map underneath as the map closed (Blizzard reopens on it first: FollowResetView)
	openSince = nil,            -- (GetTime() of the opening's first frame drawn: the look lasts OPEN_FRAMES and a second)
	atZoom = nil,               -- the zoom it's following you at (FollowZoomNow)
	lit = false,                -- (Find me's look as last shown: lit or not)
}

-- Inside a dungeon (an instance, or a dungeon's map over the world's: NeedRoll's or OpenMap's own) Follow
-- mode isn't there at all: the map opens, resets and is moved as it does without it, Find me is as it was.
-- The setting and the zoom kept stay as they are, for when you're out again
local function InDungeon() return (IsInInstance and IsInInstance()) or mod.instanceWorldHidden or false end
local function FollowHere() return mod.db.followPlayer == true and not InDungeon() end
mod.FollowHere = FollowHere
mod.FollowInDungeon = InDungeon

-- where you are on the world (normalized), or nil (in an instance, or a place the map doesn't cover); nil
-- too where Follow mode isn't (FollowHere): everything it does starts from here
local function PlayerWorldNow()
	if not FollowHere() then return end
	local best = ns.Safe.Call(C_Map.GetBestMapForUnit, "player")
	if not best or not S.Rect(best) then return end
	local p = ns.Safe.Call(C_Map.GetPlayerMapPosition, best, "player")
	if not p then return end
	local x, y = ns.Safe.XY(p)
	if ns.Safe.IsSecret(x) or ns.Safe.IsSecret(y) or not x or not y or (x == 0 and y == 0) then return end
	return ToWorld(best, x, y)
end

-- the point the view follows (you), or nil when it isn't following
local function FollowPoint()
	if not (following and active) then return end
	return PlayerWorldNow()
end

-- the view's centre moved to a world point (normalized) at the zoom it's at: the scroll alone, as a drag moves
-- it. The scale isn't set, so no map data provider is told it changed (every addon's pins laid out again:
-- #411 #413). In a fight only OpenMap's own view moves (OwnView.lua); Blizzard's map isn't written then (#345),
-- and the view is put up on it as combat ends (waitingView, FlushWaitingView)
local function FollowScroll(u, v)
	local mapID = map:GetMapID()
	local x, y = FromWorld(mapID, u, v)
	if not ns.Safe.Finite(x, y) then return end
	if InCombatLockdown() then
		if not own.on then return end
		own.x, own.y, own.u, own.v = x, y, u, v
		waitingView = { mapID = mapID, scale = own.scale, x = x, y = y }
		if mod.OwnViewPlace then mod.OwnViewPlace() end
	else
		x = Clamp(x, sc.scrollXExtentsMin, sc.scrollXExtentsMax)
		y = Clamp(y, sc.scrollYExtentsMin, sc.scrollYExtentsMax)
		sc.currentScrollX, sc.targetScrollX, sc.currentScrollY, sc.targetScrollY = x, x, y, y
		sc:SetNormalizedHorizontalScroll(x)
		sc:SetNormalizedVerticalScroll(y)
		sc:MarkAreaTriggersDirty()
		sc:MarkViewRectDirty()
	end
	if mod.RefreshView then mod.RefreshView() end   -- (ApplyView: OpenMap's art for the view, as a drag's pan does)
end

-- each frame with no zoom or glide running: the view eased onto you (follow.EASE: the steps of where the game
-- says you are, and of frame times, smoothed out; a few pixels behind you at a run). Moved by fractions of a
-- pixel, every frame: by whole pixels it went in jerks. Far off (a jump, a teleport), straight onto you
local function FollowStep(elapsed)
	if follow.held then return end    -- (a press: a drag or a zoom may be starting)
	-- (a view refused in combat waits for its end: not asked again each frame. Follow mode's own in a fight is
	-- the own view's, FollowScroll)
	if waitingView and not InCombatLockdown() then return end
	local fu, fv = FollowPoint()
	if not fu then return end
	local u, v, zoom = View()
	local pu, pv = PerPx(zoom)
	local dx, dy = (fu - u) / pu, (fv - v) / pv   -- (in pixels)
	if math.abs(dx) < 0.05 and math.abs(dy) < 0.05 then return end
	if math.abs(dx) < 200 and math.abs(dy) < 200 and elapsed then
		local k = 1 - math.exp(-elapsed * follow.EASE)
		if math.abs(dx) * k > 0.05 or math.abs(dy) * k > 0.05 then fu, fv = u + (fu - u) * k, v + (fv - v) * k end
	end
	FollowScroll(fu, fv)
	userMoved = true
end

-- the zoom Follow mode is following you at, noted each frame (Animate): kept as it stops or the map closes. Not
-- read from the view then: another map put up (the world's) has moved the view already, and that zoom was kept
local function FollowZoomNow()
	return anim and anim.mode == "anchor" and anim.target or follow.atZoom or select(3, View())
end
-- Follow mode stops (a drag, a click that zooms, a glide or a map put up): the zoom it was following
-- you at, right before, is kept for the next opening. A wheel zoom under way counts at the zoom it's going to
local function StopFollowing()
	if following and active then
		local zoom = FollowZoomNow()
		if ns.Safe.Finite(zoom) and zoom > 0 then mod.db.followZoom = zoom end
	end
	following = false
	follow.atZoom = nil
end
mod.StopFollowing = StopFollowing   -- (Setup reaches it here: it is at Lua 5.1's 60 upvalues)

-- the map just opened: Follow mode goes on as soon as the view is on you. Blizzard and Nav.lua put the view
-- up as the map opens, maybe a frame or two after it shows (its reset, another map put up after it): looked
-- at each frame for a moment, not once. A drag, a click or a glide of the user's ends the look (followOpenUntil)
local function FollowOpenCheck()
	if following or followOpenUntil == 0 then return end
	if not map:IsShown() or not FollowHere() then followOpenUntil = 0 return end
	if not active then return end
	follow.openSince = follow.openSince or GetTime()
	if followOpenUntil > 1 then followOpenUntil = followOpenUntil - 1
	elseif GetTime() - follow.openSince > 1 then followOpenUntil = 0 return end
	if anim then return end
	local fu, fv = PlayerWorldNow()
	if not fu then return end
	local id = map:GetMapID()
	local zone = ns.Safe.Call(C_Map.GetBestMapForUnit, "player")
	local display = MapUtil and MapUtil.GetDisplayableMapForPlayer and ns.Safe.Call(MapUtil.GetDisplayableMapForPlayer)
	-- (your map, or the one the map was left on, which it reopens on before yours: a continent, after a drag
	-- out over the sea. Not another map put up for something else)
	if id ~= zone and id ~= display and id ~= follow.closedOn then return end
	local u, v, zoom = View()
	local hu, hv = mod.ViewHalfExtents(zoom)
	if math.abs(fu - u) <= hu * follow.ON_OPEN and math.abs(fv - v) <= hv * follow.ON_OPEN then following = true return end
	-- (not on you, on your map, untouched: the view the opening should have had, if it's Follow mode's, put up
	-- now. The first opening builds the map, and the view put up as it opens can be the whole zone then)
	local yours = (id == zone or id == display) and id or nil   -- (the map left on: the view your map would have)
	local ou, ov, oz = mod.FollowOpenView(yours, zoom)
	if not ou then return end
	ShowWorld(ou, ov, Clamp(oz, LeastZoom(), MaxZoomAt(ou, ov)))
	userMoved = true
	following = true
	follow.atZoom = Clamp(oz, LeastZoom(), MaxZoomAt(ou, ov))
end

-- wheel: zoom about the point under the cursor (zooming in never takes it out: deep over a cave,
-- with the cursor moved off it)
local function ZoomAtCursor(factor)
	if not following then followOpenUntil = 0 end   -- (the user zooms the map as it opens: Follow mode doesn't go on by itself now)
	local u, v, zoom = View()
	local sx, sy = CursorOffset()
	local pu, pv = PerPx(zoom)
	-- (following you: the zoom is about you, in the middle, not the cursor)
	local fu, fv = FollowPoint()
	if fu then u, v, sx, sy = fu, fv, 0, 0 end
	local from = anim and anim.mode == "anchor" and anim.target or zoom
	local most = MaxZoomAt(u + sx * pu, v + sy * pv)
	if factor > 1 then most = math.max(most, from) end
	local target = Clamp(from * factor, LeastZoom(), most)
	anim = { mode = "anchor", u = u + sx * pu, v = v + sy * pv, sx = sx, sy = sy, target = target }
	userMoved = true
end

-- glides the view to a world point (normalized) at `zoom`
local function GlideTo(u, v, zoom)
	StopFollowing()                 -- (somewhere else: Find me follows again after its glide)
	followOpenUntil = 0
	local u0, v0, z0 = View()
	anim = { mode = "glide", u0 = u0, v0 = v0, z0 = z0, u1 = u, v1 = v,
		z1 = Clamp(zoom, LeastZoom(), MaxZoomAt(u, v)), t = 0 }
	userMoved = true
end

-- the gamepad's zoom stick: a steady rate in log zoom, about its cursor (Blizzard's adds a fixed
-- scale a second, which at the stitched map's depths is too slow zoomed in, too fast out)
local PAD_ZOOM_RATE = 1.8       -- per second at full tilt (in log zoom: 6x a second)
local PAD_DEAD = 0.05           -- the zoom stick's tilt below which it's at rest

-- With the Gamepad UI (Options' padMap) the zoom stick is read from the controller itself. Blizzard
-- binds it to the map's zoom (GamepadZoom: sc.gamepadZoom) through its binding stack, but on OpenMap's
-- map those bindings are made again from OpenMap's map changes (the footer's Refresh in OnMapChanged),
-- so the stick can end up on the quest log's scrolling (SmartNavigation's), which refuses to run then
-- ("Interface action failed because of an AddOn") and the map never zooms. Reading the stick takes no
-- binding at all. nil: not to be read (no Gamepad UI, or the game doesn't give it): sc.gamepadZoom then
local function PadStickTilt()
	if not (PadUI() and C_GamePad and C_GamePad.GetDeviceMappedState and C_GamePad.StickIndexToConfigName) then
		return nil
	end
	local ok, state = pcall(C_GamePad.GetDeviceMappedState)
	if not ok or type(state) ~= "table" then return nil end
	local count, sticks = ns.Safe.Value(state.stickCount), ns.Safe.Value(state.sticks)
	if type(count) ~= "number" or type(sticks) ~= "table" then return nil end
	for i = 1, count do
		if C_GamePad.StickIndexToConfigName(i - 1) == "Camera" then   -- (0 based; Blizzard's right stick)
			local stick = sticks[i]
			local y = type(stick) == "table" and ns.Safe.Value(stick.y)
			if type(y) ~= "number" then return nil end
			if math.abs(y) < PAD_DEAD then return 0 end
			local tilt = math.min(math.abs(y), 1) ^ 1.8               -- (Blizzard's curve, GetZoomVelocityFromMagnitude)
			return y >= 0 and tilt or -tilt
		end
	end
	return nil
end
mod.PadStickTilt = PadStickTilt   -- (PadView.lua's zoom too)

-- tilt: the zoom stick, -1 (out) to 1 (in)
local function PadZoom(elapsed, tilt)
	local u, v, zoom = View()
	local sx, sy = CursorOffset()
	local pu, pv = PerPx(zoom)
	local cu, cv = u + sx * pu, v + sy * pv
	anim = nil
	userMoved = true
	local most = MaxZoomAt(cu, cv)
	if tilt > 0 then most = math.max(most, zoom) end
	local to = Clamp(zoom * math.exp(tilt * PAD_ZOOM_RATE * elapsed), LeastZoom(), most)
	if math.abs(to - zoom) < 1e-6 then return end
	pu, pv = PerPx(to)
	mod.padZoomAt = GetTime()
	ShowWorld(cu - sx * pu, cv - sy * pv, to)
end

-- after Blizzard's own OnUpdate, so its panning never adds to ours
local function Animate(_, elapsed)
	FollowOpenCheck()   -- (Follow mode, as the map opens)
	if following ~= follow.lit then   -- (Find me lit while following, Panel.lua: its look follows each change)
		follow.lit = following
		if mod.RefreshPanel then mod:RefreshPanel() end
	end
	if following and active then follow.atZoom = anim and anim.mode == "anchor" and anim.target or select(3, View()) else follow.atZoom = nil end
	local tilt = active and mod.db.padMap and PadFocus() and PadStickTilt() or nil
	if tilt == nil and active and (sc.gamepadZoom or 0) ~= 0 then
		local speed = sc.gamepadZoomSpeed
		tilt = Clamp(sc.gamepadZoom / ((speed and speed > 0) and speed or 1), -1, 1)   -- (Blizzard's curve applied)
	end
	padTilt = tilt or 0
	if padTilt ~= 0 then return PadZoom(elapsed, padTilt) end
	-- the gamepad's cursor at the view's edge pans it (Blizzard's): a move of the user's
	if active and sc.HasGamepadScrollSpeed and sc:HasGamepadScrollSpeed() then userMoved = true end
	if not anim then
		if following then FollowStep(elapsed) end
		return
	end
	if not active then anim = nil return end
	local a = anim
	if a.mode == "anchor" then
		local _, _, z = View()
		local zoom = math.exp(math.log(z) + (math.log(a.target) - math.log(z)) * (1 - math.exp(-elapsed * ZOOM_RATE)))
		local done = math.abs(math.log(a.target / zoom)) < 0.003
		if done then zoom = a.target end
		local down = sc.mouseButtonInfo.LeftButton.down
		if down and not a.down then
			-- grabbed mid-zoom: what's under the cursor now is what the cursor carries
			local u, v = View()
			local sx, sy = CursorOffset()
			local pu, pv = PerPx(z)
			a.u, a.v, a.sx, a.sy = u + sx * pu, v + sy * pv, sx, sy
		elseif down then
			a.sx, a.sy = CursorOffset()
		end
		if not down then
			-- (following you: the zoom stays about you as you move)
			local fu, fv = FollowPoint()
			if fu then a.u, a.v, a.sx, a.sy = fu, fv, 0, 0 end
		end
		a.down = down
		local pu, pv = PerPx(zoom)
		ShowWorld(a.u - a.sx * pu, a.v - a.sy * pv, zoom)
		if done then
			anim = nil
		elseif waitingView and not own.on then
			-- (refused in combat: the zoom would never arrive, every addon's icons rescaled each frame
			-- till it's over. It ends here, and where it was going is what waits)
			anim = nil
			local mapID = map:GetMapID()
			pu, pv = PerPx(a.target)
			local x, y = FromWorld(mapID, a.u - a.sx * pu, a.v - a.sy * pv)
			waitingView = { mapID = mapID, scale = ScaleFor(mapID, a.target), x = x, y = y }
		end
	else
		a.t = math.min(1, a.t + elapsed / GLIDE_TIME)
		local e = a.t * a.t * (3 - 2 * a.t)
		local zoom = math.exp(math.log(a.z0) + (math.log(a.z1) - math.log(a.z0)) * e)
		-- the centre moves with 1/zoom, which is what zooming about one fixed point looks like
		local w = math.abs(a.z1 - a.z0) < 1e-6 and e or (1 / a.z0 - 1 / zoom) / (1 / a.z0 - 1 / a.z1)
		ShowWorld(a.u0 + (a.u1 - a.u0) * w, a.v0 + (a.v1 - a.v0) * w, zoom)
		if a.t >= 1 then anim = nil end
	end
end

--------------------------------------------------------------------------------
-- Following the view: which map should be underneath
--------------------------------------------------------------------------------

local function PickMap(u, v, zoom, current)
	local chain = S.ChainAt(u, v)
	local pick = WORLD
	for _, mapID in ipairs(chain) do
		local need = (mapID == current) and LEAVE or ENTER
		if mapID ~= WORLD and Stitchable(mapID) and zoom >= FitZoom(mapID) * need then pick = mapID end
	end
	-- (the map you're on, a city in the zone picked, when the view's on it: the game's lookup can answer the zone
	-- where the city's own rectangle holds the point, near its edge, and the city the map opened on was put down
	-- for its zone a moment later. Silvermoon, #728 #731)
	if pick ~= WORLD then
		local best = ns.Safe.Call(C_Map.GetBestMapForUnit, "player")
		if best and best ~= pick and Stitchable(best) then
			local info = ns.Safe.Call(C_Map.GetMapInfo, best)
			local l, r, t, b = S.Rect(best)
			if type(info) == "table" and info.parentMapID == pick and l and l <= u and u <= r and t <= v and v <= b
				and zoom >= FitZoom(best) * ((best == current) and LEAVE or ENTER) then
				pick = best
			end
		end
	end
	return pick
end

local switchView                  -- the view a switch is for, while the new map's icons are placed (mod.PinView)
local function Switch(target)
	local u, v, zoom = View()
	switching = true
	switchView = { u, v, zoom }
	local g = Before()
	local ok, err = KeepPadCursor(pcall, map.SetMapID, map, target)
	After("map switch (all addons)", g)
	switching = false
	switchView = nil
	if not ok then geterrorhandler()(err) return end
	if active then
		local x, y = FromWorld(target, u, v)
		SetView(ScaleFor(target, zoom), x, y)
	end
end

-- (a current value of nil is Blizzard's "lay it out again" (MarkCanvasDirty, on every pin another addon
-- adds), not a move: it's the target then. Taken as a move, the map underneath never followed the view
-- with such an addon on, Questie's or GatherLite's icons never coming in for the zone you'd panned to)
local function Settled()
	return not anim and not sc.mouseButtonInfo.LeftButton.down
		and (sc.currentScale or sc.targetScale) == sc.targetScale
		and (sc.currentScrollX or sc.targetScrollX) == sc.targetScrollX
		and (sc.currentScrollY or sc.targetScrollY) == sc.targetScrollY
end

-- the player's arrow on top of every other icon (#31): Blizzard's (its group members pin, the party's
-- with it) and ours. Blizzard sets its level again as it reuses the pin, so it's checked each tick.
-- Its blips are sized away where OpenMap's switch for them is off: your own while Your arrow is off
-- (and the yellow ring it pings on opening, #78), the party's and raid's while Party and raid members
-- is off (#77). Blizzard sizes them again on every zoom step (SynchronizePinSizes): hooked, so they
-- go at once, and each tick as well where there's no such step to hook
local BLIP_GONE = 0.01            -- (a size too small to draw: 0 is taken as the texture's own size, a huge arrow)
local BLIP_UNITS = { player = "playerArrow", party = "group", raid = "group" }
local blipHidden = setmetatable({}, { __mode = "k" })    -- pin -> { unit = true } sized away
local blipHooked = setmetatable({}, { __mode = "k" })
local groupBlipSizes = setmetatable({}, { __mode = "k" })
local loweredGroupBlips = setmetatable({}, { __mode = "k" })
local function BlipOff(unit)
	if mod.instanceWorldHidden or mod.db[BLIP_UNITS[unit]] == false then return true end
	-- OpenMap's own arrow up (the map underneath couldn't place you): Blizzard's goes, one arrow not two (#229).
	-- Not on retail (ns.MapWorld): its zones' rectangles come from the game's chain of maps, which is off
	-- by tens of yards, so ours could be the one out of place, and only it was left (#254)
	if ns.MapWorld then return false end
	return unit == "player" and active and S.PlayerShown and S.PlayerShown() or false
end
local function Locked(pin) return pin:IsProtected() and InCombatLockdown() end
-- Blizzard's arrow and group dots default to sublevel 7 within the same frame.
local function LayerGroupBlips(pin)
	local lowered = active or nil
	local set = pin.SetPinSubLevel
	if loweredGroupBlips[pin] == lowered or not set or Locked(pin) then return end
	local sublevel = lowered and 6 or 7
	if not pcall(set, pin, "party", sublevel) then return end
	if not pcall(set, pin, "raid", sublevel) then
		pcall(set, pin, "party", lowered and 7 or 6)
		return
	end
	loweredGroupBlips[pin] = lowered
end

local function ScaleGroupBlips(pin)
	if not pin.SetPinSize or Locked(pin) then return end
	if active and BlipOff("party") then
		groupBlipSizes[pin] = nil
		return
	end
	local applied = groupBlipSizes[pin]
	local factor = active and tonumber(mod.db.iconScale) or 1
	if factor <= 0 then factor = 1 end
	if factor == 1 and not applied then return end
	local scale = map.GetCanvasScale and map:GetCanvasScale() or 1
	if scale <= 0 or (applied and applied.factor == factor and applied.scale == scale) then return end
	local provider = pin.dataProvider
	local sizes = provider and provider.GetUnitPinSizesTable and provider:GetUnitPinSizesTable()
	if not sizes or not sizes.party or not sizes.raid then return end
	if not pcall(pin.SetPinSize, pin, "party", sizes.party * factor / scale) then return end
	if not pcall(pin.SetPinSize, pin, "raid", sizes.raid * factor / scale) then
		local previous = applied and applied.factor / applied.scale or 1 / scale
		pcall(pin.SetPinSize, pin, "party", sizes.party * previous)
		return
	end
	groupBlipSizes[pin] = factor ~= 1 and { factor = factor, scale = scale } or nil
end

local playerBlipSizes = setmetatable({}, { __mode = "k" })
local function ScalePlayerBlip(pin)
	if not pin.SetPinSize or Locked(pin) or InCombatLockdown() then return end   -- (nothing of Blizzard's set in a fight)
	-- (OpenMap's own arrow, in a fight and off the map underneath, the size of Blizzard's on screen: its size for
	-- the player, before the arrow-size setting, which both take; they differed as combat came and went)
	do
		local dp = pin.dataProvider
		local base = dp and dp.GetUnitPinSizesTable and dp:GetUnitPinSizesTable()
		base = base and tonumber(base.player)
		if base and base > 0 and S.SetPlayerBase then S.SetPlayerBase(base) end
	end
	if active and BlipOff("player") then
		playerBlipSizes[pin] = nil
		return
	end
	local applied = playerBlipSizes[pin]
	local factor = active and tonumber(mod.db.playerArrowScale) or 1
	if factor <= 0 then factor = 1 end
	if factor == 1 and not applied then return end
	local scale = map.GetCanvasScale and map:GetCanvasScale() or 1
	if scale <= 0 or (applied and applied.factor == factor and applied.scale == scale) then return end
	local provider = pin.dataProvider
	local sizes = provider and provider.GetUnitPinSizesTable and provider:GetUnitPinSizesTable()
	if not sizes or not sizes.player then return end
	if not pcall(pin.SetPinSize, pin, "player", sizes.player * factor / scale) then return end
	playerBlipSizes[pin] = factor ~= 1 and { factor = factor, scale = scale } or nil
end

-- for Nav.lua, your group's dots on the own view in a fight: Blizzard's size for a `kind` ("party", "raid"), with
-- the icon-size setting, as Blizzard's own dots are out of one (nil: the dots are off), and that setting
function mod.GroupDotSize(pin, kind)
	if BlipOff(kind) then return end
	local dp = pin and pin.dataProvider
	local sizes = dp and dp.GetUnitPinSizesTable and dp:GetUnitPinSizesTable()
	local base = sizes and tonumber(sizes[kind]) or (kind == "raid" and 8.25 or 11)
	local factor = active and tonumber(mod.db.iconScale) or 1
	if not factor or factor <= 0 then factor = 1 end
	if base <= 0 then return end
	return base * factor, factor
end

-- The rim uses the size that could be applied to the stock dot.
function mod.NativeGroupIconScale(pin)
	local applied = groupBlipSizes[pin]
	return applied and applied.factor or 1
end

local function Blips(pin)
	local ping = type(pin.StartPlayerPing) == "function" and type(pin.StopPlayerPing) == "function"
	if not blipHooked[pin] then
		blipHooked[pin] = true
		if pin.SetPinSize and type(pin.SynchronizePinSizes) == "function" then
			hooksecurefunc(pin, "SynchronizePinSizes", function(self)
				groupBlipSizes[self] = nil -- Blizzard just restored the provider's default sizes
				playerBlipSizes[self] = nil
				if Locked(self) then return end
				for unit in pairs(BLIP_UNITS) do
					if BlipOff(unit) then pcall(self.SetPinSize, self, unit, BLIP_GONE) end
				end
				ScaleGroupBlips(self)
				ScalePlayerBlip(self)
			end)
		end
		if ping then
			hooksecurefunc(pin, "StartPlayerPing", function(self)
				if BlipOff("player") and not Locked(self) then pcall(self.StopPlayerPing, self) end
			end)
		end
	end
	if ping and BlipOff("player") then pcall(pin.StopPlayerPing, pin) end
	if not pin.SetPinSize then return end
	local hidden = blipHidden[pin] or {}
	blipHidden[pin] = hidden
	for unit in pairs(BLIP_UNITS) do
		if BlipOff(unit) then
			pcall(pin.SetPinSize, pin, unit, BLIP_GONE)
			hidden[unit] = true
		elseif hidden[unit] then
			-- (back at Blizzard's size for this zoom: its size over the canvas's scale, as it sets it)
			local dp = pin.dataProvider
			local sizes = dp and dp.GetUnitPinSizesTable and dp:GetUnitPinSizesTable()
			local scale = map.GetCanvasScale and map:GetCanvasScale() or 1
			if sizes and sizes[unit] and scale and scale > 0 then pcall(pin.SetPinSize, pin, unit, sizes[unit] / scale) end
			hidden[unit] = nil
		end
	end
	ScaleGroupBlips(pin)
	ScalePlayerBlip(pin)
end

local STRATA_ABOVE = { BACKGROUND = "LOW", LOW = "MEDIUM", MEDIUM = "HIGH", HIGH = "DIALOG", DIALOG = "FULLSCREEN", FULLSCREEN = "FULLSCREEN_DIALOG" }
local function RaisePlayer()
	local baseStrata = (sc.GetFrameStrata and sc:GetFrameStrata()) or "MEDIUM"
	local onTop = active and mod.db.playerArrowOnTop
	local strata = onTop and (STRATA_ABOVE[baseStrata] or baseStrata) or baseStrata
	local level = math.min(sc:GetFrameLevel() + PLAYER_ABOVE, 9500)
	for pin in map:EnumeratePinsByTemplate("GroupMembersPinTemplate") do
		if not Locked(pin) then
			if pin:GetFrameLevel() ~= level then pin:SetFrameLevel(level) end
			Blips(pin)
			LayerGroupBlips(pin)
		end
	end
	S.RaiseArrow(onTop and 9990 or (level + 1), strata)
	if mod.RefreshNativeRingLayout then mod.RefreshNativeRingLayout() end
end

-- where you are on the world (normalized) and your facing; nil when not known (OpenMap's arrow: S.FollowPlayer)
local function PlayerWorld()
	local best, x, y = ns.Safe.PlayerPos()
	if not (best and S.Rect(best) and x and y) then return end
	local u, v = ToWorld(best, x, y)
	return u, v, ns.Safe.Call(GetPlayerFacing)
end
S.PlayerSource = PlayerWorld

local ticker = CreateFrame("Frame")
ticker:Hide()
local elapsedSum = 0
-- a switch has Blizzard refresh every map data provider (every Questie pin with them): a
-- hitch, so it waits until the view has been still this long, not the moment it stops
local SWITCH_AFTER = 0.6
local stillFor = 0
ticker:SetScript("OnUpdate", function(_, elapsed)
	elapsedSum = elapsedSum + elapsed
	if elapsedSum < 0.1 then return end
	elapsedSum = 0
	if not active then
		if mod.instanceWorldHidden then RaisePlayer() end
		return
	end
	-- another addon's zoom steps past ours (BetterMaps', High Fidelity World Map's): the deepest
	-- zoom is OpenMap's, and Blizzard's icons size themselves from the last step
	local zl = sc.zoomLevels
	if levelCount and zl and #zl > levelCount and not InCombatLockdown() then
		for i = #zl, levelCount + 1, -1 do zl[i] = nil end
	end
	local mapID = map:GetMapID()

	-- the player, when the map underneath can't show them; and in a fight, always OpenMap's own arrow: Blizzard's
	-- (its group members pin) is protected then, so it can't be lifted over the art again as Blizzard reuses it,
	-- and it went under the art: the arrow was gone. OpenMap's hangs in the art and is lifted with S.RaiseArrow.
	-- (With "Your arrow over everything", OpenMap's own too: it's the one that can be lifted over everything)
	local _, mx, my = ns.Safe.PlayerPos(mapID)
	if mx and my and not InCombatLockdown() and not (mod.db.playerArrowOnTop and not ns.MapWorld) then
		S.SetPlayer(nil)
	else
		local u, v, facing = PlayerWorld()
		if u then S.SetPlayer(u, v, facing) else S.SetPlayer(nil) end
	end

	RaisePlayer()

	stillFor = Settled() and stillFor + 0.1 or 0
	if mod.db.autoSwitch and userMoved and stillFor >= SWITCH_AFTER and not InCombatLockdown() and not mod.benching then
		local u, v, zoom = View()
		local target = PickMap(u, v, zoom, mapID)
		if target ~= mapID then Switch(target) end
	end
end)

--------------------------------------------------------------------------------
-- Hooks into Blizzard's map
--------------------------------------------------------------------------------

-- how long opening the map takes, to the next frame drawn (/openmap status): the game's
-- work, Questie's and ours (the first opening also builds the map); and OpenMap's own part,
-- its handlers' time from the open until the second frame after it
local openTimes, openOurs, openFrames = {}, 0, 0
local openParts, openLast = {}, {}
-- (the session's first opening: its entry in openTimes, with its parts, kept once the latest three have moved
-- on: it's the one that sets up what later openings find ready)
local openFirst
local openTimer = CreateFrame("Frame")
openTimer:Hide()
openTimer:SetScript("OnUpdate", function(self)
	openFrames = openFrames + 1
	if openFrames == 1 and openStart then
		table.insert(openTimes, 1, { debugprofilestop() - openStart, 0 })
		openTimes[4] = nil
	elseif openFrames >= 2 then
		if openTimes[1] then openTimes[1][2] = openOurs end
		openLast, openParts = openParts, {}
		if not openFirst and openTimes[1] then openFirst = openTimes[1] openFirst.parts = openLast end
		openStart = nil
		self:Hide()
	end
end)
-- `fn`, with its time counted as OpenMap's part of an opening (while one is being timed),
-- by part. "icons rescaled" (Blizzard telling every addon's map icons the new scale, from
-- SetView) is timed apart: it runs inside our handlers but is mostly other addons' work.
Part = function(name, ms)
	openParts[name] = (openParts[name] or 0) + ms
end
local function Ours(name, fn)
	return function(...)
		if not openStart or not debugprofilestop then return fn(...) end
		local start = debugprofilestop()
		fn(...)
		local ms = debugprofilestop() - start
		openOurs = openOurs + ms
		Part(name, ms)
	end
end

-- After an opening (AFTER_OPEN seconds) and as the map closes: OpenMap's later work (timers, the
-- warm art's let-go, the friends scan, Questie's icons and paths), the worst of each, and the longest
-- frame then, ours or not (/openmap status). A stall after the opening frame shows here, not above
local AFTER_OPEN = 3
local after = { parts = {}, close = {}, gap = 0, gapAt = 0 }
local afterFrame = CreateFrame("Frame")
afterFrame:Hide()
-- (after.first: the session's first opening's longest frame, { ms, ms in }, kept as AFTER_OPEN ends or the map
-- closes, whichever is first: a loading screen just after, its frame seconds long, isn't the opening's)
local function KeepFirst()
	if after.firstOn then after.firstOn, after.first = nil, { after.gap, after.gapAt } end
end
afterFrame:SetScript("OnUpdate", function(self)
	local now = debugprofilestop()
	if not map:IsShown() or now - after.start > AFTER_OPEN * 1000 then KeepFirst() end
	if after.last and now - after.last > after.gap then after.gap, after.gapAt = now - after.last, after.last - after.start end
	after.last = now
	if now - after.start > AFTER_OPEN * 1000 then self:Hide() end
end)
local function AfterOpening()
	if not debugprofilestop then return end
	KeepFirst()                                 -- (opened again before it was kept)
	if not after.first then after.firstOn = true end
	after.start, after.last, after.gap, after.gapAt = debugprofilestop(), nil, 0, 0
	wipe(after.parts)
	afterFrame:Show()
end
local function Note(list, name, ms) if ms > (list[name] or 0) then list[name] = ms end end
-- fn(...) timed as `name` while an opening's later work is being watched (its results passed on)
function mod.TimeAfter(name, fn, ...)
	if not debugprofilestop or not afterFrame:IsShown() then return fn(...) end
	local start = debugprofilestop()
	local a, b, c = fn(...)
	Note(after.parts, name, debugprofilestop() - start)
	return a, b, c
end
-- fn(...) timed as `name`, as the map closes
function mod.TimeClose(name, fn, ...)
	if not debugprofilestop then return fn(...) end
	local start = debugprofilestop()
	local a, b, c = fn(...)
	after.close[name] = debugprofilestop() - start
	return a, b, c
end
local function Worst(list)
	local parts = {}
	for name, ms in pairs(list) do parts[#parts + 1] = { name, ms } end
	table.sort(parts, function(x, y) return x[2] > y[2] end)
	for i, p in ipairs(parts) do parts[i] = ("%s %.0f"):format(p[1], p[2]) end
	return #parts > 0 and table.concat(parts, ", ") or "nothing timed"
end

-- the view for Close.lua (minimap, grain, caves): centre, half extents (normalized), zoom
-- (Blizzard reports a pan several times a frame: the work is done once, on the next frame)
local live                      -- { u, v, zoom, width, height, mapID = id }: the drawn view and its host
local reopenTimer
local viewFrame = CreateFrame("Frame")
viewFrame:Hide()
viewFrame:SetScript("OnUpdate", Ours("view update", function(self)
	self:Hide()
	-- (only on the map open: Blizzard resets the view once more as it closes, and a view taken then was
	-- read on the next opening as one put up while it's open, the zone's whole map, before the zoom kept
	-- was put back a frame later: "Center on player, keep zoom" opened closer, then jumped. The opening
	-- runs it again: ApplyZoom)
	if not active or not S.SetView or not map:IsShown() then return end
	local u, v, zoom = View()
	local w, h = sc:GetWidth(), sc:GetHeight()
	local pu, pv = PerPx(zoom)
	local g, t0 = Before(), Clock()
	local applied = S.SetView(u, v, w / 2 * pu, h / 2 * pv, zoom * DetailK(), zoom / (ns.ClientMaps and ns.ClientMaps.zoom or 1), not live)
	After("close-up", g)
	Clocked("OpenMap's view update", t0)
	if not applied then return end
	live = live or {}                             -- (kept: the view updates every frame of a pan)
	live[1], live[2], live[3], live[4], live[5] = u, v, zoom, w, h
	live.mapID = map:GetMapID()
	if mod.OnViewMoved then mod.OnViewMoved() end   -- (API.lua: other addons told, a few times a second at most)
end))
local function ApplyView()
	if active then viewFrame:Show() end
end

ApplyZoom = function()
	if not active then return end
	local g, t0 = Before(), Clock()
	S.SetZoom(ZoomFor(map:GetMapID(), CanvasScale()) * DetailK(), CanvasScale())
	-- (no view culled yet, at the session's first opening, or after the bench: the view's own box at once, not a
	-- frame on in the view update. With none, the art the zoom brought in took everything as near the view,
	-- the baked tiles all of the world's, two hundred and more files; and its first frame had nothing culled)
	if S.Culled and not S.Culled() and map:IsShown() then
		local u, v, zoom = View()
		local pu, pv = PerPx(zoom)
		local hu, hv = sc:GetWidth() / 2 * pu, sc:GetHeight() / 2 * pv
		if ns.Safe.Finite(u, v, hu, hv) then S.Cull(u - hu, v - hv, u + hu, v + hv) end
	end
	After("zoom", g)
	Clocked("OpenMap's zoom update", t0)
	ApplyView()
end

function mod:OnMapHidden()
	anim = nil
	if reopenTimer then
		-- Closing before restoration leaves the last saved view available for the next opening.
		reopenTimer:Cancel()
		reopenTimer = nil
		return
	end
	if not active or not mod.RememberView then return end
	-- The scroll container can already have cleared its current scale and scroll on hide.
	if own.on then
		mod.RememberView(View())
	elseif live then
		mod.RememberView(live[1], live[2], live[3])
	end
end

function mod:OnMapShown()
	-- ResetView handles the first map. Reapply the saved view if the client switches maps while opening.
	if not mod.SavedView or not mod.SavedView(nil, true) then return end
	if reopenTimer then reopenTimer:Cancel() end
	reopenTimer = C_Timer.NewTimer(0, function()
		reopenTimer = nil
		if not active or not map:IsShown() or anim then return end
		local details = QuestMapFrame and QuestMapFrame.DetailsFrame
		if details and details:IsShown() then return end
		local u, v, zoom = mod.SavedView(map:GetMapID(), true)
		if not u then return end
		local nu, nv, nz = View()
		if nu and math.abs(nu - u) < 1e-4 and math.abs(nv - v) < 1e-4 and math.abs(nz - zoom) < 1e-3 then return end
		-- The early opening frame may have drawn a temporary view. Save the next view drawn after restoration.
		live = nil
		mod.ShowNow(u, v, zoom)
	end)
end

-- a map is about to show: decide whether it's stitched, then lay the art out for it
-- Blizzard's own art for the host map (its tiles, and the explored-area pin, which also
-- runs every frame): all under ours, so off while the stitched map shows
local function BlizzardArt()
	local show = not active
	if map.detailLayerPool then
		for layer in map.detailLayerPool:EnumerateActive() do layer:SetShown(show) end
	end
	for pin in map:EnumeratePinsByTemplate("MapExplorationPinTemplate") do pin:SetShown(show) end
	mod.RefreshZoneHighlight()
end

-- A viewport-sized shade above all stitched art (including close-up terrain and caves),
-- below Blizzard's and OpenMap's pins. It stays still while the canvas pans or zooms.
function mod:UpdateBrightness()
	if not sc or not S.IsBuilt() then return end
	local brightness = math.max(0.25, math.min(1, tonumber(self.db.brightness) or self.defaults.brightness))
	local shade = self.brightnessShade
	if not shade and brightness == 1 then return end
	if not shade then
		shade = CreateFrame("Frame", nil, sc)
		shade:SetAllPoints(sc)
		shade:EnableMouse(false)
		shade.texture = shade:CreateTexture(nil, "OVERLAY")
		shade.texture:SetAllPoints(shade)
		shade.texture:SetColorTexture(0, 0, 0, 1)
		self.brightnessShade = shade
	end
	shade:SetFrameLevel(S.artTop)
	shade.texture:SetAlpha(1 - brightness)
	shade:SetShown(active and self.enabled and brightness < 1)
end

local function Attach(mapID, refreshed)
	if not refreshed then mod:RefreshInstancePins(true) end
	local wasHidden = mod.instanceWorldHidden
	mod.instanceWorldHidden = mod.InstanceWorldHidden(mapID)
	active = mod.enabled and not mod.instanceWorldHidden and Stitchable(mapID) and S.IsBuilt() and S.Layout(mapID) or false
	-- (another addon's dungeon map up in a fight: the own view would cover it)
	if not active and own and own.on and mod.OwnViewStop then mod.OwnViewStop(false) end
	S.SetShown(active)
	mod:UpdateBrightness()
	BlizzardArt()
	if InCombatLockdown() then
		afterCombat = true                          -- (Blizzard's map left as it is in a fight: CombatOver)
	elseif active then
		mod.modesOurs = true
		sc:SetMouseWheelZoomMode(MAP_CANVAS_MOUSE_WHEEL_ZOOM_BEHAVIOR_NONE)
		sc:SetScalingMode("SCALING_MODE_LINEAR")
	end
	if active then
		if map:IsShown() then ticker:Show() end
	else
		for pin in pairs(groupBlipSizes) do ScaleGroupBlips(pin) end
		for pin in pairs(loweredGroupBlips) do LayerGroupBlips(pin) end
		-- (only where OpenMap's were put in: Blizzard's map reads its scaling mode each frame and works its scale out
		-- after, and its clicks read that scale; written on a battleground's map, Report AFK was blocked, #472)
		if mod.modesOurs and not InCombatLockdown() then
			mod.modesOurs = false
			sc:SetMouseWheelZoomMode(wheelMode)
			sc:SetScalingMode(scalingMode)
		end
		S.SetPlayer(nil)
		ticker:Hide()
		if mod.RefreshNativeRingLayout then mod.RefreshNativeRingLayout() end
		anim = nil
		if mod.IsPainting and mod:IsPainting() then mod:TogglePaint(false) end
		if mod.IsSketching and mod:IsSketching() then mod:ToggleSketch(false) end
	end
	if map:IsShown() and (wasHidden or mod.instanceWorldHidden) then
		RaisePlayer()
		if mod.instanceWorldHidden then ticker:Show() end
	end
	if mod.OnStitchedChanged then mod.OnStitchedChanged(active) end
end

-- zoom levels from the whole world to street level, in this map's scale
-- what's built on the stitched art once it is, one a step (a frame each, built ahead: Prebuild), then a refresh
local EXTRAS = { "BuildFlights", "BuildPaint", "BuildSketch", "BuildNav", "BuildMapPins" }
local extrasDone = 0
local function ExtrasBuilt() return extrasDone > #EXTRAS end
local function BuildExtra()             -- (the next; true once they're all done)
	if ExtrasBuilt() then return true end
	extrasDone = extrasDone + 1
	local name = EXTRAS[extrasDone]
	if name then
		if mod[name] then mod[name](mod) end
		return false
	end
	mod:Refresh()
	return true
end
local function BuildArgs()
	local fl = map:GetPinFrameLevelsManager()
	return map:GetCanvas(), fl:GetValidFrameLevel("PIN_FRAME_LEVEL_OPENMAP_STITCH"), ART_RANGE,
		fl:GetValidFrameLevel("PIN_FRAME_LEVEL_OPENMAP_ICONS")
end

-- The map built ahead, a few ms a frame, a moment after the loading screen (out of combat, the map
-- closed): neither the loading screen nor the map's first opening carries it all (thousands of regions,
-- hundreds of files). The map opened before it's done: the rest at once (OnCreateZoomLevels)
local prebuildOwner = {}
local function Prebuild()
	if S.IsBuilt() and ExtrasBuilt() then return end
	if InCombatLockdown() or map:IsShown() then C_Timer.After(2, Prebuild) return end   -- (open: its own build)
	if not S.IsBuilt() then
		if not S.pace then
			local parent, artLevel, range, iconLevel = BuildArgs()   -- (all four: a call not last gives one)
			S.BuildSoon(parent, artLevel, range, iconLevel, function()
				ns.loadMs.build, ns.loadMs.builtShown = S.paceMs, false
				C_Timer.After(0, Prebuild)
			end)
		end
		return
	end
	if not BuildExtra() then C_Timer.After(0, Prebuild) return end
	if mod.WarmAround then mod.WarmAround() end   -- (built: the art round you warmed before the first opening)
end
local function PrebuildSoon()
	ns.UnregisterEvent(prebuildOwner, "LOADING_SCREEN_DISABLED")
	ns.UnregisterEvent(prebuildOwner, "PLAYER_ENTERING_WORLD")
	C_Timer.After(3, Prebuild)
end

-- (OnCreateZoomLevels: a size pass asked for while the view had no size, how many in a row, and in which
-- showing of the map: each opening has its own few)
local sizeRetry, sizeTries, sizeGen, SIZE_TRIES = false, 0, nil, 10

-- Forever's OnShow reads the zoom steps and pan limits during ResetZoom, then calls the protected
-- READ emote (#82). Chat can be locked outside combat. Keep this opening's changes on our side
-- until the OnShow post-hook. This can't undo taint left on the scroll container by an earlier view.
local opening = {}
function mod.WaitForMapShow(part)
	if opening.shown or ns.Client ~= "Forever" or not C_ChatInfo
		or not ns.Safe.Call(C_ChatInfo.InChatMessagingLockdown) then return false end
	if part and map:IsShown() then opening[part] = true end
	return true
end
local function InstallLevels(self, levels)
	self.zoomLevels = levels
	self.baseScale = levels[1].scale    -- panning allowed above the whole-world view
	levelCount = #levels
end
function mod.SetupMapOpen(reset)
	if ns.Client ~= "Forever" then return end
	opening.shown = map:IsShown()
	map:HookScript("OnHide", function() wipe(opening) end)
	map:HookScript("OnShow", function()
		local levels, host = opening.levels, opening.host
		local pan, view, follow = opening.pan, opening.view, opening.follow
		wipe(opening)
		opening.shown = map:IsShown()
		if not opening.shown or not active then return end
		if InCombatLockdown() then
			if levels then afterCombat = true end
			if view then resetDue = true end
			return
		end
		if levels and host == sc.mapID then InstallLevels(sc, levels) end
		if pan then sc:CalculateScrollExtents() end
		if view then reset(sc) end
		if follow then mod.FollowOnShow() end
	end)
end

local function OnCreateZoomLevels(self)
	opening.levels, opening.host = nil, nil    -- (a new host or size supersedes the last one)
	if not (S.IsBuilt() and ExtrasBuilt()) then
		-- (not while the map is closed: the game sizes the full-screen map as the screen and the UI scale are
		-- set, at login, FillScreen lays it out again, and other addons lay the closed window out too; the
		-- whole map was built then, in the loading screen. It's built ahead (Prebuild), or as it first
		-- opens: `shown`, below)
		if not map:IsShown() then return end
		local t0 = debugprofilestop and debugprofilestop()
		local ahead = S.IsBuilt()
		S.Build(BuildArgs())
		repeat until BuildExtra()
		if t0 and not ahead then ns.loadMs.build, ns.loadMs.builtShown = debugprofilestop() - t0, map:IsShown() end
	end
	Attach(self.mapID)
	if not active then return end
	if S.Chart then S.Chart.Layout(self:GetWidth(), self:GetHeight()) end   -- (the sea chart for the view's shape)
	-- (in combat Blizzard's own zoom levels stand: nothing of its map written then, CombatOver puts ours in)
	if InCombatLockdown() then afterCombat = true return end
	-- (the view no size yet: Blizzard's OnShow sets the map before the window is laid out, and levels of scale 0
	-- had its ResetZoom stop the opening, "Scale must be > 0", #698. Blizzard's own stand; ours come with the size)
	local fit = FitPx()
	if not (ns.Safe.Finite(fit) and fit > 0) then
		-- (and nothing of Blizzard's lays the view out again once the window has its size: its levels stood, and
		-- the wheel was held in their range, #738. A size pass a frame on, for a few frames at most)
		if sizeGen ~= mod.instanceMapGeneration then sizeGen, sizeTries = mod.instanceMapGeneration, 0 end
		if not sizeRetry and sizeTries < SIZE_TRIES then
			sizeRetry, sizeTries = true, sizeTries + 1
			C_Timer.After(0, function()
				sizeRetry = false
				if map:IsShown() and active and not InCombatLockdown() then KeepPadCursor(sc.OnCanvasSizeChanged, sc) end
			end)
		end
		return
	end
	sizeTries = 0
	local levels = {}
	local zoom = LeastZoom()
	local deepest = mod.db.maxZoom * CITY_ZOOM               -- (the deepest anywhere: a city's)
	while zoom < deepest * ZOOM_STEP do
		levels[#levels + 1] = { scale = ScaleFor(self.mapID, math.min(zoom, deepest)), layerIndex = 1 }
		zoom = zoom * ZOOM_STEP
	end
	if mod.WaitForMapShow() then
		opening.levels, opening.host = levels, self.mapID
	else
		InstallLevels(self, levels)
	end
end

-- combat over: what was left as Blizzard had it in the fight (its wheel and scaling modes, OpenMap's zoom
-- levels) put in, then the view asked for in it (SetView), if that map is still the one up
function mod.CombatOver()
	-- (the own view's view, kept to the end: OpenMap's zoom levels and room to pan, put in below, have Blizzard
	-- reset its view and OpenMap's reset follows, "When reopening the map": the zoom jumped as the fight ended)
	local keep
	if own.on then
		keep = { mapID = map:GetMapID(), scale = own.scale, x = own.x, y = own.y }
		afterFight = { own.u, own.v, own.zoom, at = GetTime() }   -- (kept through the game's resets just after: ResetView)
		if mod.OwnViewStop then mod.OwnViewStop(true) end   -- (its view put on Blizzard's canvas: SetViewNow)
		resetDue, waitingView = false, nil
	end
	if afterCombat and map and map:IsShown() and not InCombatLockdown() then
		afterCombat = false
		KeepPadCursor(sc.OnCanvasSizeChanged, sc)   -- (the zoom levels again: OnCreateZoomLevels, Attach)
	end
	if mod.ResetDue then mod.ResetDue() end
	if keep then waitingView, anim = keep, nil end
	mod.FlushWaitingView()
end
function mod.FlushWaitingView()
	local w = waitingView
	waitingView = nil
	if not w or InCombatLockdown() or not active or anim or not map:IsShown() or map:GetMapID() ~= w.mapID then return end
	SetView(w.scale, w.x, w.y)
end

-- Blizzard showed a map (opening, the quest log, the dropdown): show it as it would
-- Blizzard's zoom reset (each time the map opens, after re-adding every addon's icons), done
-- our way while the map is stitched: straight to where you left off, in one step (not the
-- whole world and then there: every addon's icons rescaled twice); and if the map is still
-- there (closed and reopened without moving), nothing at all. The window resized while open
-- (full screen and back): where you were looking, at the same framing; its corner dragged: the
-- map as it is on screen (the drag shows more or less of it, at the same scale). Another
-- map put up while it's open (the quest log's, the dropdown's) shows whole, as Blizzard's does
-- Follow mode and Blizzard putting your map up again (as the map opens, it can twice: the second time,
-- once a view is drawn, it showed the whole zone and Follow mode stopped). Your own map (your zone's, or
-- the one shown for it) put up again keeps the view on you: following, at the zoom it's at; the map just
-- opened, as it opened (FollowOpenView). Another map (a quest's, a dungeon's) shows as it would
local function YourMap(mapID)
	if not mapID then return false end
	local zone = ns.Safe.Call(C_Map.GetBestMapForUnit, "player")
	local display = MapUtil and MapUtil.GetDisplayableMapForPlayer and ns.Safe.Call(MapUtil.GetDisplayableMapForPlayer)
	return mapID == zone or mapID == display
end
function mod.FollowYourMap(mapID) return YourMap(mapID) end   -- (for Setup: its upvalues are at Lua 5.1's limit)
local function FollowResetView(mapID)
	if not FollowHere() then return end
	-- (opening: Blizzard puts up the map it was left on first, the zone the view had gone on to, a frame
	-- before yours. That one opens as yours would, not shown whole for a frame. A map put up for a quest
	-- comes after the opening, a reset of its own)
	if not live then
		-- (your map, or the one it was left on: the view the opening has for you, when it's Follow mode's)
		if not (YourMap(mapID) or (follow.closedOn and mapID == follow.closedOn)) then return end
		local _, _, zoom = mod.SavedView()
		return mod.FollowOpenView(nil, zoom)
	end
	if not YourMap(mapID) then return end
	if following then
		local fu, fv = PlayerWorldNow()
		-- (at the zoom it's following you at: not the view last drawn, which can be from before a move onto you)
		if fu then return fu, fv, follow.atZoom or mod.db.followZoom or live[3] end
		return
	end
	-- (the map just opened, maybe first on another map, the one it was left on, then on yours: the view it
	-- opens on for your map, as Nav.lua's SavedView has it, when that's Follow mode's)
	if followOpenUntil > 0 then
		local _, _, zoom = mod.SavedView(mapID)
		return mod.FollowOpenView(mapID, zoom)
	end
end
mod.FollowResetView = FollowResetView   -- (ResetView reaches it here)

local beforeReset                 -- the view on screen when Blizzard last put up a map: { u, v, zoom, at = GetTime() }
local resize                      -- the window's corner being dragged: { u, v, scale }, its view as it began
local function ResetView(self)
	userMoved = false
	anim = nil
	if live and map:IsShown() then beforeReset = { live[1], live[2], live[3], at = GetTime() } end
	local u, v, zoom
	local fu, fv, fz
	-- (Follow mode. As the map opens, its reset can come before it counts as shown: looked at then too)
	if not resize and (map:IsShown() or not live) and mod.FollowResetView then fu, fv, fz = mod.FollowResetView(self.mapID) end
	if resize and map:IsShown() then
		-- (the drag's view, noted as it began: this runs after the game's reset, a hook, and the view now is its
		-- whole map's. At the same scale: the zoom for it in the window's new size)
		u, v, zoom = resize.u, resize.v, ZoomFor(self.mapID, resize.scale)
	elseif fu then
		u, v, zoom = fu, fv, fz         -- (Follow mode: your own map put up again, the view stays on you)
	elseif afterFight and GetTime() - afterFight.at <= AFTER_FIGHT and map:IsShown() then
		-- (a fight just over: the view it ended on, whatever the game resets as it lays its map out again then:
		-- its quest log's update held over the fight, the window laid out again ... the map went out as it ended)
		u, v, zoom = afterFight[1], afterFight[2], afterFight[3]
	elseif live and map:IsShown() and (live.mapID == self.mapID
		or math.abs(sc:GetWidth() - live[4]) > 0.5 or math.abs(sc:GetHeight() - live[5]) > 0.5) then
		-- Reloading phased art can reset the canvas on the same map without resizing it.
		u, v, zoom = live[1], live[2], live[3]
	elseif not live and mod.SavedView then          -- (no view drawn yet: the map is opening)
		u, v, zoom = mod.SavedView(self.mapID)
	end
	if not u and mod.ReturnView then u, v, zoom = mod.ReturnView(self.mapID) end   -- (out of a dungeon's map: Dungeons.lua)
	if u then zoom = Clamp(zoom, LeastZoom(), MaxZoomAt(u, v)) end
	-- (a quest's details up for this map: a view the map underneath would follow off it closes them, so it
	-- shows whole, as the details' own hook does. The tracker's click opens the map, and the window grown for
	-- the quest log a frame later reset it again: the view from before, the quest's map left, the details shut, #600)
	local details = u and QuestMapFrame and QuestMapFrame.DetailsFrame
	if details and details:IsShown() and details.questMapID == self.mapID and PickMap(u, v, zoom, self.mapID) ~= self.mapID then
		u = nil
	end
	if u then
		local nu, nv, nz = View()
		if resize or not (nu and math.abs(nu - u) < 1e-4 and math.abs(nv - v) < 1e-4 and math.abs(nz - zoom) < 1e-3) then
			ShowWorld(u, v, zoom)
		end
		userMoved = true
		return
	end
	local aw, ah = S.ArtSize(self.mapID)
	SetView(math.min(self:GetWidth() / aw, self:GetHeight() / ah), 0.5, 0.5)
end

-- the window's corner dragged (Window.lua): the view keeps its centre and its scale all through the drag, the
-- window showing more or less round it (as the own view does in a fight). Both are noted once, as the drag
-- starts, and put back at every change of size, in one place: the game lays its map out again as the window's
-- size changes (its reset to the whole map, its room to pan worked out for the new size), and a view read back
-- from the map after that was its whole map's, or a scroll clamped for the new size: the map went out to a
-- continent, then jumped about as the drag went on (test20, test21)
function mod.BeginResize()
	resize = nil
	if not active or not map:IsShown() or not sc:GetLeft() or own.on then return end
	local u, v = View()
	resize = { u = u, v = v, scale = sc:GetCanvasScale() }
end
function mod.FollowResize()
	if not resize or not active or not map:IsShown() or InCombatLockdown() then return end
	local mapID = map:GetMapID()
	-- (the game's reset changed the scale: the view put back whole, at the scale the drag began at)
	if Kept(resize.scale, sc:GetCanvasScale()) then return ShowWorld(resize.u, resize.v, ZoomFor(mapID, resize.scale)) end
	-- (else only the scroll: the scale is the same, so the icons needn't be laid out again each frame)
	local x, y = FromWorld(mapID, resize.u, resize.v)
	sc:CalculateScrollExtents()
	x = Clamp(x, sc.scrollXExtentsMin, sc.scrollXExtentsMax)
	y = Clamp(y, sc.scrollYExtentsMin, sc.scrollYExtentsMax)
	sc.currentScrollX, sc.targetScrollX, sc.currentScrollY, sc.targetScrollY = x, x, y, y
	sc:SetNormalizedHorizontalScroll(x)
	sc:SetNormalizedVerticalScroll(y)
	sc:MarkAreaTriggersDirty()
	sc:MarkViewRectDirty()
	ApplyView()
end
function mod.EndResize() resize = nil end
-- (each change of the map's size in a drag, the game's own layout of it included: the drag's view put back)
function mod.ResizeStep() if resize then mod.FollowResize() end end
-- the window resized in a fight (OwnView.lua, the view's size changed): the own view keeps its centre and its
-- scale (the window shows more or less round it, as out of a fight), its art and icons laid out for the new size
function mod.OwnViewResized()
	if not own.on or not active then return end
	own.zoom = ZoomFor(map:GetMapID(), own.scale)
	if mod.OwnViewPlace then mod.OwnViewPlace() end
	if ApplyZoom then ApplyZoom() end
end

-- pan anywhere on the world, not just this map. Zoomed right out the world is centred;
-- zooming in, the view gains room to go past its edges (EDGE_SLACK, in by CENTRE_UNTIL), so
-- the wheel zooms about the point under the cursor from the first step
local EDGE_SLACK = 0.2          -- world widths / heights
local CENTRE_UNTIL = 1.6        -- zoom by which the view has all that room
local function Range(a0, a1, half, slack, t)
	local lo, hi = a0 + half, a1 - half
	local c = (a0 + a1) / 2
	local plainLo, plainHi = lo, hi         -- on the world, or (the view wider than it) centred
	if lo > hi then plainLo, plainHi = c, c end
	-- with room: the whole world kept in view (if wider), and EDGE_SLACK past it
	local fullLo, fullHi = math.min(lo, hi) - slack, math.max(lo, hi) + slack
	return plainLo + (fullLo - plainLo) * t, plainHi + (fullHi - plainHi) * t
end
local function Extents(origExtents)
	return function(self, scale)
		if not active then return origExtents(self, scale) end
		local mapID = map:GetMapID()
		local hw = self:NormalizeHorizontalSize(self:GetWidth() * 0.5 / scale)
		local hh = self:NormalizeVerticalSize(self:GetHeight() * 0.5 / scale)
		-- with the sea chart: anywhere on it, to its edges and no further, at every zoom
		local cl, ct, cr, cb
		if S.Chart and S.Chart.on then cl, ct, cr, cb = S.Chart.Rect(self:GetWidth(), self:GetHeight()) end
		if cl then
			local x0, y0 = FromWorld(mapID, cl, ct)
			local x1, y1 = FromWorld(mapID, cr, cb)
			local minX, maxX = Range(x0, x1, hw, 0, 0)
			local minY, maxY = Range(y0, y1, hh, 0, 0)
			return minX, maxX, minY, maxY
		end
		local x0, y0 = FromWorld(mapID, 0, 0)
		local x1, y1 = FromWorld(mapID, 1, 1)
		local t = Clamp((ZoomFor(mapID, scale) - 1) / (CENTRE_UNTIL - 1), 0, 1)
		local minX, maxX = Range(x0, x1, hw, (x1 - x0) * EDGE_SLACK, t)
		local minY, maxY = Range(y0, y1, hh, (y1 - y0) * EDGE_SLACK, t)
		return minX, maxX, minY, maxY
	end
end

-- the hover highlight. Blizzard's shows the host map's children: on the world, whole
-- continents. Once the continents' art (and its zone outlines) is in, it's the zone under
-- the cursor instead: the continent's own highlight for it, placed on the world (or with the map
-- underneath kept where it opened, on that map: Blizzard's would show only that map's children, #412)
local ZONE_HIGHLIGHT = 1.5      -- zoom from which the world highlights zones (Stitch.lua's continents half in)
-- (the highlight's cursor, and what it found: looked up again only when that moves a pixel, and put back
-- each frame, as Blizzard's Refresh puts up its own continent's glow every frame first: the map flickered, #507)
local hlLast = {}
local function FindZoneHighlight(pin, u, v, host)
	local h = hlLast
	h.shown = false
	local cont
	for _, id in ipairs(u and S.ChainAt(u, v) or {}) do
		local info = C_Map.GetMapInfo(id)
		if info and info.mapType == Enum.UIMapType.Continent then cont = id end
	end
	local l, r, t, b = S.Rect(cont or WORLD)
	if not cont or not l then return end
	local x, y = FromWorld(cont, u, v)
	local fid, atlas, tx, ty, w, ht, left, top = C_Map.GetMapHighlightInfoAtPosition(cont, x, y)
	if not ((fid and fid > 0) or atlas) or not w or w <= 0 or ht <= 0 then return end
	-- from the continent's normalized space to the host map's (the world's, 0..1, or the map underneath)
	local hl, hr, htop, hb = S.Rect(host)
	if not hl then return end
	local pw, ph = pin:GetWidth() / (hr - hl), pin:GetHeight() / (hb - htop)
	h.shown, h.fid, h.atlas, h.tx, h.ty = true, fid, atlas, tx, ty
	h.w, h.h = w * (r - l) * pw, ht * (b - t) * ph
	h.x, h.y = (l + left * (r - l) - hl) * pw, -(t + top * (b - t) - htop) * ph
end
local function HighlightZone(pin)
	local tex, h = pin.HighlightTexture, hlLast
	local u, v, pu = mod.CursorWorld()
	local key, host = sc:GetCanvasScale(), map:GetMapID()
	if not (u and h.u and h.key == key and h.host == host and math.abs(u - h.u) < pu and math.abs(v - h.v) < pu) then
		h.u, h.v, h.key, h.host = u, v, key, host
		FindZoneHighlight(pin, u, v, host)
	end
	if not h.shown then return tex:Hide() end
	if h.atlas then
		tex:SetAtlas(h.atlas, false, "TRILINEAR")
	else
		tex:SetTexture(h.fid, nil, nil, "TRILINEAR")
		tex:SetTexCoord(0, h.tx, 0, h.ty)
	end
	tex:ClearAllPoints()
	tex:SetSize(h.w, h.h)
	tex:SetPoint("TOPLEFT", h.x, h.y)
	tex:Show()
end
-- A highlight pin's artwork holds both the hover glow and the pulse. Disable the layer so the
-- native update can still manage its textures, even when it restarts the pulse on mouse leave.
local highlightPins = setmetatable({}, { __mode = "k" })
function mod.RefreshZoneHighlight()
	if not map then return end
	-- (off: none whatever map is underneath, not only while it's stitched: a city's glow up close, #475 #501)
	local suppress = mod.instanceWorldHidden or (mod.enabled and not mod.db.hoverHighlight)
	for pin in map:EnumeratePinsByTemplate("MapHighlightPinTemplate") do
		if highlightPins[pin] == nil and pin.Refresh and pin.HighlightTexture then
			highlightPins[pin] = false
			hooksecurefunc(pin, "Refresh", function(self)
				if mod.instanceWorldHidden then return self.HighlightTexture:Hide() end
				if mod.enabled and not mod.db.hoverHighlight then return self.HighlightTexture:Hide() end
				if active and (map:GetMapID() == WORLD or not mod.db.autoSwitch) and select(3, View()) >= ZONE_HIGHLIGHT then
					return HighlightZone(self)
				end
			end)
		end
		if suppress then
			if ns.Safe.Call(pin.IsDrawLayerEnabled, pin, "ARTWORK") then
				pin:DisableDrawLayer("ARTWORK")
				highlightPins[pin] = true
			end
		elseif highlightPins[pin] then
			pin:EnableDrawLayer("ARTWORK")
			highlightPins[pin] = false
			hlLast.u = nil
		end
	end
end

local function SetupHighlight()
	mod.RefreshZoneHighlight()
	hooksecurefunc(map, "AcquirePin", function(_, template)
		if template == "MapHighlightPinTemplate" then mod.RefreshZoneHighlight() end
	end)
end

-- wheel: a step, about the point under the cursor
local function OnMouseWheel(_, delta)
	if not active then return end
	ZoomAtCursor(delta > 0 and ZOOM_STEP or 1 / ZOOM_STEP)
end

-- Blizzard's map-pin button (#324), in one table: WorldMap's Setup is at Lua's 60 upvalues
local pinBtn = { syncing = false, pending = false }
function pinBtn.RuleOff()
	local rule = Enum and Enum.GameRule and Enum.GameRule.WorldMapTrackingPinDisabled
	return rule ~= nil and C_GameRules ~= nil and C_GameRules.IsGameRuleActive ~= nil and C_GameRules.IsGameRuleActive(rule) and true or false
end
function pinBtn.Find()
	for _, f in ipairs(map and map.overlayFrames or {}) do
		if f.SetActive and f.ActiveTexture then return f end
	end
end
function pinBtn.Armed()
	if pinBtn.RuleOff() then return false end
	local btn = pinBtn.Find()
	return btn and ((btn.IsActive and btn:IsActive()) or (btn.ActiveTexture and btn.ActiveTexture:IsShown())) and true or false
end
-- (armed, and not only waiting for combat's end to be put down)
function pinBtn.ArmedNow() return pinBtn.Armed() and not pinBtn.pending end
function pinBtn.Disarm()
	local btn = pinBtn.Find()
	if not (btn and btn.SetActive and pinBtn.Armed()) then
		pinBtn.pending = false
		return
	end
	if InCombatLockdown and InCombatLockdown() then
		pinBtn.pending = true
		return
	end
	pinBtn.pending = false
	pinBtn.syncing = true
	btn:SetActive(false)
	pinBtn.syncing = false
end

-- whose pin a Ctrl-click and Blizzard's map-pin button drop: the game's own with "Use the game's own map pin"
-- (gamePin), and a Ctrl-click with "Ctrl-click drops a pin" off (the game's, or another addon's: #19); else OpenMap's (#524)
function pinBtn.GameCtrl() return mod.db.gamePin == true or mod.db.ctrlClickPin == false end
function pinBtn.GameButton() return mod.db.gamePin == true end

-- a left click drops OpenMap's pin under the cursor when the menu's pin button or Blizzard's map-pin
-- button is on, or with Ctrl (unless either is the game's pin: above)
local function Dropping(button)
	return active and button == "LeftButton" and mod.DropWaypoint
		and ((IsControlKeyDown() and not pinBtn.GameCtrl()) or (mod.PinMode and mod.PinMode())
			or (pinBtn.ArmedNow() and not pinBtn.GameButton()))
end

-- a left click that's for the game's own pin (above; Dropping first: the menu's pin button is OpenMap's)
local function GameClick(button)
	return active and button == "LeftButton"
		and ((IsControlKeyDown() and pinBtn.GameCtrl()) or (pinBtn.ArmedNow() and pinBtn.GameButton()))
end

local function DropAtCursor()
	if mod.SetPinMode then mod.SetPinMode(false) end
	pinBtn.Disarm()
	mod.DropWaypoint(mod.CursorWorld())     -- (not the click position Blizzard passes: that's clamped to this map's rectangle)
end

-- clicks: in = the next map down under the cursor, out = the map above
-- Shift-click with Shortest Path Forever: its own click plans a journey to the point on the map
-- underneath (its GetNormalizedCursorPosition), which past that map's edge is off it (another
-- continent, or the whole world's view, where the game places nothing). There, the journey goes
-- through its API instead, to the point on the zone under the cursor
local function PathTo()
	local api = _G.ShortestPathForever and _G.ShortestPathForever.API
	if type(api) ~= "table" or type(api.Navigate) ~= "function" then return false end
	local chat = (ChatFrameUtil and ChatFrameUtil.GetActiveWindow) or _G.ChatEdit_GetActiveWindow
	if chat and chat() then return false end   -- (a chat box open: Shift-click puts a link in it)
	local u, v = mod.CursorWorld()
	if not u then return false end
	local host = map:GetMapID()
	local hx, hy = FromWorld(host, u, v)
	if host ~= WORLD and hx >= 0 and hx <= 1 and hy >= 0 and hy <= 1 then return false end
	local chain = S.ChainAt(u, v)
	local zone = chain[#chain]
	if not zone or zone == WORLD then return false end
	local x, y = FromWorld(zone, u, v)
	if x < 0 or x > 1 or y < 0 or y > 1 then return false end
	local ok, started = pcall(api.Navigate, "OpenMap", zone, x, y)
	return ok and started and true or false
end

-- a left press that wandered off and came back isn't a click: Blizzard's test only compares where it
-- went down with where it came up (about 4 pixels), so a drag back and forth over the map, or a slow
-- one that ends near its start, zoomed into the zone or city under the cursor (#37, #64)
local press = { moved = false }
local PRESS_SLOP_SQ = 20          -- (Blizzard's own click distance, squared: MAX_DIST_FOR_CLICK_SQ)
local function PressDown(_, button)
	if button ~= "LeftButton" then return end
	press.x, press.y = sc:GetCursorPosition()
	press.moved = false
end
local function PressMoved()
	if press.moved or not press.x or not sc.mouseButtonInfo.LeftButton.down then return end
	local x, y = sc:GetCursorPosition()
	local dx, dy = x - press.x, y - press.y
	if dx * dx + dy * dy > PRESS_SLOP_SQ then press.moved = true end
end
-- Follow mode held by a press (OnGrab): a left drag stops it; let go without one, it goes on (a click that
-- zoomed the map has stopped it already: GlideTo)
local function FollowHoldTrack()
	if not follow.held then return end
	if follow.held == "LeftButton" and press.moved then follow.held = false StopFollowing() return end
	if not IsMouseButtonDown(follow.held) then follow.held = false end
end
local function PressTrack()
	PressMoved()
	FollowHoldTrack()
end
local function WasDrag() return press.moved end

-- someone of your group's dot under the cursor (Blizzard's GroupMembersPin; read only, nothing written to it)
local function GroupDotUnderCursor()
	for pin in map:EnumeratePinsByTemplate("GroupMembersPinTemplate") do
		if pin:IsShown() and pin.GetMouseOverUnits then
			local units = { pcall(pin.GetMouseOverUnits, pin) }
			for i = 2, units[1] and #units or 0 do
				local unit = ns.Safe.Value(units[i])
				if type(unit) == "string" and unit ~= "player" then return true end
			end
		end
	end
	return false
end

-- the zone a map links at a world point that isn't on the stitched map (UiMapLink: Voidstorm on Quel'Thalas'
-- map), from the deepest map there; or nil
local function AwayZoneAt(chain, u, v)
	local deepest = chain and chain[#chain]
	if not deepest or deepest == WORLD or not u then return end
	if not S.Rect(deepest) then              -- (the chain has it already, the link's rectangle on its map)
		local info = ns.Safe.Call(C_Map.GetMapInfo, deepest)
		return type(info) == "table" and info.mapType == Enum.UIMapType.Zone and deepest or nil
	end
	local x, y = FromWorld(deepest, u, v)
	if not ns.Safe.Finite(x, y) or x < 0 or x > 1 or y < 0 or y > 1 then return end
	local info = ns.Safe.Call(C_Map.GetMapInfoAtPosition, deepest, x, y)
	if type(info) ~= "table" or not info.mapID or info.mapID == deepest or info.mapType ~= Enum.UIMapType.Zone then return end
	if S.Rect(info.mapID) then return end
	return info.mapID
end

local function OnCanvasClick(from, button)
	if from then pinBtn.seen = true end       -- (Blizzard's waypoint provider passed it on: pinBtn.Up)
	-- (a right-click on the map of the battleground you're in, or on a group dot anywhere, is never OpenMap's:
	-- Blizzard's group dots' Report AFK menu and its own way up a map, #472)
	if from and button == "RightButton" then
		local mapID = map:GetMapID()
		if mod.InsideBattleground and mapID and mod.InsideBattleground(mapID) then return false end
		-- (not on the own view in a fight: Blizzard's dots under it get no click, Nav.lua has its own)
		if not own.on and GroupDotUnderCursor() then return false end
	end
	-- NeedRoll draws over a world-map host: a click must not select a zone underneath it.
	if mod.instanceWorldHidden then return true end
	if not active then return false end
	if Dropping(button) then
		DropAtCursor()
		return true
	end
	-- (Shift-click is other addons' first, Shortest Path Forever's journeys: handled by none of them,
	-- it comes back here through NavigateToCursor, `from` nil, and zooms in as a click)
	if from and button == "LeftButton" and IsShiftKeyDown() then return PathTo() end
	-- (a click for the game's own pin is Blizzard's waypoint provider's, which comes before this and took it unless the
	-- game's rule is against it, and other addons', Map Pin Enhanced's: passed on, not a zoom that ends the click
	-- here (#19))
	if from and GameClick(button) then
		-- (in a fight Blizzard's canvas is under OpenMap's own view and never gets it: the waypoint set from here, Nav.lua)
		if own.on then
			if not pinBtn.RuleOff() and mod.OwnViewWaypoint then mod.OwnViewWaypoint() end
			return true
		end
		return false
	end
	-- (right-click with "Right-click zooms out" off is the map's and other addons', Questie's objectives:
	-- passed on, #117. The controller's B, `from` nil, still steps out)
	if from and button == "RightButton" and mod.db.rightClickOut == false then return false end
	if from and button == "LeftButton" and WasDrag() then return true end
	local u, v = mod.CursorWorld()
	local _, _, zoom = View()
	local chain = S.ChainAt(u, v)
	if button == "LeftButton" then
		for _, id in ipairs(chain) do
			if id ~= WORLD and Stitchable(id) and FitZoom(id) > zoom * 1.05 then
				local l, r, t, b = S.Rect(id)
				GlideTo((l + r) / 2, (t + b) / 2, FitZoom(id))
				return true
			end
		end
		-- (a zone drawn on its continent's map but somewhere else in the world, Voidstorm and Harandar on
		-- Quel'Thalas', #688: the game links it there, and it has no place on the stitched map. Its own map
		-- opened, as Blizzard's map does)
		local away = AwayZoneAt(chain, u, v)
		if away and not InCombatLockdown() then S.OpenMap(away) end
	elseif button == "RightButton" then
		if mod.ClearFlightRoute then mod:ClearFlightRoute() end
		-- (a city's map is its continent's child in the game's tables: out of it, its own zone comes
		-- first, as out of any other part of that zone; ns.MapCityZones, banners.py)
		-- (S.ChainAt puts it there itself now: kept for safety, not twice)
		local zone = ns.MapCityZones and ns.MapCityZones[chain[#chain]]
		if zone and chain[#chain - 1] ~= zone then tinsert(chain, #chain, zone) end
		local target = WORLD
		for _, id in ipairs(chain) do
			if id ~= WORLD and Stitchable(id) and FitZoom(id) < zoom * 0.95 then target = id end
		end
		if following and FitZoom(target) >= zoom * 0.95 then return true end   -- (Follow mode: no zoom out, nothing changes)
		local l, r, t, b = S.Rect(target)
		GlideTo((l + r) / 2, (t + b) / 2, FitZoom(target))
	end
	return true
end

function pinBtn.OnCanvasDrop(_, button)
	if mod.instanceWorldHidden or not Dropping(button) then return false end
	-- A drag back to its start can reach the click handlers. Consume it before either pin handler places one.
	if not WasDrag() then DropAtCursor() end
	return true
end
-- (it runs before Blizzard's handlers, so not in a battleground or arena: called ahead of the group dots' own,
-- OpenMap's code left the Report menu they open running as OpenMap's, and Report was blocked, #595, as #472.
-- Blizzard's map keeps its handlers by function, so taking it off and putting it back is one table entry)
function pinBtn.HoldDrop()
	local inside, kind = false, nil
	if IsInInstance then inside, kind = IsInInstance() end
	local want = not (inside and (kind == "pvp" or kind == "arena"))
	if want == (pinBtn.dropOn or false) then return end
	if want then
		map:AddCanvasClickHandler(pinBtn.OnCanvasDrop, 100)
	elseif map.RemoveCanvasClickHandler then
		map:RemoveCanvasClickHandler(pinBtn.OnCanvasDrop)
	else
		return
	end
	pinBtn.dropOn = want
end

-- our icons: a press still drags the map, a click is the icon's
-- the map was grabbed (on it or on one of our icons)
local function OnGrab(_, button)
	userMoved = true
	followOpenUntil = 0               -- (the map is the user's: Follow mode doesn't go on by itself now)
	-- Follow mode: a left or right press only holds it: a drag (FollowHoldTrack) or a click that zooms the map
	-- (OnCanvasClick's glide) stops it then, keeping the zoom from before; any other click lets it go on.
	-- Middle-click (Find me at this zoom) leaves it as it is. In a fight (the own view's press, no button) it stops
	if button == "LeftButton" or button == "RightButton" then
		follow.held = following and button or false
	elseif button ~= "MiddleButton" then
		StopFollowing()
	end
	if not own.on then waitingView = nil end   -- (the view is the user's again: not put back where it was as combat ends)
	if anim and anim.mode == "glide" then anim = nil end   -- a grab stops a glide where it is
end

local function OnPinMouseDown(_, button)
	if InCombatLockdown() then
		PressDown(nil, button)
		if mod.OwnDragStart then mod.OwnDragStart(button) end
		OnGrab()                      -- (in a fight any press on the map stops Follow mode: the own view's drag is its own)
		return
	end
	sc:OnMouseDown(button)
	PressDown(nil, button)
	OnGrab(nil, button)
end

local function OnPinMouseUp(pin, button)
	if InCombatLockdown() then
		local dragged = mod.OwnDragStop and mod.OwnDragStop()
		if button == "LeftButton" and not dragged then
			if pinBtn.OnIcon(pin, button) then return end
			if pin.OnClick then pin:OnClick() end
		end
		return
	end
	local x, y = sc:GetCursorPosition()
	if button ~= "LeftButton" or not sc:WouldCursorPositionBeClick(button, x, y) or WasDrag() then
		sc:OnMouseUp(button)
		return
	end
	sc.mouseButtonInfo.LeftButton.down = false
	if pinBtn.OnIcon(pin, button) then return end
	if pin.OnClick then pin:OnClick() end
end

-- a click on one of Blizzard's map icons goes to its pin handlers, not the canvas's: dropping a
-- pin works there too (Blizzard's own only took Ctrl-clicks, never the menu's pin button)
-- (the game's pin there: set from here at the cursor, on the zone there, as a click on the map would be)
local function OnBlizzardPinAction(_, action, button)
	local drop = Dropping(button)
	local game = not drop and GameClick(button) and not pinBtn.RuleOff() and mod.OwnViewWaypoint
	if not (drop or game) then return false end
	if action == MapCanvasMixin.MouseAction.Click then
		if drop then DropAtCursor() else mod.OwnViewWaypoint() end
	end
	return action ~= MapCanvasMixin.MouseAction.Up
end

-- a left click on one of OpenMap's icons: OpenMap's pin dropped on it, or the game's set there; a pin's (the map
-- pins', the waypoint's) own Ctrl-click is its own, taking it off (Pins.lua, Nav.lua). True if it's done
function pinBtn.OnIcon(pin, button)
	if IsControlKeyDown() and pin.ctrlClick then return false end
	if Dropping(button) then DropAtCursor() return true end
	if GameClick(button) and not pinBtn.RuleOff() and mod.OwnViewWaypoint then mod.OwnViewWaypoint() return true end
	return false
end

-- Blizzard's waypoint provider takes a Ctrl-click and a click with its map-pin button on before OpenMap's handler
-- (its priority 90; OpenMap's after Blizzard's, #472) and sets the game's waypoint at the cursor on the map
-- underneath, clamped to its edge. After it, from hooks on the map's mouse down and up (nothing of Blizzard's
-- written): OpenMap's pin instead where the click is OpenMap's, else the game's put where the click was (Nav.lua)
function pinBtn.Down(_, button)
	if button ~= "LeftButton" then return end
	pinBtn.armedDown = pinBtn.Armed()
	pinBtn.before = mod.GameWaypointNow and mod.GameWaypointNow() or false
	pinBtn.seen = false
end
function pinBtn.Up(_, button)
	if button ~= "LeftButton" or not active or own.on or pinBtn.seen or InCombatLockdown() or pinBtn.RuleOff() then return end
	if not mod.GameWaypointClicked or not press.x then return end
	local x, y = sc:GetCursorPosition()
	local dx, dy = x - press.x, y - press.y
	if dx * dx + dy * dy > PRESS_SLOP_SQ then return end    -- (not a click to Blizzard either: its own test)
	local game
	if pinBtn.armedDown then game = pinBtn.GameButton()
	elseif IsControlKeyDown() then game = pinBtn.GameCtrl()
	else
		if mod.ZoneWaypoint then mod.ZoneWaypoint() end    -- (another addon's waypoint, set by its click)
		return
	end
	if mod.GameWaypointClicked(pinBtn.before, game) and not game then DropAtCursor() end
end

-- one part of the setup, its time kept (ns.loadMs.parts: /openmap status)
-- /openmap bisect (a test build's): parts of OpenMap's map left out at login, by name, to find which one taints
-- Blizzard's map (#472): the setups below (Timed's names), and Click, Handlers and Provider (what OpenMap registers on
-- Blizzard's map). Kept in mod.db.bisect for the version it was set in (a new version starts with everything
-- on); a /reload applies it
mod.BISECT = { "Extras", "Flights", "Nav", "Pins", "Friends", "Quests", "Dungeons", "Battlegrounds", "Explore", "News",
	"Panel", "Paint", "Sketch", "Debug", "Bench", "Gamepad", "Report", "Window", "Compat", "Click", "Handlers", "Provider",
	"WindowPlace", "WindowClamp", "WindowLog", "WindowGrips" }   -- (the last four: parts of Window's)
function mod.Skipped(name)
	local s = mod.db and mod.db.bisect
	if type(s) ~= "table" then return false end
	if mod.db.bisectVersion ~= ns.version then mod.db.bisect, mod.db.bisectVersion = nil, nil return false end
	return s[name] or false
end
function mod:Bisect(arg)
	local s = type(mod.db.bisect) == "table" and mod.db.bisectVersion == ns.version and mod.db.bisect or {}
	arg = (arg or ""):lower()
	local known = {}
	for _, n in ipairs(mod.BISECT) do known[n:lower()] = n end
	if arg == "none" then s = {}
	elseif arg == "all" then s = {} for _, n in ipairs(mod.BISECT) do s[n] = true end
	elseif arg ~= "" then
		for word in arg:gmatch("%S+") do
			local n = known[word]
			if n then s[n] = not s[n] or nil else ns:Print("bisect: no part called " .. word) end
		end
	end
	mod.db.bisect = next(s) and s or nil
	mod.db.bisectVersion = mod.db.bisect and ns.version or nil
	local off = {}
	for _, n in ipairs(mod.BISECT) do if s[n] then off[#off + 1] = n end end
	ns:Print("bisect: left out at login: " .. (#off > 0 and table.concat(off, " ") or "nothing") .. ". Parts: "
		.. table.concat(mod.BISECT, " ") .. ". /openmap bisect <part ...> switches them, none, all; then /reload.")
end

local function Timed(name, fn, ...)
	if not fn or mod.Skipped(name) then return end
	local t0 = debugprofilestop and debugprofilestop()
	fn(...)
	if t0 then ns.loadMs.parts[name] = debugprofilestop() - t0 end
end

-- Follow mode as the map closes: the zoom it was following you at, and the map it closed on, for the next opening
-- (out of Setup: its upvalues are at Lua's limit)
function mod.FollowOnHide()
	if not FollowHere() then following, follow.atZoom = false, nil return end
	follow.closedOn = map and map:GetMapID()
	if active then
		local zoom = FollowZoomNow()
		if following and ns.Safe.Finite(zoom) and zoom > 0 then mod.db.followZoom = zoom end
	end
	following = false
	follow.atZoom = nil
end

-- Follow mode as the map opens: the view is put straight on you, at the zoom kept (FollowOpenView, here
-- and through Nav.lua's SavedView), and it follows you; once it's laid out, FollowOpenCheck makes sure.
-- Only for the map opened for you (your zone's), not one put up for a quest
function mod.FollowOnShow()
	following = false
	if not FollowHere() then followOpenUntil = 0 return end
	followOpenUntil = follow.OPEN_FRAMES   -- (FollowOpenCheck, each frame)
	follow.openSince = nil
	-- (reopened with no reset, the map as it was left, a drag away from you: put on you now, before it's drawn.
	-- Your map, or the one it was left on; not one put up for a quest)
	if not active or mod.db.followPlayer ~= true then return end
	local id = map:GetMapID()
	local yours = YourMap(id)
	if not (yours or (follow.closedOn and id == follow.closedOn)) then return end
	local fu, fv, fz = mod.FollowOpenView(yours and id or nil)
	if not fu then return end
	fz = Clamp(fz, LeastZoom(), MaxZoomAt(fu, fv))
	ShowWorld(fu, fv, fz)
	userMoved = true
	following, follow.atZoom = true, fz
end

-- the view the map opens on in Follow mode, for Nav.lua's SavedView: you, at the zoom kept (or `zoom`, before
-- any was). Follow mode on, the map always opens following you, however it was left (a drag away from you, a
-- zoom out over the world). nil when it's off or where you are isn't known. mapID: the map opening (only
-- your zone's, or the one shown for it), nil for any
function mod.FollowOpenView(mapID, zoom)
	if mod.db.followPlayer ~= true then return end
	local fu, fv = PlayerWorldNow()
	if not fu then return end
	if mapID then
		local zone = ns.Safe.Call(C_Map.GetBestMapForUnit, "player")
		local display = MapUtil and MapUtil.GetDisplayableMapForPlayer and ns.Safe.Call(MapUtil.GetDisplayableMapForPlayer)
		if mapID ~= zone and mapID ~= display then return end
	end
	local keep = mod.db.followZoom
	if not (ns.Safe.Finite(keep) and keep > 0) then keep = zoom end
	if not (ns.Safe.Finite(keep) and keep > 0) then return end
	return fu, fv, keep
end

local function Setup()
	local setupStart = debugprofilestop and debugprofilestop()
	map = _G.WorldMapFrame
	sc = map and map.ScrollContainer
	if not sc or not sc.CreateZoomLevels or not map.GetPinFrameLevelsManager or not map:GetPinFrameLevelsManager() then
		ns:Print(ns.L["World map: Blizzard's map isn't the expected kind; the seamless map is off."])
		return
	end
	wheelMode = sc.mouseWheelZoomMode or MAP_CANVAS_MOUSE_WHEEL_ZOOM_BEHAVIOR_FULL
	scalingMode = sc.scalingMode or "SCALING_MODE_TRANSLATE_FASTER_THAN_SCALE"

	-- our art sits just above Blizzard's exploration overlays, our icons above the highlight
	local fl = map:GetPinFrameLevelsManager()
	local okArt = fl:InsertFrameLevelAbove("PIN_FRAME_LEVEL_OPENMAP_STITCH", "PIN_FRAME_LEVEL_MAP_EXPLORATION", ART_RANGE)
	local okIcons = fl:InsertFrameLevelAbove("PIN_FRAME_LEVEL_OPENMAP_ICONS", "PIN_FRAME_LEVEL_MAP_HIGHLIGHT", 6)
	-- (and where they came out: the art over the exploration overlays, the icons over all of the art.
	-- Said, not acted on, till the real levels are known in game: /openmap status prints them. PR #22)
	local art = okArt and fl:GetValidFrameLevel("PIN_FRAME_LEVEL_OPENMAP_STITCH")
	local icons = okIcons and fl:GetValidFrameLevel("PIN_FRAME_LEVEL_OPENMAP_ICONS")
	local explore = fl:GetValidFrameLevel("PIN_FRAME_LEVEL_MAP_EXPLORATION")
	if not (art and icons and explore and art > explore and icons > art + ART_RANGE) then
		ns:Print(ns.L["World map: Blizzard's map layers aren't the expected ones; the stitched art may cover some map icons."])
	end

	S.OnPinMouseDown, S.OnPinMouseUp = OnPinMouseDown, OnPinMouseUp
	S.GlideToWorld = function(u, v, zoom) GlideTo(u, v, math.max(zoom or 1, select(3, View()))) end
	-- glides until a world rectangle (normalized) just fills the view
	S.GlideToRect = function(u0, v0, u1, v1, fill)
		local W, H = S.Size()
		local z = math.min(sc:GetWidth() / ((u1 - u0) * W), sc:GetHeight() / ((v1 - v0) * H)) / FitPx()
		GlideTo((u0 + u1) / 2, (v0 + v1) / 2, z * (fill or 1))
	end
	S.OpenMap = function(mapID) KeepPadCursor(map.SetMapID, map, mapID) end
	S.Switching = function() return switching end   -- (the map underneath following the view, not another map put up)
	hooksecurefunc(sc, "CreateZoomLevels", Ours("zoom levels", OnCreateZoomLevels))
	-- (hooked after Blizzard's, never in its place: Blizzard's code calling OpenMap's taints what it does next,
	-- the quest log's protected calls included, #345. Its reset done, ours puts the view where it should be)
	local ourReset = Ours("reset zoom", ResetView)
	mod.SetupMapOpen(ourReset)
	hooksecurefunc(sc, "ResetZoom", function(self)
		if not active or switching then return end
		-- (Blizzard resets its view in a fight too, the quest log opened from the tracker: the whole map then,
		-- left as it is till combat ends, and OpenMap's view put up then, CombatOver)
		if InCombatLockdown() then
			if mod.OwnViewStart and mod.OwnViewStart() then ourReset(self) else resetDue = true end
			return
		end
		if mod.WaitForMapShow("view") then return end
		ourReset(self)
	end)
	mod.ResetDue = function()
		if resetDue and active and map:IsShown() and not InCombatLockdown() then ourReset(sc) end
		resetDue = false
	end
	if map.RefreshDetailLayers then hooksecurefunc(map, "RefreshDetailLayers", BlizzardArt) end
	-- (the world's room to pan, put in after Blizzard works out its map's, out of combat)
	local extents = Extents(function() end)
	hooksecurefunc(sc, "CalculateScrollExtents", function(self)
		if not active or InCombatLockdown() then return end
		if mod.WaitForMapShow("pan") then return end
		local x0, x1, y0, y1 = extents(self, self:GetCanvasScale())
		if x0 then self.scrollXExtentsMin, self.scrollXExtentsMax, self.scrollYExtentsMin, self.scrollYExtentsMax = x0, x1, y0, y1 end
	end)
	sc:HookScript("OnSizeChanged", mod.ResizeStep)
	sc:HookScript("OnMouseWheel", OnMouseWheel)
	sc:HookScript("OnMouseDown", OnGrab)
	sc:HookScript("OnMouseDown", PressDown)
	sc:HookScript("OnMouseDown", pinBtn.Down)
	-- Listen directly: Blizzard's canvas click dispatcher only tracks left/right buttons.
	sc:HookScript("OnMouseUp", function(_, button)
		if active and button == "MiddleButton" then mod:FindMe(true) end
	end)
	sc:HookScript("OnMouseUp", pinBtn.Up)
	sc:HookScript("OnUpdate", Animate)
	sc:HookScript("OnUpdate", PressTrack)
	-- the gamepad (Forever's gamepad mode): its zoom stick is ours on the stitched map (PadZoom);
	-- its A (Blizzard's icons under the cursor, then this) presses OpenMap's control or icon under
	-- the cursor (Gamepad.lua), or else zooms in as a click does; its X, with no icon under the
	-- cursor, zooms out a map as a right-click does (Blizzard's would change the map underneath)
	-- (the gamepad's ways in, OpenMap's map with the controller only: padMap, a test, off. Replaced, not hooked:
	-- they answer Blizzard's code, which a hook can't; they'd taint the map for everyone else)
	local padHooks = mod.db.padMap
	if padHooks and sc.IsGamepadZooming then
		local zooming = sc.IsGamepadZooming
		sc.IsGamepadZooming = function(self, ...)   -- (padMap only)
			if active then return false end
			return zooming(self, ...)
		end
	end
	-- other addons' view changes (zoom remembered per map, keep centred, a jump into a cave) don't
	-- apply on the stitched map: its view is OpenMap's. Blizzard's own calls go through
	if debugstack then
		-- (put back after another addon's change, not stopped before it: a hook, as above)
		hooksecurefunc(sc, "InstantPanAndZoom", function()
			if not active or InCombatLockdown() or not live then return end
			local caller = (debugstack(3, 1, 0) or ""):match("AddOns[\\/]([^\\/]+)[\\/]")
			if caller and caller ~= "OpenMap" and not caller:find("^Blizzard_") then
				local u, v, zoom = live[1], live[2], live[3]
				C_Timer.After(0, function() if active and not InCombatLockdown() then ShowWorld(u, v, zoom) end end)
			end
		end)
	end
	if padHooks and map.NavigateToGamepadCursor then
		local navigate = map.NavigateToGamepadCursor
		map.NavigateToGamepadCursor = function(self, ...)   -- (padMap only)
			local x, y = PadCursor()
			-- (A has just clicked Blizzard's own icons under the cursor, GamepadMapClick's ClickHoveredPins:
			-- then OpenMap's icon there isn't pressed as well, only its windows over the map)
			local clicked = self.GetHoveredPin and self:GetHoveredPin() ~= nil
			if x and mod.PadPress and mod.PadPress(x, y, clicked) then return true end
			if not active then return navigate(self, ...) end
			if clicked then return true end
			return OnCanvasClick(nil, "LeftButton")
		end
	end
	-- the pad's waypoint (its left stick pressed: GamepadTryPlaceWaypoint) is set where the cursor is on
	-- the map underneath, clamped to its edge: on the stitched map, where the cursor is, on the zone there
	if map.GamepadTryPlaceWaypoint then
		hooksecurefunc(map, "GamepadTryPlaceWaypoint", function()
			if not active or InCombatLockdown() or not PadCursor() or not (C_Map.HasUserWaypoint and C_Map.HasUserWaypoint()) then return end   -- (#295)
			local u, v = mod.CursorWorld()
			local chain = u and S.ChainAt(u, v)
			local mapID = chain and chain[#chain]
			if not mapID or mapID == WORLD or not UiMapPoint then return end
			if C_Map.CanSetUserWaypointOnMap and not C_Map.CanSetUserWaypointOnMap(mapID) then return end
			local x, y = FromWorld(mapID, u, v)
			pcall(C_Map.SetUserWaypoint, UiMapPoint.CreateFromCoordinates(mapID, x, y))
		end)
	end
	if padHooks and map.NavigateToParentMap then
		local up = map.NavigateToParentMap
		map.NavigateToParentMap = function(self, ...)   -- (padMap only)
			if active and PadFocus() then return OnCanvasClick(nil, "RightButton") end
			return up(self, ...)
		end
	end
	if not mod.Skipped("Click") then
		-- Forever's waypoint provider takes Ctrl-clicks and armed pin clicks at priority 90 (#524).
		if ns.Client == "Forever" then
			pinBtn.HoldDrop()
			ns.RegisterEvent(pinBtn, "PLAYER_ENTERING_WORLD", pinBtn.HoldDrop)
			ns.RegisterEvent(pinBtn, "ZONE_CHANGED_NEW_AREA", pinBtn.HoldDrop)
		end
		-- Navigation follows Blizzard's handlers, including the group dots' Report AFK menu (#472).
		map:AddCanvasClickHandler(OnCanvasClick, -1)
	end
	if map.AddGlobalPinMouseActionHandler and MapCanvasMixin and MapCanvasMixin.MouseAction and not mod.Skipped("Handlers") then
		map:AddGlobalPinMouseActionHandler(OnBlizzardPinAction, 1000)
	end
	-- Blizzard's pin cursor while the menu's pin button or Blizzard's map-pin button is on
	if map.AddCursorHandler and not mod.Skipped("Handlers") then
		map:AddCursorHandler(function()
			if active and ((mod.PinMode and mod.PinMode()) or pinBtn.ArmedNow()) then return "MAP_PIN_CURSOR" end
		end, 1000)
	end
	function mod.SyncBlizzardPin(on)
		if pinBtn.syncing or on then return end
		pinBtn.Disarm()
	end
	local hookedPinBtn                -- (Blizzard's map-pin button, once hooked: here, Setup is at Lua's 60 upvalues)
	local function HookBlizzardPin()
		local btn = pinBtn.Find()
		-- (kept here, not as a field on Blizzard's button: a field OpenMap writes there is read as tainted)
		if not btn or btn == hookedPinBtn then return end
		hookedPinBtn = btn
		hooksecurefunc(btn, "SetActive", function(_, on)
			if pinBtn.syncing or pinBtn.RuleOff() or not active or not mod.SetPinMode then return end
			if on and pinBtn.GameButton() then return end     -- (the game's own pin: not OpenMap's pin mode)
			pinBtn.syncing = true
			mod.SetPinMode(on and true or false)
			pinBtn.syncing = false
		end)
	end
	HookBlizzardPin()
	if map.RefreshOverlayFrames then hooksecurefunc(map, "RefreshOverlayFrames", HookBlizzardPin) end
	ns.RegisterEvent({}, "PLAYER_REGEN_ENABLED", function()
		if pinBtn.pending then pinBtn.Disarm() end
	end)
	SetupHighlight()
	-- a quest's details, Back: the map stays where you're looking (most likely at the quest's place,
	-- to pick another nearby). Blizzard puts back the map it was on when they opened, and a map Blizzard
	-- puts up shows whole: the view from just before that comes back
	if QuestMapFrame_ReturnFromQuestDetails then
		hooksecurefunc("QuestMapFrame_ReturnFromQuestDetails", function()
			local b = beforeReset
			if b and b.at == GetTime() and active and map:IsShown() then mod.ShowNow(b[1], b[2], b[3]) end
		end)
	end
	-- a quest's details (the tracker's click opens the map, then them): Blizzard closes them when its map
	-- changes, and the view kept from the last opening could have the map underneath follow it off the
	-- quest's map (the tracker's first click showed the quest list: #224). So a view that would leave
	-- their map shows that map whole instead
	if QuestMapFrame_ShowQuestDetails then
		hooksecurefunc("QuestMapFrame_ShowQuestDetails", function()
			local d = QuestMapFrame and QuestMapFrame.DetailsFrame
			local id = d and d.questMapID
			if not (active and not anim and id and id ~= 0 and id == map:GetMapID() and map:IsShown()) then return end
			local u, v, zoom = View()
			-- (or the map opened for the quest, its first frame not drawn yet: shown whole, as Blizzard shows it;
			-- "Center on player, keep zoom" kept you at your zoom in your own zone, the quest off screen: #255)
			if u and (not live or PickMap(u, v, zoom, id) ~= id) then
				local aw, ah = S.ArtSize(id)
				if aw then SetView(math.min(sc:GetWidth() / aw, sc:GetHeight() / ah), 0.5, 0.5) end
			end
		end)
	end

	local dp = CreateFromMixins(MapCanvasDataProviderMixin)
	dp.OnCanvasScaleChanged = Ours("scale changed", function()
		if viewSetting or InCombatLockdown() or not active then return ApplyZoom() end
		if scaleWaiting then return end
		scaleWaiting = true
		C_Timer.After(0, function()
			if scaleWaiting then scaleWaiting = false ApplyZoom() end   -- (no view of OpenMap's followed it)
		end)
	end)
	dp.OnCanvasPanChanged = ApplyView
	dp.OnMapChanged = function()
		-- (another map put up, a quest's or a dungeon's: Follow mode stops. Your own map put up again doesn't stop it)
		if not switching and not mod.FollowYourMap(map:GetMapID()) then mod.StopFollowing() end
		mod.OwnMapChanged()
		mod.RefreshZoneHighlight()
		ApplyZoom()
		if mod.OnHostMapChanged then mod.OnHostMapChanged() end
		if mod.RefreshPortrait then pcall(mod.RefreshPortrait) end   -- (OpenMap's icon only while stitching)
	end
	hooksecurefunc(map, "OnMapChanged", function()
		if active then RaisePlayer() end
		-- (NeedRoll's map goes as another map is picked: the world's back, as after its right-click)
		if mod.instanceWorldHidden and mod.instanceHost and map:IsShown() and map:GetMapID() ~= mod.instanceHost
			and not (mod.DungeonJournalMapShown and mod.DungeonJournalMapShown()) then
			mod.instanceWorldBrowsing = true
			mod:RefreshInstancePins()
			if not InCombatLockdown() then sc:CreateZoomLevels() sc:ResetZoom() end
		end
	end)
	dp.OnHide = function()
		mod.instanceHost = nil
		mod.FollowOnHide()   -- (Follow mode: the zoom it followed you at, for the next opening)
		-- (the view noted first: closed in a fight, it's the own view's, which stopping it leaves behind; read
		-- after, it was Blizzard's canvas's, the view from before the fight, and the map reopened there)
		if mod.OnMapHidden then mod:OnMapHidden() end
		if mod.OwnViewStop then mod.OwnViewStop(false) end
		mod.instanceWorldBrowsing = nil
		mod.instanceMapGeneration = (mod.instanceMapGeneration or 0) + 1
		live = nil
		ticker:Hide()
	end
	local shown = Ours("map shown", function()
		mod.RefreshZoneHighlight()
		mod.instanceWorldBrowsing = nil
		mod.instanceMapGeneration = (mod.instanceMapGeneration or 0) + 1
		if not (S.IsBuilt() and ExtrasBuilt()) and map:GetMapID() and not (mod.InsideBattleground and mod.InsideBattleground(map:GetMapID())) then
			sc:OnCanvasSizeChanged()                -- built on first showing (not from here on your battleground's map, #472)
		end
		mod.instanceHost = map:GetMapID()
		mod:RefreshInstancePins()
		if mod.instanceWorldHidden then ticker:Show() RaisePlayer() end
		-- (Dungeon Journal puts its map up as the map opens, maybe after this)
		if mod.HasDungeonJournal and mod.HasDungeonJournal() then
			C_Timer.After(0, function() if map:IsShown() then mod:RefreshInstancePins() end end)
		end
		if active then
			ticker:Show()
			S.Recull()
			ApplyZoom()
			RaisePlayer()
		end
		-- (opened in a fight: the own view at once, not only once it's zoomed or dragged, OwnView.lua)
		if InCombatLockdown() and mod.OwnViewStart then C_Timer.After(0, function() mod.OwnViewStart() end) end
		if mod.OnMapShown then mod:OnMapShown() end
	end)
	dp.OnShow = function()
		if debugprofilestop then openStart, openOurs, openFrames, openParts = debugprofilestop(), 0, 0, {} openTimer:Show() end
		AfterOpening()
		shown()
		-- Follow mode can set the view too. On a restricted opening it follows the deferred reset.
		if active and not InCombatLockdown() and mod.WaitForMapShow("follow") then return end
		mod.FollowOnShow()
	end
	if not mod.Skipped("Provider") then map:AddDataProvider(dp) end

	Timed("Extras", mod.SetupExtras, mod, map)
	Timed("Flights", mod.SetupFlights, mod)
	if mod.SetupTownsfolk then mod:SetupTownsfolk(map) end
	-- map closed: the world-wide re-grade waits for the next opening
	-- (dirty from the start: the map is built at login, maybe before the game has sent what you explored)
	local exploredDirty, citiesDirty = true, false
	ns.RegisterEvent(mod, "MAP_EXPLORATION_UPDATED", function()
		if not S.IsBuilt() then return end
		if map:IsShown() then S.RefreshExplored() else exploredDirty = true end
	end)
	-- (into a city: found, though nothing was explored there just now)
	ns.RegisterEvent(mod, "ZONE_CHANGED_NEW_AREA", function()
		if not S.IsBuilt() then return end
		if map:IsShown() then S.RefreshCities() else citiesDirty = true end
		exploredDirty = true
	end)
	-- (into a new subzone, where exploring happens: what's explored read again at the next opening, not only on
	-- MAP_EXPLORATION_UPDATED, which a reveal can come without: places you'd found weren't shown, #410 #422)
	local exploredOwner = {}
	ns.RegisterEvent(exploredOwner, "ZONE_CHANGED", function()
		if not S.IsBuilt() then return end
		if map:IsShown() then S.RefreshExplored() else exploredDirty = true end
	end)
	map:HookScript("OnShow", function()
		if not (exploredDirty or citiesDirty) then return end
		C_Timer.After(0, function()
			if not S.IsBuilt() then return end
			if exploredDirty then exploredDirty = false citiesDirty = false S.RefreshExplored()
			elseif citiesDirty then citiesDirty = false S.RefreshCities() end
		end)
	end)
	Timed("Nav", mod.SetupNav, mod, map)          -- (before the menu; Nav puts the search on the title bar)
	Timed("Pins", mod.SetupPins, mod, map)
	if mod.SetupOwnView then mod:SetupOwnView(map) end   -- (the map in a fight: OwnView.lua)
	Timed("Friends", mod.SetupFriends, mod, map)
	Timed("Quests", mod.SetupQuests, mod, map)
	Timed("Dungeons", mod.SetupDungeons, mod, map)
	Timed("Battlegrounds", mod.SetupBattlegrounds, mod, map)
	if mod.SetupExplore then Timed("Explore", mod.SetupExplore, mod, map) end   -- (Forever's toc only)
	-- (the map's pins' mouse setters held through fights: off in 0.8.14 for #472, and opening the map or the quest log
	-- in a fight was "action blocked" again, #516. Never set up in a battleground or arena: Combat.lua)
	Timed("Combat", mod.SetupCombat, mod, map)
	ns.RegisterEvent(viewOwner, "PLAYER_REGEN_ENABLED", mod.CombatOver)
	-- (a fight with the map open: the own view, OwnView.lua)
	ns.RegisterEvent(viewOwner, "PLAYER_REGEN_DISABLED", function() if mod.OwnViewStart then mod.OwnViewStart() end end)
	-- (the map built ahead once the loading screen is gone: Prebuild)
	if not ns.RegisterEvent(prebuildOwner, "LOADING_SCREEN_DISABLED", PrebuildSoon) then
		ns.RegisterEvent(prebuildOwner, "PLAYER_ENTERING_WORLD", PrebuildSoon)
	end
	Timed("News", mod.SetupNews, mod)
	Timed("Panel", mod.SetupPanel, mod, map)
	Timed("Paint", mod.SetupPaint, mod, map)
	Timed("Sketch", mod.SetupSketch, mod, map)
	Timed("Debug", mod.SetupDebug, mod, map)
	Timed("Bench", mod.SetupBench, mod, map)
	Timed("Gamepad", mod.SetupGamepad, mod, map)
	Timed("Report", mod.SetupReport, mod, map)
	Timed("Window", mod.SetupWindow, mod, map)
	Timed("Compat", mod.SetupCompat, mod, map)

	if setupStart then ns.loadMs.setup = debugprofilestop() - setupStart end

	-- the map may already be showing something
	if map:IsShown() and map:GetMapID() and not (mod.InsideBattleground and mod.InsideBattleground(map:GetMapID())) then
		sc:OnCanvasSizeChanged()
	end
end

-- for Extras / Flights / Townsfolk / Panel / Paint
function mod.IsStitched() return active end
-- Unexplored areas: every character's (the account's setting), or this character's own once it has one
-- (Unexplored areas for this character, the menu's: mod.char.unexploredOwn)
function mod.Unexplored()
	local c = mod.char
	if c and c.unexploredOwn and c.unexplored then return c.unexplored end
	return mod.db.unexplored
end
function mod.SetUnexplored(v)
	local c = mod.char
	if c and c.unexploredOwn then c.unexplored = v else mod.db.unexplored = v end
	mod:Refresh()
end
function mod.SetUnexploredOwn(on)
	local c = mod.char
	if not c then return end
	if on and not c.unexploredOwn then c.unexplored = mod.db.unexplored end   -- (starts as it is now)
	c.unexploredOwn = on and true or nil
	mod:Refresh()
end
-- a zoom of the user's under way (the wheel's, a click's glide, the gamepad's stick): for Extras.lua's
-- icons resting while the map zooms (not a view put back, a map switch or the window laid out again)
function mod.Zooming() return anim ~= nil or GetTime() - (mod.padZoomAt or -10) < 0.2 end
function mod.WheelZoom(delta) if active then ZoomAtCursor(delta > 0 and ZOOM_STEP or 1 / ZOOM_STEP) end end
-- the world point (normalized) under the cursor, and world units per view px
mod.SetViewNow = function(scale, x, y) SetView(scale, x, y) end
-- the host map changed in a fight: the own view's world point kept, on the new map (Setup's upvalues are full)
function mod.OwnMapChanged()
	if not (own.on and own.u) then return end
	local id = map:GetMapID()
	own.x, own.y = FromWorld(id, own.u, own.v)
	own.scale = ScaleFor(id, own.zoom)
	if mod.OwnViewPlace then mod.OwnViewPlace() end
end
function mod.OwnInput()
	return { View = View, PerPx = PerPx, CursorOffset = CursorOffset, Wheel = OnMouseWheel, PressDown = PressDown,
		Click = function(button) return OnCanvasClick(true, button) end, Grab = OnGrab, FromWorld = FromWorld,
		ScaleFor = ScaleFor, CanvasScale = CanvasScale }
end
function mod.CursorWorld()
	if not active then return end
	local u, v, zoom = View()
	local sx, sy = CursorOffset()
	local pu, pv = PerPx(zoom)
	return u + sx * pu, v + sy * pv, pu, pv
end
-- the gamepad's cursor (screen px) while it's the one in use on the map, else nil
function mod.PadCursor() if sc then return PadCursor() end end
mod.ToWorld = function(mapID, x, y) return ToWorld(mapID, x, y) end
function mod.ViewHalfExtents(zoom)
	local pu, pv = PerPx(zoom)
	return sc:GetWidth() / 2 * pu, sc:GetHeight() / 2 * pv
end
-- Follow mode (Nav.lua's Find me; a right-click on Find me or /openmap follow turns it off or on altogether)
function mod.SetFollowing(on) following = on and mod.db.followPlayer == true and PlayerWorldNow() ~= nil or false end
function mod.Following() return following and FollowHere() end
function mod:ToggleFollow()
	-- (not in an instance: Follow mode isn't there, and the setting stays as it is for when you're out)
	if InDungeon() then return ns:Print(ns.L["Follow mode can't be changed inside an instance."]) end
	mod.db.followPlayer = mod.db.followPlayer ~= true
	if not mod.db.followPlayer then following = false followOpenUntil = 0 end
	-- (turned on with the map open: it glides to you and follows you from there, as Find me does)
	if mod.db.followPlayer and active and map:IsShown() then mod:FindMe() end
	if mod.RefreshPanel then mod:RefreshPanel() end   -- (Find me's icon: your arrow or the crosshair)
	ns:Print(ns.L["Follow mode"] .. " " .. (mod.db.followPlayer and "|cff40ff40" .. ns.L["on"] or "|cffff4040" .. ns.L["off"]) .. "|r.")
end
-- for Nav.lua: glide / jump to a world point (normalized) at a zoom; the zoom where a map fits
function mod.Glide(u, v, zoom) if active then GlideTo(u, v, zoom) end end
function mod.ShowNow(u, v, zoom) if active then StopFollowing() anim = nil ShowWorld(u, v, Clamp(zoom, LeastZoom(), MaxZoomAt(u, v))) userMoved = true end end
-- for Bench.lua: the view heads for a world point (normalized) the way a drag moves it, Blizzard's
-- scroll easing there over the next frames; and whether a zoom or glide of ours is running
function mod.PanTo(u, v)
	if not active then return end
	local x, y = FromWorld(map:GetMapID(), u, v)
	sc.targetScrollX = Clamp(x, sc.scrollXExtentsMin, sc.scrollXExtentsMax)
	sc.targetScrollY = Clamp(y, sc.scrollYExtentsMin, sc.scrollYExtentsMax)
end
function mod.Animating() return anim ~= nil end
function mod.FitZoom(mapID) return FitZoom(mapID) end
-- the deepest zoom (the menu's slider and the options): the zoom levels are rebuilt for it
function mod.SetMaxZoom(v)
	mod.db.maxZoom = math.max(MAX_ZOOM[1], math.min(MAX_ZOOM[2], v))
	if map and active then KeepPadCursor(sc.OnCanvasSizeChanged, sc) end
end
function mod.HostMap() return active and map:GetMapID() or nil end
-- the close-up layers again, for the view as it is (a setting changed)
function mod.RefreshView() ApplyView() end
mod.FromWorld = function(mapID, u, v) return FromWorld(mapID, u, v) end
-- the view now: centre (normalized), zoom; nil when the map isn't stitched
function mod.ViewNow() if active then return View() end end
-- for Extras.lua, placing other addons' icons: the view's centre and half extents (world, normalized),
-- the one a map switch is for while it puts the new map up (the view is set after it)
function mod.PinView()
	if not active then return end
	local u, v, zoom
	if switchView then u, v, zoom = switchView[1], switchView[2], switchView[3] else u, v, zoom = View() end
	local hu, hv = mod.ViewHalfExtents(zoom)
	return u, v, hu, hv
end

-- The Gamepad UI and OpenMap's map don't mix. The UI sets the controller's buttons on the map again on
-- every map change, and on OpenMap's map those changes (and the view they read) are OpenMap's code,
-- not Blizzard's: the buttons then run as OpenMap's, and closing the map with B does what only
-- Blizzard's code may ("OpenMap has been blocked from an action only available to the Blizzard UI").
-- With the Gamepad UI on at login OpenMap leaves the map alone, touching nothing of it, until the UI
-- is off; turned on later, the map is OpenMap's already and only a reload gives it back. Options'
-- padMap keeps OpenMap's map with the Gamepad UI too: Gamepad.lua binds B and the full-screen buttons
-- to secure clicks of the map's own buttons, which the game doesn't block (mod.PadKeys)
local started = false
local function Start()
	started = true
	if _G.WorldMapFrame then
		Setup()
	elseif EventUtil and EventUtil.ContinueOnAddOnLoaded then
		EventUtil.ContinueOnAddOnLoaded("Blizzard_WorldMap", Setup)
	end
end

-- (said once at login, and whenever /openmap or the options are opened while it waits)
function mod.PadOffText()
	return ns.L["The Gamepad UI is on, so OpenMap leaves the world map to Blizzard: with OpenMap's map the game blocks the controller's buttons (B to close the map). Turn the Gamepad UI off for OpenMap's map."]
end

local styleOwner = {}
local function StyleChanged()
	if PadUI() then
		if started and not mod.db.padMap then ns:Print(ns.L["The Gamepad UI is on: /reload so OpenMap leaves the world map to Blizzard (until then the game may block closing the map with the controller)."]) end
	elseif mod.padWaits then
		if InCombatLockdown() then      -- (set up out of combat, as at login)
			ns.RegisterEvent(styleOwner, "PLAYER_REGEN_ENABLED", function()
				ns.UnregisterEvent(styleOwner, "PLAYER_REGEN_ENABLED")
				StyleChanged()
			end)
			return
		end
		-- (the controller view built: the art is on its frame, not Blizzard's map: a reload gives it back)
		if mod.PadViewBuilt and mod.PadViewBuilt() then return end
		mod.padWaits = nil
		mod.enabled = true
		Start()
		ns:Print(ns.L["The Gamepad UI is off: OpenMap's map is back."])
	end
end

-- Options' padMap turned on or off: on, while OpenMap waits for the Gamepad UI to go, its map at once
-- (in combat, once it's over: set up out of combat, as at login); off with the Gamepad UI on and the
-- map OpenMap's, only a reload gives it back
local padMapOwner = {}
function mod.SetPadMap(on)
	if on and mod.padWaits and not InCombatLockdown() then
		mod.padWaits = nil
		mod.enabled = true
		Start()
	elseif on and mod.padWaits then
		ns.RegisterEvent(padMapOwner, "PLAYER_REGEN_ENABLED", function()
			ns.UnregisterEvent(padMapOwner, "PLAYER_REGEN_ENABLED")
			if mod.db.padMap then mod.SetPadMap(true) end   -- (not turned off again meanwhile)
		end)
	elseif not on and started and PadUI() then
		ns:Print(ns.L["The Gamepad UI is on: /reload so OpenMap leaves the world map to Blizzard (until then the game may block closing the map with the controller)."])
	end
	if mod.PadKeys then mod.PadKeys() end
end

-- Options' padView turned on or off: on, while OpenMap waits for the Gamepad UI to go, its map over
-- Blizzard's at once (PadView.lua); off once it's up, a reload (it's set up on Blizzard's map)
function mod.SetPadView(on)
	if on and mod.padWaits and mod.StartPadView then
		mod.StartPadView()
	elseif not on and mod.PadViewBuilt and mod.PadViewBuilt() then
		ns:Print(ns.L["Takes effect after a /reload."])
	end
end

function mod:OnEnable()
	self.instancePinsEvents = self.instancePinsEvents or {}
	for _, event in ipairs({ "PLAYER_ENTERING_WORLD", "ZONE_CHANGED_NEW_AREA", "ZONE_CHANGED", "ZONE_CHANGED_INDOORS" }) do
		ns.RegisterEvent(self.instancePinsEvents, event, function(_, raised, ...)
			mod.NoteDungeonWing(raised, ...)
			mod:RefreshInstancePins()
		end)
	end
	if ns.Client == "Forever" then
		ns.RegisterEvent(self, "HEARTHSTONE_BOUND", self.RememberHearthstone)
		ns.RegisterEvent(self.instancePinsEvents, "LOADING_SCREEN_ENABLED", mod.SampleDungeonPortal)
		ns.RegisterEvent(self.instancePinsEvents, "LOADING_SCREEN_DISABLED", function(_, event) mod.NoteDungeonWing(event) end)
	end
	ns.RegisterEvent(self.instancePinsEvents, "GLOBAL_MOUSE_UP", function(_, _, button)
		if button ~= "RightButton" or not mod.instanceWorldHidden
			or mod.instanceWorldBrowsing or not map or not map:IsShown() or not sc:IsMouseOver()
			or (mod.MenuShown and mod.MenuShown()) then return end
		local generation = mod.instanceMapGeneration
		-- NeedRoll also watches this event. Let its handler dismiss the overlay first.
		C_Timer.After(0, function()
			if generation == mod.instanceMapGeneration then mod:BrowseInstanceWorld() end
		end)
	end)
	mod:RefreshInstancePins()
	mod.NoteDungeonWing()
	ns.RegisterEvent(styleOwner, "INPUT_DEVICE_INTERFACE_TRANSITION", StyleChanged)
	if PadUI() and not self.db.padMap then
		self.enabled, self.padWaits = false, true
		-- (padView: OpenMap's map on a frame of its own over Blizzard's, which it leaves alone)
		if self.db.padView and mod.StartPadView then
			mod.StartPadView()
			return
		end
		if not self.db.padNoted then
			self.db.padNoted = true
			ns:Print(mod.PadOffText())
		end
		return
	end
	Start()
end

-- which pin sets each option shows
local SET_OPTION = { dungeons = "icons", boats = "boats", zeppelins = "zeppelins", flight = "flight", routes = "routes" }

-- the sea chart as Options has it, the view kept where it was (the least zoom and the reach change with it)
local function ApplyChart()
	if not S.Chart or not sc or (S.Chart.on == (mod.db.chart and true or false)) then return end
	local u, v, zoom
	if active and map:IsShown() then u, v, zoom = View() end
	S.Chart.SetShown(mod.db.chart)
	if active then
		sc:CreateZoomLevels()                       -- (ours: OnCreateZoomLevels, from the new least zoom)
		if u then ShowWorld(u, v, Clamp(zoom, LeastZoom(), MaxZoomAt(u, v))) end
	end
end

function mod.InstanceWorldHidden(mapID)
	-- A real dungeon map keeps its native player/group positions. Only suspend a world host.
	if not Stitchable(mapID or (map and map:GetMapID())) then return false end
	local inside, kind = IsInInstance()
	inside, kind = ns.Safe.Value(inside), ns.Safe.Value(kind)
	if inside and (kind == "party" or kind == "raid") then
		-- Another addon's map of the dungeon, which OpenMap's art, icons and own view (in a fight) were drawn
		-- over: they're put away, whatever the markers' setting.
		if mod.DungeonJournalMapShown and mod.DungeonJournalMapShown() then return true end
		if not mod.instanceWorldBrowsing and mod.NeedRollMap and mod.NeedRollMap() then return true end
	end
	return mod.instancePinsHidden and not mod.instanceWorldBrowsing and mod.db.dungeonMaps == false or false
end

function mod:RefreshInstancePins(onlyPins)
	-- Use the player's instance, not the displayed map: NeedRoll can keep a world map as host.
	local inside, kind = IsInInstance()
	inside, kind = ns.Safe.Value(inside), ns.Safe.Value(kind)
	self.instancePinsHidden = self.db.hideWorldPinsInInstances and inside
		and (kind == "party" or kind == "raid" or kind == "pvp" or kind == "arena") or false
	if not inside then self.instanceWorldBrowsing = nil end
	if not inside and self.RememberOutsideInstance then self.RememberOutsideInstance() end
	S.SetWorldPinsHidden(self.instancePinsHidden and not self.instanceWorldBrowsing)
	if not onlyPins and map and sc and S.IsBuilt()
		-- (nil before the first Attach counts as false: nil ~= false attached the map during its first build, while
		-- the canvas was still 0 x 0, and every view after that was NaN: #261, found by OlehPetrykUA)
		and (self.instanceWorldHidden or false) ~= self.InstanceWorldHidden(map:GetMapID()) then
		Attach(map:GetMapID(), true)
	end
end

function mod:BrowseInstanceWorld()
	if not self.instanceWorldHidden or self.instanceWorldBrowsing
		or not map or not map:IsShown() or not Stitchable(map:GetMapID()) then return end
	self.instanceWorldBrowsing = true
	self:RefreshInstancePins()
	sc:CreateZoomLevels()
	local u, v, zoom
	if self.InstanceEntranceView then u, v, zoom = self.InstanceEntranceView() end
	if not u and self.outsideInstanceView then
		local last = self.outsideInstanceView
		u, v = last[1], last[2]
		zoom = math.min(self.FitZoom(last[3]), self.db.maxZoom or math.huge)
	end
	if u then self.ShowNow(u, v, zoom) end
	self:Refresh()
end

function mod:Refresh()
	self:RefreshInstancePins()
	mod.RefreshZoneHighlight()
	ApplyChart()
	self:UpdateBrightness()
	for key, opt in pairs(SET_OPTION) do
		local set = S.GetPinSet(key)
		if set then S.SetPinSetOn(set, self.db[opt]) end
	end
	if S.RefreshRoutes then S.RefreshRoutes() end
	if self.RefreshExplore then self.RefreshExplore() end
	S.SetPlayerHidden(self.db.playerArrow == false)
	if S.SetPlayerScale then S.SetPlayerScale(self.db.playerArrowScale or 1) end
	if active and map:IsShown() then RaisePlayer() end
	S.SetPlacesFrom(self.db.iconsFrom)
	S.SetFoundOnly(self.db.foundOnly)
	if self.RefreshFlightsFound then self.RefreshFlightsFound() end
	S.SetIconScale(self.db.iconScale or 1)
	S.SetGapFillsShown(self.db.gapFills ~= false)       -- (before the grade: it decides on the baked tiles)
	if S.SetDarkening then S.SetDarkening(self.db.darkening or 1, self.db.darkenColor or nil) end
	S.ApplyGrade(self.db.colorMatch, self.db.desaturate, mod.Unexplored())
	ApplyZoom()
	if self.RefreshExtras then self.RefreshExtras() end
	if self.RefreshTownsfolk then self:RefreshTownsfolk() end
	if self.RefreshQuests then self:RefreshQuests() end
	if self.RefreshDungeonCard then self.RefreshDungeonCard() end
	if self.RefreshSketch then self.RefreshSketch() end
	if self.RefreshFriends then self.RefreshFriends() end
	if self.RefreshPanel then self:RefreshPanel() end
end

-- /openmap status: what the map is doing
function mod:Diag()
	-- what loading cost: its files, the login, the map's setup (its dearest parts)
	local lm = ns.loadMs
	local parts = {}
	for name, ms in pairs(lm.parts) do parts[#parts + 1] = { name, ms } end
	table.sort(parts, function(x, y) return x[2] > y[2] end)
	local top = {}
	for i = 1, math.min(5, #parts) do top[i] = ("%s %.0f"):format(parts[i][1], parts[i][2]) end
	ns:Print("Loading: files %.0f ms, login %.0f ms (the map's setup %.0f: %s); building the map %.0f ms (%s).", lm.files or 0,
		lm.login or 0, lm.setup or 0, table.concat(top, ", "), lm.build or 0,
		lm.build == nil and "not yet" or lm.builtShown and "as it opened" or "before it was opened")
	if not map or not sc or not S.IsBuilt() then
		ns:Print("World map: not built yet (it's built the first time the map opens).")
		return
	end
	local fl = map.GetPinFrameLevelsManager and map:GetPinFrameLevelsManager()
	if fl then
		local _, explore = pcall(fl.GetValidFrameLevel, fl, "PIN_FRAME_LEVEL_MAP_EXPLORATION")
		local _, art = pcall(fl.GetValidFrameLevel, fl, "PIN_FRAME_LEVEL_OPENMAP_STITCH")
		local _, icons = pcall(fl.GetValidFrameLevel, fl, "PIN_FRAME_LEVEL_OPENMAP_ICONS")
		ns:Print("Frame levels: exploration %s, art %s (+%d), icons %s.", tostring(explore), tostring(art), ART_RANGE, tostring(icons))
	end
	local mapID = map:GetMapID()
	local info = C_Map.GetMapInfo(mapID)
	ns:Print("World map: %s (%d), %s, zoom %.2f, scale %.3f, %d zones / %d base tiles / %d overlay tiles / %d icons.",
		info and info.name or "?", mapID or 0, active and "stitched" or "Blizzard's",
		active and select(3, View()) or 0, sc:GetCanvasScale(),
		S.stats.zones, S.stats.tiles, S.stats.overlays, S.stats.pins)
	local fixed, live = S.RegionCount()
	local kb
	if UpdateAddOnMemoryUsage and GetAddOnMemoryUsage then
		UpdateAddOnMemoryUsage()
		kb = GetAddOnMemoryUsage(ns.name)
	end
	ns:Print("World map: %d art regions, %d live ones; addon memory %s.", fixed, live, kb and ("%.1f MB"):format(kb / 1024) or "?")
	if map:IsVisible() then
		ns:Print("Drawing %d of the art's textures now; %.0f frames a second.", S.DrawnCount(), GetFramerate())
	else
		ns:Print("The map is closed: open it and run this again for what it's drawing.")
	end
	if #openTimes > 0 then
		local list = {}
		for i, t in ipairs(openTimes) do list[i] = ("%.0f (OpenMap %.0f)"):format(t[1], t[2]) end
		ns:Print("Opening the map took %s ms, latest first; the rest is the game and other addons.", table.concat(list, ", "))
		local parts = {}
		for name, ms in pairs(openLast) do parts[#parts + 1] = { name, ms } end
		table.sort(parts, function(a, b) return a[2] > b[2] end)
		for i, p in ipairs(parts) do parts[i] = ("%s %.0f"):format(p[1], p[2]) end
		if #parts > 0 then ns:Print("  the latest, by part (ms; parts can run inside each other): %s.", table.concat(parts, ", ")) end
	end
	-- (the session's first opening, once a later one is the latest: the lines above are about that one)
	if openFirst and openFirst ~= openTimes[1] then
		local gap = after.first
		ns:Print("The session's first opening took %.0f ms (OpenMap %.0f)%s%s.", openFirst[1], openFirst[2],
			next(openFirst.parts) and "; by part: " .. Worst(openFirst.parts) or "",
			gap and ("; the longest frame in the %d s after it %.0f ms, %.1f s in"):format(AFTER_OPEN, gap[1], gap[2] / 1000) or "")
	end
	if S.BakedMade then
		local made, all = S.BakedMade()
		if all > 0 then ns:Print("Baked zone tiles with their files set so far (each as it first comes near the view): %d of %d.", made, all) end
	end
	if after.start then
		ns:Print("In the %d s after the latest opening: the longest frame %.0f ms, %.1f s in; OpenMap's later work, slowest (ms): %s.",
			AFTER_OPEN, after.gap, after.gapAt / 1000, Worst(after.parts))
	end
	if next(after.close) then ns:Print("As the map last closed (ms): %s.", Worst(after.close)) end
	if mod.dungeonOpenMs then ns:Print("Opening the latest dungeon's map took %.0f ms (OpenMap's part).", mod.dungeonOpenMs) end
	if mod.FlightStatus then ns:Print("%s", mod.FlightStatus()) end
	do   -- (the zone you're in: its explored pieces, as OpenMap and the game count them: #357 #360)
		local here = ns.Safe.Call(C_Map.GetBestMapForUnit, "player")
		local found, all, game
		if here and S.ExploredCount then found, all, game = S.ExploredCount(here) end
		if found then ns:Print("Explored here (map %d): %d of %d pieces; the game reports %d explored.", here, found, all, game) end
	end
	local missing, where = 0, nil
	if S.BakedMissing then missing, where = S.BakedMissing() end
	if missing and missing > 0 then ns:Print("Baked zone tiles the game couldn't find: %d (in %s); restart the game, or reinstall OpenMap if it goes on.", missing, where) end
	if mod.QuestsStatus then ns:Print("%s", mod.QuestsStatus()) end
	local registered, shown, placed, ours, moved
	if mod.QuestieStatus then registered, shown, placed, ours, moved = mod.QuestieStatus() end
	if registered then
		ns:Print("Questie: %d map icons, %d on this map (%d placed by Questie, %d of those moved to Forever's positions, %d placed by OpenMap), map %d.",
			registered, shown, placed, moved, ours, map:GetMapID() or 0)
	end
	local kinds = mod.QuestieKinds and mod.QuestieKinds()
	if kinds then ns:Print("Questie's icons by kind (all / on this map): %s.", kinds) end
	local lost = mod.QuestieLost and mod.QuestieLost()
	if lost then
		ns:Print("Questie's pins: %d; pin hidden %d, no icon %d, icon off its pin %d, icon hidden %d, see-through %d, under the art %d.",
			lost.pins, lost.pinHidden, lost.noIcon, lost.offPin, lost.hidden, lost.faint, lost.under)
		local k = math.max(lost.pins - lost.noIcon, 1)
		ns:Print("Questie's icons: %d visible; on screen %.1f px across on average (scale %.2f, pins' own %.2f); top level %d, art's top %d.",
			lost.visible, lost.size / k, lost.scale / k, lost.pinScale / k, lost.level, S.artTop or 0)
	end
	local cv = S.closeView or {}
	ns:Print("Up close: zoom %.1f, softening %.0f%%, minimap %.0f%% (%d tiles, %d in the gaps); %d view updates, the last %.1fs ago; %.2f ms each (worst %.1f).",
		cv.zoom or 0, (cv.soft or 0) * 100, (cv.mix or 0) * 100, cv.tiles or 0, cv.gapTiles or 0,
		cv.updates or 0, cv.time and (GetTime() - cv.time) or -1, cv.ms or 0, cv.worst or 0)
	cv.worst = 0
	-- its slowest steps (by their worst), so a slow update says where the time went
	local steps = {}
	for name, s in pairs(S.closeSteps or {}) do steps[#steps + 1] = { name, s } end
	table.sort(steps, function(a, b) return a[2].worst > b[2].worst end)
	local list = {}
	for i = 1, math.min(3, #steps) do
		list[i] = ("%s %.1f (worst %.1f)"):format(steps[i][1], steps[i][2].ms, steps[i][2].worst)
		steps[i][2].worst = 0
	end
	if #list > 0 then ns:Print("Slowest steps, ms: %s.", table.concat(list, "; ")) end
	-- and the zoom update's (S.SetZoom, "scale changed" when the map opens)
	steps = {}
	for name, st in pairs(S.zoomSteps or {}) do steps[#steps + 1] = { name, st } end
	table.sort(steps, function(a, b) return a[2].worst > b[2].worst end)
	list = {}
	for i = 1, math.min(4, #steps) do
		list[i] = ("%s %.1f (worst %.1f)"):format(steps[i][1], steps[i][2].ms, steps[i][2].worst)
		steps[i][2].worst = 0
	end
	if #list > 0 then ns:Print("Zoom update, slowest parts, ms: %s.", table.concat(list, "; ")) end
	for name, err in pairs(S.closeFailed or {}) do ns:Print("|cffff6060%s failed:|r %s", name, err) end
end


function mod:Options()
	local get, set = ns.Bind(function() return mod.db end, function() mod:Refresh() end)
	local function off() return not mod.db.enabled end
	local opts = {
		intro = ns.Desc("Blizzard's world map with every zone stitched together: scroll out of a zone into the next, drag across the whole world. The quest log, the map's controls and Questie all keep working.\n\n|cffffd100Wheel|r zooms at the cursor, |cffffd100drag|r pans, |cffffd100left-click|r zooms into the place under the cursor, |cffffd100right-click|r zooms out a level.\n\nIf you use Leatrix Maps or another world map addon, turn it off.", 1),
		autoSwitch = { type = "toggle", name = ns.L["Load the zone in view"], order = 10, width = "full", get = get, set = set, disabled = off,
			desc = ns.L["Once the map stops moving, it loads the zone or continent you're looking at: its quest areas, coordinates and name, and other addons' icons for it (Questie's, GatherLite's ...). Off, the map keeps the zone it opened on."] },
		hoverHighlight = { type = "toggle", name = ns.L["Highlight the zone under the cursor"], order = 11, width = "full", get = get, set = set, disabled = off,
			desc = ns.L["Blizzard's glow on the zone you're pointing at."] },
		-- (not shown yet: it isn't working in game; the setting and Gamepad.lua's keys stay for when it's taken up again)
		padMap = { type = "toggle", name = ns.L["OpenMap's map with the controller (test)"], order = 12, width = "full", get = get,
			set = function(info, v) set(info, v) mod.SetPadMap(v) end, hidden = true,
			desc = ns.L["With the game's Gamepad UI on, OpenMap's map instead of Blizzard's. The controller's B and full-screen buttons on the map are OpenMap's then, so the game doesn't block them. Still being tried out: if the game blocks something, turn this off and /reload."] },
		padView = { type = "toggle", name = ns.L["OpenMap's map with the Gamepad UI (test)"], order = 12.5, width = "full", get = get,
			set = function(info, v) set(info, v) mod.SetPadView(v) end,
			desc = ns.L["With the game's Gamepad UI on, OpenMap draws its map over Blizzard's and leaves Blizzard's map as it is, so the controller's buttons keep working. Off: Blizzard's map while the Gamepad UI is on. Still being tried out: if something doesn't work, turn this off and /reload."] },
		lookHeader = ns.Header(ns.L["Look"], 20),
		brightness = { type = "range", name = ns.L["Map brightness"], order = 20.5, min = 0.25, max = 1, step = 0.05, isPercent = true,
			get = get, set = set, disabled = off,
			desc = ns.L["Brightness of the entire OpenMap map, including explored areas and the sea. Player and quest icons stay bright. 100% restores the original brightness."] },
		colorMatch = { type = "range", name = ns.L["Colour matching"], order = 21, min = 0, max = 1, step = 0.05, isPercent = true,
			get = get, set = set, disabled = off,
			desc = ns.L["How far each zone's borders move toward a shared palette, so mountains and borders hand over smoothly between zones. Zone interiors keep their own colours. Below 100%, the ready-made zone tiles aren't used and every zone is drawn from its own art, which costs more while zooming."] },
		desaturate = { type = "range", name = ns.L["Take colour out"], order = 22, min = 0, max = 0.6, step = 0.05, isPercent = true,
			get = get, set = set, disabled = off },
		chart = { type = "toggle", name = ns.L["Responsive ocean & border"], order = 23.6, get = get, set = set, disabled = off,
			hidden = function() return not ns.MapChart end,   -- (WoW Forever's only: Data\Forever\Chart.lua)
			desc = ns.L["Zoomed right out, the world map lies on an ocean that fills the window, in a border: the sea, compass roses, sea creatures, ships and the frame round it painted by Santiago Reyes (used with his permission), laid out for the window's shape, wide or tall. The game's own map stays in the middle. Off: no border."] },
		gapFills = { type = "toggle", name = ns.L["Filled gaps"], order = 23.5, get = get, set = set, disabled = off,
			desc = ns.L["Land no zone map covers, painted by hand in the zone maps' style from Blizzard's own art (by Santiago Reyes, used with his permission). Off: blank map paper there."] },
		unexplored = { type = "select", name = ns.L["Unexplored areas"], order = 23, disabled = off,
			get = function() return mod.Unexplored() end, set = function(_, v) mod.SetUnexplored(v) end,
			values = { show = ns.L["Show"], dim = ns.L["Darken"], hide = ns.L["Hide"] }, sorting = { "show", "dim", "hide" },
			desc = ns.L["Areas you haven't explored yet: shown as they are, darkened and cooled (and a zone you haven't found at all darkened from every zoom, the continents' too), or hidden like Blizzard's own map (blank parchment until you get there)."] },
		darkening = { type = "range", name = ns.L["Darkening"], order = 23.5, min = 0.2, max = 1, step = 0.05, isPercent = true,
			get = get, set = set, disabled = function() return off() or mod.Unexplored() ~= "dim" end,
			desc = ns.L["How dark unexplored areas are when they're darkened."] },
		darkenColor = { type = "color", name = ns.L["Darkening colour"], order = 23.55, hasAlpha = false,
			get = function()
				local c = mod.db.darkenColor
				if type(c) == "table" then return c[1], c[2], c[3] end
				return 0.05, 0.06, 0.08              -- (Stitch.lua's UNDISCOVERED)
			end,
			set = function(_, r, g, b) mod.db.darkenColor = { r, g, b } mod:Refresh() end,
			disabled = function() return off() or mod.Unexplored() ~= "dim" end,
			desc = ns.L["The colour unexplored areas are darkened with."] },
		darkenColorReset = { type = "execute", name = ns.L["Default colour"], order = 23.56, width = "half",
			func = function() mod.db.darkenColor = false mod:Refresh() end,
			disabled = function() return off() or mod.Unexplored() ~= "dim" or not mod.db.darkenColor end },
		explore = { type = "toggle", name = ns.L["Show places to explore"], order = 23.57, get = get, set = set, disabled = off,
			hidden = function() return not ns.MapExplore end,     -- (Explore.lua's data: WoW Forever's toc only)
			desc = ns.L["Outlines and pins where you still need to go to explore each zone, for its Explore achievement; further out, how many places each zone has left."] },
		maxZoom = { type = "range", name = ns.L["Deepest zoom"], order = 24, min = MAX_ZOOM[1], max = MAX_ZOOM[2], step = MAX_ZOOM[3],
			get = get, set = function(_, v) mod.SetMaxZoom(v) if mod.RefreshPanel then mod:RefreshPanel() end end, disabled = off,
			desc = ns.L["How far in the map zooms, in times the whole-world view (cities go half as far again). Past about 48 the art is only enlarged."] },
		iconHeader = ns.Header(ns.L["Icons"], 30),
		routes = { type = "toggle", name = ns.L["Boat and zeppelin routes"], order = 34, get = get, set = set, disabled = off },
		icons = { type = "toggle", name = ns.L["Dungeons and raids"], order = 31, get = get, set = set, disabled = off,
			desc = ns.L["Dungeon and raid entrances, with their levels (click one: its map)."] },
		boats = { type = "toggle", name = ns.L["Boats"], order = 31.4, get = get, set = set, disabled = off,
			desc = ns.L["Boat docks (click one: the other end), and boats' routes when routes are shown."] },
		zeppelins = { type = "toggle", name = ns.L["Zeppelins"], order = 31.6, get = get, set = set, disabled = off,
			desc = ns.L["Zeppelin towers (click one: the other end), and zeppelins' routes when routes are shown."] },
		flight = { type = "toggle", name = ns.L["Flight masters"], order = 32, get = get, set = set,
			disabled = off },
		foundOnly = { type = "toggle", name = ns.L["Only places you've found"], order = 32.5, get = get, set = set, disabled = off,
			desc = ns.L["Dungeons, boats and zeppelins only once you've explored where they are, and flight masters only once you've learned them."]
				.. (ns.Client == "Forever" and " " .. ns.L["Service icons show only in areas this character has explored."] or "") },
		iconsFrom = { type = "range", name = ns.L["Icons from zoom"], order = 33.5, min = ICONS_FROM[1], max = ICONS_FROM[2], step = ICONS_FROM[3],
			get = get, set = set, disabled = off,
			desc = ns.L["The zoom (in times the whole-world view) the map's icons for places show from: dungeons, boats, zeppelins and flight masters (1: from the whole world; higher: only further in). 0 is Auto: each from its own zoom, as it comes. Townsfolk never show further out than their own; your pins, drawings and party always show."] },
		iconScale = { type = "range", name = ns.L["Icon size"], order = 33.6, min = ICON_SCALE[1], max = ICON_SCALE[2], step = ICON_SCALE[3],
			isPercent = true, get = get, set = set, disabled = off,
			desc = ns.L["OpenMap's icons on the map (dungeons, flight masters, boats, townsfolk, your pins ...) at this size. Questie's icons have their own size, in Questie's options."] },
		playerArrowScale = { type = "range", name = ns.L["Arrow size"], order = 33.65, min = ARROW_SCALE[1], max = ARROW_SCALE[2], step = ARROW_SCALE[3],
			isPercent = true, get = get, set = set, disabled = off,
			desc = ns.L["Your own arrow on the world map at this size."] },
		modernTrainers = { type = "toggle", name = ns.L["Modern trainer icons"], order = 33.62, get = get, set = set, disabled = off,
			hidden = function() return (ns.ClientMaps or {}).townsfolk == false end,
			desc = ns.L["Trainers on the map with each profession's own icon, your class's icon and a beast for pet trainers. Off: the game's classic trainer icons."] },
		allQuests = { type = "toggle", name = ns.L["Quests from every zone"], order = 33.7, get = get, set = set, disabled = off,
			hidden = function() return mod.defaults.allQuests == nil end,   -- (Quests.lua: not in retail's toc)
			desc = ns.L["The quests in your log on the map from every zone and at any zoom. Blizzard's map shows a zone's quests only once you've zoomed in on that zone."] },
		trackOnClick = { type = "toggle", name = ns.L["Highlight quest in log on click"], order = 33.75, get = get, set = set, disabled = off,
			hidden = function() return mod.defaults.trackOnClick == nil end,   -- (Quests.lua: not in retail's toc)
			desc = ns.L["A click on a quest's icon on the map also tracks the quest if it isn't tracked, as the game's own quest icons do, so it's selected in the quest log. For addons that track only your zone's quests (Quest Pin). Turn it off if your tracked quests stop updating in fights."] },
		hideWorldPinsInInstances = { type = "toggle", name = ns.L["Hide world markers in instances"], order = 33.8,
			get = get, set = set, disabled = off,
			desc = ns.L["In dungeons, raids and battlegrounds, temporarily hide OpenMap's friends, guild, transport and world quest markers. Party and raid members and other addons' maps and markers stay visible. Your marker settings are kept."] },
		playerArrow = { type = "toggle", name = ns.L["Your arrow"], order = 33, get = get, set = set, disabled = off,
			desc = ns.L["Your own arrow on the world map. Off, you find your way old-school, by the land around you; your party still shows, and so does the minimap."] },
		playerArrowOnTop = { type = "toggle", name = ns.L["Your arrow over everything"], order = 33.1, get = get, set = set, disabled = off,
			desc = ns.L["Draw your own arrow above every other addon's icons and pins on the map."] },
	}
	if mod.ExtraOptions then mod:ExtraOptions(opts, get, set, off) end
	if mod.NavOptions then mod:NavOptions(opts, get, set, off) end
	if mod.PinOptions then mod:PinOptions(opts, get, set, off) end
	if mod.FriendsOptions then mod:FriendsOptions(opts, get, set, off) end
	if mod.DungeonOptions then mod:DungeonOptions(opts, get, set, off) end
	if mod.BattlegroundOptions then mod:BattlegroundOptions(opts, get, set, off) end
	if mod.LauncherOptions then mod:LauncherOptions(opts, get, off) end
	if mod.SketchOptions then mod:SketchOptions(opts, get, set, off) end
	if mod.WindowOptions then mod:WindowOptions(opts, get, set, off) end
	if mod.CloseOptions then mod:CloseOptions(opts, get, set, off) end
	opts.news = { type = "execute", name = ns.L["What's new"], order = 1.5, func = function() mod:ToggleNews(true) end,
		desc = ns.L["This version's changes, and the versions before."] }
	opts.resetSliders = { type = "execute", name = ns.L["Reset sliders to defaults"], order = 2, disabled = off,
		desc = ns.L["Every slider here (and the OpenMap menu's) back to how OpenMap comes."],
		confirm = true, confirmText = ns.L["Put every slider back to its default?"],
		func = function() mod:ResetSliders() end }
	-- (what a client's data has none of isn't offered: retail's has no colour matching or painted gaps, and
	-- darkening the unexplored areas takes the colour-matched zones' land masks: hidden or shown, there)
	if not ns.MapGrade then
		opts.colorMatch = nil
		opts.darkening = nil
		opts.darkenColor, opts.darkenColorReset = nil, nil
		opts.unexplored.values, opts.unexplored.sorting = { show = ns.L["Show"], hide = ns.L["Hide"] }, { "show", "hide" }
		opts.unexplored.desc = ns.L["Areas you haven't explored yet: shown as they are, or hidden like Blizzard's own map (blank parchment until you get there)."]
	end
	if not ns.MapGaps then opts.gapFills = nil end
	return opts
end

-- every slider back to its default (Options' Reset sliders, the menu's Defaults): each through its own
-- setter, so what it changes follows as if it had been dragged there
function mod:ResetSliders()
	for key, opt in pairs(mod:Options()) do
		local default = mod.defaults[key]
		if type(opt) == "table" and opt.type == "range" and opt.set and default ~= nil and mod.db[key] ~= default then
			opt.set({ key }, default)
		end
	end
	if mod.RefreshPanel then mod:RefreshPanel() end
	if ns.NotifyOptions then ns.NotifyOptions() end
end
