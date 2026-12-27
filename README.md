<picture>
  <source media="(prefers-color-scheme: dark)" srcset="custom_components/emporia_vue/brand/dark_logo%402x.png">
  <img alt="Emporia Vue for Home Assistant" src="custom_components/emporia_vue/brand/logo%402x.png" height="96">
</picture>

# Emporia Vue Home Assistant Integration

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Validate](https://github.com/alex-savin/hassio-integration-emporia-vue/actions/workflows/validate.yml/badge.svg)](https://github.com/alex-savin/hassio-integration-emporia-vue/actions/workflows/validate.yml)
[![Lint](https://github.com/alex-savin/hassio-integration-emporia-vue/actions/workflows/lint.yml/badge.svg)](https://github.com/alex-savin/hassio-integration-emporia-vue/actions/workflows/lint.yml)

Custom Home Assistant integration that connects to the Emporia Vue WebSocket bridge add-on. Inspired by [ha-emporia-vue](https://github.com/magico13/ha-emporia-vue) but designed for local communication via the WebSocket add-on.

## Prerequisites

This integration requires the **[Emporia Vue WebSocket Add-on](https://github.com/alex-savin/hassio-apps/tree/main/emporia-ws)** to be installed and running.

The add-on connects to Emporia's servers, authenticates with your credentials, and exposes device data via a local websocket. This integration then connects to that websocket to create Home Assistant entities.

### Add-on Installation

1. Add the add-on repository to Home Assistant:
   - Go to **Settings → Add-ons → Add-on Store**
   - Click the three dots (⋮) in the top right → **Repositories**
   - Add: `https://github.com/alex-savin/hassio-apps`
2. Find and install **Emporia Vue WebSocket**
3. Start the add-on. It needs no Emporia credentials: this integration sends them when it connects.

For detailed add-on configuration and endpoints, see the [add-on documentation](https://github.com/alex-savin/hassio-apps/tree/main/emporia-ws).

## Features

- Set up from the UI with the add-on's address, your Emporia username and password, and an optional API token
- The add-on polls Emporia, every 60 seconds by default, and pushes each update to the integration
- **Sensors**: per-device connection status, and energy and power per device and per channel, with device registry entries
- **Switches**: outlets and EV chargers (on/off)

## Installation

### HACS (Recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=alex-savin&repository=hassio-integration-emporia-vue&category=integration)

1. Open HACS in Home Assistant
2. Click "Integrations"
3. Click the three dots in the top right corner
4. Select "Custom repositories"
5. Add this repository URL: `https://github.com/alex-savin/hassio-integration-emporia-vue`
6. Select "Integration" as the category
7. Click "Add"
8. Search for "Emporia Vue" and install it
9. Restart Home Assistant

### Manual Installation

1. Copy `custom_components/emporia_vue/` into your Home Assistant `custom_components/` directory
2. Restart Home Assistant
3. Go to Settings → Devices & Services → Add Integration
4. Search for "Emporia Vue" and follow the setup wizard

## Configuration

During setup, you'll need to provide:

| Field | Description |
|-------|-------------|
| **WebSocket URL** | The default, `ws://a06ed963-emporia-vue-ws:8080/ws`, is right if the add-on runs on the same Home Assistant. For another host, give the add-on's port 8080 a host port in its network settings and use `ws://<host>:<port>/ws` |
| **Username** | Your Emporia account username |
| **Password** | Your Emporia account password |
| **API token** | Only if `api_token` is set in the add-on, which needs version 1.2.0 or later |

If Emporia rejects the password, or the add-on rejects the API token, Home Assistant asks for the new ones.

## Entities

### Sensors (per device)
- Device connection status
- Energy and power of the device: that of its mains, or the sum of its channels if it has none
- Energy and power per channel

### Switches
- Outlet on/off control
- EV charger on/off control

## Automation Examples

### Alert on high energy usage
```yaml
alias: High energy usage alert
trigger:
  - platform: numeric_state
    entity_id: sensor.emporia_vue_total_usage
    above: 5000
action:
  - service: notify.mobile_app_your_phone
    data:
      title: "High Energy Usage"
      message: "Current usage is {{ states('sensor.emporia_vue_total_usage') }}W"
```

### Turn off EV charger during peak hours
```yaml
alias: EV charger peak hours
trigger:
  - platform: time
    at: "16:00:00"
action:
  - service: switch.turn_off
    target:
      entity_id: switch.emporia_vue_ev_charger
```

## How energy is counted

The usage sensors add up the energy that Emporia reports since midnight, so they don't depend on the app's poll interval, and catch up after an outage or a restart. Emporia refreshes that figure every few minutes, so the sensors rise in steps. The usage of a device with mains is that of its mains, not the sum of its circuits.

This needs version 1.2.0 or later of the app. With older ones, energy is estimated from the usage of the last minute.

## Notes / TODO

- Usage coordinator currently uses the device list captured at setup; add dynamic refresh if devices change
- Consider adding services for EVSE rate settings and channel control if needed

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
