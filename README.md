# Philps 智慧鎖 Home Assistant 整合

主要就是想要接受門鎖的事件才開始的，然後就順手做了開門/鎖門。因為還在研究中 Home Assistant 整合可能還有點問題，目前是走 MQTT。
安裝在 HAOS 可能會有 D-Bus 資源競爭的問題，另外就是藍芽訊號強度要用藍芽掃描可以看到你的鎖。


## 功能
- 可以接收事件
- 可以透過藍芽開門/鎖門

## ToDo
- HAOS Addon or somethin else?

## Support Model
Alpha, DDL702E, 6200, 6300, 6500, 6500, 7300, 9100, 9200, 9300
[Support Model List](support-models.txt)

*OEM* [Alfred/AJCloud OEM](https://www.alfred-iot.com)


## 使用本專案前必要資訊

- 門鎖序號（設備資訊頁有） e.g. HX123456789
- 門鎖藍芽 address e.g. 00:00:00:00:00:00 
- APP 帳號 密碼

### 取得金鑰

會輸出 password1, password2 & systemId **請務必妥善保存 可以開鎖的！！**
同時會產生 .env  **一樣請務必妥善保存 可以開鎖的！！**

```bash
python3 get_lock_key.py --email 'user@mail.com' --password 'pass' --device-id '門鎖序號' --env
password1: 123456789
password2: 12124
systemId: 111111

```


# 自訂元件(custom_components)安裝及使用

1. 取得金鑰
1. 把 custom_components 放到 HA/config/ ，然後重新開機
1. 至「設定」>「裝置與服務」>「新增整合」搜尋 philips
1. 填上必要資料

note:
lock_key = password1 + password2.
e.g. 
password1=12345678901234567890
password2=123456
=> lock_key=12345678901234567890123456



# MQTT & python script 安裝及使用 

## Install (on the RPi4 / HA host)
```bash
sudo apt update && sudo apt install -y bluez python3-pip
pip3 install "bleak>=3.0,<4.0" cryptography requests
# optional, for HA via MQTT:
pip3 install paho-mqtt
```

## .env 新增 BTMAC
BTMAC=AA:BB:CC:DD:EE:FF


## 手動測試

```bash
python3 listen_lock.py --key <32hex>                        # print events to stdout
python3 listen_lock.py --key <32hex> --raw                  # also show idle beacons + hex
python3 listen_lock.py --key <32hex> --device BTMAC         # only this lock
LOCK_KEY=<32hex> python3 listen_lock.py                     # key via env instead of --key
```

Example output:
```
21:46:34 [BT:0M:AC:0A:DD:00 -85dBm seq3] event=UNLOCK  method=manual/mechanical  param=102  counter=4
21:46:36 [BT:0M:AC:0A:DD:00 -85dBm seq4] event=LOCK  counter=9
```

## Home Assistant integration (MQTT)

```bash
python3 listen_lock.py  \
  --mqtt-host 127.0.0.1 --mqtt-user <u> --mqtt-pass <p> \
  --mqtt-topic philips_lock/event

```


## Control (unlock/lock)

手動開關鎖，需要進行藍芽配對所以在 HAOS 直接執行會不能用。 
另外不保證一定能用，好像有不同的 BLE 晶片??

```bash
python3 unlock_lock.py --key <32hex> --system-id <hex> --mac <AA:BB:CC:DD:EE:FF> --action unlock
python3 unlock_lock.py --key <32hex> --system-id <hex> --mac <AA:BB:CC:DD:EE:FF> --action lock
BTMAC=<門鎖藍芽address> LOCK_KEY=<32hex> LOCK_SYSTEM_ID=<hex> python3 unlock_lock.py --action unlock   # via .env

```










# 免責聲明與使用條款 (Disclaimer & Terms of Use)

## 1. 專案性質與目的 (Educational & Interoperability Purpose)
* 本專案為**個人學術研究、技術驗證與智慧家庭相容性（Interoperability）**之獨立開發成果。
* 本專案之開發目的僅在於提升設備於個人區域網路（LAN / BLE）與 Home Assistant 等開源生態系之整合能力，絕非用於任何商業用途、侵權行為或未經授權之存取。

## 2. 獨立開發與智財權聲明 (Clean Room Implementation)
* 本專案採用**淨室設計（Clean Room Implementation）**原則進行開發，**未包含、未重製、亦未引用**任何原廠軟體、固件（Firmware）或 Shared Library（如 `.so` 檔）之原始碼。
* 本專案中涉及之通訊協定、API 格式與封包結構，均基於合法取得之硬體設備於本地端觀察運作邏輯後**從零撰寫**，符合台灣《著作權法》第 10 條之 1「思想與表達分離原則」及第 80 條之 2 系統相容性之合理使用規定。

## 3. 非官方關聯聲明 (Non-Affiliation Disclaimer)
* 本專案為完全獨立之開源專案，**與任何智慧鎖製造商、商標持有者或其子公司／關係企業無任何附屬、授權、背書或官方合作關係**。
* 專案內提及之所有品牌名稱、商標及產品型號（例如：Philips、HX 等），其智慧財產權均歸屬於原權利人所有，此處引用僅作相容性標示與技術說明之用。

## 4. 無擔保與責任限制 (No Warranty & Limitation of Liability)
* **按現狀提供（AS IS）：** 本軟體係基於「現狀（AS IS）」及「現有（AS AVAILABLE）」基礎提供，不附帶任何明示或暗示之擔保（包括但不限於適售性、特定目的適用性或不侵權之擔保）。
* **風險自負：** 使用者須自行承擔因下載、安裝或執行本專案腳本所衍生之所有風險。包含但不限於：
  * 硬體設備故障、損壞或保固失效。
  * 原廠雲端帳號受限、停權或服務中斷。
  * 數據遺失或安全風險。
* 在任何情況下，本專案之開發者與貢獻者均不對因使用或無法使用本專案所生之任何直接、間接、附帶、特別、懲罰性或衍生性損害承擔法律責任。

## 5. 使用者遵法義務 (User Compliance)
* 使用者在使用本專案時，必須確保**擁有相關實體硬體之合法物權與帳號使用權**。
* 使用者嚴禁將本專案用於任何非法目的，包含但不限於未經授權侵入他人設備、發送高頻率惡意請求（DoS/DDoS）或對原廠雲端伺服器進行非正常存取。
