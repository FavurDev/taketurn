# Chrome's prompt on a public page: what we saw

Date: 2026-12-22. Browser: Chrome/159.0.8154.113 on Windows 11.
Script: `test/prompt_test.py` (exit 0). Raw values: `test/prompt-test.json`.

The public page was `https://example.com`. The host was a small stub on `127.0.0.1:47800`.
Each part had a new Chrome profile. The script stops only the Chrome it opened.

**Nobody clicked Allow.** The script gave the permission through Chrome's debugging port (CDP,
`Browser.grantPermissions`, `loopbackNetwork`). That sets the permission but does not answer the open
prompt, so the prompt stayed on screen. Not tested: a person clicking Allow or Block, and whether the
waiting request goes on by itself after a real Allow.

## The prompt

A small window of its own, 334 by 190. Its words, read through Windows UI Automation:

> example.com wants to: Access other apps and services on this device. [Allow] [Block]

## What happened

| Page and first ask | Before the permission | After it, no reload | After a reload |
|---|---|---|---|
| Public page, host running, `fetch /connect` | Hangs, no error: still waiting after about 20 s. Nothing reached the host | The waiting request still hung 2 s later. A new fetch answered in 2 ms, then a WebSocket opened in 2 ms | Fetch answers in 1 ms |
| Public page, host running, WebSocket | Hangs the same way | The waiting socket still hung. A new socket to the same address hung too. A fetch answered in 2 ms | Socket opens in 2 ms |
| Public page, no host running, `fetch /connect` | Fails at once (2 ms, `Failed to fetch`), and the prompt still appears. Once the host starts, the next ask hangs | A new fetch answered in 2 ms | Not tested |
| Page on this computer (`http://127.0.0.1:47800`) | No prompt. Fetch 1 ms, socket 2 ms | - | - |

`navigator.permissions.query({name})` on the public page:

| Name | Before | After |
|---|---|---|
| `loopback-network` | prompt | granted |
| `local-network` | prompt | denied |
| `local-network-access` | prompt | denied |

On this computer's own page `loopback-network` also reads `prompt`, and nothing is asked. So that value
alone does not mean a prompt is showing.

One trap: in an early run a new fetch with the very same address also hung after the permission. With
`cache: "no-store"` and a different `try` value it answered. We think Chrome queues it behind the waiting one.

## What the endpoint does because of this

- The first thing Chrome holds is `/connect`, not the socket. The host hears nothing until Allow.
- No reload was needed, so the console line does not ask for one:
  `TakeTurn: Chrome is asking if this page may reach your computer. Choose Allow.`
- A waiting request on a public page is never canceled.
- The endpoint watches `loopback-network`. If it turns to `granted` and the request is still stuck 5 s
  later, it sends one more, with `cache: "no-store"`.

The built file did this in the same Chrome (`test/chrome.mjs`, exit 0): no line at 3 s, one line at 7 s,
and after the CDP permission it connected with no reload in 5,027 ms, on try 1. Most of that is the 5 s wait.
