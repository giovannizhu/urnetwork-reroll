# URnetwork Residential Reroller

A tool for rolling a URnetwork free-plan proxy until its exit node meets residential IP criteria.

## Language

**Auth Code (授权码)**:
A short-lived, single-use credential copied from URnetwork that grants temporary authorization to establish a Session.
_Avoid_: Token, API key, verification code (验证码)

**Session (会话)**:
An active, temporary authenticated connection to a user's URnetwork account redeemed from an Auth Code, revoked when the user disconnects or becomes idle.
_Avoid_: Login, account, bearer token

**Proxy (代理)**:
A URnetwork proxy instance attached to a user's account that exposes an endpoint URL for routing outbound traffic through an Exit.
_Avoid_: Node, server, client

**Exit (出口)**:
The real-world egress point (IP address, ISP, and geographic location) serving a Proxy's outbound traffic; on the free plan, an Exit may silently drift if its underlying provider goes offline.
_Avoid_: Proxy, server, endpoint

**Roll (单次抽卡)**:
A single cycle of replacing the account's Proxy at a target location, inspecting its Exit, and evaluating it against the active screening criteria.
_Avoid_: Retry, request, attempt

**Hunt (抽卡任务)**:
A bounded sequence of Rolls for a chosen target location that stops when a qualifying Exit is found, the Roll limit is reached, or the user cancels.
_Avoid_: Session, job, scan

**Residential (家宽)**:
An Exit originating from consumer home broadband or mobile carrier infrastructure rather than a datacenter or hosting provider, as judged by the active screening criteria.
_Avoid_: Clean IP, native IP

**Single-Exit Lock (单出口锁定)**:
A Proxy configuration constraining all outbound destinations to route through one Exit rather than splitting traffic across a pool of Exits.
_Avoid_: Sticky IP, static proxy

**Exit Drift (出口漂移)**:
A silent change of a free-plan Proxy's Exit (often falling back to a datacenter) after its original provider goes offline.
_Avoid_: Disconnect, rotation

