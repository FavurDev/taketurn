# Linux X11 Route Probe Record

- **Schema**: `taketurn-demo/linux-route-record/1`
- ac7_verdict: b
- **Order**: `docker, wsl2`
- **Host**: `Windows 11` / `AMD64` / Python `3.13.17`

## Route: docker

- **Verdict**: `closed`
- **Closed at step**: `D2`

### Step D1

- **Command**: `docker version --format '{{.Server.Version}}'`
- **Exit code**: `0`
- **OK**: `true`
- **Started UTC**: `2026-12-18T22:10:59.165724Z`
- **Elapsed (s)**: `0.065`

```text
29.8.0
```

```text
(empty stderr)
```

### Step D2

- **Command**: `docker pull ghcr.io/linuxserver/baseimage-selkies:ubunturesolute@sha256:65efeffcbee232868721de574ae0ef1bb1350b166f15301743f38250ebe4a814`
- **Exit code**: `1`
- **OK**: `false`
- **Started UTC**: `2026-12-18T22:10:59.273178Z`
- **Elapsed (s)**: `0.665`

```text
(empty stdout)
```

```text
Error response from daemon: manifest unknown
```

## Route: wsl2

- **Verdict**: `closed`
- **Closed at step**: `W4`

### Step W1

- **Command**: `wsl.exe --status`
- **Exit code**: `0`
- **OK**: `true`
- **Started UTC**: `2026-12-18T22:10:59.938538Z`
- **Elapsed (s)**: `0.028`

```text
Default Distribution: Ubuntu
Default Version: 2
```

```text
(empty stderr)
```

### Step W2

- **Command**: `wsl.exe --list --verbose`
- **Exit code**: `0`
- **OK**: `true`
- **Started UTC**: `2026-12-18T22:10:59.967221Z`
- **Elapsed (s)**: `0.021`

```text
  NAME              STATE           VERSION
* Ubuntu            Running         2
  docker-desktop    Running         2
```

```text
(empty stderr)
```

### Step W3

- **Command**: `wsl.exe -d Ubuntu -- uname -a`
- **Exit code**: `0`
- **OK**: `true`
- **Started UTC**: `2026-12-18T22:10:59.988342Z`
- **Elapsed (s)**: `0.067`

```text
Linux build-pc 6.18.33.2-microsoft-standard-WSL2 #1 SMP PREEMPT_DYNAMIC Thu Jun 18 21:54:43 UTC 2026 x86_64 x86_64 x86_64 GNU/Linux
```

```text
(empty stderr)
```

### Step W4

- **Command**: `wsl.exe -d Ubuntu -- sudo -n apt-get install -y xvfb openbox`
- **Exit code**: `1`
- **OK**: `false`
- **Started UTC**: `2026-12-18T22:11:00.156224Z`
- **Elapsed (s)**: `0.058`

```text
(empty stdout)
```

```text
sudo: a password is required
```
