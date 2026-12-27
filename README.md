<picture>
  <source media="(prefers-color-scheme: dark)" srcset="custom_components/emporia_vue/brand/dark_logo%402x.png">
  <img alt="Emporia Vue for Home Assistant" src="custom_components/emporia_vue/brand/logo%402x.png" height="96">
</picture>

# Emporia Vue integration for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Validate](https://github.com/alex-savin/hassio-integration-emporia-vue/actions/workflows/validate.yml/badge.svg)](https://github.com/alex-savin/hassio-integration-emporia-vue/actions/workflows/validate.yml)
[![Lint](https://github.com/alex-savin/hassio-integration-emporia-vue/actions/workflows/lint.yml/badge.svg)](https://github.com/alex-savin/hassio-integration-emporia-vue/actions/workflows/lint.yml)

Home Assistant integration for Emporia Vue energy monitors, smart outlets and EV chargers. It connects to the Emporia Vue Websocket app, receives the usage as soon as the app has it, and provides power and energy sensors for every circuit, ready for the Energy dashboard.

## Prerequisites

- Home Assistant 2024.1 or newer
- The **[Emporia Vue Websocket app](https://github.com/alex-savin/hassio-apps/tree/main/emporia-ws)**, version 1.2.0 or newer recommended. Older versions don't send the [energy used since midnight](#how-energy-is-counted). Apps were called add-ons before Home Assistant 2026.2, and need Home Assistant OS or a supervised installation.
- An Emporia account with a device that is set up in the Emporia app on your phone

The Home Assistant app logs in to Emporia's cloud and provides the data of your devices over a websocket. This integration connects to it and creates the entities.

> **Note:** This integration has the same domain, `emporia_vue`, as [ha-emporia-vue](https://github.com/magico13/ha-emporia-vue), which inspired it. You can't install both.

### Install the app

1. Add the app repository to Home Assistant:

   [![Add the repository to your Home Assistant instance.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Falex-savin%2Fhassio-apps)

   Or open the app store in the settings, click the three dots (⋮) → **Repositories**, and add `https://github.com/alex-savin/hassio-apps`.
2. Install **Emporia Vue Websocket** and start it.

The app needs no configuration: your Emporia account is entered in the integration. Its options, such as how often to fetch the data, are described in the [app documentation](https://github.com/alex-savin/hassio-apps/tree/main/emporia-ws).

## Install the integration

### HACS (recommended)

HACS is called **Marketplace** since Home Assistant 2026.11.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=alex-savin&repository=hassio-integration-emporia-vue&category=integration)

1. Click the button above. Or open HACS, click the three dots → **Custom repositories**, and add `https://github.com/alex-savin/hassio-integration-emporia-vue` with the category **Integration**.
2. Download **Emporia Vue (WS Add-on)**.
3. Restart Home Assistant.

### Manual

1. Download `emporia_vue.zip` from the [latest release](https://github.com/alex-savin/hassio-integration-emporia-vue/releases/latest), and extract it in the `custom_components` folder of your Home Assistant configuration directory. This creates the folder `custom_components/emporia_vue`.
2. Restart Home Assistant.

## Configuration

Go to **Settings → Devices & services → Add integration**, and search for **Emporia Vue**.

| Field | Description |
|-------|-------------|
| WebSocket URL | Keep the default, `ws://a06ed963-emporia-vue-ws:8080/ws`, if the app was installed from the repository above and runs on the same Home Assistant. For another host, see the port configuration in the app documentation |
| Username, password | The email address and password of your Emporia account |
| API token | Only if `api_token` is set in the app, which needs version 1.2.0 or newer |

If Emporia later rejects the password, or the app rejects the API token, Home Assistant asks you for the new ones.

To change the account or the websocket URL, remove the integration and add it again.

## Entities

| Entity | Per | Description |
|--------|-----|-------------|
| Power (1 min) | Device and circuit | Average power during the last minute, in W |
| Usage (1 min) | Device and circuit | Energy in kWh, as a total that keeps rising. "1 min" is only part of the name: this is not the usage of the last minute |
| Connection | Device | `on` or `off`: whether the device is connected to Emporia's cloud |
| Outlet | Smart outlet | Switch |
| EV Charger | EV charger | Switch |

- **The usage of a device** is that of its mains, or the sum of its circuits if it has no mains.
- **If a device is offline**, all of its entities except Connection are unavailable.
- **If the app can't be reached**, the entities keep their last values, and the integration reconnects by itself.
- **After you add or rename a device or circuit** in the Emporia app, reload the integration: open **Settings → Devices & services → Emporia Vue**, click the three dots of the entry, and choose **Reload**.

## Energy dashboard

In the [settings of the Energy dashboard](https://my.home-assistant.io/redirect/config_energy/):

- **Electricity grid:** add the usage sensor of your Vue. The sensor of its mains, such as "Channel 1,2,3", measures the same energy, so add only one of the two.
- **Individual devices:** add the usage sensors of the circuits.

For the energy per day or month in a sensor of its own, create a **Utility Meter** helper from a usage sensor.

**With solar panels:** energy that you export to the grid is not counted, and the power is 0 meanwhile. There is no sensor for the export.

## How energy is counted

The usage sensors add up the energy that Emporia reports since midnight, so they don't depend on the app's poll interval, and catch up after an outage or a restart. Emporia refreshes that figure every few minutes, so the sensors rise in steps.

This needs version 1.2.0 or newer of the app. With older ones, energy is estimated from the usage of the last minute.

## Automation examples

Replace the entity IDs with your own, which you find on the page of the device, and `mobile_app_your_phone` with your own notification service. The examples need Home Assistant 2024.10 or newer.

### Notify about high power usage
```yaml
alias: High power usage
triggers:
  - trigger: numeric_state
    entity_id: sensor.your_vue_power_1_min
    above: 5000
    for: "00:10:00"
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: High power usage
      message: >-
        The house has used more than 5 kW for 10 minutes. It is
        {{ states('sensor.your_vue_power_1_min') | round(0) }} W now.
```

### Turn off the EV charger during peak hours
```yaml
alias: EV charger off during peak hours
triggers:
  - trigger: time
    at: "16:00:00"
actions:
  - action: switch.turn_off
    target:
      entity_id: switch.your_ev_charger
```

### Notify if the monitor is offline
```yaml
alias: Energy monitor offline
triggers:
  - trigger: state
    entity_id: sensor.your_vue_connection
    to: "off"
    for: "00:15:00"
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: Energy monitor offline
      message: The Emporia Vue has been offline for 15 minutes. Check its Wi-Fi connection.
```

## Troubleshooting

| Problem | What to check |
|---------|---------------|
| "Failed to connect to the WebSocket server" | Is the app running, and is the websocket URL `ws://a06ed963-emporia-vue-ws:8080/ws`? This also appears if the app can't reach Emporia; its log says so |
| "Invalid authentication" | Do the email address and password work in the Emporia app on your phone? |
| "The app did not accept the API token" | The API token must be the same as `api_token` in the app |
| The usage doesn't rise every minute | This is normal, see [how energy is counted](#how-energy-is-counted) |
| A circuit is missing or has its old name | Reload the integration |

For more details, set `log_level` to `debug` in the app, and [open an issue](https://github.com/alex-savin/hassio-integration-emporia-vue/issues) if that doesn't help.

## License

[MIT](LICENSE)
