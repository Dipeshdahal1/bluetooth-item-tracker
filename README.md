# Bluetooth Item Tracker

A DIY AirTag-style tracker for my keys, built from an ESP32, a Raspberry Pi and a buzzer. Passing iPhones pick up the tag through Apple's Find My network. A Kalman filter turns their noisy sightings into one location on a map I can open on my phone.

![The tracker page in demo mode, with made-up sightings around Central Park](docs/demo-map.jpg)

*Demo mode with made-up data. No real locations are in this repository.*

<!-- Photos and videos: put the files in docs/ and add them here, for example:
![The finished tag](docs/tag.jpg)
-->

## How it works

```
ESP32 tag  --Bluetooth beacon-->  Passing iPhone
                                        |
                                encrypted location
                                        v
                                  Apple Find My
                                        |
                                 encrypted reports
                                        v
My phone  <--map over Tailscale--  Raspberry Pi
    |                                   ^  |
    +----------- Play sound ------------+  |
                                           |
ESP32 tag  <--signed Bluetooth command-----+
```

1. **Beacon:** the tag broadcasts a public key over Bluetooth.
2. **Sighting:** a nearby iPhone encrypts its own location with that key and uploads it to Apple.
3. **Decrypt:** the Raspberry Pi downloads the reports and unlocks them with the private key, which only my devices have.
4. **Filter:** the sightings are combined into one best location and an error in meters.
5. **Find:** the page shows the tag on a map, and a button makes the tag beep.

## Key features

- **Map from anywhere:** opens on my phone over a private Tailscale network
- **Play sound:** the Pi sends a signed Bluetooth command and the tag's buzzer goes off
- **Location filtering:** a Kalman filter weighs each sighting by how accurate it is
- **Past 7 days:** a list of where the tag has been and when
- **Left-behind alerts:** learns the tag's usual places and warns an iPhone when it stays somewhere unusual
- **Distance estimate:** turns Bluetooth signal strength into a rough range in meters
- **Demo mode:** try the page with made-up data and no hardware

## The math

Every sighting has a position and an error. A sharp one should count more than a rough one.

**Weighted least squares** ([`best_guess.py`](app/best_guess.py)) combines sightings of a tag that stays still:

$$w_i = \frac{1}{\sigma_i^2} \qquad \hat{x} = \frac{\sum w_i x_i}{\sum w_i} \qquad \hat{\sigma} = \frac{1}{\sqrt{\sum w_i}}$$

For example, 40 ± 20 m and 100 ± 60 m combine to 46 ± 19 m.

**A Kalman filter** ([`kalman.py`](app/kalman.py)) handles a tag that may have moved. The guess gets less certain as time passes, then each new sighting pulls it closer:

$$P \leftarrow P + Q \Delta t \qquad K = \frac{P}{P + R} \qquad x \leftarrow x + K(z - x) \qquad P \leftarrow (1 - K)P$$

The live tracker runs this filter once for east and once for north. With no time between sightings it gives the same answer as weighted least squares, and a test checks that.

| Also used | For | File |
| --- | --- | --- |
| Z-score | Deciding that the tag has left, so the filter starts over | [`has_left.py`](app/has_left.py) |
| DBSCAN-style clustering | Learning usual places | [`usual_places.py`](app/usual_places.py) |
| Linear regression on log distance | Signal strength to meters | [`distance.py`](app/distance.py) |

## Stack

| Part | Built with |
| --- | --- |
| Tag | ESP32, active buzzer, C, ESP-IDF, PlatformIO |
| Home server | Raspberry Pi 3 B+, Python, systemd, Docker |
| Web page | HTML, CSS, JavaScript, Leaflet, OpenStreetMap |
| Location reports | Apple Find My through Macless-Haystack |
| Remote access | Tailscale |
| Security | ECDH and AES-GCM for reports, HMAC-SHA256 for buzzer commands |

## Try the demo

Needs Python 3.10 or newer. No hardware, Apple account or keys.

```bash
git clone https://github.com/Dipeshdahal1/bluetooth-item-tracker.git
cd bluetooth-item-tracker
pip install -r requirements.txt
python app/app.py --demo
```

Run the tests:

```bash
cd app && python -m unittest test_app
cd ../pi/beep && python -m unittest test_beep
```

## Build your own

<details>
<summary>Wiring, keys and setup</summary>

**Wiring:** connect the active buzzer's positive pin to GPIO 25 on the ESP32 and its negative pin to GND. Power the ESP32 over USB.

**Keys:** make a key pair with the [Macless-Haystack](https://github.com/dchristl/macless-haystack) key generator and save the results as `keys/tag1/output/tag1_keyfile` and `keys/tag1/output/tag1_devices.json`. Then make the buzzer secret:

```bash
python -c "import os; open('keys/tag1/beep_secret','wb').write(b'RNG1' + os.urandom(16))"
```

Never commit the `keys` folder. Anyone with the private key can see where the tag has been. It is already in `.gitignore`.

**Tag (Windows):**

```powershell
pip install platformio esptool
pio run -d firmware/tag
.\scripts\flash-esp32.ps1
```

**Raspberry Pi:** use 64-bit Raspberry Pi OS with the hostname `tracker`, and an SSH key saved as `~/.ssh/tracker_pi`. On the Pi, run `setup-pi-server.sh` and `start-pi-server.sh` as root to set up Macless-Haystack. Use a spare Apple account. Then, from the PC:

```powershell
$env:TRACKER_PI_USER = "your-pi-username"
.\scripts\install-pi-beep.ps1
.\scripts\install-pi-page.ps1
```

</details>

## Project structure

```
app/              Tracker page, location math and tests
  best_guess.py   Weighted least squares
  kalman.py       Kalman filter step
  app.py          Web server
  static/         Map page
firmware/tag/     ESP32 firmware: beacon and buzzer
pi/beep/          Sends buzzer commands and reads signal strength
pi/page/          Runs the page on the Raspberry Pi
scripts/          Flashing and install scripts
docs/             Images
```

## Limits

- Locations can be minutes or hours old, because they depend on iPhones passing by.
- Play sound works only when the tag is within Bluetooth range of the Pi.
- The tag stays awake to listen for commands, so it needs USB power for now.
- Find My has no public API for this, so Apple could change it at any time.

Only track things you own.

## Credits

- [Macless-Haystack](https://github.com/dchristl/macless-haystack) and [OpenHaystack](https://github.com/seemoo-lab/openhaystack): report server and the base of the tag firmware
- [Leaflet](https://leafletjs.com) and [OpenStreetMap](https://www.openstreetmap.org/copyright): map

## Author

Designed and built by [Dipesh Dahal](https://github.com/Dipeshdahal1), applied math student at Ohio State. I assembled the hardware and wrote the weighted least squares and Kalman filter functions, and developed the rest with AI tools (Claude).

Licensed under [AGPL-3.0](LICENSE).
