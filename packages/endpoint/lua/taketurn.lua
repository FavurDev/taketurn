-- TakeTurn endpoint 1.0.0 for LOVE. MIT license. Does nothing unless the game is started with ?taketurn=1.
-- Written for LOVE 11. It has not run in the real LOVE yet.
--
-- Lets TakeTurn (https://github.com/FavurDev/taketurn) read your running game and act in it. Put this file beside main.lua:
--
--     function love.load()
--       new_game()
--       if love.filesystem.getInfo("taketurn.lua") then  -- leave the file out of a release, and the game is the same
--         local taketurn = require("taketurn")
--         taketurn.connect({
--           name = "My Game",
--           state = function() return {player = {x = player.x, z = player.y}, score = score, over = over} end,
--           about = {player = "z is the height on screen"},
--           reset = function(seed) new_game() end,
--           actions = {move = taketurn.stick("left", "right"), jump = taketurn.button("space", "Jump")},
--         })
--       end
--     end
--
-- Start it with:  love . "?taketurn=1"
--
-- connect() puts itself in front of love.update, so there is no line to add there and none to forget. Call it in love.load,
-- when your love.update is there. If your game sets another love.update later, call taketurn.frame() once a frame yourself.
-- state: what a good player looks at. A table with the keys 1 to n is a list, any other one an object. Lua cannot tell an
--   empty list from an empty object: {} is told as a list, and taketurn.object({}) as an object. A nil in a table is lost:
--   write taketurn.null for "nothing there", as in  target = target or taketurn.null.
-- reset: a new run. love.math and math.random get the seed before it, so the same seed gives the same run.
-- An action of your own, or one of the tools = {...} for a tester. args: a type or a JSON schema for each:
--     buy = {about = "Buy a thing", args = {item = "string"}, run = function(args) return {gold = buy(args.item)} end}
--   When it cannot be done, return {error = "why"}. Each coroutine.yield() in it, or in reset, waits for the next frame.
-- If your game catches its own errors, call taketurn.crashed(message) there. The others are found without it.
-- It talks to 127.0.0.1 and to no other address, and only answers what it is asked.

local taketurn = {null = setmetatable({}, {__tostring = function() return "null" end})}

local HOST = "127.0.0.1"
local FIRST_PORT, LAST_PORT = 47800, 47809  -- taketurn-host listens on the first free one of these
local WAIT = 5  -- seconds that one step of connecting may take
local LONGEST = 2 ^ 22  -- bytes in one message
local OBJECT = {}  -- the metatable that says: this table is an object, also when it is empty
local ENDED = {error = "the game ended with an error"}

local socket, bit, utf8, dice  -- loaded by connect(), so that a game without TakeTurn has none of it
local spec  -- what the maker gave to connect()
local actions, tools, all  -- all: every tool by its name
local held = {}  -- key: when it comes up
local moved = false  -- the action "move" was asked for
local last = {}  -- the state, as it was seen last
local crash  -- the first error
local told = false  -- a get_state has read the crash
local dying = false  -- an error ends the game: no more frames
local mark = ""  -- what the host wants at the end of the title
local link  -- the connection, once registered
local serving  -- the coroutine that finds the host and answers it. It goes on once a frame

local next_frame = coroutine.yield
local function now() return love.timer.getTime() end

-- Marks a table as an object, for one that may be empty.
function taketurn.object(values) return setmetatable(values or {}, OBJECT) end

-- JSON ------------------------------------------------------------------------------------------------------------------

local function text_to_json(value)
  if not utf8.len(value) then value = value:gsub("[\128-\255]", "?") end  -- the host hangs up on text that is not UTF-8
  return '"' .. value:gsub('[%c"\\]', function(one) return ("\\u%04x"):format(one:byte()) end) .. '"'
end

local function number_to_json(value)
  if value ~= value or math.abs(value) == math.huge then return "null" end
  -- An id must go back as it came: 7 and not 7.0.
  if value == math.floor(value) and math.abs(value) < 2 ^ 53 then return ("%.0f"):format(value) end
  if math.abs(value) < 1e9 then value = math.floor(value * 10000 + 0.5) / 10000 end
  return ("%.14g"):format(value)
end

-- Functions are left out: this answers nil for one. inside: the tables around this one, so that a circle has an end.
local function encode(value, inside)
  local kind = type(value)
  inside = inside or {}
  if value == nil or value == taketurn.null or inside[value] then return "null" end
  if kind == "function" then return nil end
  if kind == "boolean" then return tostring(value) end
  if kind == "number" then return number_to_json(value) end
  if kind ~= "table" then return text_to_json(tostring(value)) end
  local count, parts, is_list = 0, {}, getmetatable(value) ~= OBJECT
  for _ in pairs(value) do count = count + 1 end
  for i = 1, count do is_list = is_list and rawget(value, i) ~= nil end
  inside[value] = true
  if is_list then
    for i = 1, count do parts[i] = encode(value[i], inside) or "null" end
  else
    for key, one in pairs(value) do
      local part = encode(one, inside)
      if part then parts[#parts + 1] = text_to_json(tostring(key)) .. ":" .. part end
    end
    table.sort(parts)
  end
  inside[value] = nil
  local whole = table.concat(parts, ",")
  return is_list and "[" .. whole .. "]" or "{" .. whole .. "}"
end

local ESCAPES = {b = "\b", f = "\f", n = "\n", r = "\r", t = "\t"}

-- These two read what begins at a place in the text. They answer it, and the place after it.
local function read_text(text, at)
  local parts = {}
  while true do
    local plain, stop, sign = text:match('^([^"\\]*)()(["\\])', at)
    if not plain then error("not JSON") end
    parts[#parts + 1] = plain
    if sign == '"' then return table.concat(parts), stop + 1 end
    local letter = text:sub(stop + 1, stop + 1)
    at = stop + 2
    if letter == "u" then
      local code, low = tonumber(text:sub(at, at + 3), 16), text:match("^\\u([dD][c-fC-F]%x%x)", at + 4)
      at = at + 4
      if low and code >= 0xD800 and code < 0xDC00 then  -- two halves of one sign
        code, at = 0x10000 + (code - 0xD800) * 1024 + tonumber(low, 16) - 0xDC00, at + 6
      end
      parts[#parts + 1] = utf8.char(code)
    else
      parts[#parts + 1] = ESCAPES[letter] or letter
    end
  end
end

local function read_value(text, at)
  at = text:match("^%s*()", at)
  local sign = text:sub(at, at)
  if sign == '"' then return read_text(text, at + 1) end
  if sign == "{" or sign == "[" then
    local out, close = sign == "{" and taketurn.object() or {}, sign == "{" and "}" or "]"
    at = text:match("^%s*()", at + 1)
    if text:sub(at, at) == close then return out, at + 1 end
    while true do
      local key, value, after = #out + 1, nil, nil
      if sign == "{" then
        key, at = read_value(text, at)
        at = text:match("^%s*:()", at) or error("not JSON")
      end
      value, at = read_value(text, at)
      out[key] = value
      after, at = text:match("^%s*([,%]}])()", at)
      if after == close then return out, at end
      if after ~= "," then error("not JSON") end
    end
  end
  local word, after = text:match("^([%w%.+-]+)()", at)
  if word == "null" then return taketurn.null, after end
  if word == "true" or word == "false" then return word == "true", after end
  return tonumber(word or "") or error("not JSON"), after
end

-- A table, and an empty one when the text is not JSON.
local function decode(text)
  local fine, value = pcall(read_value, text, 1)
  return fine and type(value) == "table" and value or {}
end

-- Arguments -------------------------------------------------------------------------------------------------------------

local function json_type(value)
  if value == taketurn.null then return "null" end
  if type(value) ~= "table" then return type(value) end
  return getmetatable(value) == OBJECT and "object" or "array"
end

local function is_among(list, value)
  for _, one in ipairs(list) do
    if one == value then return true end
  end
  return false
end

-- The arguments with their defaults. Or nil, and what is wrong with them.
local function check(schemas, given)
  local args = {}
  for name, schema in pairs(schemas) do
    local value, want, wrong = given[name], schema.type, nil
    local is = json_type(value)
    if value == nil then
      if schema.default == nil then return nil, ("missing '%s'"):format(name) end
      value = schema.default
    elseif want and is ~= want and not (want == "integer" and is == "number" and value == math.floor(value)) then
      wrong = "of type " .. want
    elseif schema.enum and not is_among(schema.enum, value) then
      wrong = "one of " .. table.concat(schema.enum, ", ")
    elseif is == "number" and value < (schema.minimum or value) then
      wrong = schema.minimum .. " or more"
    elseif is == "number" and value > (schema.maximum or value) then
      wrong = schema.maximum .. " or less"
    end
    if wrong then return nil, ("'%s' must be %s"):format(name, wrong) end
    args[name] = value
  end
  return args
end

-- Keys ------------------------------------------------------------------------------------------------------------------

-- isDown() says it at once. love.keypressed and love.keyreleased come from LOVE's own queue, before the next update, so an
-- error in them is the game's error, as always.
local function hold(key, down, till)
  if down ~= (held[key] ~= nil) then
    love.event.push(down and "keypressed" or "keyreleased", key, love.keyboard.getScancodeFromKey(key), false)
  end
  held[key] = down and till or nil
end

-- Walking, by the keys of your game. up and down are for a game seen from above: z grows down the screen.
function taketurn.stick(left, right, up, down)
  local number = {type = "number", default = 0}
  local function run(asked)
    hold(left, asked.x < 0, math.huge)
    hold(right, asked.x > 0, math.huge)
    if up then
      hold(up, asked.z < 0, math.huge)
      hold(down, asked.z > 0, math.huge)
    end
  end
  return {about = "Walk. Holds until changed. 0 stops. A key has no half speed", example = {x = 1}, run = run,
    args = {x = number, z = up and number or nil}}
end

-- One press of a key. seconds: how long it stays down, when a rule does not say.
function taketurn.button(key, about, seconds)
  local function run(asked)  -- asked again while it is down: it is the same press
    if not held[key] then hold(key, true, now() + asked.seconds) end
  end
  return {about = about, args = {seconds = {type = "number", default = seconds or 0.1, minimum = 0.02, maximum = 10}}, run = run}
end

local function let_go()
  for key in pairs(held) do hold(key, false) end
  if moved then  -- for a "move" of the maker's own: its defaults mean "stand still"
    moved = false
    pcall(all.move.run, (check(all.move.args, {})))
  end
end

-- Puts the held keys into LOVE's own two questions, so that a game needs no change.
local function wrap_keyboard()
  local function same(key) return key end
  for name, to_key in pairs({isDown = same, isScancodeDown = love.keyboard.getKeyFromScancode}) do
    local real = love.keyboard[name]
    love.keyboard[name] = function(first, ...)
      for _, one in ipairs(type(first) == "table" and first or {first, ...}) do
        if held[to_key(one)] then return true end
      end
      return real(first, ...)
    end
  end
end

-- The tools -------------------------------------------------------------------------------------------------------------

-- For a game that catches its own errors: tell this one. The first one wins, and later ones are counted.
function taketurn.crashed(message)
  if not spec then return end
  told = false
  if crash then crash.more = (crash.more or 0) + 1; return end
  local fine, seen = pcall(spec.state)
  if fine and type(seen) == "table" then last = seen end
  message = tostring(message)  -- "src/player.lua:88: attempt to ..."
  local where, text = message:match("([^/\\:]+%.%w+:%d+): (.*)")
  crash = {message = text or message, where = where or taketurn.null,
    step = last.step or taketurn.null, t = last.time or taketurn.null}
end

local function look()
  local fine, seen = pcall(spec.state)
  if not fine then taketurn.crashed(seen) end
  if fine and type(seen) == "table" then last = seen end
  local out = {}
  for key, value in pairs(last) do out[key] = value end
  out.crash = crash or taketurn.null
  told = crash ~= nil
  return out
end

local function reset(args)
  if not spec.reset then return {error = "no reset yet: give connect() a reset = function(seed) ... end"} end
  let_go()
  next_frame()  -- the game hears of the released keys now, and not in its new run
  love.math.setRandomSeed(args.seed)
  math.randomseed(args.seed)
  local answer = spec.reset(args.seed)
  crash = nil
  return answer
end

local function reset_by_seed(args)
  local answer = reset(args)
  return type(answer) == "table" and answer.error and answer or {reset = true}
end

local function describe()
  return {name = spec.name, version = spec.version, about = taketurn.object(spec.about), actions = actions, tools = tools,
    profile = {"taketurn.readiness", "taketurn.state", "taketurn.reset"},
    notes = {"State moves between two reads unless the game is paused or over."}}
end

-- A copy of a list of tools, with every argument as a JSON schema.
local function tidy(list)
  local out = taketurn.object()
  for name, given in pairs(list or {}) do
    local one = {}
    for key, value in pairs(given) do one[key] = value end
    one.args = taketurn.object()
    for arg, schema in pairs(given.args or {}) do
      one.args[arg] = type(schema) == "string" and {type = schema} or taketurn.object(schema)
    end
    out[name] = one
  end
  return out
end

-- reads: may still be answered when an error has ended the game.
local function every_tool()
  actions, tools = tidy(spec.actions), tidy(spec.tools)
  tools.reset = {about = "A new run. The same seed gives the same run", args = {seed = {type = "integer", default = 1}}, run = reset}
  local own = tidy({
    get_state = {about = "The game now. describe explains it", reads = true, run = look},
    describe = {about = "What each value and action means", reads = true, run = describe},
    set_acts = {about = "Who presses", args = {acts = {type = "string", enum = {"driver", "keys", "both"}}},
      run = function(args) return {acts = args.acts} end},
    ["taketurn.state"] = {about = "get_state, under state", reads = true, run = function() return {state = look()} end},
    ["taketurn.readiness"] = {about = "Can it take a reset?", run = function() return {ready = true} end},
    ["taketurn.reset"] = {about = "reset, by seed", args = {seed = {type = "integer", default = 0}}, run = reset_by_seed},
  })
  all = {}
  for _, list in ipairs({tools, actions, own}) do
    for name, one in pairs(list) do all[name] = one end
  end
end

-- Runs a tool to its end, over as many frames as it takes. Answers an object.
local function run_tool(tool, args)
  local work = coroutine.create(tool.run)
  local fine, body = coroutine.resume(work, args)
  while coroutine.status(work) ~= "dead" do
    next_frame()
    if dying then return ENDED end
    fine, body = coroutine.resume(work)
  end
  if not fine then
    print("TakeTurn: " .. tostring(body))
    return {error = tostring(body)}
  end
  if body ~= nil and (type(body) ~= "table" or #body > 0) then return {value = body} end
  local out = taketurn.object()  -- a copy, because the table may be one of the game's own
  for key, value in pairs(body or {}) do out[key] = value end
  return out
end

local function listed()
  local out = {}
  for name, one in pairs(all) do
    local required = {}
    for arg, schema in pairs(one.args) do
      if schema.default == nil then required[#required + 1] = arg end
    end
    out[#out + 1] = {name = name, description = one.about or "",
      inputSchema = {type = "object", properties = one.args, required = required}}
  end
  table.sort(out, function(a, b) return a.name < b.name end)
  return out
end

local function trouble(code, message) return {error = {code = code, message = message}} end

local function answer_to(message)
  local params = type(message.params) == "table" and message.params or {}
  if message.method == "tools/list" then return {result = {tools = listed()}} end
  if message.method == "resources/list" then return {result = {resources = {}}} end
  if message.method ~= "tools/call" then return trouble(-32601, "Method not found: " .. tostring(message.method)) end
  local tool = all[params.name]
  if not tool then return trouble(-32601, "Tool not found: " .. tostring(params.name)) end
  local args, wrong = check(tool.args, type(params.arguments) == "table" and params.arguments or {})
  if not args then return trouble(-32602, "Invalid params: " .. wrong) end
  moved = moved or params.name == "move"
  local body = dying and not tool.reads and ENDED or run_tool(tool, args)
  local failed = body.error ~= nil
  return {result = {content = {{type = "text", text = failed and tostring(body.error) or encode(body)}},
    structuredContent = body, isError = failed}}
end

-- The wire --------------------------------------------------------------------------------------------------------------
-- A line is one connection: tcp, got (bytes that came), out (bytes that wait to go), text (a message in parts), over (it
-- ended). No call here waits. What is not there yet is looked for again in the next frame.

-- What done() answers, as soon as it answers something. It is asked once a frame, until the time is up.
local function wait_for(seconds, done)
  local till = now() + seconds
  while true do
    local answer = done()
    if answer or now() > till then return answer end
    next_frame()
  end
end

-- Windows takes two seconds to say that a port is closed. An open one answers at once.
local function dial(port, seconds)
  local tcp = socket.tcp()
  tcp:settimeout(0)
  tcp:connect(HOST, port)  -- answers "timeout", because it goes on by itself
  local open = wait_for(seconds, function()
    local _, ready = socket.select(nil, {tcp}, 0)
    return ready[tcp]
  end)
  if not open then tcp:close(); return nil end
  tcp:setoption("tcp-nodelay", true)
  return {tcp = tcp, got = "", out = "", text = "", over = false}
end

-- Sends what can go now and takes what has come.
local function flow(line)
  if line.over then return end
  if line.out ~= "" then
    local sent, why, part = line.tcp:send(line.out)
    line.out = line.out:sub((sent or part or 0) + 1)
    line.over = why ~= nil and why ~= "timeout"
  end
  local whole, why, part = line.tcp:receive(65536)
  line.got = line.got .. (whole or part or "")
  if (why and why ~= "timeout") or #line.got > LONGEST then line.over = true end
end

-- Waits for the lines before the empty one, and takes them. "" when the line ends first.
local function take_head(line, seconds)
  return wait_for(seconds, function()
    flow(line)
    local head, rest = line.got:match("^(.-\r\n)\r\n(.*)$")
    if head then line.got = rest end
    return head or (line.over and "")
  end)
end

-- Not from love.math.random: that would change the game's own luck.
local function random_bytes(count)
  local bytes = {}
  for i = 1, count do bytes[i] = string.char(dice:random(0, 255)) end
  return table.concat(bytes)
end

-- One WebSocket frame. kind: 1 text, 8 the end, 10 the answer to a ping. A client must hide its bytes with a mask.
local function write(line, kind, data)
  local size, mask, hidden = #data, random_bytes(4), {}
  for i = 1, size do hidden[i] = string.char(bit.bxor(data:byte(i), mask:byte((i - 1) % 4 + 1))) end
  local length = string.char(128 + math.min(size, 126))
  if size > 125 then length = length .. string.char(math.floor(size / 256) % 256, size % 256) end
  if size > 65535 then
    length = string.char(255, 0, 0, 0, 0, math.floor(size / 2 ^ 24) % 256, math.floor(size / 65536) % 256) .. length:sub(2)
  end
  line.out = line.out .. string.char(128 + kind) .. length .. mask .. table.concat(hidden)
  flow(line)
end

local function send(line, message)
  message.jsonrpc = "2.0"
  write(line, 1, encode(message))
end

local function hang_up(line)
  if not line.over then write(line, 8, "") end
  line.tcp:close()
end

-- The first byte and the data of the next frame, or nil while not all of it has come.
local function take_frame(line)
  local got = line.got
  local first, size = got:byte(1, 2)
  local more = size == 126 and 2 or size == 127 and 8 or 0  -- a long one has its size in the bytes after
  if not size or #got < 2 + more then return nil end
  if more > 0 then
    size = 0
    for i = 3, 2 + more do size = size * 256 + got:byte(i) end
  end
  local stop = 2 + more + size
  if #got < stop then return nil end
  line.got = got:sub(stop + 1)
  return first, got:sub(3 + more, stop)
end

-- The next message, or nil while there is none.
local function hear(line)
  flow(line)
  for first, data in take_frame, line do
    local kind = first % 16
    if kind == 8 then
      write(line, 8, "")
      line.over = true
      return nil
    elseif kind == 9 then
      write(line, 10, data)
    elseif kind < 3 then  -- text, or more of it
      line.text = line.text .. data
      if first > 127 then  -- the last part
        data, line.text = line.text, ""
        return data
      end
    end
  end
end

-- Finding the host and talking to it -----------------------------------------------------------------------------------

local function url_text(value)
  return (tostring(value):gsub("[^%w%-._~]", function(one) return ("%%%02X"):format(one:byte()) end))
end

local function process_id()
  local ffi = require("ffi")
  local windows = ffi.os == "Windows"
  ffi.cdef(windows and "unsigned long GetCurrentProcessId(void);" or "int getpid(void);")
  return windows and ffi.C.GetCurrentProcessId() or ffi.C.getpid()
end

-- One GET. An empty table when nobody is there, or when the answer is not JSON.
local function ask_port(port, path)
  local line = dial(port, 0.1)
  if not line then return {} end
  line.out = "GET " .. path .. " HTTP/1.1\r\nHost: " .. HOST .. ":" .. port .. "\r\nOrigin: http://" .. HOST
    .. "\r\nConnection: close\r\n\r\n"
  local head = take_head(line, 2 * WAIT)
  local size = head and tonumber(head:lower():match("\r\ncontent%-length:%s*(%d+)"))
  local body = head and wait_for(WAIT, function()
    flow(line)
    return (line.over or (size and #line.got >= size)) and line.got
  end)
  line.tcp:close()
  return decode(body or "")
end

local function find_host(page, tries, pid)
  local path = "/connect?name=" .. url_text(spec.name) .. "&title=" .. url_text(love.window.getTitle())
    .. "&page=" .. page .. "&try=" .. tries .. "&pid=" .. pid
  local given = tonumber(os.getenv("TAKETURN_PORT") or "")
  for port = given or FIRST_PORT, given or LAST_PORT do
    local found = ask_port(port, path)
    if found.url or found.error then return found end
  end
  return {}
end

local function set_mark(new)
  local title = love.window.getTitle()
  if mark ~= "" and title:sub(-#mark) == mark then title = title:sub(1, -#mark - 1) end
  mark = new
  love.window.setTitle(title .. mark)
end

-- One connection, from dialing to its end: "served", "failed" or "refused".
local function talk(found)
  -- "ws://127.0.0.1:80@other.host/" is another address: after the port comes a slash, or nothing.
  local port, path = tostring(found.url):match("^ws://127%.0%.0%.1:(%d+)(.*)$")
  if path == "" then path = "/" end
  if not port or not path:match("^/%S*$") then
    print("TakeTurn: that is not an address on this computer")
    return "refused"
  end
  local line = dial(port, WAIT)
  if not line then return "failed" end
  line.out = "GET " .. path .. " HTTP/1.1\r\nHost: " .. HOST .. ":" .. port .. "\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
    .. "Sec-WebSocket-Key: " .. love.data.encode("string", "base64", random_bytes(16)) .. "\r\nSec-WebSocket-Version: 13\r\n\r\n"
  local head = take_head(line, WAIT) or ""
  if not head:match("^HTTP/1%.1 101") then line.tcp:close(); return "failed" end
  send(line, {id = 1, method = "taketurn/register", params = {sessionId = found.session, token = found.token,
    protocolVersion = {1}, application = {name = spec.name, version = spec.version, language = "lua"}}})
  local how, till = "failed", now() + WAIT
  repeat
    for text in hear, line do
      local message = decode(text)
      if message.method then
        if message.id ~= nil and message.id ~= taketurn.null then
          local reply = answer_to(message)
          reply.id = message.id
          send(line, reply)
        end
      elseif not link and type(message.result) == "table" and message.result.status == "registered" then
        link, how = line, "served"
        set_mark("")
      elseif not link then
        print("TakeTurn: the host refused this game: " .. encode(message.error))
        hang_up(line)
        return type(message.error) == "table" and message.error.code == -32600 and "refused" or "failed"
      end
    end
    next_frame()
  until line.over or (not link and now() > till)
  link = nil
  hang_up(line)
  return how
end

local function serve()
  local url = os.getenv("TAKETURN_TTIC_URL")
  if url then  -- the TakeTurn library says where to connect in this way
    return talk({url = url, session = os.getenv("TAKETURN_TTIC_SESSION"), token = os.getenv("TAKETURN_TTIC_TOKEN")})
  end
  local page, pid, tries = love.data.encode("string", "hex", random_bytes(8)), process_id(), 1
  while true do
    local found, pause = find_host(page, tries, pid), 1
    if found.error == "replaced" then return end  -- a newer window of the game has the connection
    if found.error == "ambiguous" then  -- two windows have the same title, so the host asks for a mark in ours
      set_mark(" " .. tostring(found.code))
      pause = 0.25
    elseif found.url then
      local how = talk(found)
      let_go()
      if how == "refused" then return end
      pause = how == "failed" and tries == 3 and 2 or 0.25
      tries = how == "served" and 1 or math.min(tries + 1, 3)
    end
    wait_for(pause, function() end)
  end
end

-- Start, frame and end -------------------------------------------------------------------------------------------------

local function stop()
  if link then hang_up(link) end
  link, serving = nil, nil
  let_go()
end

-- Goes on with the host's questions until there is nothing more to do in this frame.
local function go_on()
  local fine, why = coroutine.resume(serving)
  if not fine then print("TakeTurn stopped: " .. tostring(why)) end  -- a mistake in this file must not end the game
  if coroutine.status(serving) == "dead" then stop() end
end

-- Once a frame, before the game's own update. connect() sees to it.
function taketurn.frame()
  -- It is not suspended when a reset calls love.update() itself.
  if not serving or coroutine.status(serving) ~= "suspended" then return end
  for key, till in pairs(held) do
    if now() >= till then hold(key, false) end
  end
  go_on()
end

-- An error ends the game, and LOVE will show its error screen. No frame comes any more, so the answers are given from here,
-- until a get_state has read the crash: one second at most. Then the line is closed, because that screen may stay for hours.
local function tell_the_end(message)
  taketurn.crashed(message)
  dying = true
  local till = now() + 1
  while serving and link and now() < till and not (told and link.out == "") do
    go_on()
    love.timer.sleep(0.001)
  end
  if told then love.timer.sleep(0.05) end  -- hanging up at once can throw away an answer that is on its way
  stop()
end

-- Was the game started for TakeTurn? The global arg has every argument as it was typed. For a folder or a .love file its name
-- comes first, and for a fused program it does not, so all of them are looked at.
function taketurn.wanted()
  return os.getenv("TAKETURN_TTIC_URL") ~= nil or is_among(arg or {}, "?taketurn=1")
end

-- Start, if the game was started for TakeTurn. The top of this file says what to give.
function taketurn.connect(given)
  if spec or not taketurn.wanted() then return end
  spec = given
  spec.name, spec.version = spec.name or love.window.getTitle(), spec.version or "1.0.0"
  socket, bit, utf8 = require("socket"), require("bit"), require("utf8")
  dice = love.math.newRandomGenerator(os.time() + math.floor(now() * 1000000) % 1000000000)
  every_tool()
  wrap_keyboard()
  local update, error_screen = love.update, love.errorhandler or love.errhand
  love.update = function(...)
    taketurn.frame()
    if update then return update(...) end
  end
  love.errorhandler = function(message, ...)
    pcall(tell_the_end, message)
    if error_screen then return error_screen(message, ...) end
  end
  serving = coroutine.create(serve)
end

return taketurn
