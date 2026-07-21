# Philips Smart Lock Home Assistant Integration

This project was originally started simply to listen to lock event notifications. Subsequently, lock and unlock functionalities were also implemented along the way. Since this is still under investigation, the Home Assistant integration might have some limitations; currently, it operates via MQTT.
Running directly on HAOS (Home Assistant OS) may lead to D-Bus resource competition/conflicts. Additionally, Bluetooth signal strength must be sufficient so that your lock is detectable during Bluetooth scanning.


## Features
- Receive/listen to lock status and operation events.
- Lock/Unlock the door via Bluetooth.

## ToDo
- HAOS Addon or another architecture option?

## Supported Models
Alpha, DDL702E, 6200, 6300, 6500, 7300, 9100, 9200, 9300
[Support Model List](support-models.txt)

*OEM:* [Alfred/AJCloud OEM](https://www.alfred-iot.com)


## Required Information Before Use

- Lock Serial Number (Found on the device info page), e.g., `HX123456789`
- App Account & Password



# Installation and Usage

## Installation (on the RPi4 / HA host)
```bash
sudo apt update && sudo apt install -y bluez python3-pip
pip3 install "bleak>=3.0,<4.0" cryptography requests
# optional, for HA via MQTT:
pip3 install paho-mqtt
```

## Obtaining Encryption Keys

This step will output password1, password2, and systemId. **Please keep them secure as they grant access to unlock the door! **
A .env file will also be generated; ** likewise, keep it safe!**


```bash
python3 get_lock_key.py --email 'user@mail.com' --password 'pass' --device-id '門鎖序號' --env

password1: 123456789
password2: 12124
systemId: 111111

```

## Manual Testing

```bash
python3 listen_lock.py --key <32hex>                        # print events to stdout
python3 listen_lock.py --key <32hex> --raw                  # also show idle beacons + hex
python3 listen_lock.py --key <32hex> --device <your-device-id>  # only this lock
LOCK_KEY=<32hex> python3 listen_lock.py                     # key via env instead of --key
```

Example output:
```
21:46:34 [BT:0M:AC:0A:DD:00 -85dBm seq3] event=UNLOCK  method=manual/mechanical  param=102  counter=4
21:46:36 [BT:0M:AC:0A:DD:00 -85dBm seq4] event=LOCK  counter=9
```

## Home Assistant integration (MQTT)

```bash
python3 listen_lock.py --key <32hex> \
  --mqtt-host 127.0.0.1 --mqtt-user <u> --mqtt-pass <p> \
  --mqtt-topic philips_lock/event

```


## Control (unlock/lock)

Manual lock/unlock control requires Bluetooth pairing, which might fail or crash when running directly inside HAOS environments due to system restrictions/conflicts.

```bash
python3 unlock_lock.py --key <32hex> --system-id <hex> --mac <AA:BB:CC:DD:EE:FF> --action unlock
python3 unlock_lock.py --key <32hex> --system-id <hex> --mac <AA:BB:CC:DD:EE:FF> --action lock
BTMAC=<mac> LOCK_KEY=<32hex> LOCK_SYSTEM_ID=<hex> python3 unlock_lock.py --action unlock   # via .env

```






