"""faction-remote: phone remote (HTTPS + WSS, QR pairing) and the local WebSocket remote API.

Ports (docs/REMOTE-API.md):
  7380  wss/https  phones, authenticated by QR token -> long-lived client key
  7381  ws/http    127.0.0.1 only, local apps / shell / browser overlay
"""
PHONE_PORT = 7380
LOCAL_PORT = 7381
