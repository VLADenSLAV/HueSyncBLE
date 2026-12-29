"""Merge incomplete advertisements within one scan. No Windows dependencies."""

import re
from datetime import UTC, datetime
from uuid import UUID

# Bluetooth SIG member UUIDs and HueBLE/const.py, HueBLE/scan.py (see README).
FE0F = "0000fe0f-0000-1000-8000-00805f9b34fb"
NAME_HINT = re.compile(r"(?:\bhue|\bphilips\b|\bsignify\b|light[\s_-]*strip)", re.IGNORECASE)
# Bluetooth SIG, AD types "Service Data - ... UUID".
SERVICE_DATA_WIDTH = {0x16: 2, 0x20: 4, 0x21: 16}


def now():
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def uuid_text(value):
    s = str(value).lower().removeprefix("0x")
    if len(s) in (4, 8):
        s = s.zfill(8) + "-0000-1000-8000-00805f9b34fb"
    return str(UUID(s))


def service_fields(sections):
    """WinRT data sections exclude the AD type. UUID is little-endian on air."""
    fields = {}
    for section in sections:
        width = SERVICE_DATA_WIDTH.get(section.data_type)
        if width:
            data = bytes(section.data)
            if len(data) >= width:
                fields[uuid_text(data[:width][::-1].hex())] = data[width:]
    return fields


def classify(device):
    reasons = []
    if FE0F in device["service_uuids"]:
        reasons.append("FE0F в Service UUIDs")
    if FE0F in device["service_data"]:
        reasons.append("FE0F в Service Data")
    if reasons:
        return "fe0f", reasons
    if any(NAME_HINT.search(name) for name in device["local_names"]):
        return "name", ["похоже рекламное имя"]
    if any(NAME_HINT.search(name) for name in device["os_names"]):
        return "name", ["похоже имя ОС"]
    return "none", []


class Observations:
    def __init__(self):
        self.devices = {}
        self.bad_events = 0
        self.last_error = None

    def add(
        self,
        address,
        name,
        rssi,
        uuids,
        manufacturer,
        services,
        *,
        os_name=None,
        address_type=None,
        connectable=None,
    ):
        address = address.upper()
        ids = {uuid_text(value) for value in uuids}
        mfg = {f"0x{k:04X}": bytes(v).hex() for k, v in manufacturer.items()}
        data = {uuid_text(k): bytes(v).hex() for k, v in services.items()}
        timestamp = now()
        if address not in self.devices:
            self.devices[address] = {
                "address": address,
                "first_seen": timestamp,
                "events": 0,
                "local_names": [],
                "os_names": [],
                "service_uuids": [],
                "manufacturer_data": {},
                "service_data": {},
                "address_types": [],
                "connectable_flags": [],
                "rssi_min": rssi,
                "rssi_max": rssi,
            }
        d = self.devices[address]
        d["last_seen"] = timestamp
        d["events"] += 1
        d["rssi"] = rssi
        d["rssi_min"] = min(rssi, d["rssi_min"])
        d["rssi_max"] = max(rssi, d["rssi_max"])
        for key, value in (
            ("local_names", name),
            ("os_names", os_name),
            ("address_types", address_type),
            ("connectable_flags", connectable),
        ):
            if value is not None and value != "" and value not in d[key]:
                d[key].append(value)
        d["service_uuids"] = sorted(ids.union(d["service_uuids"]))
        d["manufacturer_data"].update(mfg)
        d["service_data"].update(data)
        d["hint"], d["reasons"] = classify(d)

    def receive(self, decoder, *args):
        # A malformed packet must not take down the watcher or the next scan.
        try:
            decoder(self, *args)
        except (AttributeError, OSError, RuntimeError, ValueError, TypeError, OverflowError) as exc:
            self.bad_events += 1
            self.last_error = f"{type(exc).__name__}: {exc}"

    def results(self):
        return sorted(
            self.devices.values(),
            key=lambda d: (("fe0f", "name", "none").index(d["hint"]), -d["rssi_max"], d["address"]),
        )


def from_bleak(records, device, adv):
    records.add(
        device.address,
        adv.local_name,
        adv.rssi,
        adv.service_uuids,
        adv.manufacturer_data,
        adv.service_data,
        os_name=device.name,
    )


def optional_field(event, key):
    # Newer properties may be unavailable on early Windows 10 builds.
    try:
        return getattr(event, key)
    except (AttributeError, OSError, NotImplementedError):
        return None


def from_winrt(records, event):
    adv = event.advertisement
    address = event.bluetooth_address.to_bytes(6, "big").hex(":")
    typ = optional_field(event, "bluetooth_address_type")
    # A scan response alone says nothing about whether the sender is connectable.
    is_response = event.advertisement_type.name == "SCAN_RESPONSE"
    records.add(
        address,
        adv.local_name,
        event.raw_signal_strength_in_dbm,
        adv.service_uuids,
        {m.company_id: m.data for m in adv.manufacturer_data},
        service_fields(adv.data_sections),
        address_type=getattr(typ, "name", None),
        connectable=None if is_response else optional_field(event, "is_connectable"),
    )
