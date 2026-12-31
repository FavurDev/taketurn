-- Hop in LOVE 11: spikes roll in from the right. Jump over eight of them.
-- The shared test has NOT been run on this game: there was no LOVE on the computer where it was written. With LOVE it is:
--
--     cd packages/host
--     uv run python ../endpoint/test/engines/conform.py -- <lovec.exe> ../endpoint/test/engines/love
--     uv run python ../endpoint/test/engines/conform.py --dies -- <lovec.exe> ../endpoint/test/engines/love dies
--
-- lovec.exe is the LOVE for Windows that prints to the console. Elsewhere it is love.
-- Without "dies" the game catches its own errors and tells them. With it, an error ends the program, without LOVE's error
-- screen, which would wait for a key.

-- The endpoint is read from its own folder, so there is no copy here that could grow old. A real game has it beside main.lua.
package.path = love.filesystem.getSource() .. "/../../../lua/?.lua;" .. package.path
local taketurn = require("taketurn")

local GROUND, TO_WIN = 420, 8
local hop
local jumping = false
local dies = false

local function new_game()
  hop = {x = 200, z = GROUND, up = 0, spikes = {}, gaps = {}, next = 1, sent = 0, passed = 0, time = 0,
    over = false, won = false, tripped = false}
  for i = 1, TO_WIN do
    hop.gaps[i] = math.floor(900 + 700 * love.math.random()) / 1000
  end
end

local function play(dt)
  if hop.over then
    return
  end
  if hop.tripped then
    hop.tripped = false
    local nobody = nil
    print(nobody.name)
  end
  hop.time = hop.time + dt
  local walk = (love.keyboard.isDown("right") and 1 or 0) - (love.keyboard.isDown("left") and 1 or 0)
  hop.x = math.min(math.max(hop.x + walk * 260 * dt, 40), 600)
  if hop.z >= GROUND and jumping then
    hop.up = 640
  end
  hop.up = hop.up - 1700 * dt
  hop.z = math.min(hop.z - hop.up * dt, GROUND)
  hop.next = hop.next - dt
  if hop.next <= 0 then
    hop.next = hop.gaps[hop.sent % TO_WIN + 1]
    hop.sent = hop.sent + 1
    table.insert(hop.spikes, 1000)
  end
  for i, x in ipairs(hop.spikes) do
    hop.spikes[i] = x - 380 * dt
    if math.abs(hop.spikes[i] - hop.x) < 30 and hop.z > GROUND - 40 then
      hop.over = true
    end
  end
  if hop.spikes[1] and hop.spikes[1] < -20 then
    table.remove(hop.spikes, 1)
    hop.passed = hop.passed + 1
  end
  if not hop.over and hop.passed >= TO_WIN then
    hop.over, hop.won = true, true
  end
end

local function see()
  local ahead
  for _, x in ipairs(hop.spikes) do
    if not ahead and x > hop.x - 40 then
      ahead = x - hop.x
    end
  end
  return {player = {x = hop.x, z = hop.z}, spike = ahead or taketurn.null, passed = hop.passed, gaps = hop.gaps, time = hop.time,
    over = hop.over, won = hop.won, killedBy = hop.over and not hop.won and "spike" or taketurn.null}
end

function love.load()
  for _, one in ipairs(arg) do
    dies = dies or one == "dies"
  end
  if dies then
    love.errorhandler = function(message)
      print(message)  -- it answers no function to go on with, so LOVE ends the program
    end
  end
  new_game()
  taketurn.connect({
    name = "Hop",
    state = see,
    about = {player = "z is the height on screen. 420 is the ground", passed = "Spikes behind you. Eight win",
      spike = "How far away the next spike is. null when there is none"},
    reset = function()
      coroutine.yield()  -- as a game that loads for some frames
      coroutine.yield()
      new_game()
    end,
    actions = {
      move = taketurn.stick("left", "right"),
      jump = taketurn.button("space", "Jump, from the ground"),
      trip = {about = "A mistake, for the test", run = function() hop.tripped = true end},
    },
  })
end

-- The jump comes by events and the walk by the keys that are down, so the test sees both.
function love.keypressed(key)
  if key == "space" then
    jumping = true
  end
end

function love.keyreleased(key)
  if key == "space" then
    jumping = false
  end
end

function love.update(dt)
  dt = math.min(dt, 0.05)
  if dies then
    play(dt)
    return
  end
  local fine, trouble = pcall(play, dt)
  if not fine then
    print(trouble)
    taketurn.crashed(trouble)
  end
end

function love.draw()
  love.graphics.scale(0.5)
  love.graphics.clear(0.08, 0.1, 0.13)
  love.graphics.setColor(0.15, 0.19, 0.24)
  love.graphics.rectangle("fill", 0, GROUND + 24, 960, 120)
  love.graphics.setColor(0.49, 0.98, 0.64)
  if hop.over and not hop.won then
    love.graphics.setColor(1, 0.48, 0.27)
  end
  love.graphics.circle("fill", hop.x, hop.z, 24)
  love.graphics.setColor(1, 0.48, 0.27)
  for _, x in ipairs(hop.spikes) do
    love.graphics.polygon("fill", x - 20, GROUND + 24, x, GROUND - 26, x + 20, GROUND + 24)
  end
end
