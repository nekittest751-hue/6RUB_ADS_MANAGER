# GoldDesk Python plugins

Add trusted Python modules to this folder. A module is shown in **Авто-бот → Python-плагины** when its filename ends in `.py` and does not start with an underscore.

Each module can define:

```python
import logging

def on_event(event, context):
    account = context["account"]
    send_message = context["send_message"]
    logging.info("Event type: %s", event.type)
```

The handler receives each FunPay Runner event while the bot is running. Keep it fast and handle exceptions. The context exposes the authenticated FunPay account and its message-sending method. Never log Golden Keys, cookies, buyer private data, or other secrets.

**Security:** plugin code runs inside the GoldDesk server process with the server's permissions. Only add code you wrote or reviewed. Plugins cannot be uploaded through the public panel; add them to the repository and redeploy. The example `example_audit.py` is disabled by default.
