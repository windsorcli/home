from automation_runner import mqtt


@mqtt.on("lutron2mqtt/4/button_2/action")
async def pico_press(event: mqtt.Message) -> None:
    if isinstance(event.payload, dict) and event.payload.get("event_type") == "press":
        await mqtt.publish("tuya2mqtt/harness-light-1/light_switch/set", "ON")
