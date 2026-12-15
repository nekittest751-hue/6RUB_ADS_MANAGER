"""Example GoldDesk plugin. Copy this file to create your own trusted plugin."""
import logging


def on_event(event, context):
    """Called for each event while the Auto Bot is running.

    context contains:
      - account: authenticated FunPayAPI Account instance
      - send_message: account.send_message callable

    Keep handlers quick. Do not log buyer messages, account cookies, or secrets.
    """
    event_type = getattr(getattr(event, "type", None), "name", "unknown")
    logging.info("GoldDesk example plugin received event type: %s", event_type)
